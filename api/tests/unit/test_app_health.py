"""Unit tests for application startup, /health, /ready, and Swagger UI."""

from __future__ import annotations

from fastapi.testclient import TestClient

from api.app.main import create_app
from api.tests.conftest import build_unit_settings, register_mock_model


def test_app_imports_and_health_responds_without_model() -> None:
    settings = build_unit_settings(enable_repo_verified_model=False, model_path=None)
    app = create_app(custom_settings=settings)

    with TestClient(app) as client:
        health_resp = client.get("/health")
        assert health_resp.status_code == 200
        body = health_resp.json()
        assert body["status"] == "ok"
        assert body["version"] == settings.app_version

        docs_resp = client.get("/docs")
        assert docs_resp.status_code == 200
        assert "swagger" in docs_resp.text.lower() or "openapi" in docs_resp.text.lower()

        openapi_resp = client.get("/openapi.json")
        assert openapi_resp.status_code == 200
        assert "/api/v1/predict" in openapi_resp.json()["paths"]


def test_readiness_reflects_model_availability() -> None:
    settings = build_unit_settings(
        enable_repo_verified_model=False,
        model_path="nonexistent/missing_model.pt",
    )
    app = create_app(custom_settings=settings)

    with TestClient(app) as client:
        not_ready = client.get("/ready")
        assert not_ready.status_code == 503
        assert not_ready.json()["ready"] is False
        assert not_ready.json()["verified_models_count"] == 0

        # Registering a verified model flips readiness to 200
        register_mock_model(app.state.inference_service.registry)
        ready_ok = client.get("/ready")
        assert ready_ok.status_code == 200
        assert ready_ok.json()["ready"] is True
        assert ready_ok.json()["verified_models_count"] == 1
        assert "mock_binary_model" in ready_ok.json()["available_model_ids"]


def test_validation_error_422_response_without_deprecation_warning() -> None:
    import warnings

    settings = build_unit_settings(enable_repo_verified_model=False, model_path=None)
    app = create_app(custom_settings=settings)

    with TestClient(app) as client:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", DeprecationWarning)
            resp = client.post("/api/v1/auth/login", json={"email": "not-an-email"})

    assert resp.status_code == 422
    assert resp.json()["error_code"] == "validation_error"
    assert not [
        w for w in caught if "HTTP_422_UNPROCESSABLE_ENTITY" in str(w.message)
    ]
