"""Shared pytest fixtures and synthetic image helpers for Phase 1 & Phase 2 API tests."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Dict, Optional, Tuple

from fastapi.testclient import TestClient
from PIL import Image
import pytest
import torch
import torch.nn as nn

from api.app.core.config import Settings
from api.app.services.legacy_bridge import load_inference_utils
from api.app.services.model_registry import (
    ModelRegistry,
    RegisteredModel,
    VerifiedModelSpec,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_PNG_PATH = REPO_ROOT / "skin cancer checker" / "1.png"
REAL_CHECKPOINT_PATH = REPO_ROOT / "VIT" / "vit-87.88%" / "final_vit_pytorch.pt"


def make_image_bytes(
    image_format: str = "PNG",
    size: Tuple[int, int] = (64, 64),
    color: Tuple[int, int, int] = (180, 120, 130),
) -> bytes:
    """Generate valid in-memory image bytes in PNG, JPEG, WEBP, or BMP format."""
    buf = io.BytesIO()
    img = Image.new("RGB", size, color=color)
    img.save(buf, format=image_format)
    return buf.getvalue()


class DeterministicMockNet(nn.Module):
    """Lightweight deterministic 2-class PyTorch module for isolated unit tests."""

    def __init__(self, logits: Tuple[float, float] = (2.0, 0.5)) -> None:
        super().__init__()
        self.register_buffer("fixed_logits", torch.tensor([list(logits)], dtype=torch.float32))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.fixed_logits.expand(x.size(0), -1)


def build_unit_settings(**overrides) -> Settings:
    defaults = {
        "app_env": "test",
        "repo_root": REPO_ROOT,
        "database_url": "sqlite:///:memory:",
        "jwt_secret_key": "unit-test-jwt-secret-key-with-at-least-32-chars",
        "api_key_pepper": "unit-test-api-key-pepper-with-at-least-32-chars",
        "enable_repo_verified_model": False,
        "model_path": None,
        "verify_sha256": True,
        "torch_device": "cpu",
        "auth_rate_limit_enabled": False,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def register_mock_model(
    registry: ModelRegistry,
    *,
    model_id: str = "mock_binary_model",
    label_mapping_verified: bool = True,
    labels=None,
    module: nn.Module | None = None,
) -> RegisteredModel:
    utils = load_inference_utils(REPO_ROOT / "skin cancer deploy web page")
    pp_cfg = utils.PreprocessConfig(image_size=224, resize_size=256, mode="resize_crop", normalize_mode="imagenet")
    spec = VerifiedModelSpec(
        model_id=model_id,
        display_name="Mock Test Classifier (Unit Test Only)",
        architecture="mock_unit_test_net",
        task="binary_classification",
        backend="pytorch_mock",
        version="0.0.0-test",
        num_classes=2,
        labels=labels if labels is not None else (["benign", "malignant"] if label_mapping_verified else None),
        label_mapping_verified=label_mapping_verified,
        preprocess_cfg=pp_cfg,
        preprocess_description="RGB resize_crop 256->224 ImageNet normalization.",
        source_reference="unit-test-in-memory",
        expected_sha256=None,
        actual_sha256="0" * 64,
        sha256_verified=False,
        notes="Isolated unit-test mock module (never real clinical/model accuracy).",
    )
    reg_model = RegisteredModel(
        spec=spec,
        module=(module or DeterministicMockNet()).eval(),
        device=torch.device("cpu"),
    )
    registry.register_verified_instance(reg_model, set_default=True)
    return reg_model


def register_login_and_create_api_key(
    client: TestClient,
    *,
    email: str = "dev@example.org",
    password: str = "StrongPass123",
    full_name: str = "Developer User",
    key_name: str = "default-test-key",
    scopes: Optional[list[str]] = None,
) -> Dict[str, object]:
    """Register a user, log in, create an API key, and return tokens + headers."""
    reg_resp = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "full_name": full_name},
    )
    assert reg_resp.status_code == 201, reg_resp.text

    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert login_resp.status_code == 200, login_resp.text
    login_data = login_resp.json()
    jwt_headers = {"Authorization": f"Bearer {login_data['access_token']}"}

    key_payload: Dict[str, object] = {"name": key_name}
    if scopes is not None:
        key_payload["scopes"] = scopes
    key_resp = client.post("/api/v1/api-keys", json=key_payload, headers=jwt_headers)
    assert key_resp.status_code == 201, key_resp.text
    key_data = key_resp.json()

    return {
        "user": login_data["user"],
        "access_token": login_data["access_token"],
        "refresh_token": login_data["refresh_token"],
        "jwt_headers": jwt_headers,
        "api_key": key_data["api_key"],
        "api_key_id": key_data["id"],
        "api_key_headers": {"Authorization": f"Bearer {key_data['api_key']}"},
    }


@pytest.fixture()
def unit_settings() -> Settings:
    return build_unit_settings()
