"""Integration tests executing against the actual repository PyTorch checkpoint."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
import pytest
import torch

from api.app.core.config import VERIFIED_STATE_DICT_SHA256
from api.app.main import create_app
from api.app.services.legacy_bridge import build_architecture_model, load_inference_utils
from api.tests.conftest import (
    REAL_CHECKPOINT_PATH,
    REPO_ROOT,
    SAMPLE_PNG_PATH,
    build_unit_settings,
    register_login_and_create_api_key,
)


pytestmark = pytest.mark.real_model


@pytest.mark.skipif(
    not REAL_CHECKPOINT_PATH.is_file() or not SAMPLE_PNG_PATH.is_file(),
    reason="Repository checkpoint or sample image not found locally.",
)
def test_real_checkpoint_readiness_registry_and_prediction() -> None:
    settings = build_unit_settings(
        enable_repo_verified_model=True,
        model_path=None,
        verify_sha256=True,
    )
    app = create_app(custom_settings=settings)

    with TestClient(app) as client:
        ready_resp = client.get("/ready")
        assert ready_resp.status_code == 200
        ready_body = ready_resp.json()
        assert ready_body["ready"] is True
        assert ready_body["database"] == "connected"
        assert "mobilenet_v3_large_vit8788" in ready_body["available_model_ids"]

        models_resp = client.get("/api/v1/models")
        assert models_resp.status_code == 200
        models_body = models_resp.json()
        assert models_body["count"] == 1
        model_meta = models_body["models"][0]
        assert model_meta["model_id"] == "mobilenet_v3_large_vit8788"
        assert model_meta["architecture"] == "mobilenet_v3_large_256"
        assert model_meta["num_classes"] == 2
        assert model_meta["labels"] == ["benign", "malignant"]
        assert model_meta["provenance"]["sha256_checksum"] == VERIFIED_STATE_DICT_SHA256
        assert model_meta["provenance"]["sha256_verified"] is True
        assert model_meta["provenance"]["label_mapping_verified"] is True

        auth = register_login_and_create_api_key(client, email="real_model@example.org")
        with open(SAMPLE_PNG_PATH, "rb") as f:
            pred_resp = client.post(
                "/api/v1/predict",
                headers=auth["api_key_headers"],
                files={"image": ("1.png", f, "image/png")},
            )
        assert pred_resp.status_code == 200, pred_resp.text
        pred = pred_resp.json()
        assert pred["model_id"] == "mobilenet_v3_large_vit8788"
        assert pred["architecture"] == "mobilenet_v3_large_256"
        assert pred["predicted_index"] in (0, 1)
        assert pred["predicted_label"] == ["benign", "malignant"][pred["predicted_index"]]
        assert pred["label_mapping_verified"] is True
        assert 0.5 <= pred["confidence"] <= 1.0
        assert pred["probabilities"] is not None
        assert abs(sum(pred["probabilities"].values()) - 1.0) < 1e-4
        assert pred["inference_time_ms"] > 0.0
        assert "not a certified medical device" in pred["disclaimer"].lower()


@pytest.mark.skipif(
    not REAL_CHECKPOINT_PATH.is_file() or not SAMPLE_PNG_PATH.is_file(),
    reason="Repository checkpoint or sample image not found locally.",
)
def test_torchscript_export_matches_state_dict_inference(tmp_path: Path) -> None:
    """Verify TorchScript loading path produces identical prediction to state_dict loading."""
    utils = load_inference_utils(REPO_ROOT / "skin cancer deploy web page")
    raw = utils.safe_load_checkpoint(
        str(REAL_CHECKPOINT_PATH),
        device="cpu",
        expected_sha256=VERIFIED_STATE_DICT_SHA256,
    )
    state_dict = utils.extract_state_dict(raw)
    model = build_architecture_model("mobilenet_v3_large_256", num_classes=2)
    model.load_state_dict(state_dict, strict=True)
    model.eval()

    traced_path = tmp_path / "scripted_mobilenet_v3.pt"
    with torch.no_grad():
        traced = torch.jit.trace(model, torch.randn(1, 3, 224, 224))
        traced.save(str(traced_path))
    ts_sha = utils.compute_file_sha256(str(traced_path))

    labels_file = REPO_ROOT / "skin cancer deploy web page" / "labels.json"
    ts_settings = build_unit_settings(
        enable_repo_verified_model=False,
        model_path=str(traced_path),
        model_sha256=ts_sha,
        model_id="scripted_mobilenet_v3_local",
        model_labels_path=str(labels_file),
        model_labels_verified=True,
    )
    sd_settings = build_unit_settings(
        enable_repo_verified_model=True,
        model_path=None,
    )

    with TestClient(create_app(custom_settings=ts_settings)) as ts_client, TestClient(
        create_app(custom_settings=sd_settings)
    ) as sd_client:
        assert ts_client.get("/ready").status_code == 200
        ts_auth = register_login_and_create_api_key(ts_client, email="ts@example.org")
        sd_auth = register_login_and_create_api_key(sd_client, email="sd@example.org")
        with open(SAMPLE_PNG_PATH, "rb") as f1, open(SAMPLE_PNG_PATH, "rb") as f2:
            ts_pred = ts_client.post(
                "/api/v1/predict",
                headers=ts_auth["api_key_headers"],
                files={"image": ("1.png", f1, "image/png")},
            ).json()
            sd_pred = sd_client.post(
                "/api/v1/predict",
                headers=sd_auth["api_key_headers"],
                files={"image": ("1.png", f2, "image/png")},
            ).json()

        assert ts_pred["predicted_index"] == sd_pred["predicted_index"]
        assert ts_pred["predicted_label"] == sd_pred["predicted_label"]
        assert abs(ts_pred["confidence"] - sd_pred["confidence"]) < 1e-5
