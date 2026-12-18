"""Unit tests for InferenceService behavior using isolated mock PyTorch modules."""

from __future__ import annotations

import io

from PIL import Image
import pytest
import torch
import torch.nn as nn

from api.app.core.exceptions import InferenceExecutionError
from api.app.services.inference_service import InferenceService
from api.tests.conftest import (
    DeterministicMockNet,
    build_unit_settings,
    make_image_bytes,
    register_mock_model,
)


class BrokenForwardNet(nn.Module):
    def forward(self, x: torch.Tensor) -> torch.Tensor:
        raise RuntimeError("C:\\secret\\internal\\path\\weights.pt exploded")


def test_mock_inference_returns_valid_schema_and_no_clinical_claims() -> None:
    settings = build_unit_settings()
    service = InferenceService(settings)
    register_mock_model(
        service.registry,
        model_id="mock_verified",
        label_mapping_verified=True,
        module=DeterministicMockNet(logits=(0.2, 2.4)),
    )
    service._initialized = True

    img = Image.open(io.BytesIO(make_image_bytes("PNG", (64, 64)))).convert("RGB")
    result = service.predict(image=img, request_id="req-unit-1")

    assert result.request_id == "req-unit-1"
    assert result.model_id == "mock_verified"
    assert result.predicted_index == 1
    assert result.predicted_label == "malignant"
    assert result.label_mapping_verified is True
    assert 0.5 < result.confidence <= 1.0
    assert result.probabilities is not None
    assert abs(sum(result.probabilities.values()) - 1.0) < 1e-4
    assert result.inference_time_ms >= 0.0
    assert "not a certified medical device" in result.disclaimer.lower()
    assert "not clinical diagnostic certainty" in result.disclaimer.lower()


def test_unverified_labels_omit_predicted_label_and_probabilities() -> None:
    settings = build_unit_settings()
    service = InferenceService(settings)
    register_mock_model(
        service.registry,
        model_id="mock_unverified_labels",
        label_mapping_verified=False,
        module=DeterministicMockNet(logits=(3.0, 0.1)),
    )
    service._initialized = True

    img = Image.open(io.BytesIO(make_image_bytes("PNG", (64, 64)))).convert("RGB")
    result = service.predict(image=img, request_id="req-unit-2")

    assert result.predicted_index == 0
    assert result.predicted_label is None
    assert result.probabilities is None
    assert result.label_mapping_verified is False


def test_inference_error_does_not_leak_internal_paths() -> None:
    settings = build_unit_settings()
    service = InferenceService(settings)
    register_mock_model(
        service.registry,
        model_id="broken_model",
        label_mapping_verified=True,
        module=BrokenForwardNet(),
    )
    service._initialized = True

    img = Image.open(io.BytesIO(make_image_bytes("PNG", (64, 64)))).convert("RGB")
    with pytest.raises(InferenceExecutionError) as exc_info:
        service.predict(image=img, request_id="req-unit-3")
    assert "C:\\secret" not in str(exc_info.value.message)
