"""Explicit model registry registering only verified, runnable PyTorch models."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import torch
import torch.nn as nn

from api.app.core.config import (
    Settings,
    VERIFIED_STATE_DICT_REL_PATH,
    VERIFIED_STATE_DICT_SHA256,
    VERIFIED_TORCHSCRIPT_RELEASE_SHA256,
)
from api.app.core.exceptions import ModelUnavailableError, UnknownModelError
from api.app.core.logging import get_logger
from api.app.services.legacy_bridge import build_architecture_model, load_inference_utils


LOGGER = get_logger("model_registry")
SUPPORTED_IMAGE_FORMATS = ["PNG", "JPG", "JPEG", "WEBP"]


@dataclass(frozen=True)
class VerifiedModelSpec:
    """Verified model metadata contract (excludes unverified or non-runnable artifacts)."""

    model_id: str
    display_name: str
    architecture: str
    task: str
    backend: str
    version: str
    num_classes: int
    labels: Optional[List[str]]
    label_mapping_verified: bool
    preprocess_cfg: Any
    preprocess_description: str
    source_reference: str
    expected_sha256: Optional[str]
    actual_sha256: str
    sha256_verified: bool
    notes: str = ""


@dataclass
class RegisteredModel:
    """Loaded, smoke-tested model ready for inference."""

    spec: VerifiedModelSpec
    module: nn.Module
    device: torch.device
    is_default: bool = False


class ModelRegistry:
    """Explicit registry that registers models only after load, shape, and smoke-test verification."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._models: Dict[str, RegisteredModel] = {}
        self._default_model_id: Optional[str] = None
        self._init_errors: Dict[str, str] = {}

    @property
    def default_model_id(self) -> Optional[str]:
        return self._default_model_id

    @property
    def initialization_errors(self) -> Dict[str, str]:
        return dict(self._init_errors)

    def clear(self) -> None:
        self._models.clear()
        self._default_model_id = None
        self._init_errors.clear()

    def list_verified(self) -> List[RegisteredModel]:
        return list(self._models.values())

    def get_verified(self, model_id: Optional[str] = None) -> RegisteredModel:
        if not self._models:
            if model_id:
                raise UnknownModelError(f"Model '{model_id}' is not registered or unavailable.")
            raise ModelUnavailableError("No verified model is currently loaded and ready for inference.")

        target_id = model_id or self._default_model_id
        if not target_id or target_id not in self._models:
            raise UnknownModelError(f"Model '{target_id}' is not registered.")
        return self._models[target_id]

    def register_verified_instance(self, registered: RegisteredModel, set_default: bool = False) -> None:
        """Register an already-loaded and verified model instance (used in startup or unit tests)."""
        self._models[registered.spec.model_id] = registered
        if set_default or self._default_model_id is None:
            for existing in self._models.values():
                existing.is_default = False
            registered.is_default = True
            self._default_model_id = registered.spec.model_id

    def resolve_device(self) -> torch.device:
        if self.settings.torch_device == "cuda":
            if not torch.cuda.is_available():
                raise RuntimeError("TORCH_DEVICE=cuda requested, but CUDA is not available.")
            return torch.device("cuda")
        if self.settings.torch_device == "auto":
            return torch.device("cuda" if torch.cuda.is_available() else "cpu")
        return torch.device("cpu")

    def _build_preprocess_config(self) -> Tuple[Any, str]:
        utils = load_inference_utils(self.settings.deploy_dir)
        mean = tuple(float(x.strip()) for x in self.settings.mean.split(","))
        std = tuple(float(x.strip()) for x in self.settings.std.split(","))
        cfg = utils.PreprocessConfig(
            image_size=self.settings.image_size,
            resize_size=self.settings.resize_size,
            mode=self.settings.preprocess_mode,
            normalize_mode=self.settings.normalize_mode,
            mean=mean,
            std=std,
        )
        if cfg.mode == "resize_crop":
            desc = (
                f"RGB conversion, shorter-edge bilinear resize to {cfg.resize_size}, "
                f"center crop to {cfg.image_size}x{cfg.image_size}, {cfg.normalize_mode} normalization."
            )
        else:
            desc = (
                f"RGB conversion, direct bilinear resize to {cfg.image_size}x{cfg.image_size}, "
                f"{cfg.normalize_mode} normalization."
            )
        return cfg, desc

    @staticmethod
    def _run_smoke_test(module: nn.Module, image_size: int, num_classes: int, device: torch.device) -> None:
        """Verify forward pass shape, finiteness, and valid softmax output."""
        dummy = torch.zeros(1, 3, image_size, image_size, dtype=torch.float32, device=device)
        with torch.no_grad():
            output = module(dummy)
        if not isinstance(output, torch.Tensor):
            raise RuntimeError("Model forward output is not a torch.Tensor.")
        if output.ndim == 2 and output.size(0) == 1:
            logits = output[0]
        elif output.ndim == 1:
            logits = output
        else:
            raise RuntimeError(f"Unexpected model output shape {tuple(output.shape)}; expected (1, {num_classes}).")
        if logits.numel() != num_classes:
            raise RuntimeError(f"Model output classes ({logits.numel()}) != expected num_classes ({num_classes}).")
        if not bool(torch.isfinite(logits).all()):
            raise RuntimeError("Model produced non-finite logits during smoke test.")
        probs = torch.softmax(logits, dim=0)
        if abs(float(probs.sum().item()) - 1.0) > 1e-4:
            raise RuntimeError("Softmax probabilities failed normalization check during smoke test.")

    def _resolve_custom_torchscript_labels(
        self,
        expected_sha256: Optional[str],
        actual_sha256: str,
        num_classes: int,
    ) -> Tuple[Optional[List[str]], bool]:
        """Resolve verified labels for a TorchScript artifact only when provenance is established."""
        labels_path_str = self.settings.model_labels_path
        labels: Optional[List[str]] = None

        if labels_path_str:
            candidate = Path(labels_path_str)
            if not candidate.is_absolute():
                candidate = (self.settings.repo_root / candidate).resolve()
            if candidate.is_file():
                raw = json.loads(candidate.read_text(encoding="utf-8"))
                if isinstance(raw, list) and all(isinstance(x, str) for x in raw) and len(raw) == num_classes:
                    labels = list(raw)

        # Known v1.0.0 release TorchScript binary exported from VIT/vit-87.88%/final_vit_pytorch.pt
        if actual_sha256.lower() == VERIFIED_TORCHSCRIPT_RELEASE_SHA256:
            if labels is None and num_classes == 2:
                labels = ["benign", "malignant"]
            return labels, labels is not None

        if self.settings.model_labels_verified and labels is not None:
            return labels, True

        # Do not claim unverified label mappings as verified
        return None, False

    def load_and_verify_configured_models(self) -> None:
        """Attempt to load and verify configured models without crashing app startup on failure."""
        self.clear()
        utils = load_inference_utils(self.settings.deploy_dir)
        device = self.resolve_device()
        pp_cfg, pp_desc = self._build_preprocess_config()

        if self.settings.model_path:
            self._try_register_torchscript(
                utils=utils,
                model_path_str=self.settings.model_path,
                model_id=self.settings.model_id,
                display_name=self.settings.model_display_name,
                architecture=self.settings.model_architecture,
                num_classes=self.settings.model_num_classes,
                expected_sha256=self.settings.model_sha256,
                device=device,
                pp_cfg=pp_cfg,
                pp_desc=pp_desc,
                set_default=True,
            )
            return

        if self.settings.enable_repo_verified_model:
            self._try_register_repo_state_dict(
                utils=utils,
                device=device,
                pp_cfg=pp_cfg,
                pp_desc=pp_desc,
                set_default=True,
            )

    def _try_register_torchscript(
        self,
        *,
        utils: Any,
        model_path_str: str,
        model_id: str,
        display_name: str,
        architecture: str,
        num_classes: int,
        expected_sha256: Optional[str],
        device: torch.device,
        pp_cfg: Any,
        pp_desc: str,
        set_default: bool,
    ) -> None:
        path = Path(model_path_str)
        if not path.is_absolute():
            path = (self.settings.repo_root / path).resolve()

        try:
            if not path.is_file():
                raise FileNotFoundError(f"Configured TorchScript artifact '{path.name}' was not found.")

            sha_to_check = expected_sha256 if self.settings.verify_sha256 else None
            actual_sha = utils.verify_file_sha256(str(path), sha_to_check)
            sha_verified = bool(sha_to_check)

            scripted = torch.jit.load(str(path), map_location=device)
            scripted.eval()

            self._run_smoke_test(scripted, pp_cfg.image_size, num_classes, device)
            labels, labels_verified = self._resolve_custom_torchscript_labels(
                expected_sha256=expected_sha256,
                actual_sha256=actual_sha,
                num_classes=num_classes,
            )
            notes = (
                "Verified TorchScript archive loaded with torch.jit.load."
                if labels_verified
                else "TorchScript archive loaded; class label mapping is not verified, so only predicted_index is exposed."
            )

            spec = VerifiedModelSpec(
                model_id=model_id,
                display_name=display_name,
                architecture=architecture,
                task="binary_classification" if num_classes == 2 else "multiclass_classification",
                backend="torchscript",
                version="1.0.0",
                num_classes=num_classes,
                labels=labels,
                label_mapping_verified=labels_verified,
                preprocess_cfg=pp_cfg,
                preprocess_description=pp_desc,
                source_reference=path.name,
                expected_sha256=expected_sha256.lower() if expected_sha256 else None,
                actual_sha256=actual_sha,
                sha256_verified=sha_verified,
                notes=notes,
            )
            self.register_verified_instance(
                RegisteredModel(spec=spec, module=scripted, device=device),
                set_default=set_default,
            )
            LOGGER.info(
                "Registered verified TorchScript model '%s' (arch=%s, sha256=%s, labels_verified=%s)",
                model_id,
                architecture,
                actual_sha[:12],
                labels_verified,
            )
        except Exception as exc:
            safe_reason = f"{type(exc).__name__}: failed to load or verify TorchScript model."
            self._init_errors[model_id] = safe_reason
            LOGGER.error("Failed initializing TorchScript model '%s': %s", model_id, exc)

    def _try_register_repo_state_dict(
        self,
        *,
        utils: Any,
        device: torch.device,
        pp_cfg: Any,
        pp_desc: str,
        set_default: bool,
    ) -> None:
        model_id = "mobilenet_v3_large_vit8788"
        ckpt_path = (self.settings.repo_root / VERIFIED_STATE_DICT_REL_PATH).resolve()
        try:
            if not ckpt_path.is_file():
                raise FileNotFoundError(f"Repository checkpoint '{ckpt_path.name}' not found.")

            sha_to_check = VERIFIED_STATE_DICT_SHA256 if self.settings.verify_sha256 else None
            actual_sha = utils.verify_file_sha256(str(ckpt_path), sha_to_check)
            raw_obj = utils.safe_load_checkpoint(str(ckpt_path), device=device, expected_sha256=None)
            state_dict = utils.extract_state_dict(raw_obj)

            model = build_architecture_model("mobilenet_v3_large_256", num_classes=2)
            model.load_state_dict(state_dict, strict=True)
            model.to(device)
            model.eval()

            self._run_smoke_test(model, pp_cfg.image_size, 2, device)

            spec = VerifiedModelSpec(
                model_id=model_id,
                display_name="MobileNetV3-Large (Binary Skin Lesion Classifier)",
                architecture="mobilenet_v3_large_256",
                task="binary_classification",
                backend="pytorch_state_dict",
                version="1.0.0",
                num_classes=2,
                labels=["benign", "malignant"],
                label_mapping_verified=True,
                preprocess_cfg=pp_cfg,
                preprocess_description=pp_desc,
                source_reference=Path(VERIFIED_STATE_DICT_REL_PATH).name,
                expected_sha256=VERIFIED_STATE_DICT_SHA256,
                actual_sha256=actual_sha,
                sha256_verified=bool(sha_to_check),
                notes=(
                    "Verified 312-key torchvision.models.mobilenet_v3_large state_dict (960->256->2 head) "
                    "from VIT/vit-87.88%/vit.ipynb; misfiled as vit in directory name."
                ),
            )
            self.register_verified_instance(
                RegisteredModel(spec=spec, module=model, device=device),
                set_default=set_default,
            )
            LOGGER.info(
                "Registered verified repository model '%s' (arch=%s, sha256=%s)",
                model_id,
                spec.architecture,
                actual_sha[:12],
            )
        except Exception as exc:
            safe_reason = f"{type(exc).__name__}: failed to load or verify repository checkpoint."
            self._init_errors[model_id] = safe_reason
            LOGGER.error("Failed initializing repository model '%s': %s", model_id, exc)
