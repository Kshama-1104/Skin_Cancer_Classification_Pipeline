"""Real PostgreSQL 16 concurrency, lease, heartbeat, DB-disconnect, and quota tests."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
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
import numpy as np
from PIL import Image
import pytest
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.exc import OperationalError

from api.app.auth.service import AuthService
from api.app.core.config import Settings
from api.app.db.models import ResearchArtifact, ResearchJob, User
from api.app.db.session import create_db_engine, create_session_factory
from api.app.main import create_app
from api.app.research.job_manager import ResearchJobManager
from api.app.services.image_service import ImageValidationService
from api.app.services.model_registry import ModelRegistry
from api.tests.conftest import REPO_ROOT, make_image_bytes
from api.tests.integration.test_postgres_and_migrations import _get_pg_url, _pg_is_reachable


pytestmark = pytest.mark.postgres


def _zip_bytes(entries: list[tuple[str, bytes]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries:
            zf.writestr(name, data)
    return buf.getvalue()


def test_postgres_two_workers_leases_heartbeat_recovery_disconnect_and_quotas(tmp_path: Path) -> None:
    pg_url = _get_pg_url()
    if not _pg_is_reachable(pg_url):
        pytest.skip("PostgreSQL instance not reachable on TEST_POSTGRES_URL / 127.0.0.1:5432.")

    env = dict(os.environ)
    env["DATABASE_URL"] = pg_url
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "api/alembic.ini", "upgrade", "head"],
        cwd=str(REPO_ROOT),
        env=env,
        check=True,
    )

    # Verify Alembic 0003 columns & indexes exist cleanly
    raw_eng = create_engine(pg_url)
    insp = inspect(raw_eng)
    job_cols = {c["name"] for c in insp.get_columns("research_jobs")}
    eval_cols = {c["name"] for c in insp.get_columns("evaluation_runs")}
    assert {"worker_pid", "max_attempts", "lease_expires_at"}.issubset(job_cols)
    assert "dataset_sha256" in eval_cols
    raw_eng.dispose()

    shared_storage = tmp_path / "shared_research_storage"
    base_settings = Settings(
        app_env="test",
        repo_root=REPO_ROOT,
        database_url=pg_url,
        jwt_secret_key="postgres-hardening-test-jwt-secret-key-at-least-32-chars",
        api_key_pepper="postgres-hardening-test-api-key-pepper-at-least-32-chars",
        enable_repo_verified_model=False,
        research_storage_dir=shared_storage,
        research_worker_execution_mode="process",
        research_worker_concurrency=2,
        research_lease_seconds=6.0,
        research_heartbeat_interval_seconds=0.5,
        research_job_stale_seconds=6.0,
        research_job_timeout_seconds=300.0,
        research_max_user_queued_jobs=10,
        research_max_user_active_jobs=10,
        research_rate_limit_enabled=False,
    )

    engine = create_db_engine(base_settings)
    sf = create_session_factory(engine)
    img_svc = ImageValidationService(base_settings)
    reg = ModelRegistry(base_settings)

    with sf() as db:
        email = f"pg_two_worker_{uuid.uuid4().hex[:8]}@example.org"
        owner = AuthService.create_user_with_role(
            db,
            email=email,
            password="StrongPassword123",
            full_name="PG Multi Worker",
            role="researcher",
        )
        other_email = f"pg_other_{uuid.uuid4().hex[:8]}@example.org"
        other_user = AuthService.create_user_with_role(
            db,
            email=other_email,
            password="StrongPassword123",
            full_name="PG Other User",
            role="researcher",
        )
        db.commit()
        owner_id = owner.id
        other_id = other_user.id

    rng = np.random.default_rng(17)
    buf = io.BytesIO()
    Image.fromarray(rng.integers(10, 240, (64, 64, 3), dtype=np.uint8), "RGB").save(buf, "PNG")
    opt_zip = _zip_bytes([("s1.png", buf.getvalue()), ("s2.png", buf.getvalue())])

    # 1. Start TWO independent ResearchJobManager instances pointing at the same PostgreSQL DB
    mgr_a = ResearchJobManager(settings=base_settings, session_factory=sf, image_service=img_svc, model_registry=reg)
    mgr_b = ResearchJobManager(settings=base_settings, session_factory=sf, image_service=img_svc, model_registry=reg)
    mgr_a.start()
    try:
        # Enqueue 4 jobs across shared storage & PostgreSQL while both workers race via SKIP LOCKED
        mgr_b.start()
        with sf() as db:
            owner_obj = db.get(User, owner_id)
            assert owner_obj is not None
            job_ids = []
            for idx in range(4):
                j = mgr_a.submit_job(
                    user=owner_obj,
                    api_key_id=None,
                    request_id=f"pg-mw-{uuid.uuid4().hex[:8]}",
                    job_type="optimization",
                    parameters={
                        "algorithm": "pso",
                        "pop_size": 4,
                        "max_iter": 2,
                        "seed": 42 + idx,
                        "stagnation_patience": 2,
                        "eval_max_side": 48,
                        "include_sensitivity": False,
                        "sensitivity_param": "clahe_clip",
                    },
                    staged_input_bytes=opt_zip,
                )
                job_ids.append(j.id)

        deadline = time.monotonic() + 360.0
        rows = []
        while time.monotonic() < deadline:
            with sf() as db:
                rows = [db.get(ResearchJob, jid) for jid in job_ids]
                if any(r is not None and r.status in {"failed", "cancelled"} for r in rows):
                    details = [(str(r.id), r.status, r.error_code, r.error_message) for r in rows if r is not None]
                    raise AssertionError(f"Concurrent PostgreSQL job failed/cancelled early: {details}")
                if all(r is not None and r.status == "completed" for r in rows):
                    assert all(r.attempt_count == 1 for r in rows)
                    break
            time.sleep(0.2)
        else:
            details = [(str(r.id), r.status, r.attempt_count, r.error_code) for r in rows if r is not None]
            raise AssertionError(f"Concurrent PostgreSQL workers did not complete all 4 jobs in time: {details}")

        # 2. Startup of healthy Worker C MUST NOT reclaim an actively running job owned by Worker A
        with sf() as db:
            healthy_running = ResearchJob(
                user_id=owner_id,
                request_id=f"pg-healthy-{uuid.uuid4().hex[:8]}",
                job_type="optimization",
                status="running",
                worker_id=mgr_a.worker_id,
                attempt_count=1,
                parameters={},
                started_at=datetime.now(timezone.utc),
                heartbeat_at=datetime.now(timezone.utc),
                lease_expires_at=datetime.now(timezone.utc) + timedelta(seconds=30),
            )
            expired_crashed = ResearchJob(
                user_id=owner_id,
                request_id=f"pg-expired-{uuid.uuid4().hex[:8]}",
                job_type="enhancement_batch",
                status="running",
                worker_id="dead-worker-999",
                attempt_count=1,
                max_attempts=2,
                parameters={"preset_id": None, "seed": 42, "parameters": {"clahe_prob": 0.4}},
                workspace_rel_dir=None,
                started_at=datetime.now(timezone.utc) - timedelta(seconds=120),
                heartbeat_at=datetime.now(timezone.utc) - timedelta(seconds=120),
                lease_expires_at=datetime.now(timezone.utc) - timedelta(seconds=60),
            )
            db.add_all([healthy_running, expired_crashed])
            db.commit()
            healthy_id = healthy_running.id
            expired_id = expired_crashed.id

        # Stage valid workspace for expired_crashed so it can safely requeue once!
        exp_ws = shared_storage / f"jobs/{expired_id}/workspace/inputs"
        exp_ws.mkdir(parents=True, exist_ok=True)
        (exp_ws / "input.zip").write_bytes(opt_zip)
        with sf() as db:
            row = db.get(ResearchJob, expired_id)
            assert row is not None
            row.workspace_rel_dir = f"jobs/{expired_id}/workspace"
            db.commit()

        mgr_c = ResearchJobManager(settings=base_settings, session_factory=sf, image_service=img_svc, model_registry=reg)
        mgr_c.start()
        try:
            with sf() as db:
                h_row = db.get(ResearchJob, healthy_id)
                assert h_row is not None and h_row.status == "running"
                assert h_row.worker_id == mgr_a.worker_id

            # Expired job should be reclaimed, completed by live workers (attempt_count == 2), while healthy_id stays running
            dl2 = time.monotonic() + 120.0
            while time.monotonic() < dl2:
                with sf() as db:
                    e_row = db.get(ResearchJob, expired_id)
                    if e_row is not None and e_row.status == "completed":
                        assert e_row.attempt_count == 2
                        break
                time.sleep(0.1)
            else:
                raise AssertionError("Expired lease job was not recovered and completed.")
        finally:
            mgr_c.shutdown()

        # 3. Verify heartbeat & lease renewal on an actively running long optimization job
        with sf() as db:
            owner_obj = db.get(User, owner_id)
            assert owner_obj is not None
            hb_job = mgr_a.submit_job(
                user=owner_obj,
                api_key_id=None,
                request_id=f"pg-hb-{uuid.uuid4().hex[:8]}",
                job_type="optimization",
                parameters={
                    "algorithm": "hybrid_adaptive",
                    "pop_size": 12,
                    "max_iter": 10,
                    "seed": 42,
                    "stagnation_patience": 2,
                    "eval_max_side": 96,
                    "include_sensitivity": False,
                    "sensitivity_param": "clahe_clip",
                },
                staged_input_bytes=opt_zip,
            )
            hb_job_id = hb_job.id

        leases_seen: list[datetime] = []
        dl3 = time.monotonic() + 120.0
        while time.monotonic() < dl3:
            with sf() as db:
                row = db.get(ResearchJob, hb_job_id)
                if row is not None and row.lease_expires_at is not None:
                    if not leases_seen or row.lease_expires_at > leases_seen[-1]:
                        leases_seen.append(row.lease_expires_at)
                if row is not None and row.status == "completed":
                    break
            time.sleep(0.25)
        assert len(leases_seen) >= 2, f"Expected periodic lease renewals, saw {leases_seen}"

        # 4. Transient DB OperationalError during final commit retries safely without losing job
        original_store = mgr_a._store_artifacts
        calls = {"n": 0}

        def _flaky_store(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise OperationalError("SELECT 1", {}, Exception("simulated disconnect"))
            return original_store(*args, **kwargs)

        mgr_a._store_artifacts = _flaky_store  # type: ignore[method-assign]
        try:
            with sf() as db:
                owner_obj = db.get(User, owner_id)
                assert owner_obj is not None
                disc_job = mgr_a.submit_job(
                    user=owner_obj,
                    api_key_id=None,
                    request_id=f"pg-disc-{uuid.uuid4().hex[:8]}",
                    job_type="enhancement_batch",
                    parameters={"preset_id": None, "seed": 42, "parameters": {"clahe_prob": 0.5}},
                    staged_input_bytes=opt_zip,
                )
                disc_id = disc_job.id
            dl4 = time.monotonic() + 120.0
            while time.monotonic() < dl4:
                with sf() as db:
                    d_row = db.get(ResearchJob, disc_id)
                    if d_row is not None and d_row.status == "completed":
                        break
                time.sleep(0.1)
            else:
                raise AssertionError("Job did not recover from transient DB disconnect retry.")
        finally:
            mgr_a._store_artifacts = original_store  # type: ignore[method-assign]

        # Shut down worker managers cleanly and close synthetic running row before isolated HTTP quota test
        mgr_a.shutdown()
        mgr_b.shutdown()
        with sf() as db:
            h_row = db.get(ResearchJob, healthy_id)
            if h_row is not None and h_row.status == "running":
                h_row.status = "completed"
                h_row.completed_at = datetime.now(timezone.utc)
                h_row.lease_expires_at = None
                db.commit()

        # 5. Cross-user HTTP isolation & simultaneous PostgreSQL row-lock quota enforcement
        quota_settings = Settings(
            app_env="test",
            repo_root=REPO_ROOT,
            database_url=pg_url,
            jwt_secret_key="postgres-quota-test-jwt-secret-key-at-least-32-chars",
            api_key_pepper="postgres-quota-test-api-key-pepper-at-least-32-chars",
            enable_repo_verified_model=False,
            research_storage_dir=shared_storage,
            research_max_user_queued_jobs=2,
            research_max_user_active_jobs=2,
            research_rate_limit_enabled=False,
        )
        q_app = create_app(custom_settings=quota_settings)
        with TestClient(q_app) as q_client:
            # Pause worker so simultaneous queued quota is deterministic under PostgreSQL row locking
            q_app.state.research_job_manager.shutdown()
            tok = q_client.post(
                "/api/v1/auth/login",
                json={"email": email, "password": "StrongPassword123"},
            ).json()["access_token"]
            h_owner = {"Authorization": f"Bearer {tok}"}

            tok_other = q_client.post(
                "/api/v1/auth/login",
                json={"email": other_email, "password": "StrongPassword123"},
            ).json()["access_token"]
            h_other = {"Authorization": f"Bearer {tok_other}"}

            def _post_q(idx: int) -> int:
                r = q_client.post(
                    "/api/v1/research/enhancement/batch",
                    headers={**h_owner, "X-Request-ID": f"pg-q-{uuid.uuid4().hex[:8]}"},
                    files={"archive": ("q.zip", opt_zip, "application/zip")},
                )
                return r.status_code

            with ThreadPoolExecutor(max_workers=5) as ex:
                q_codes = list(ex.map(_post_q, range(5)))
            assert q_codes.count(202) == 2
            assert q_codes.count(429) == 3

            # Verify cross-user access returns 403 on completed artifact download
            assert (
                q_client.get(f"/api/v1/research/jobs/{job_ids[0]}/results", headers=h_other).status_code
                == 403
            )
            assert (
                q_client.post(f"/api/v1/research/jobs/{job_ids[0]}/cancel", headers=h_other).status_code
                == 403
            )
    finally:
        mgr_a.shutdown()
        mgr_b.shutdown()
        engine.dispose()


def test_postgres_distributed_rate_limiter_across_apps_and_key_cap() -> None:
    pg_url = _get_pg_url()
    if not _pg_is_reachable(pg_url):
        pytest.skip("PostgreSQL instance not reachable on TEST_POSTGRES_URL / 127.0.0.1:5432.")

    from api.app.api_keys.service import APIKeyService
    from api.app.core.exceptions import QuotaExceededError
    from api.tests.conftest import register_mock_model

    env = dict(os.environ)
    env["DATABASE_URL"] = pg_url
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "api/alembic.ini", "upgrade", "head"],
        cwd=str(REPO_ROOT),
        env=env,
        check=True,
    )

    eng = create_engine(pg_url)
    insp = inspect(eng)
    assert "rate_limit_counters" in set(insp.get_table_names())
    rl_cols = {c["name"] for c in insp.get_columns("rate_limit_counters")}
    assert {"bucket_key", "window_start", "request_count", "expires_at"}.issubset(rl_cols)
    eng.dispose()

    def _pg_settings() -> Settings:
        return Settings(
            app_env="test",
            repo_root=REPO_ROOT,
            database_url=pg_url,
            jwt_secret_key="postgres-rl-test-jwt-secret-key-at-least-32-chars",
            api_key_pepper="postgres-rl-test-api-key-pepper-at-least-32-chars",
            enable_repo_verified_model=False,
            research_role_mode="api",
            enable_embedded_research_worker=False,
            predict_rate_limit_enabled=True,
            predict_rate_limit_requests=3,
            predict_rate_limit_ip_requests=20,
            predict_rate_limit_window_seconds=2,
            api_key_rate_limit_enabled=False,
            max_active_api_keys_per_user=2,
        )

    app_a = create_app(custom_settings=_pg_settings())
    app_b = create_app(custom_settings=_pg_settings())

    with TestClient(app_a) as client_a, TestClient(app_b) as client_b:
        register_mock_model(app_a.state.inference_service.registry, model_id="pg_rl_net")
        register_mock_model(app_b.state.inference_service.registry, model_id="pg_rl_net")

        app_a.state.rate_limiter.reset()
        email = f"pg_rl_{uuid.uuid4().hex[:8]}@example.org"
        with app_a.state.session_factory() as db:
            u = AuthService.create_user_with_role(
                db,
                email=email,
                password="StrongPassword123",
                full_name="PG Rate Limit User",
                role="developer",
                is_verified=True,
            )
            db.commit()
            uid = u.id

        # Concurrent API-key creation cap under PostgreSQL row lock
        def _concurrent_key(idx: int) -> bool:
            with app_a.state.session_factory() as db:
                user_row = db.get(User, uid)
                try:
                    APIKeyService.create_key(
                        db,
                        user=user_row,
                        name=f"pg-k-{idx}",
                        scopes=["predict:write"],
                        expires_in_days=None,
                        settings=app_a.state.settings,
                    )
                    db.commit()
                    return True
                except QuotaExceededError:
                    db.rollback()
                    return False

        with ThreadPoolExecutor(max_workers=5) as ex:
            key_results = list(ex.map(_concurrent_key, range(5)))
        assert key_results.count(True) == 2

        tok = client_a.post("/api/v1/auth/login", json={"email": email, "password": "StrongPassword123"}).json()["access_token"]
        keys = client_a.get("/api/v1/api-keys", headers={"Authorization": f"Bearer {tok}"}).json()["keys"]
        assert len(keys) == 2
        # Revoke one and mint a fresh key via HTTP to test /predict across app_a and app_b
        client_a.delete(f"/api/v1/api-keys/{keys[0]['id']}", headers={"Authorization": f"Bearer {tok}"})
        raw_key = client_a.post(
            "/api/v1/api-keys",
            json={"name": f"pg-live-{uuid.uuid4().hex[:6]}"},
            headers={"Authorization": f"Bearer {tok}"},
        ).json()["api_key"]
        api_h = {"Authorization": f"Bearer {raw_key}"}
        png = make_image_bytes("PNG", (32, 32))

        def _hit_split(idx: int) -> int:
            cl = client_a if idx % 2 == 0 else client_b
            return cl.post("/api/v1/predict", headers=api_h, files={"image": ("p.png", png, "image/png")}).status_code

        with ThreadPoolExecutor(max_workers=4) as ex:
            statuses = list(ex.map(_hit_split, range(6)))
        assert statuses.count(200) == 3
        assert statuses.count(429) == 3

        time.sleep(2.1)
        assert app_a.state.rate_limiter.cleanup_expired() >= 1
        assert client_b.post("/api/v1/predict", headers=api_h, files={"image": ("p.png", png, "image/png")}).status_code == 200
