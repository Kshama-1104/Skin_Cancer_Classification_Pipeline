"""PostgreSQL and Alembic migration integration tests."""

from __future__ import annotations

import os
import subprocess
import sys

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, inspect, text

from api.app.core.config import Settings
from api.app.main import create_app
from api.tests.conftest import (
    REPO_ROOT,
    SAMPLE_PNG_PATH,
    make_image_bytes,
    register_login_and_create_api_key,
)


pytestmark = pytest.mark.postgres

DEFAULT_PG_URL = "postgresql+psycopg://skincancer:test_pg_password_2026@127.0.0.1:5432/skin_cancer_api"


def _get_pg_url() -> str:
    return os.environ.get("TEST_POSTGRES_URL") or DEFAULT_PG_URL


def _pg_is_reachable(url: str) -> bool:
    try:
        eng = create_engine(url, pool_pre_ping=True)
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
        eng.dispose()
        return True
    except Exception:
        return False


def test_alembic_upgrade_downgrade_and_full_postgres_flow() -> None:
    pg_url = _get_pg_url()
    if not _pg_is_reachable(pg_url):
        pytest.skip("PostgreSQL instance not reachable on TEST_POSTGRES_URL / 127.0.0.1:5432.")

    env = dict(os.environ)
    env["DATABASE_URL"] = pg_url

    # Verify clean downgrade -> upgrade -> downgrade -> upgrade cycle via Alembic CLI
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "api/alembic.ini", "downgrade", "base"],
        cwd=str(REPO_ROOT),
        env=env,
        check=True,
    )
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "api/alembic.ini", "upgrade", "head"],
        cwd=str(REPO_ROOT),
        env=env,
        check=True,
    )
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "api/alembic.ini", "downgrade", "base"],
        cwd=str(REPO_ROOT),
        env=env,
        check=True,
    )
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "api/alembic.ini", "upgrade", "head"],
        cwd=str(REPO_ROOT),
        env=env,
        check=True,
    )

    eng = create_engine(pg_url)
    inspector = inspect(eng)
    tables = set(inspector.get_table_names())
    assert {
        "users",
        "refresh_token_sessions",
        "api_keys",
        "usage_records",
        "research_jobs",
        "research_artifacts",
        "evaluation_runs",
        "rate_limit_counters",
        "alembic_version",
    }.issubset(tables)
    usage_cols = {c["name"] for c in inspector.get_columns("usage_records")}
    assert {"operation_type", "job_id"}.issubset(usage_cols)
    eng.dispose()

    # Boot real FastAPI app backed by PostgreSQL + real repository model
    settings = Settings(
        app_env="test",
        repo_root=REPO_ROOT,
        database_url=pg_url,
        jwt_secret_key="postgres-integration-test-jwt-secret-key-at-least-32-chars",
        api_key_pepper="postgres-integration-test-api-key-pepper-at-least-32-chars",
        enable_repo_verified_model=True,
        verify_sha256=True,
        torch_device="cpu",
        auth_rate_limit_enabled=False,
    )
    app = create_app(custom_settings=settings)
    with TestClient(app) as client:
        ready = client.get("/ready")
        assert ready.status_code == 200
        assert ready.json()["database"] == "connected"
        assert ready.json()["ready"] is True

        auth = register_login_and_create_api_key(
            client,
            email="pg_dev@example.org",
            key_name="pg-key",
        )
        img_bytes = SAMPLE_PNG_PATH.read_bytes() if SAMPLE_PNG_PATH.is_file() else make_image_bytes("PNG", (64, 64))
        pred = client.post(
            "/api/v1/predict",
            headers=auth["api_key_headers"],
            files={"image": ("1.png", img_bytes, "image/png")},
        )
        assert pred.status_code == 200, pred.text
        assert pred.json()["predicted_label"] in ("benign", "malignant")

        usage = client.get("/api/v1/usage/me/summary", headers=auth["jwt_headers"])
        assert usage.status_code == 200
        assert usage.json()["total_requests"] == 1
        assert usage.json()["successful_requests"] == 1

        # Phase 3 real PostgreSQL researcher workflow (enhancement + async optimization + compare)
        import io
        import time
        import zipfile
        from api.app.auth.service import AuthService

        with app.state.session_factory() as db:
            AuthService.create_user_with_role(
                db,
                email="pg_researcher@example.org",
                password="StrongPassword123",
                full_name="PG Researcher",
                role="researcher",
            )
            db.commit()

        res_tok = client.post(
            "/api/v1/auth/login",
            json={"email": "pg_researcher@example.org", "password": "StrongPassword123"},
        ).json()["access_token"]
        res_jwt = {"Authorization": f"Bearer {res_tok}"}

        enh = client.post(
            "/api/v1/research/enhancement",
            headers=res_jwt,
            files={"image": ("1.png", img_bytes, "image/png")},
            data={"preset_id": "hybrid_hpo_11d_full", "seed": "42"},
        )
        assert enh.status_code == 200, enh.text

        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w") as zf:
            zf.writestr("sample.png", make_image_bytes("PNG", (32, 32), color=(140, 120, 110)))
        opt_sub = client.post(
            "/api/v1/research/optimization",
            headers=res_jwt,
            files={"archive": ("opt.zip", zbuf.getvalue(), "application/zip")},
            data={"algorithm": "pso", "pop_size": "4", "max_iter": "1", "eval_max_side": "32"},
        )
        assert opt_sub.status_code == 202, opt_sub.text
        opt_job_id = opt_sub.json()["job_id"]

        deadline = time.monotonic() + 150.0
        opt_status = None
        while time.monotonic() < deadline:
            polled = client.get(f"/api/v1/research/jobs/{opt_job_id}", headers=res_jwt)
            assert polled.status_code == 200
            opt_status = polled.json()
            if opt_status["status"] in {"completed", "failed", "cancelled"}:
                break
            time.sleep(0.25)
        assert opt_status is not None and opt_status["status"] == "completed", opt_status

        cmp_resp = client.post(
            "/api/v1/research/compare",
            headers=res_jwt,
            json={"historical_benchmark_ids": ["track4a_vit_base_best", "track5_14class_vit_best"]},
        )
        assert cmp_resp.status_code == 200
        assert cmp_resp.json()["overall_comparable"] is False
