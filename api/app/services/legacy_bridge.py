"""Bridge importing verified preprocessing and safe loading helpers from inference_utils.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Optional

import torch
import torch.nn as nn


_CACHED_MODULE: Optional[ModuleType] = None


def load_inference_utils(deploy_dir: Path) -> ModuleType:
    """Import `skin cancer deploy web page/inference_utils.py` without duplicating its logic."""
    global _CACHED_MODULE
    if _CACHED_MODULE is not None:
        return _CACHED_MODULE

    target = (deploy_dir / "inference_utils.py").resolve()
    if not target.is_file():
        raise FileNotFoundError("Shared inference_utils.py module was not found in deployment directory.")

    spec = importlib.util.spec_from_file_location("scc_legacy_inference_utils", str(target))
    if spec is None or spec.loader is None:
        raise ImportError("Unable to create module spec for inference_utils.py.")

    module = importlib.util.module_from_spec(spec)
    import sys
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    _CACHED_MODULE = module
    return module


def build_architecture_model(architecture: str, num_classes: int) -> nn.Module:
    """Construct verified PyTorch backbone matching export_to_torchscript.py presets."""
    import torchvision.models as models

    arch = architecture.strip().lower()
    if arch == "mobilenet_v3_large_256":
        # Exact architecture from VIT/vit-87.88%/vit.ipynb and export_to_torchscript.py
        backbone = models.mobilenet_v3_large(weights=None)
        in_features = backbone.classifier[0].in_features
        backbone.classifier = nn.Sequential(
            nn.Linear(in_features, 256),
            nn.Hardswish(),
            nn.Dropout(p=0.2),
            nn.Linear(256, num_classes),
        )
        return backbone
    if arch == "mobilenet_v3_large":
        backbone = models.mobilenet_v3_large(weights=None)
        in_features = backbone.classifier[-1].in_features
        backbone.classifier[-1] = nn.Linear(in_features, num_classes)
        return backbone
    if arch == "resnet18":
        backbone = models.resnet18(weights=None)
        backbone.fc = nn.Linear(backbone.fc.in_features, num_classes)
        return backbone
    if arch == "resnet50":
        backbone = models.resnet50(weights=None)
        backbone.fc = nn.Linear(backbone.fc.in_features, num_classes)
        return backbone
    if arch == "efficientnet_b0":
        backbone = models.efficientnet_b0(weights=None)
        backbone.classifier[1] = nn.Linear(backbone.classifier[1].in_features, num_classes)
        return backbone

    raise ValueError(f"Unsupported architecture for state_dict loading: {architecture!r}")
