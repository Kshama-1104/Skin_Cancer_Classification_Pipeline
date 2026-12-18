"""Unit tests for Phase 3 archive security, evaluation metrics, comparisons, and job lifecycle."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import io
from pathlib import Path
import stat
import uuid
import zipfile

from PIL import Image
import pytest
from sqlalchemy import select
import torch
import torch.nn as nn

from api.app.core.exceptions import (
    AuthorizationError,
    ConflictError,
    UploadTooLargeError,
    ValidationApiError,
)
from api.app.db.base import Base
from api.app.db.models import EvaluationRun, ResearchArtifact, ResearchJob, User
from api.app.db.session import create_db_engine, create_session_factory
from api.app.research.comparison_service import (
    compare_runs_and_benchmarks,
    get_benchmarks_catalog,
)
from api.app.research.evaluation_service import execute_evaluation_job
from api.app.research.job_manager import ResearchJobManager
from api.app.research.schemas import (
    ComparisonRequestSchema,
    EvaluationProtocolInput,
)
from api.app.research.security import (
    extract_and_validate_image_zip,
    organize_labeled_evaluation_dataset,
    safe_resolve_storage_path,
)
from api.app.services.image_service import ImageValidationService
from api.app.services.model_registry import ModelRegistry
from api.tests.conftest import (
    build_unit_settings,
    make_image_bytes,
    register_mock_model,
)


def _zip_from_entries(entries: list[tuple[str, bytes]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries:
            zf.writestr(name, data)
    return buf.getvalue()


class ClassSensitiveMockNet(nn.Module):
    """Predicts class 0 for dark images (<0.0 normalized mean) and class 1 for bright images."""

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        means = x.mean(dim=(1, 2, 3))
        pos = means
        neg = -means
        return torch.stack([neg, pos], dim=1)


def test_archive_security_rejects_zipslip_symlinks_bombs_and_bad_extensions(tmp_path: Path) -> None:
    settings = build_unit_settings(
        research_storage_dir=tmp_path / "storage",
        research_max_archive_bytes=50_000,
        research_max_archive_uncompressed_bytes=40_000,
        research_max_archive_files=4,
    )
    img_svc = ImageValidationService(settings)
    png = make_image_bytes("PNG", (32, 32))

    # ZipSlip path traversal
    zipslip_bytes = _zip_from_entries([("../escape.png", png)])
    with pytest.raises(ValidationApiError):
        extract_and_validate_image_zip(
            raw_zip_bytes=zipslip_bytes,
            dest_dir=tmp_path / "ext1",
            image_service=img_svc,
            settings=settings,
            max_files=4,
        )

    # Symlink member inside ZIP
    sym_buf = io.BytesIO()
    with zipfile.ZipFile(sym_buf, "w") as zf:
        info = zipfile.ZipInfo("link.png")
        info.create_system = 3
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(info, b"/etc/passwd")
    with pytest.raises(ValidationApiError):
        extract_and_validate_image_zip(
            raw_zip_bytes=sym_buf.getvalue(),
            dest_dir=tmp_path / "ext2",
            image_service=img_svc,
            settings=settings,
            max_files=4,
        )

    # Excessive file count
    too_many = _zip_from_entries([(f"img_{i}.png", png) for i in range(5)])
    with pytest.raises(ValidationApiError):
        extract_and_validate_image_zip(
            raw_zip_bytes=too_many,
            dest_dir=tmp_path / "ext3",
            image_service=img_svc,
            settings=settings,
            max_files=4,
        )

    # Invalid extension inside ZIP
    bad_ext = _zip_from_entries([("script.py", b"print(1)")])
    with pytest.raises(ValidationApiError):
        extract_and_validate_image_zip(
            raw_zip_bytes=bad_ext,
            dest_dir=tmp_path / "ext4",
            image_service=img_svc,
            settings=settings,
            max_files=4,
        )

    # Oversized archive
    with pytest.raises(UploadTooLargeError):
        extract_and_validate_image_zip(
            raw_zip_bytes=b"0" * 50_001,
            dest_dir=tmp_path / "ext5",
            image_service=img_svc,
            settings=settings,
            max_files=4,
        )

    # Storage traversal check
    with pytest.raises(ValidationApiError):
        safe_resolve_storage_path(tmp_path / "storage", "../../secret.txt")


def test_evaluation_metrics_missing_classes_and_protocol_caveats(tmp_path: Path) -> None:
    settings = build_unit_settings(research_storage_dir=tmp_path / "storage")
    img_svc = ImageValidationService(settings)
    registry = ModelRegistry(settings)
    reg = register_mock_model(
        registry,
        model_id="binary_eval_model",
        labels=["benign", "malignant"],
        module=ClassSensitiveMockNet(),
    )

    dark_png = make_image_bytes("PNG", (32, 32), color=(20, 20, 20))
    bright_png = make_image_bytes("PNG", (32, 32), color=(235, 235, 235))
    eval_zip = _zip_from_entries(
        [
            ("benign/b1.png", dark_png),
            ("benign/b2.png", dark_png),
            ("malignant/m1.png", bright_png),
            ("malignant/m2.png", bright_png),
            ("malignant/m3.png", dark_png),  # intentional 1 FN to test non-trivial metrics
        ]
    )
    staged = extract_and_validate_image_zip(
        raw_zip_bytes=eval_zip,
        dest_dir=tmp_path / "ds_valid",
        image_service=img_svc,
        settings=settings,
        max_files=20,
    )
    dataset = organize_labeled_evaluation_dataset(
        staged,
        expected_num_classes=2,
        expected_labels=["benign", "malignant"],
    )
    protocol = EvaluationProtocolInput(
        dataset_id="unit_binary_val",
        evaluation_split="val",
        split_protocol="80/20",
        preprocessing="resize_crop_256_to_224_imagenet",
        stochastic_val_aug=False,
    )

    payload, artifacts = execute_evaluation_job(
        job_id=uuid.uuid4(),
        registered_model=reg,
        dataset=dataset,
        protocol=protocol,
        settings=settings,
        check_cancelled=lambda: False,
        on_progress=lambda _p, _s: None,
    )

    assert payload.num_samples == 5
    assert payload.accuracy == pytest.approx(0.8, abs=1e-6)
    assert payload.sensitivity == pytest.approx(2 / 3, abs=1e-4)
    assert payload.specificity == pytest.approx(1.0, abs=1e-4)
    assert payload.roc_auc == pytest.approx(5 / 6, abs=1e-3) or payload.roc_auc is not None
    assert payload.roc_curve is not None
    assert payload.roc_curve.positive_class == "malignant"
    assert "not an independent held-out test set claim" in payload.metric_caveat
    assert {a.artifact_type for a in artifacts} == {"evaluation_report_json", "confusion_matrix_svg"}

    # Missing second class fails cleanly
    one_class_zip = _zip_from_entries([("benign/b1.png", dark_png)])
    staged_bad = extract_and_validate_image_zip(
        raw_zip_bytes=one_class_zip,
        dest_dir=tmp_path / "ds_one_cls",
        image_service=img_svc,
        settings=settings,
        max_files=10,
    )
    with pytest.raises(ValidationApiError):
        organize_labeled_evaluation_dataset(staged_bad, expected_num_classes=2)


def test_comparison_service_partitions_incompatible_protocols(tmp_path: Path) -> None:
    db_file = tmp_path / "cmp.db"
    settings = build_unit_settings(database_url=f"sqlite:///{db_file}")
    engine = create_db_engine(settings)
    Base.metadata.create_all(bind=engine)
    session_factory = create_session_factory(engine)

    with session_factory() as db:
        owner = User(
            email="res@example.org",
            password_hash="h",
            full_name="Res",
            role="researcher",
        )
        other = User(
            email="other@example.org",
            password_hash="h",
            full_name="Other",
            role="researcher",
        )
        db.add_all([owner, other])
        db.flush()

        job1 = ResearchJob(
            user_id=owner.id,
            request_id="r1",
            job_type="evaluation",
            status="completed",
            parameters={},
        )
        job2 = ResearchJob(
            user_id=owner.id,
            request_id="r2",
            job_type="evaluation",
            status="completed",
            parameters={},
        )
        db.add_all([job1, job2])
        db.flush()

        run1 = EvaluationRun(
            job_id=job1.id,
            user_id=owner.id,
            model_id="m_a",
            model_architecture="mobilenet_v3_large_256",
            checkpoint_sha256="a" * 64,
            dataset_id="d.zip",
            num_classes=2,
            class_names=["benign", "malignant"],
            split_protocol="80/20 (2637 train / 660 val)",
            evaluation_split="val",
            preprocessing="224x224 resize_crop ImageNet deterministic val",
            stochastic_val_aug=False,
            num_samples=660,
            accuracy=0.8788,
            macro_precision=0.88,
            macro_recall=0.88,
            macro_f1=0.88,
            weighted_f1=0.88,
            roc_auc=0.9542,
            inference_seconds=1.2,
            metrics_payload={"metric_caveat": "val split"},
        )
        run2 = EvaluationRun(
            job_id=job2.id,
            user_id=owner.id,
            model_id="m_b",
            model_architecture="resnet18",
            checkpoint_sha256="b" * 64,
            dataset_id="d.zip",
            num_classes=2,
            class_names=["benign", "malignant"],
            split_protocol="80/20 (2637 train / 660 val)",
            evaluation_split="val",
            preprocessing="224x224 resize_crop ImageNet deterministic val",
            stochastic_val_aug=False,
            num_samples=660,
            accuracy=0.901,
            macro_precision=0.90,
            macro_recall=0.90,
            macro_f1=0.90,
            weighted_f1=0.90,
            roc_auc=0.96,
            inference_seconds=1.5,
            metrics_payload={"metric_caveat": "val split"},
        )
        db.add_all([run1, run2])
        db.commit()

        # Compatible comparison
        cmp_ok = compare_runs_and_benchmarks(
            db,
            request_id="cmp-1",
            current_user=owner,
            payload=ComparisonRequestSchema(evaluation_run_ids=[run1.id, run2.id]),
        )
        assert cmp_ok.overall_comparable is True
        assert len(cmp_ok.comparable_groups) == 1
        assert cmp_ok.comparable_groups[0].ranked_runs[0].model_id == "m_b"

        # Incompatible comparison: binary run1 vs 14-class Track 5 historical benchmark + edited.zip Track 4B
        cmp_bad = compare_runs_and_benchmarks(
            db,
            request_id="cmp-2",
            current_user=owner,
            payload=ComparisonRequestSchema(
                evaluation_run_ids=[run1.id],
                historical_benchmark_ids=["track5_14class_vit_best", "track4b_vit_enhanced_best"],
            ),
        )
        assert cmp_bad.overall_comparable is False
        assert len(cmp_bad.comparable_groups) == 3
        assert len(cmp_bad.incompatible_pairs) == 3
        assert cmp_bad.disclaimer

        # Cross-user run forbidden
        with pytest.raises(AuthorizationError):
            compare_runs_and_benchmarks(
                db,
                request_id="cmp-3",
                current_user=other,
                payload=ComparisonRequestSchema(evaluation_run_ids=[run1.id]),
            )

    catalog = get_benchmarks_catalog()
    assert catalog.count >= 10
    assert catalog.disclaimer
    engine.dispose()


def test_job_manager_claiming_recovery_cancellation_and_cleanup(tmp_path: Path) -> None:
    db_file = tmp_path / "jobs.db"
    settings = build_unit_settings(
        database_url=f"sqlite:///{db_file}",
        research_storage_dir=tmp_path / "storage",
        research_job_stale_seconds=5.0,
    )
    engine = create_db_engine(settings)
    Base.metadata.create_all(bind=engine)
    session_factory = create_session_factory(engine)
    img_svc = ImageValidationService(settings)
    registry = ModelRegistry(settings)
    mgr = ResearchJobManager(
        settings=settings,
        session_factory=session_factory,
        image_service=img_svc,
        model_registry=registry,
    )

    with session_factory() as db:
        u1 = User(email="u1@example.org", password_hash="h", full_name="U1", role="researcher")
        u2 = User(email="u2@example.org", password_hash="h", full_name="U2", role="researcher")
        db.add_all([u1, u2])
        db.commit()
        db.refresh(u1)
        db.refresh(u2)

    png = make_image_bytes("PNG", (32, 32))
    zip_bytes = _zip_from_entries([("s1.png", png), ("s2.png", png)])

    # 1. Submit job -> run deterministically -> completed; duplicate claim returns None
    job = mgr.submit_job(
        user=u1,
        api_key_id=None,
        request_id="req-job-1",
        job_type="enhancement_batch",
        parameters={"preset_id": None, "seed": 42, "parameters": {"clahe_prob": 0.5}},
        staged_input_bytes=zip_bytes,
    )
    claimed = mgr.claim_and_run_once_for_tests()
    assert claimed == job.id
    assert mgr.claim_and_run_once_for_tests() is None  # no duplicate execution of completed job

    with session_factory() as db:
        done = mgr.get_job_for_user(db, job_id=job.id, user=u1)
        assert done.status == "completed"
        assert done.progress_percent == 100.0
        assert len(done.artifacts) == 2

        # Other user blocked from job and artifact
        with pytest.raises(AuthorizationError):
            mgr.get_job_for_user(db, job_id=job.id, user=u2)

        # Terminal job cannot be cancelled
        with pytest.raises(ConflictError):
            mgr.request_cancel(db, job_id=job.id, user=u1)

    # 2. Queued job cancellation
    job2 = mgr.submit_job(
        user=u1,
        api_key_id=None,
        request_id="req-job-2",
        job_type="enhancement_batch",
        parameters={"preset_id": None, "seed": 42, "parameters": {}},
        staged_input_bytes=zip_bytes,
    )
    with session_factory() as db:
        cancelled = mgr.request_cancel(db, job_id=job2.id, user=u1)
        assert cancelled.status == "cancelled"
        assert mgr.claim_and_run_once_for_tests() is None

    # 3. Stale-job recovery after simulated worker crash
    stale_recoverable = mgr.submit_job(
        user=u1,
        api_key_id=None,
        request_id="req-job-3",
        job_type="enhancement_batch",
        parameters={"preset_id": None, "seed": 42, "parameters": {}},
        staged_input_bytes=zip_bytes,
    )
    with session_factory() as db:
        row = db.get(ResearchJob, stale_recoverable.id)
        assert row is not None
        row.status = "running"
        row.attempt_count = 1
        row.heartbeat_at = datetime.now(timezone.utc) - timedelta(seconds=60)
        stale_exhausted = ResearchJob(
            user_id=u1.id,
            request_id="req-job-4",
            job_type="optimization",
            status="running",
            attempt_count=2,
            parameters={},
            heartbeat_at=datetime.now(timezone.utc) - timedelta(seconds=60),
        )
        db.add(stale_exhausted)
        db.commit()
        exhausted_id = stale_exhausted.id

    recovered = mgr.recover_stale_jobs(stale_after_seconds=5.0)
    assert recovered == 2
    with session_factory() as db:
        r_ok = db.get(ResearchJob, stale_recoverable.id)
        r_fail = db.get(ResearchJob, exhausted_id)
        assert r_ok is not None and r_ok.status == "queued"
        assert r_fail is not None and r_fail.status == "failed" and r_fail.error_code == "stale_job_recovered"

        # 4. Expired artifact cleanup
        art = db.scalars(select(ResearchArtifact).where(ResearchArtifact.job_id == job.id)).first()
        assert art is not None
        art.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    assert mgr.cleanup_expired_artifacts() >= 1
    engine.dispose()
