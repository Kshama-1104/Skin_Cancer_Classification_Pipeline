"""Model registry, verification, preprocessing, CLI, and Flask REST inference."""

from __future__ import annotations

from typing import Any

from skin_cancer_pipeline.inference.loader import LoadedModelBundle, load_verified_model
from skin_cancer_pipeline.inference.predictor import InferenceService, PredictionResult
from skin_cancer_pipeline.inference.preprocess import (
    PreprocessConfig,
    compute_file_sha256,
    preprocess_pil_image,
    safe_load_checkpoint,
    verify_file_sha256,
)
from skin_cancer_pipeline.inference.registry import ModelRegistry, ModelSpec

__all__ = [
    "InferenceService",
    "LoadedModelBundle",
    "ModelRegistry",
    "ModelSpec",
    "PredictionResult",
    "PreprocessConfig",
    "compute_file_sha256",
    "create_app",
    "load_verified_model",
    "preprocess_pil_image",
    "safe_load_checkpoint",
    "verify_file_sha256",
]


def __getattr__(name: str) -> Any:
    """Lazily expose Flask `create_app` so non-Flask consumers (experiment/FastAPI) do not require Flask."""
    if name == "create_app":
        from skin_cancer_pipeline.inference.api import create_app

        return create_app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
