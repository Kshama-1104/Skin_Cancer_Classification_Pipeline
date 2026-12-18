"""HTTP integration tests for Core AI API routes, validation, and error handling."""

from __future__ import annotations

from fastapi.testclient import TestClient
import torch
import torch.nn as nn

from api.app.main import create_app
from api.tests.conftest import (
    DeterministicMockNet,
    build_unit_settings,
    make_image_bytes,
    register_login_and_create_api_key,
    register_mock_model,
)


class ExplodingNet(nn.Module):
    def forward(self, x: torch.Tensor) -> torch.Tensor:
        raise RuntimeError("INTERNAL_SECRET_ENV=abc C:\\Users\\secret\\traceback")


def test_models_endpoints_and_404_for_unknown_model() -> None:
    app = create_app(custom_settings=build_unit_settings())
    with TestClient(app) as client:
        register_mock_model(app.state.inference_service.registry, model_id="verified_test_net")

        list_resp = client.get("/api/v1/models")
        assert list_resp.status_code == 200
        data = list_resp.json()
        assert data["count"] == 1
        assert data["models"][0]["model_id"] == "verified_test_net"
        assert data["models"][0]["artifact_verification_status"] == "verified"
        assert data["models"][0]["availability_status"] == "available"

        detail_resp = client.get("/api/v1/models/verified_test_net")
        assert detail_resp.status_code == 200
        assert detail_resp.json()["model_id"] == "verified_test_net"

        missing_resp = client.get("/api/v1/models/nonexistent_model")
        assert missing_resp.status_code == 404
        assert missing_resp.json()["error_code"] == "unknown_model"

        # Unverified repository entries like Keras or missing 14-class ViT must not be advertised
        assert client.get("/api/v1/models/keras_mobilenetv3_sgd").status_code == 404
        assert client.get("/api/v1/models/meta_vit_14class_37k").status_code == 404


def test_predict_rejects_when_model_unavailable_without_fabricating() -> None:
    settings = build_unit_settings(model_path="missing_artifact.pt")
    app = create_app(custom_settings=settings)
    with TestClient(app) as client:
        assert client.get("/ready").status_code == 503
        assert client.get("/api/v1/models").json()["count"] == 0

        auth = register_login_and_create_api_key(client, email="unavail@example.org")
        resp = client.post(
            "/api/v1/predict",
            headers=auth["api_key_headers"],
            files={"image": ("lesion.png", make_image_bytes("PNG"), "image/png")},
        )
        assert resp.status_code == 503
        body = resp.json()
        assert body["error_code"] == "model_unavailable"
        assert "predicted_index" not in body


def test_predict_validates_all_image_cases_and_sanitizes_errors() -> None:
    settings = build_unit_settings(
        max_upload_bytes=128_000,
        max_image_pixels=200_000,
        max_image_dimension=1000,
    )
    app = create_app(custom_settings=settings)

    with TestClient(app) as client:
        register_mock_model(
            app.state.inference_service.registry,
            model_id="mock_ok",
            module=DeterministicMockNet(logits=(1.5, 0.3)),
        )
        auth = register_login_and_create_api_key(client, email="predict_val@example.org")
        headers = auth["api_key_headers"]

        # Unauthenticated predict must be rejected by default
        unauth = client.post(
            "/api/v1/predict",
            files={"image": ("a.png", make_image_bytes("PNG", (64, 64)), "image/png")},
        )
        assert unauth.status_code == 401

        # Valid PNG, JPEG, WEBP
        for fmt, name, mime in [
            ("PNG", "a.png", "image/png"),
            ("JPEG", "a.jpg", "image/jpeg"),
            ("WEBP", "a.webp", "image/webp"),
        ]:
            resp = client.post(
                "/api/v1/predict",
                headers=headers,
                files={"image": (name, make_image_bytes(fmt, (64, 64)), mime)},
            )
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert body["model_id"] == "mock_ok"
            assert body["predicted_index"] == 0
            assert body["predicted_label"] == "benign"

        # Empty upload -> 400
        empty_resp = client.post(
            "/api/v1/predict",
            headers=headers,
            files={"image": ("empty.png", b"", "image/png")},
        )
        assert empty_resp.status_code == 400
        assert empty_resp.json()["error_code"] == "empty_upload"

        # Corrupt image -> 400
        corrupt_resp = client.post(
            "/api/v1/predict",
            headers=headers,
            files={"image": ("bad.png", b"corrupted-data", "image/png")},
        )
        assert corrupt_resp.status_code == 400
        assert corrupt_resp.json()["error_code"] == "invalid_image"

        # Unsupported extension -> 415
        txt_resp = client.post(
            "/api/v1/predict",
            headers=headers,
            files={"image": ("bad.txt", b"hello", "text/plain")},
        )
        assert txt_resp.status_code == 415
        assert txt_resp.json()["error_code"] == "unsupported_format"

        # Disguised BMP as .png -> 415
        disguised_resp = client.post(
            "/api/v1/predict",
            headers=headers,
            files={"image": ("fake.png", make_image_bytes("BMP", (32, 32)), "image/png")},
        )
        assert disguised_resp.status_code == 415
        assert disguised_resp.json()["error_code"] == "unsupported_format"

        # Oversized upload -> 413
        oversized_resp = client.post(
            "/api/v1/predict",
            headers=headers,
            files={"image": ("huge.png", b"\x89PNG\r\n\x1a\n" + (b"0" * 130_000), "image/png")},
        )
        assert oversized_resp.status_code == 413
        assert oversized_resp.json()["error_code"] == "upload_too_large"

        # Excessive dimensions -> 422
        large_dim_resp = client.post(
            "/api/v1/predict",
            headers=headers,
            files={"image": ("big.png", make_image_bytes("PNG", (1200, 100)), "image/png")},
        )
        assert large_dim_resp.status_code == 422
        assert large_dim_resp.json()["error_code"] == "image_dimensions_exceeded"

        # Unknown model -> 404
        unknown_model_resp = client.post(
            "/api/v1/predict",
            headers=headers,
            data={"model_id": "unknown_id"},
            files={"image": ("ok.png", make_image_bytes("PNG", (64, 64)), "image/png")},
        )
        assert unknown_model_resp.status_code == 404
        assert unknown_model_resp.json()["error_code"] == "unknown_model"

        # Inference failure does NOT leak stack traces, paths, or env secrets
        register_mock_model(
            app.state.inference_service.registry,
            model_id="exploding_net",
            module=ExplodingNet(),
        )
        err_resp = client.post(
            "/api/v1/predict",
            headers=headers,
            data={"model_id": "exploding_net"},
            files={"image": ("ok.png", make_image_bytes("PNG", (64, 64)), "image/png")},
        )
        assert err_resp.status_code == 500
        err_text = err_resp.text
        assert "INTERNAL_SECRET_ENV" not in err_text
        assert "C:\\Users" not in err_text
        assert "Traceback" not in err_text
