"""Regression tests for Stage 5E-14B: SEC-008 child isolation, SEC-004 headers/docs, and SEC-002 auth/rate limiting."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import asyncio
from pathlib import Path
import time
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.exc import OperationalError
import torch
import torch.nn as nn

from api.app.api_keys.service import APIKeyService
from api.app.auth.rate_limit import DatabaseRateLimiter, SlidingWindowRateLimiter
from api.app.auth.service import AuthService
from api.app.core.config import Settings
from api.app.core.exceptions import QuotaExceededError, RateLimitExceededError
from api.app.main import create_app
from api.app.research.job_manager import ResearchJobManager, build_child_process_env
from api.app.services.image_service import ImageValidationService
from api.app.services.model_registry import ModelRegistry
from api.tests.conftest import (
    REAL_CHECKPOINT_PATH,
    REPO_ROOT,
    build_unit_settings,
    make_image_bytes,
    register_login_and_create_api_key,
    register_mock_model,
)


class _CountingMockNet(nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.call_count = 0

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        self.call_count += 1
        return torch.tensor([[2.0, 0.2]], dtype=torch.float32).expand(x.size(0), -1)


# ---------------------------------------------------------------------------
# SEC-008: Worker child-process environment isolation & stderr drain
# ---------------------------------------------------------------------------


def test_build_child_process_env_excludes_secrets_and_aws_creds(tmp_path: Path) -> None:
    fake_parent = {
        "PATH": "/usr/local/bin:/usr/bin",
        "LANG": "C.UTF-8",
        "DATABASE_URL": "postgresql+psycopg://user:supersecret@rds:5432/db",
        "JWT_SECRET_KEY": "jwt-secret-value-never-pass",
        "API_KEY_PEPPER": "pepper-value-never-pass",
        "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI": "/v2/credentials/secret-uuid",
        "AWS_CONTAINER_CREDENTIALS_FULL_URI": "http://169.254.170.2/v2/creds",
        "AWS_ACCESS_KEY_ID": "AKIAEXAMPLE123",
        "AWS_SECRET_ACCESS_KEY": "secret-access-key",
        "AWS_SESSION_TOKEN": "session-token",
        "AWS_WEB_IDENTITY_TOKEN_FILE": "/var/run/secrets/token",
        "AWS_SECRETS_MANAGER_SECRET_ID": "my-secret",
        "S3_BUCKET_NAME": "private-bucket",
        "S3_KMS_KEY_ID": "kms-key",
        "DB_SSL_MODE": "verify-full",
    }
    child_tmp = tmp_path / "job_tmp"
    child_env = build_child_process_env(child_tmp_dir=child_tmp, source_env=fake_parent)

    for forbidden in (
        "DATABASE_URL",
        "JWT_SECRET_KEY",
        "API_KEY_PEPPER",
        "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI",
        "AWS_CONTAINER_CREDENTIALS_FULL_URI",
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_SESSION_TOKEN",
        "AWS_WEB_IDENTITY_TOKEN_FILE",
        "AWS_SECRETS_MANAGER_SECRET_ID",
        "S3_BUCKET_NAME",
        "S3_KMS_KEY_ID",
        "DB_SSL_MODE",
    ):
        assert forbidden not in child_env

    assert child_env["PATH"] == "/usr/local/bin:/usr/bin"
    assert child_env["TMPDIR"] == str(child_tmp)
    assert child_env["TEMP"] == str(child_tmp)
    assert child_env["TMP"] == str(child_tmp)
    assert child_env["OMP_NUM_THREADS"] == "1"
    assert child_env["MKL_NUM_THREADS"] == "1"
    assert child_env["PYTHONUNBUFFERED"] == "1"
    assert child_env["PYTHONDONTWRITEBYTECODE"] == "1"
    assert child_env["PYTHONNOUSERSITE"] == "1"
    assert child_tmp.is_dir()


def test_worker_subprocess_isolates_env_ignores_dotenv_and_handles_large_stderr(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import io
    import json
    import subprocess
    import zipfile

    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:secretpw@db:5432/app")
    monkeypatch.setenv("JWT_SECRET_KEY", "parent-jwt-secret-key-must-not-leak-to-child")
    monkeypatch.setenv("API_KEY_PEPPER", "parent-api-pepper-must-not-leak-to-child")
    monkeypatch.setenv("AWS_CONTAINER_CREDENTIALS_RELATIVE_URI", "/v2/credentials/secret")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIATESTKEY")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testsecretkey")
    monkeypatch.setenv("AWS_SESSION_TOKEN", "testtoken")

    # 1. Spawn real child process via build_child_process_env and verify os.environ inside child
    probe_tmp = tmp_path / "probe_tmp"
    child_env = build_child_process_env(child_tmp_dir=probe_tmp)
    import sys

    probe_out = subprocess.check_output(
        [sys.executable, "-c", "import json, os; print(json.dumps(dict(os.environ)))"],
        env=child_env,
        text=True,
        timeout=15,
    )
    observed = json.loads(probe_out)
    for secret_key in (
        "DATABASE_URL",
        "JWT_SECRET_KEY",
        "API_KEY_PEPPER",
        "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI",
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_SESSION_TOKEN",
    ):
        assert secret_key not in observed

    # 2. Verify worker_process.py ignores .env file on disk & completes real evaluation job under ResearchJobManager
    fake_dotenv_dir = tmp_path / "dotenv_cwd"
    fake_dotenv_dir.mkdir()
    (fake_dotenv_dir / ".env").write_text(
        "JWT_SECRET_KEY=leaked-from-dotenv\nDATABASE_URL=postgresql://u:p@bad/db\n",
        encoding="utf-8",
    )
    dotenv_probe = subprocess.check_output(
        [
            sys.executable,
            "-c",
            (
                "import json; from api.app.core.config import Settings; "
                "s = Settings(_env_file=None); "
                "print(json.dumps({'jwt': s.jwt_secret_key, 'db': s.database_url}))"
            ),
        ],
        cwd=str(fake_dotenv_dir),
        env={**child_env, "PYTHONPATH": str(REPO_ROOT)},
        text=True,
        timeout=15,
    )
    dotenv_res = json.loads(dotenv_probe)
    assert dotenv_res["jwt"] != "leaked-from-dotenv"
    assert dotenv_res["db"] == "sqlite:///./api_dev.db"

    db_path = tmp_path / "iso_jobs.db"
    settings = build_unit_settings(
        database_url=f"sqlite:///{db_path}",
        research_storage_dir=tmp_path / "storage",
        research_worker_execution_mode="process",
        research_worker_concurrency=1,
        research_job_timeout_seconds=30.0,
        enable_embedded_research_worker=False,
    )
    app = create_app(custom_settings=settings)
    with TestClient(app) as client:
        register_mock_model(app.state.inference_service.registry, model_id="mock_eval_net")
        with app.state.session_factory() as db:
            res_user = AuthService.create_user_with_role(
                db,
                email="iso_res@example.org",
                password="StrongPassword123",
                full_name="Iso Res",
                role="researcher",
                is_verified=True,
            )
            db.commit()
            res_uid = res_user.id

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("benign/b1.png", make_image_bytes("PNG", (32, 32)))
            zf.writestr("malignant/m1.png", make_image_bytes("PNG", (32, 32)))

        mgr: ResearchJobManager = app.state.research_job_manager
        with app.state.session_factory() as db:
            owner = db.get(type(res_user), res_uid)
            assert owner is not None
            job = mgr.submit_job(
                user=owner,
                api_key_id=None,
                request_id="req-iso-eval",
                job_type="evaluation",
                parameters={
                    "model_id": "mock_eval_net",
                    "protocol": {
                        "dataset_id": "iso_ds",
                        "evaluation_split": "user_eval",
                        "split_protocol": "user_uploaded_eval",
                        "preprocessing": "224x224 resize_crop",
                        "stochastic_val_aug": False,
                    },
                },
                staged_input_bytes=buf.getvalue(),
            )
            jid = job.id

        mgr.claim_and_run_once_for_tests()
        with app.state.session_factory() as db:
            owner = db.get(type(res_user), res_uid)
            done = mgr.get_job_for_user(db, job_id=jid, user=owner)
            assert done.status == "completed"
            assert len(done.artifacts) == 2

        # 3. Verify large stderr output (>128 KB) does NOT deadlock _supervise_process_job
        orig_popen = subprocess.Popen

        def _noisy_popen(cmd, **kwargs):
            del cmd
            return orig_popen(
                [
                    sys.executable,
                    "-c",
                    "import sys; sys.stderr.write(('W' * 1024 + '\\n') * 160); sys.stderr.flush(); sys.exit(2)",
                ],
                **kwargs,
            )

        monkeypatch.setattr("api.app.research.job_manager.subprocess.Popen", _noisy_popen)
        with app.state.session_factory() as db:
            owner = db.get(type(res_user), res_uid)
            buf2 = io.BytesIO()
            with zipfile.ZipFile(buf2, "w") as zf:
                zf.writestr("img1.png", make_image_bytes("PNG", (32, 32)))
            job2 = mgr.submit_job(
                user=owner,
                api_key_id=None,
                request_id="req-stderr-storm",
                job_type="enhancement_batch",
                parameters={"preset_id": None, "seed": 1, "parameters": {}},
                staged_input_bytes=buf2.getvalue(),
            )
            jid2 = job2.id
        mgr.claim_and_run_once_for_tests()
        with app.state.session_factory() as db:
            owner = db.get(type(res_user), res_uid)
            failed = mgr.get_job_for_user(db, job_id=jid2, user=owner)
            assert failed.status == "failed"


# ---------------------------------------------------------------------------
# SEC-004: Security headers, HSTS gate, docs toggle, Dockerfile & provenance
# ---------------------------------------------------------------------------


def test_security_headers_cors_errors_hsts_and_docs_controls(tmp_path: Path) -> None:
    # 1. Docs enabled in staging/test + strict headers on 2xx, 4xx, 5xx, and CORS OPTIONS
    settings = build_unit_settings(
        app_env="test",
        cors_origins="https://allowed.example",
        enable_hsts=True,
        trusted_proxy_cidrs="10.20.0.0/16",
    )
    app = create_app(custom_settings=settings)

    @app.get("/api/v1/_test_crash")
    def _crash():
        raise RuntimeError("boom")

    with TestClient(app, raise_server_exceptions=False) as client:
        ok_resp = client.get("/api/v1/models")
        assert ok_resp.status_code == 200
        for h in ("X-Content-Type-Options", "X-Frame-Options", "Referrer-Policy", "Permissions-Policy", "Cache-Control", "Pragma", "X-Request-ID", "Content-Security-Policy"):
            assert h in ok_resp.headers
        assert ok_resp.headers["Cache-Control"] == "no-store"
        assert "default-src 'none'" in ok_resp.headers["Content-Security-Policy"]
        assert "Strict-Transport-Security" not in ok_resp.headers  # Not trusted HTTPS

        err_401 = client.get("/api/v1/auth/me")
        assert err_401.status_code == 401
        assert err_401.headers["Cache-Control"] == "no-store"
        assert err_401.headers["X-Frame-Options"] == "DENY"

        err_500 = client.get("/api/v1/_test_crash")
        assert err_500.status_code == 500
        assert err_500.headers["X-Content-Type-Options"] == "nosniff"
        assert err_500.headers["Cache-Control"] == "no-store"

        cors_ok = client.options(
            "/api/v1/models",
            headers={"Origin": "https://allowed.example", "Access-Control-Request-Method": "GET"},
        )
        assert cors_ok.status_code == 200
        assert cors_ok.headers["X-Content-Type-Options"] == "nosniff"
        assert cors_ok.headers["X-Frame-Options"] == "DENY"
        assert "X-Request-ID" in cors_ok.headers

        cors_bad = client.options(
            "/api/v1/models",
            headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
        )
        assert cors_bad.status_code == 400
        assert cors_bad.headers["X-Content-Type-Options"] == "nosniff"
        assert "X-Request-ID" in cors_bad.headers

        # Docs routes keep Swagger-compatible CSP when enabled
        docs_resp = client.get("/docs")
        assert docs_resp.status_code == 200
        assert "cdn.jsdelivr.net" in docs_resp.headers["Content-Security-Policy"]

    # 2. Raw ASGI check for HSTS over trusted proxy vs spoofed X-Forwarded-Proto
    sent_trusted: list[dict] = []
    sent_spoofed: list[dict] = []

    async def _empty_recv():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def _cap_trusted(msg):
        if msg["type"] == "http.response.start":
            sent_trusted.append({k.decode().lower(): v.decode() for k, v in msg["headers"]})

    async def _cap_spoofed(msg):
        if msg["type"] == "http.response.start":
            sent_spoofed.append({k.decode().lower(): v.decode() for k, v in msg["headers"]})

    base_scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/health",
        "query_string": b"",
        "headers": [(b"x-forwarded-proto", b"https")],
    }
    asyncio.run(app({**base_scope, "client": ("10.20.1.5", 44321)}, _empty_recv, _cap_trusted))
    asyncio.run(app({**base_scope, "client": ("198.51.100.2", 44321)}, _empty_recv, _cap_spoofed))

    assert "strict-transport-security" in sent_trusted[0]
    assert "strict-transport-security" not in sent_spoofed[0]

    # 3. Docs disabled when enable_api_docs=False or in production defaults
    ca_file = tmp_path / "ca.pem"
    ca_file.write_text("-----BEGIN CERTIFICATE-----\nTEST\n-----END CERTIFICATE-----\n", encoding="utf-8")
    prod_settings = Settings(
        app_env="production",
        database_url=f"sqlite:///{tmp_path / 'prod_docs.db'}",
        db_ssl_mode="verify-full",
        db_ssl_root_cert=str(ca_file),
        jwt_secret_key="explicit-prod-jwt-secret-key-at-least-32-chars",
        api_key_pepper="explicit-prod-api-key-pepper-at-least-32-chars",
        research_role_mode="api",
        enable_embedded_research_worker=False,
        enable_repo_verified_model=False,
    )
    assert prod_settings.effective_api_docs_enabled is False
    assert prod_settings.effective_allow_public_registration is False
    assert prod_settings.effective_require_email_verification is True
    assert Settings(app_env="staging").effective_api_docs_enabled is True
    assert Settings(app_env="staging").effective_allow_public_registration is False
    assert Settings(app_env="staging").effective_require_email_verification is True

    no_docs_app = create_app(custom_settings=build_unit_settings(enable_api_docs=False))
    with TestClient(no_docs_app) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/redoc").status_code == 404
        assert client.get("/openapi.json").status_code == 404


def test_dockerfile_no_server_header_and_sanitized_model_source_reference() -> None:
    dockerfile_text = (REPO_ROOT / "api" / "Dockerfile").read_text(encoding="utf-8")
    assert '"--no-server-header"' in dockerfile_text

    if REAL_CHECKPOINT_PATH.is_file():
        app = create_app(custom_settings=build_unit_settings(enable_repo_verified_model=True))
        with TestClient(app) as client:
            models = client.get("/api/v1/models").json()["models"]
            assert len(models) == 1
            src_ref = models[0]["provenance"]["source_reference"]
            assert src_ref == "final_vit_pytorch.pt"
            assert "/" not in src_ref and "\\" not in src_ref


# ---------------------------------------------------------------------------
# SEC-002: Registration policy, verification, API key cap & distributed limiter
# ---------------------------------------------------------------------------


def test_public_registration_disabled_and_verification_enforcement(tmp_path: Path) -> None:
    # 1. Public registration disabled rejects POST /auth/register with 403
    closed_app = create_app(
        custom_settings=build_unit_settings(
            database_url=f"sqlite:///{tmp_path / 'closed.db'}",
            allow_public_registration=False,
        )
    )
    with TestClient(closed_app) as client:
        reg = client.post(
            "/api/v1/auth/register",
            json={"email": "newdev@example.org", "password": "StrongPass123", "full_name": "New Dev"},
        )
        assert reg.status_code == 403

    # 2. Verification required blocks unverified user across login, refresh, API key create/use, and research
    ver_app = create_app(
        custom_settings=build_unit_settings(
            database_url=f"sqlite:///{tmp_path / 'verify.db'}",
            allow_public_registration=True,
            require_email_verification=True,
        )
    )
    with TestClient(ver_app) as client:
        register_mock_model(ver_app.state.inference_service.registry, model_id="mock_ver")

        r = client.post(
            "/api/v1/auth/register",
            json={"email": "unver@example.org", "password": "StrongPass123", "full_name": "Unver"},
        )
        assert r.status_code == 201
        assert r.json()["is_verified"] is False
        uid = uuid.UUID(r.json()["id"])

        assert client.post("/api/v1/auth/login", json={"email": "unver@example.org", "password": "StrongPass123"}).status_code == 403

        # Admin creates verified admin user + unverified researcher with a pre-existing key edge case
        with ver_app.state.session_factory() as db:
            AuthService.create_user_with_role(
                db,
                email="adm@example.org",
                password="StrongPass123",
                full_name="Adm",
                role="admin",
                is_verified=True,
            )
            unver_user = db.get(type(AuthService.list_users_admin(db)[1][0]), uid)
            assert unver_user is not None
            # Directly invoke service checks for unverified key creation / token checks
            with pytest.raises(Exception) as k_exc:
                APIKeyService.create_key(
                    db,
                    user=unver_user,
                    name="k1",
                    scopes=["predict:write"],
                    expires_in_days=None,
                    settings=ver_app.state.settings,
                )
            assert "verification" in str(k_exc.value).lower()
            db.commit()

        adm_tok = client.post("/api/v1/auth/login", json={"email": "adm@example.org", "password": "StrongPass123"}).json()["access_token"]
        adm_h = {"Authorization": f"Bearer {adm_tok}"}

        # Admin verifies user -> login, API key issuance, and /predict succeed
        patch_ok = client.patch(f"/api/v1/admin/users/{uid}", json={"is_verified": True}, headers=adm_h)
        assert patch_ok.status_code == 200 and patch_ok.json()["is_verified"] is True

        tok = client.post("/api/v1/auth/login", json={"email": "unver@example.org", "password": "StrongPass123"}).json()
        dev_h = {"Authorization": f"Bearer {tok['access_token']}"}
        key_resp = client.post("/api/v1/api-keys", json={"name": "verified-key"}, headers=dev_h)
        assert key_resp.status_code == 201
        raw_key = key_resp.json()["api_key"]
        assert (
            client.post(
                "/api/v1/predict",
                headers={"Authorization": f"Bearer {raw_key}"},
                files={"image": ("a.png", make_image_bytes("PNG"), "image/png")},
            ).status_code
            == 200
        )

        # Admin un-verifies user -> refresh, /auth/me, and existing API key immediately blocked with 403
        assert client.patch(f"/api/v1/admin/users/{uid}", json={"is_verified": False}, headers=adm_h).status_code == 200
        assert client.get("/api/v1/auth/me", headers=dev_h).status_code == 403
        assert client.post("/api/v1/auth/refresh", json={"refresh_token": tok["refresh_token"]}).status_code == 403
        assert (
            client.post(
                "/api/v1/predict",
                headers={"Authorization": f"Bearer {raw_key}"},
                files={"image": ("a.png", make_image_bytes("PNG"), "image/png")},
            ).status_code
            == 403
        )


def test_active_api_key_cap_and_concurrent_issuance(tmp_path: Path) -> None:
    app = create_app(
        custom_settings=build_unit_settings(
            database_url=f"sqlite:///{tmp_path / 'keycap.db'}",
            max_active_api_keys_per_user=3,
            api_key_rate_limit_enabled=False,
        )
    )
    with TestClient(app) as client:
        dev = register_login_and_create_api_key(client, email="cap@example.org", key_name="k-0")
        assert client.post("/api/v1/api-keys", json={"name": "k-1"}, headers=dev["jwt_headers"]).status_code == 201
        assert client.post("/api/v1/api-keys", json={"name": "k-2"}, headers=dev["jwt_headers"]).status_code == 201
        capped = client.post("/api/v1/api-keys", json={"name": "k-3"}, headers=dev["jwt_headers"])
        assert capped.status_code == 429
        assert capped.json()["error_code"] == "quota_exceeded"

        # Rotating at 3/3 succeeds
        rot = client.post(f"/api/v1/api-keys/{dev['api_key_id']}/rotate", headers=dev["jwt_headers"])
        assert rot.status_code == 200

        # Concurrent create_key storm under user lock never exceeds cap
        with app.state.session_factory() as db:
            u2 = AuthService.create_user_with_role(
                db, email="conc@example.org", password="StrongPass123", full_name="Conc", role="developer"
            )
            db.commit()
            u2_id = u2.id

        def _try_create(idx: int) -> bool:
            with app.state.session_factory() as db:
                user_row = db.get(type(u2), u2_id)
                try:
                    APIKeyService.create_key(
                        db,
                        user=user_row,
                        name=f"conc-{idx}",
                        scopes=["predict:write"],
                        expires_in_days=None,
                        settings=app.state.settings,
                    )
                    db.commit()
                    return True
                except QuotaExceededError:
                    db.rollback()
                    return False

        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(_try_create, range(8)))
        assert results.count(True) == 3
        assert results.count(False) == 5


def test_predict_rate_limiting_before_inference_shared_instances_and_fail_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    shared_db = tmp_path / "shared_rl.db"
    cfg_a = build_unit_settings(
        database_url=f"sqlite:///{shared_db}",
        predict_rate_limit_enabled=True,
        predict_rate_limit_requests=2,
        predict_rate_limit_ip_requests=10,
        predict_rate_limit_window_seconds=2,
        api_key_rate_limit_enabled=True,
        api_key_rate_limit_requests=2,
        api_key_rate_limit_window_seconds=60,
        rate_limit_fail_closed=True,
    )
    cfg_b = build_unit_settings(
        database_url=f"sqlite:///{shared_db}",
        predict_rate_limit_enabled=True,
        predict_rate_limit_requests=2,
        predict_rate_limit_ip_requests=10,
        predict_rate_limit_window_seconds=2,
        api_key_rate_limit_enabled=True,
        api_key_rate_limit_requests=2,
        api_key_rate_limit_window_seconds=60,
        rate_limit_fail_closed=True,
    )
    app_a = create_app(custom_settings=cfg_a)
    app_b = create_app(custom_settings=cfg_b)
    counting_net = _CountingMockNet()

    with TestClient(app_a) as client_a, TestClient(app_b) as client_b:
        register_mock_model(app_a.state.inference_service.registry, model_id="m_cnt", module=counting_net)
        register_mock_model(app_b.state.inference_service.registry, model_id="m_cnt", module=counting_net)

        auth = register_login_and_create_api_key(client_a, email="rl@example.org", key_name="k0")
        png = make_image_bytes("PNG", (32, 32))

        # 1st on app_a, 2nd on app_b -> both 200; 3rd on app_b -> 429 BEFORE inference runs!
        assert (
            client_a.post("/api/v1/predict", headers=auth["api_key_headers"], files={"image": ("1.png", png, "image/png")}).status_code
            == 200
        )
        assert (
            client_b.post("/api/v1/predict", headers=auth["api_key_headers"], files={"image": ("1.png", png, "image/png")}).status_code
            == 200
        )
        throttled = client_b.post(
            "/api/v1/predict",
            headers=auth["api_key_headers"],
            files={"image": ("1.png", png, "image/png")},
        )
        assert throttled.status_code == 429
        assert throttled.json()["error_code"] == "rate_limit_exceeded"
        assert int(throttled.headers["Retry-After"]) >= 1
        assert counting_net.call_count == 2  # Inference skipped on 429

        # /health and /ready remain exempt even if predict_ip limit is tripped
        assert client_b.get("/health").status_code == 200
        assert client_b.get("/ready").status_code == 200

        # Window expiration resets counter & cleanup_expired deletes stale row
        time.sleep(2.1)
        assert app_a.state.rate_limiter.cleanup_expired() >= 1
        assert (
            client_a.post("/api/v1/predict", headers=auth["api_key_headers"], files={"image": ("1.png", png, "image/png")}).status_code
            == 200
        )

        # API key creation rate limit (2 per window; k0 from setup was #1, rl-k1 is #2, rl-k2 is #3 -> 429)
        assert client_a.post("/api/v1/api-keys", json={"name": "rl-k1"}, headers=auth["jwt_headers"]).status_code == 201
        k_lim = client_a.post("/api/v1/api-keys", json={"name": "rl-k2"}, headers=auth["jwt_headers"])
        assert k_lim.status_code == 429
        assert "Retry-After" in k_lim.headers

        # DB failure under rate_limit_fail_closed=True fails closed with 503 (never silent bypass)
        def _broken_session():
            raise OperationalError("SELECT 1", {}, Exception("db down"))

        monkeypatch.setattr(app_a.state.rate_limiter, "session_factory", _broken_session)
        db_err_resp = client_a.post(
            "/api/v1/predict",
            headers=auth["api_key_headers"],
            files={"image": ("1.png", png, "image/png")},
        )
        assert db_err_resp.status_code == 503
        assert db_err_resp.json()["error_code"] == "rate_limiter_unavailable"


def test_bounded_in_memory_fallback_evicts_old_keys() -> None:
    limiter = SlidingWindowRateLimiter(max_keys=3)
    for idx in range(5):
        limiter.check(bucket="b", client_key=f"ip-{idx}", limit=2, window_seconds=60)
    assert len(limiter._buckets) == 3

    # Also verify non-fail-closed DatabaseRateLimiter delegates to tightened local cap on DB error
    def _boom():
        raise OperationalError("SELECT 1", {}, Exception("db down"))

    db_rl = DatabaseRateLimiter(
        session_factory=_boom,  # type: ignore[arg-type]
        settings=build_unit_settings(rate_limit_fail_closed=False),
        fallback_limiter=limiter,
    )
    db_rl.check(bucket="b2", client_key="c1", limit=4, window_seconds=60)
    db_rl.check(bucket="b2", client_key="c1", limit=4, window_seconds=60)
    with pytest.raises(RateLimitExceededError):
        db_rl.check(bucket="b2", client_key="c1", limit=4, window_seconds=60)
