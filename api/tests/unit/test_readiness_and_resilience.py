"""Regression tests for REL-01 (/ready DB failure logging), REL-02 (PG connect_timeout), and REL-03 (usage DB resilience)."""

from __future__ import annotations

import io
import logging
from pathlib import Path

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.exc import OperationalError

from api.app.core.config import RESEARCH_DISCLAIMER, Settings
from api.app.db.session import (
    check_database_connection,
    create_db_engine,
    resolve_postgres_connect_args,
)
from api.app.main import create_app
from api.app.usage.service import UsageService
from api.tests.conftest import (
    build_unit_settings,
    make_image_bytes,
    register_login_and_create_api_key,
    register_mock_model,
)


def test_rel01_check_database_connection_logs_redacted_failure_and_ready_returns_503(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = create_app(custom_settings=build_unit_settings(database_url=f"sqlite:///{tmp_path / 'rel01.db'}"))
    with TestClient(app) as client:
        register_mock_model(app.state.inference_service.registry, model_id="m_rel01")

        def _broken_connect():
            raise OperationalError(
                "SELECT 1",
                {},
                Exception(
                    'FATAL: password authentication failed for user "skincancer" '
                    "postgresql+psycopg://skincancer:TopSecretDbPw!@rds:5432/app sk_live_secretvalue123456"
                ),
            )

        monkeypatch.setattr(app.state.db_engine, "connect", _broken_connect)
        buf = io.StringIO()
        handler = logging.getLogger("skin_cancer_api").handlers[0]
        assert isinstance(handler, logging.StreamHandler)
        old_stream = handler.setStream(buf)
        try:
            assert check_database_connection(app.state.db_engine) is False
            resp = client.get("/ready")
        finally:
            handler.setStream(old_stream)

        assert resp.status_code == 503
        body = resp.json()
        assert body["ready"] is False
        assert body["database"] == "error"
        assert body["detail"] == "Database connection check failed."

        log_text = buf.getvalue()
        assert "Database readiness check failed (OperationalError)" in log_text
        assert "password authentication failed" in log_text
        assert "TopSecretDbPw!" not in log_text
        assert "sk_live_secretvalue123456" not in log_text
        assert "[REDACTED]" in log_text
        assert "[REDACTED_API_KEY]" in log_text


def test_rel02_create_db_engine_sets_postgres_connect_timeout_without_breaking_tls_helper(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DB_SSL_MODE", raising=False)
    monkeypatch.delenv("PGSSLMODE", raising=False)
    monkeypatch.delenv("DB_SSL_ROOT_CERT", raising=False)
    monkeypatch.delenv("PGSSLROOTCERT", raising=False)

    ca_file = tmp_path / "ca.pem"
    ca_file.write_text("-----BEGIN CERTIFICATE-----\nTEST\n-----END CERTIFICATE-----\n", encoding="utf-8")

    settings = Settings(
        app_env="staging",
        database_url="postgresql+psycopg://u:p@rds.internal:5432/app",
        db_ssl_mode="verify-full",
        db_ssl_root_cert=str(ca_file),
        jwt_secret_key="staging-jwt-secret-key-at-least-32-characters",
        api_key_pepper="staging-api-key-pepper-at-least-32-characters",
        research_role_mode="api",
        enable_embedded_research_worker=False,
    )
    assert resolve_postgres_connect_args(settings) == {
        "sslmode": "verify-full",
        "sslrootcert": str(ca_file),
    }

    captured: dict = {}

    def _fake_create_engine(url, **kwargs):
        captured["url"] = url
        captured["kwargs"] = kwargs
        return object()

    monkeypatch.setattr("api.app.db.session.create_engine", _fake_create_engine)
    create_db_engine(settings)
    assert captured["kwargs"]["connect_args"] == {
        "sslmode": "verify-full",
        "sslrootcert": str(ca_file),
        "connect_timeout": 5,
    }
    assert captured["kwargs"]["pool_pre_ping"] is True


def test_rel03_predict_preserves_200_when_usage_recording_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = create_app(custom_settings=build_unit_settings(database_url=f"sqlite:///{tmp_path / 'rel03.db'}"))
    with TestClient(app) as client:
        register_mock_model(app.state.inference_service.registry, model_id="m_rel03")
        auth = register_login_and_create_api_key(client, email="rel03@example.org", key_name="k_rel03")

        def _usage_boom(*args, **kwargs):
            del args, kwargs
            raise OperationalError(
                "INSERT",
                {},
                Exception("db hiccup postgresql+psycopg://u:SecretPw99@rds:5432/app"),
            )

        monkeypatch.setattr(UsageService, "record_request", _usage_boom)
        buf = io.StringIO()
        handler = logging.getLogger("skin_cancer_api").handlers[0]
        assert isinstance(handler, logging.StreamHandler)
        old_stream = handler.setStream(buf)
        try:
            resp = client.post(
                "/api/v1/predict",
                headers=auth["api_key_headers"],
                files={"image": ("syn.png", make_image_bytes("PNG", (64, 64)), "image/png")},
            )
        finally:
            handler.setStream(old_stream)

        assert resp.status_code == 200, resp.text
        payload = resp.json()
        assert payload["model_id"] == "m_rel03"
        assert payload["predicted_label"] in ("benign", "malignant")
        assert payload["disclaimer"] == RESEARCH_DISCLAIMER

        log_text = buf.getvalue()
        assert "Failed to persist prediction usage record (OperationalError" in log_text
        assert "SecretPw99" not in log_text
        assert "[REDACTED]" in log_text
