"""Production-hardening tests: OS process timeouts, mid-run cancellation, NaN guards, ZIP bombs, quotas, and cleanup."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import ctypes
from datetime import datetime, timedelta, timezone
import io
import os
from pathlib import Path
import sys
import time
import uuid
import zipfile

from fastapi.testclient import TestClient
import numpy as np
from PIL import Image
import pytest
import torch
import torch.nn as nn

from api.app.auth.service import AuthService
from api.app.core.exceptions import ValidationApiError
from api.app.db.base import Base
from api.app.db.models import EvaluationRun, ResearchArtifact, ResearchJob, User
from api.app.db.session import create_db_engine, create_session_factory
from api.app.main import create_app
from api.app.research.comparison_service import compare_runs_and_benchmarks
from api.app.research.evaluation_service import execute_evaluation_job
from api.app.research.job_manager import ResearchJobManager
from api.app.research.schemas import ComparisonRequestSchema, EvaluationProtocolInput
from api.app.research.security import (
    extract_and_validate_image_zip,
    organize_labeled_evaluation_dataset,
)
from api.app.services.image_service import ImageValidationService
from api.app.services.model_registry import ModelRegistry
from api.tests.conftest import (
    build_unit_settings,
    make_image_bytes,
    register_mock_model,
)


def _zip_bytes(entries: list[tuple[str, bytes]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries:
            zf.writestr(name, data)
    return buf.getvalue()


def _is_pid_alive(pid: int) -> bool:
    """Cross-platform OS-level check whether a child process PID still exists."""
    if sys.platform == "win32":
        SYNCHRONIZE = 0x00100000
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        handle = ctypes.windll.kernel32.OpenProcess(
            SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION,
            False,
            int(pid),
        )
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
            return bool(ok and exit_code.value == STILL_ACTIVE)
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


class NaNLogitsMockNet(nn.Module):
    """Emits non-finite logits to verify evaluation numerical safety."""

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        batch = x.size(0)
        out = torch.zeros((batch, 2), dtype=torch.float32)
        out[:, 0] = float("nan")
        return out


class InfLogitsMockNet(nn.Module):
    """Emits infinite logits to verify evaluation numerical safety."""

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        batch = x.size(0)
        out = torch.zeros((batch, 2), dtype=torch.float32)
        out[:, 1] = float("inf")
        return out


def _make_researcher_headers(app, client: TestClient, email: str) -> tuple[dict[str, str], str]:
    with app.state.session_factory() as db:
        u = AuthService.create_user_with_role(
            db,
            email=email,
            password="StrongPassword123",
            full_name="Hardening Researcher",
            role="researcher",
        )
        db.commit()
        uid = str(u.id)
    tok = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "StrongPassword123"},
    ).json()["access_token"]
    return {"Authorization": f"Bearer {tok}"}, uid


def test_evaluation_rejects_nan_and_infinite_logits_and_deep_folders(tmp_path: Path) -> None:
    settings = build_unit_settings(research_storage_dir=tmp_path / "storage")
    img_svc = ImageValidationService(settings)
    png = make_image_bytes("PNG", (32, 32))

    # Deep nested folder (>3 segments) is strictly rejected
    deep_zip = _zip_bytes([("root/val/benign/b1.png", png), ("root/val/malignant/m1.png", png)])
    staged_deep = extract_and_validate_image_zip(
        raw_zip_bytes=deep_zip,
        dest_dir=tmp_path / "ext_deep",
        image_service=img_svc,
        settings=settings,
        max_files=10,
    )
    with pytest.raises(ValidationApiError, match="nested subdirectories"):
        organize_labeled_evaluation_dataset(staged_deep, expected_num_classes=2)

    # Valid single-wrapper layout works cleanly
    wrap_zip = _zip_bytes([("bundle/benign/b1.png", png), ("bundle/malignant/m1.png", png)])
    staged_wrap = extract_and_validate_image_zip(
        raw_zip_bytes=wrap_zip,
        dest_dir=tmp_path / "ext_wrap",
        image_service=img_svc,
        settings=settings,
        max_files=10,
    )
    dataset = organize_labeled_evaluation_dataset(
        staged_wrap,
        expected_num_classes=2,
        expected_labels=["benign", "malignant"],
    )
    assert len(dataset.dataset_sha256) == 64

    protocol = EvaluationProtocolInput(dataset_id="nan_test_ds")
    for bad_mod in (NaNLogitsMockNet(), InfLogitsMockNet()):
        reg = register_mock_model(
            ModelRegistry(settings),
            model_id="bad_logits_model",
            labels=["benign", "malignant"],
            module=bad_mod,
        )
        with pytest.raises(ValidationApiError, match="non-finite"):
            execute_evaluation_job(
                job_id=uuid.uuid4(),
                registered_model=reg,
                dataset=dataset,
                protocol=protocol,
                settings=settings,
                check_cancelled=lambda: False,
                on_progress=lambda _p, _s: None,
            )


def test_comparison_checks_all_pairs_and_dataset_content_sha256(tmp_path: Path) -> None:
    db_file = tmp_path / "cmp3.db"
    settings = build_unit_settings(database_url=f"sqlite:///{db_file}")
    engine = create_db_engine(settings)
    Base.metadata.create_all(bind=engine)
    session_factory = create_session_factory(engine)

    with session_factory() as db:
        user = User(email="cmp3@example.org", password_hash="h", full_name="Res", role="researcher")
        db.add(user)
        db.flush()

        def _make_run(model_id: str, dataset_sha: str, eval_split: str, acc: float) -> EvaluationRun:
            job = ResearchJob(
                user_id=user.id,
                request_id=f"req-{model_id}",
                job_type="evaluation",
                status="completed",
                parameters={},
            )
            db.add(job)
            db.flush()
            run = EvaluationRun(
                job_id=job.id,
                user_id=user.id,
                model_id=model_id,
                model_architecture="mobilenet_v3_large_256",
                checkpoint_sha256="c" * 64,
                dataset_id="shared_client_name",
                dataset_sha256=dataset_sha,
                num_classes=2,
                class_names=["benign", "malignant"],
                split_protocol="80/20",
                evaluation_split=eval_split,
                preprocessing="224x224 resize_crop",
                stochastic_val_aug=False,
                num_samples=100,
                accuracy=acc,
                macro_precision=acc,
                macro_recall=acc,
                macro_f1=acc,
                weighted_f1=acc,
                inference_seconds=1.0,
                metrics_payload={"metric_caveat": "test"},
            )
            db.add(run)
            db.flush()
            return run

        r1 = _make_run("m1", "sha_a" * 12 + "aaaa", "val", 0.90)
        r2 = _make_run("m2", "sha_b" * 12 + "bbbb", "val", 0.92)  # same dataset_id string, different pixels!
        r3 = _make_run("m3", "sha_a" * 12 + "aaaa", "test", 0.88)  # same sha_a, different split
        db.commit()

        res = compare_runs_and_benchmarks(
            db,
            request_id="cmp-all-pairs",
            current_user=user,
            payload=ComparisonRequestSchema(evaluation_run_ids=[r1.id, r2.id, r3.id]),
        )
        assert res.overall_comparable is False
        assert len(res.comparable_groups) == 3
        # All 3 pairwise combinations (r1-r2, r1-r3, r2-r3) must be recorded
        assert len(res.incompatible_pairs) == 3
        assert any("dataset content hash differs" in msg for msg in res.incompatibility_reasons)
    engine.dispose()


def test_http_zip_bomb_zipslip_quotas_and_rate_limits(tmp_path: Path) -> None:
    db_file = tmp_path / "sec_quota.db"
    settings = build_unit_settings(
        database_url=f"sqlite:///{db_file}",
        research_storage_dir=tmp_path / "storage",
        research_max_archive_uncompressed_bytes=40_000,
        research_max_user_queued_jobs=2,
        research_max_user_active_jobs=2,
        research_worker_concurrency=1,
        research_rate_limit_enabled=True,
        research_rate_limit_requests=8,
        research_rate_limit_window_seconds=60,
    )
    app = create_app(custom_settings=settings)
    with TestClient(app) as client:
        headers, _ = _make_researcher_headers(client.app, client, "quota_res@example.org")
        png = make_image_bytes("PNG", (32, 32))

        # HTTP ZipSlip rejected cleanly (422)
        bad_zip = _zip_bytes([("../evil.png", png)])
        assert (
            client.post(
                "/api/v1/research/enhancement/batch",
                headers=headers,
                files={"archive": ("evil.zip", bad_zip, "application/zip")},
            ).status_code
            == 422
        )

        # HTTP ZIP bomb / uncompressed stream > 40KB rejected cleanly (413)
        big_bmp_or_png = b"\x89PNG\r\n\x1a\n" + (b"\x00" * 45_000)
        bomb_zip = _zip_bytes([("huge.png", big_bmp_or_png)])
        assert (
            client.post(
                "/api/v1/research/optimization",
                headers=headers,
                files={"archive": ("bomb.zip", bomb_zip, "application/zip")},
            ).status_code
            == 413
        )

        # Rate limit & quota enforcement on concurrent submissions
        # Stop background worker temporarily so queued jobs stay queued to test queued quota strictly
        client.app.state.research_job_manager.shutdown()

        good_zip = _zip_bytes([("ok.png", png)])

        def _submit(idx: int) -> int:
            r = client.post(
                "/api/v1/research/enhancement/batch",
                headers={**headers, "X-Request-ID": f"q-req-{idx}"},
                files={"archive": ("ok.zip", good_zip, "application/zip")},
            )
            return r.status_code

        with ThreadPoolExecutor(max_workers=5) as pool:
            statuses = list(pool.map(_submit, range(5)))

        assert statuses.count(202) == 2, f"Expected strictly 2 queued jobs, got {statuses}"
        assert statuses.count(429) == 3

        # Trigger sliding-window compute rate limit (limit=8 total compute requests above: 2 + 5 = 7 so next hits)
        rate_hit = False
        for extra in range(5):
            r = client.post(
                "/api/v1/research/enhancement",
                headers={**headers, "X-Request-ID": f"rl-{extra}"},
                files={"image": ("ok.png", png, "image/png")},
            )
            if r.status_code == 429:
                assert r.json()["error_code"] == "rate_limit_exceeded"
                rate_hit = True
                break
        assert rate_hit is True


def test_process_timeout_kills_os_process_and_midrun_cancel_stops_worker(tmp_path: Path) -> None:
    db_file = tmp_path / "proc_term.db"
    # Very short 0.5s timeout on a heavy 20x15 optimization job guarantees real timeout in child OS process
    settings = build_unit_settings(
        database_url=f"sqlite:///{db_file}",
        research_storage_dir=tmp_path / "storage",
        research_worker_execution_mode="process",
        research_job_timeout_seconds=0.5,
        research_timeout_grace_seconds=0.2,
        research_rate_limit_enabled=False,
    )
    rng = np.random.default_rng(5)
    img_buf = io.BytesIO()
    Image.fromarray(rng.integers(0, 255, (128, 128, 3), dtype=np.uint8), "RGB").save(img_buf, "PNG")
    heavy_zip = _zip_bytes([(f"s{i}.png", img_buf.getvalue()) for i in range(4)])

    app = create_app(custom_settings=settings)
    observed_pid: int | None = None
    with TestClient(app) as client:
        headers, _ = _make_researcher_headers(client.app, client, "timeout_res@example.org")
        sub = client.post(
            "/api/v1/research/optimization",
            headers=headers,
            files={"archive": ("heavy.zip", heavy_zip, "application/zip")},
            data={"algorithm": "hybrid_adaptive", "pop_size": "24", "max_iter": "20", "eval_max_side": "128"},
        )
        assert sub.status_code == 202, sub.text
        job_id = sub.json()["job_id"]

        deadline = time.monotonic() + 10.0
        final_state = None
        while time.monotonic() < deadline:
            st = client.get(f"/api/v1/research/jobs/{job_id}", headers=headers).json()
            if st.get("worker_pid"):
                observed_pid = int(st["worker_pid"])
            if st["status"] in {"completed", "failed", "cancelled"}:
                final_state = st
                break
            time.sleep(0.05)

        assert final_state is not None
        assert final_state["status"] == "failed", final_state
        assert final_state["error_code"] == "job_timeout"
        assert final_state["worker_pid"] is None
        if observed_pid is not None:
            time.sleep(0.2)
            assert _is_pid_alive(observed_pid) is False

    # Part 2: Mid-run cooperative/process cancellation on a longer timeout
    db_file2 = tmp_path / "proc_cancel.db"
    settings2 = build_unit_settings(
        database_url=f"sqlite:///{db_file2}",
        research_storage_dir=tmp_path / "storage2",
        research_worker_execution_mode="process",
        research_job_timeout_seconds=30.0,
        research_timeout_grace_seconds=0.3,
        research_rate_limit_enabled=False,
    )
    app2 = create_app(custom_settings=settings2)
    with TestClient(app2) as client2:
        headers2, _ = _make_researcher_headers(client2.app, client2, "cancel_res@example.org")
        sub2 = client2.post(
            "/api/v1/research/optimization",
            headers=headers2,
            files={"archive": ("heavy.zip", heavy_zip, "application/zip")},
            data={"algorithm": "hybrid_adaptive", "pop_size": "24", "max_iter": "20", "eval_max_side": "128"},
        )
        assert sub2.status_code == 202
        jid2 = sub2.json()["job_id"]

        cancel_pid: int | None = None
        wait_run = time.monotonic() + 10.0
        while time.monotonic() < wait_run:
            st2 = client2.get(f"/api/v1/research/jobs/{jid2}", headers=headers2).json()
            if st2["status"] == "running" and st2.get("worker_pid"):
                cancel_pid = int(st2["worker_pid"])
                break
            time.sleep(0.03)
        assert cancel_pid is not None, "Job did not transition to running state in time."

        can = client2.post(f"/api/v1/research/jobs/{jid2}/cancel", headers=headers2)
        assert can.status_code == 200
        assert can.json()["cancel_requested"] is True

        wait_done = time.monotonic() + 10.0
        done2 = None
        while time.monotonic() < wait_done:
            st2 = client2.get(f"/api/v1/research/jobs/{jid2}", headers=headers2).json()
            if st2["status"] in {"completed", "failed", "cancelled"}:
                done2 = st2
                break
            time.sleep(0.05)

        assert done2 is not None and done2["status"] == "cancelled", done2
        time.sleep(0.2)
        assert _is_pid_alive(cancel_pid) is False


def test_periodic_artifact_cleanup_skips_active_jobs_and_prunes_empty_dirs(tmp_path: Path) -> None:
    db_file = tmp_path / "cleanup.db"
    settings = build_unit_settings(
        database_url=f"sqlite:///{db_file}",
        research_storage_dir=tmp_path / "storage",
    )
    engine = create_db_engine(settings)
    Base.metadata.create_all(bind=engine)
    sf = create_session_factory(engine)
    mgr = ResearchJobManager(
        settings=settings,
        session_factory=sf,
        image_service=ImageValidationService(settings),
        model_registry=ModelRegistry(settings),
    )

    storage = mgr.storage_root
    with sf() as db:
        u = User(email="clean@example.org", password_hash="h", full_name="Clean", role="researcher")
        db.add(u)
        db.flush()

        past = datetime.now(timezone.utc) - timedelta(hours=2)
        j_done = ResearchJob(user_id=u.id, request_id="c1", job_type="optimization", status="completed", parameters={})
        j_run = ResearchJob(user_id=u.id, request_id="c2", job_type="optimization", status="running", parameters={})
        db.add_all([j_done, j_run])
        db.flush()

        p_done = storage / f"jobs/{j_done.id}/artifacts/old.json"
        p_run = storage / f"jobs/{j_run.id}/artifacts/active.json"
        p_done.parent.mkdir(parents=True, exist_ok=True)
        p_run.parent.mkdir(parents=True, exist_ok=True)
        p_done.write_bytes(b"{}")
        p_run.write_bytes(b"{}")

        db.add(
            ResearchArtifact(
                job_id=j_done.id,
                user_id=u.id,
                artifact_type="optimization_result_json",
                filename="old.json",
                content_type="application/json",
                storage_rel_path=f"jobs/{j_done.id}/artifacts/old.json",
                size_bytes=2,
                sha256_checksum="a" * 64,
                expires_at=past,
            )
        )
        db.add(
            ResearchArtifact(
                job_id=j_run.id,
                user_id=u.id,
                artifact_type="optimization_result_json",
                filename="active.json",
                content_type="application/json",
                storage_rel_path=f"jobs/{j_run.id}/artifacts/active.json",
                size_bytes=2,
                sha256_checksum="b" * 64,
                expires_at=past,
            )
        )
        db.commit()
        done_id, run_id = j_done.id, j_run.id

    cleaned = mgr.cleanup_expired_artifacts(batch_limit=10)
    assert cleaned == 1
    assert not (storage / f"jobs/{done_id}").exists()
    assert (storage / f"jobs/{run_id}/artifacts/active.json").is_file()
    engine.dispose()
