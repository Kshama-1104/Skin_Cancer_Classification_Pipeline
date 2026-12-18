"""Unit tests for explicit model registry verification and fail-closed loading."""

from __future__ import annotations

from pathlib import Path

import pytest
import torch

from api.app.core.exceptions import UnknownModelError
from api.app.services.legacy_bridge import load_inference_utils
from api.app.services.model_registry import ModelRegistry
from api.tests.conftest import DeterministicMockNet, REPO_ROOT, build_unit_settings


def test_missing_checkpoint_is_not_advertised(tmp_path: Path) -> None:
    settings = build_unit_settings(
        enable_repo_verified_model=False,
        model_path=str(tmp_path / "does_not_exist.pt"),
    )
    registry = ModelRegistry(settings)
    registry.load_and_verify_configured_models()

    assert registry.list_verified() == []
    assert registry.initialization_errors
    with pytest.raises(UnknownModelError):
        registry.get_verified("scripted_mobilenet_v3_v1")


def test_torchscript_sha256_enforcement_and_unverified_labels(tmp_path: Path) -> None:
    model = DeterministicMockNet().eval()
    ts_path = tmp_path / "mock_ts.pt"
    torch.jit.trace(model, torch.randn(1, 3, 224, 224)).save(str(ts_path))

    utils = load_inference_utils(REPO_ROOT / "skin cancer deploy web page")
    actual_sha = utils.compute_file_sha256(str(ts_path))

    # Wrong SHA-256 must fail verification and NOT register the model
    bad_settings = build_unit_settings(
        enable_repo_verified_model=False,
        model_path=str(ts_path),
        model_sha256="f" * 64,
        verify_sha256=True,
    )
    bad_reg = ModelRegistry(bad_settings)
    bad_reg.load_and_verify_configured_models()
    assert bad_reg.list_verified() == []

    # Correct SHA-256 registers the model, with label_mapping_verified=False unless proven
    ok_settings = build_unit_settings(
        enable_repo_verified_model=False,
        model_path=str(ts_path),
        model_sha256=actual_sha,
        model_id="custom_ts",
        verify_sha256=True,
    )
    ok_reg = ModelRegistry(ok_settings)
    ok_reg.load_and_verify_configured_models()
    verified = ok_reg.list_verified()
    assert len(verified) == 1
    assert verified[0].spec.model_id == "custom_ts"
    assert verified[0].spec.sha256_verified is True
    assert verified[0].spec.label_mapping_verified is False
    assert verified[0].spec.labels is None
