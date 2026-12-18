"""Real PostgreSQL + MinIO S3 + TLS + API/Worker separation integration tests (Phase 4 T6)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import io
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid
import zipfile

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.exc import OperationalError

from api.app.auth.service import AuthService
from api.app.core.config import Settings
from api.app.db.models import ResearchArtifact, ResearchJob, User
from api.app.db.session import check_database_connection, create_db_engine, create_session_factory
from api.app.main import create_app
from api.app.research.job_manager import ResearchJobManager
from api.app.research.storage import S3StorageBackend
from api.app.services.image_service import ImageValidationService
from api.app.services.model_registry import ModelRegistry
from api.tests.conftest import REPO_ROOT, make_image_bytes
from api.tests.integration.test_postgres_and_migrations import _get_pg_url, _pg_is_reachable


pytestmark = pytest.mark.postgres


def _get_minio_env() -> dict[str, str] | None:
    endpoint = os.environ.get("TEST_S3_ENDPOINT_URL", "").strip()
    if not endpoint:
        return None
    return {
        "endpoint_url": endpoint,
        "bucket": os.environ.get("TEST_S3_BUCKET", "skin-cancer-research"),
        "access_key": os.environ.get("TEST_S3_ACCESS_KEY_ID", "minioadmin"),
        "secret_key": os.environ.get("TEST_S3_SECRET_ACCESS_KEY", "minioadmin_dev_secret"),
    }


def _zip_bytes(entries: list[tuple[str, bytes]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries:
            zf.writestr(name, data)
    return buf.getvalue()


def test_minio_s3_api_worker_separation_streaming_and_lease_recovery(tmp_path: Path) -> None:
    pg_url = _get_pg_url()
    minio = _get_minio_env()
    if not pg_url or not _pg_is_reachable(pg_url) or minio is None:
        pytest.skip("Set TEST_POSTGRES_URL and TEST_S3_ENDPOINT_URL to run live PostgreSQL+MinIO integration.")

    mig_env = dict(os.environ)
    mig_env["DATABASE_URL"] = pg_url
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "api/alembic.ini", "upgrade", "head"],
        cwd=str(REPO_ROOT),
        env=mig_env,
        check=True,
    )

    s3_prefix = f"inttest/{uuid.uuid4().hex[:8]}"
    s3_client_cfg = {
        "storage_backend": "s3",
        "s3_bucket_name": minio["bucket"],
        "s3_region": "ap-south-1",
        "s3_key_prefix": s3_prefix,
        "s3_endpoint_url": minio["endpoint_url"],
        "s3_force_path_style": True,
        "s3_access_key_id": minio["access_key"],
        "s3_secret_access_key": minio["secret_key"],
        "s3_use_ssl": minio["endpoint_url"].startswith("https://"),
        "s3_sse_algorithm": "none",
    }

    api_settings = Settings(
        app_env="test",
        repo_root=REPO_ROOT,
        database_url=pg_url,
        jwt_secret_key="pg-phase4-jwt-secret-key-at-least-32-chars",
        api_key_pepper="pg-phase4-api-key-pepper-at-least-32-chars",
        research_role_mode="api",
        enable_embedded_research_worker=False,
        enable_repo_verified_model=False,
        research_storage_dir=tmp_path / "api_never_used_for_artifacts",
        auth_rate_limit_enabled=False,
        research_rate_limit_enabled=False,
        **s3_client_cfg,
    )
    worker_settings = Settings(
        app_env="test",
        repo_root=REPO_ROOT,
        database_url=pg_url,
        jwt_secret_key="pg-phase4-jwt-secret-key-at-least-32-chars",
        api_key_pepper="pg-phase4-api-key-pepper-at-least-32-chars",
        research_role_mode="worker",
        research_worker_concurrency=1,
        research_lease_seconds=3.0,
        research_heartbeat_interval_seconds=0.5,
        research_job_stale_seconds=3.0,
        enable_repo_verified_model=False,
        research_storage_dir=tmp_path / "worker_scratch_only",
        **s3_client_cfg,
    )

    api_app = create_app(custom_settings=api_settings)
    with TestClient(api_app) as client:
        # 1. API container starts cleanly with zero embedded dispatcher/worker threads
        assert api_app.state.research_job_manager._dispatcher_thread is None
        assert api_app.state.research_job_manager._executor is None

        email = f"phase4-{uuid.uuid4().hex[:8]}@example.org"
        reg_resp = client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": "StrongPassword!123", "full_name": "Phase 4 Researcher"},
        )
        assert reg_resp.status_code == 201, reg_resp.text
        sf = api_app.state.session_factory
        with sf() as db:
            user = db.scalar(select(User).where(User.email == email))
            assert user is not None
            user.role = "researcher"
            db.commit()

        login_resp = client.post("/api/v1/auth/login", json={"email": email, "password": "StrongPassword!123"})
        assert login_resp.status_code == 200
        headers = {"Authorization": f"Bearer {login_resp.json()['access_token']}"}

        # 2. Submit optimization job via API -> staged input goes to MinIO, stays queued because API has no worker
        sample_zip = _zip_bytes([("s1.png", make_image_bytes("PNG", (64, 64), (100, 140, 120)))])
        sub = client.post(
            "/api/v1/research/optimization",
            files={"archive": ("samples.zip", sample_zip, "application/zip")},
            data={"algorithm": "pso", "pop_size": 4, "max_iter": 2, "eval_max_side": 48},
            headers=headers,
        )
        assert sub.status_code == 202, sub.text
        job_id = uuid.UUID(sub.json()["job_id"])

        time.sleep(0.4)
        st_queued = client.get(f"/api/v1/research/jobs/{job_id}", headers=headers)
        assert st_queued.status_code == 200 and st_queued.json()["status"] == "queued"

        # Verify input.zip actually exists in MinIO S3
        s3_backend = api_app.state.research_job_manager.storage
        assert isinstance(s3_backend, S3StorageBackend)
        assert s3_backend.exists(f"jobs/{job_id}/workspace/inputs/input.zip")

        # 3. Inject an expired running lease from a crashed worker sharing MinIO S3 input
        expired_job_id = uuid.uuid4()
        with sf() as db:
            owner = db.scalar(select(User).where(User.email == email))
            assert owner is not None
            exp_rel = f"jobs/{expired_job_id}/workspace"
            s3_backend.put_bytes(
                f"{exp_rel}/inputs/input.zip",
                sample_zip,
                content_type="application/zip",
                metadata={"user_id": str(owner.id), "job_id": str(expired_job_id)},
            )
            db.add(
                ResearchJob(
                    id=expired_job_id,
                    user_id=owner.id,
                    request_id=f"exp-s3-{uuid.uuid4().hex[:8]}",
                    job_type="optimization",
                    status="running",
                    worker_id="crashed-ecs-worker",
                    attempt_count=1,
                    max_attempts=2,
                    parameters={"algorithm": "pso", "pop_size": 4, "max_iter": 2, "eval_max_side": 48},
                    workspace_rel_dir=exp_rel,
                    started_at=datetime.now(timezone.utc) - timedelta(seconds=60),
                    heartbeat_at=datetime.now(timezone.utc) - timedelta(seconds=60),
                    lease_expires_at=datetime.now(timezone.utc) - timedelta(seconds=30),
                )
            )
            db.commit()

        # 4. Boot separate Worker instance pointing at same PostgreSQL + MinIO S3
        w_engine = create_db_engine(worker_settings)
        w_sf = create_session_factory(w_engine)
        worker_mgr = ResearchJobManager(
            settings=worker_settings,
            session_factory=w_sf,
            image_service=ImageValidationService(worker_settings),
            model_registry=ModelRegistry(worker_settings),
        )
        worker_mgr.start()
        try:
            dl = time.monotonic() + 150.0
            r1 = {}
            r2 = {}
            while time.monotonic() < dl:
                r1 = client.get(f"/api/v1/research/jobs/{job_id}", headers=headers).json()
                r2 = client.get(f"/api/v1/research/jobs/{expired_job_id}", headers=headers).json()
                if r1["status"] == "completed" and r2["status"] == "completed":
                    break
                if r1["status"] in {"failed", "cancelled"} or r2["status"] in {"failed", "cancelled"}:
                    raise AssertionError(f"S3 worker job terminated unexpectedly: r1={r1}, r2={r2}")
                time.sleep(0.2)
            else:
                raise AssertionError(
                    f"Separate Worker did not complete queued + recovered S3 jobs in time: r1={r1}, r2={r2}"
                )
        finally:
            worker_mgr.shutdown()
            w_engine.dispose()

        # 5. Stream artifact back through API from MinIO S3 (even after worker is shut down!)
        res_payload = client.get(f"/api/v1/research/jobs/{job_id}/results", headers=headers).json()
        assert res_payload["artifacts"]
        art_id = res_payload["artifacts"][0]["id"]
        dl_resp = client.get(f"/api/v1/research/jobs/{job_id}/artifacts/{art_id}", headers=headers)
        assert dl_resp.status_code == 200
        assert len(dl_resp.content) > 0
        assert dl_resp.headers.get("X-Content-SHA256") == res_payload["artifacts"][0]["sha256_checksum"]

        # 6. Verify real MinIO S3 multipart upload (>5 MiB) persists SHA-256 metadata + fails closed on missing owner
        mp_s3 = S3StorageBackend(
            bucket=minio["bucket"],
            region_name="ap-south-1",
            key_prefix=f"{s3_prefix}/mp",
            endpoint_url=minio["endpoint_url"],
            force_path_style=True,
            access_key_id=minio["access_key"],
            secret_access_key=minio["secret_key"],
            use_ssl=minio["endpoint_url"].startswith("https://"),
            sse_algorithm="none",
            multipart_threshold_bytes=5 * 1024 * 1024,
            multipart_chunk_bytes=5 * 1024 * 1024,
        )
        mp_payload = b"M" * (5 * 1024 * 1024 + 1024)
        mp_key = f"jobs/{job_id}/artifacts/multipart_test.bin"
        mp_stored = mp_s3.put_bytes(
            mp_key,
            mp_payload,
            content_type="application/octet-stream",
            metadata={"user_id": str(owner.id), "job_id": str(job_id)},
        )
        mp_head = mp_s3.head(mp_key)
        assert mp_head is not None
        assert mp_head.sha256 == mp_stored.sha256
        assert mp_head.size_bytes == len(mp_payload)

        unowned_key = f"jobs/{job_id}/artifacts/unowned.bin"
        mp_s3.put_bytes(unowned_key, b"missing-owner", content_type="application/octet-stream")
        from api.app.research.storage import StorageIntegrityError

        with pytest.raises(StorageIntegrityError):
            mp_s3.read_bytes(unowned_key, expected_user_id=owner.id, expected_job_id=job_id)


def test_real_postgres_tls_verify_full_succeeds_and_wrong_ca_fails() -> None:
    tls_pg_url = os.environ.get("TEST_TLS_POSTGRES_URL", "").strip()
    ca_cert = os.environ.get("TEST_TLS_POSTGRES_CA", "").strip()
    bad_ca = os.environ.get("TEST_TLS_POSTGRES_BAD_CA", "").strip()
    if not tls_pg_url or not ca_cert or not bad_ca:
        pytest.skip("Set TEST_TLS_POSTGRES_URL, TEST_TLS_POSTGRES_CA, TEST_TLS_POSTGRES_BAD_CA for live TLS test.")

    good_settings = Settings(
        app_env="production",
        repo_root=REPO_ROOT,
        database_url=tls_pg_url,
        db_ssl_mode="verify-full",
        db_ssl_root_cert=ca_cert,
        jwt_secret_key="tls-test-jwt-secret-key-at-least-32-characters",
        api_key_pepper="tls-test-api-key-pepper-at-least-32-characters",
        research_role_mode="worker",
    )
    good_settings.validate_runtime_security()
    eng = create_db_engine(good_settings)
    try:
        assert check_database_connection(eng) is True
    finally:
        eng.dispose()

    bad_settings = Settings(
        app_env="production",
        repo_root=REPO_ROOT,
        database_url=tls_pg_url,
        db_ssl_mode="verify-full",
        db_ssl_root_cert=bad_ca,
        jwt_secret_key="tls-test-jwt-secret-key-at-least-32-characters",
        api_key_pepper="tls-test-api-key-pepper-at-least-32-characters",
        research_role_mode="worker",
    )
    bad_settings.validate_runtime_security()
    bad_eng = create_db_engine(bad_settings)
    try:
        assert check_database_connection(bad_eng) is False
        with pytest.raises(OperationalError):
            with bad_eng.connect() as conn:
                conn.exec_driver_sql("SELECT 1")
    finally:
        bad_eng.dispose()


def test_live_docker_compose_api_and_worker_smoke() -> None:
    base_url = os.environ.get("TEST_COMPOSE_API_URL", "").strip()
    if not base_url:
        pytest.skip("Set TEST_COMPOSE_API_URL (e.g. http://127.0.0.1:8000) to run live Compose smoke checks.")

    with httpx.Client(base_url=base_url, timeout=15.0) as http:
        health = http.get("/health")
        assert health.status_code == 200
        ready = http.get("/ready")
        assert ready.status_code == 200 and ready.json()["ready"] is True
