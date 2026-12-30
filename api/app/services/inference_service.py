"""Explicit-lifecycle PyTorch inference service reusing verified preprocessing."""

from __future__ import annotations

from concurrent.futures import (
    Future,
    ThreadPoolExecutor,
    TimeoutError as FuturesTimeoutError,
    wait as futures_wait,
)
from datetime import datetime, timezone
import threading
import time
from typing import Dict, Optional, Set, Tuple

from PIL import Image
import torch

from api.app.core.config import RESEARCH_DISCLAIMER, Settings
from api.app.core.exceptions import InferenceExecutionError, ModelUnavailableError
from api.app.core.logging import get_logger
from api.app.schemas.prediction import PredictionResponse
from api.app.services.legacy_bridge import load_inference_utils
from api.app.services.model_bootstrap import ensure_model_checkpoint_available
from api.app.services.model_registry import ModelRegistry, RegisteredModel


LOGGER = get_logger("inference_service")


class InferenceService:
    """Manages model initialization lifecycle and deterministic PyTorch inference."""

    def __init__(self, settings: Settings, registry: Optional[ModelRegistry] = None) -> None:
        self.settings = settings
        self.registry = registry or ModelRegistry(settings)
        self._executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="core-ai-infer")
        self._state_lock = threading.Lock()
        self._in_flight: Set[Future[Tuple[int, float, Optional[Dict[str, float]]]]] = set()
        self._shutting_down = False
        self._initialized = False
        self._device_name = settings.torch_device

    def _discard_future(
        self,
        future: Future[Tuple[int, float, Optional[Dict[str, float]]]],
    ) -> None:
        with self._state_lock:
            self._in_flight.discard(future)

    def initialize(self) -> None:
        """Load and verify configured models explicitly on application startup."""
        try:
            device = self.registry.resolve_device()
            self._device_name = str(device)
        except Exception as exc:
            LOGGER.error("Device initialization failed: %s", exc)
            self._device_name = "unavailable"
            self._initialized = True
            return

        try:
            ensure_model_checkpoint_available(self.settings)
            self.registry.load_and_verify_configured_models()
        except Exception as exc:
            LOGGER.error("Model registry initialization failed: %s", exc)
        self._initialized = True

    def shutdown(self, grace_seconds: Optional[float] = None) -> None:
        """Drain in-flight inference futures up to a bounded grace window before clearing state."""
        wait_budget = max(
            0.0,
            float(
                grace_seconds
                if grace_seconds is not None
                else min(float(self.settings.inference_timeout_seconds), 10.0)
            ),
        )
        with self._state_lock:
            self._shutting_down = True
            self._initialized = False
            pending = list(self._in_flight)

        not_done: Set[Future[Tuple[int, float, Optional[Dict[str, float]]]]] = set()
        if pending:
            _, not_done = futures_wait(pending, timeout=wait_budget)
            if not_done:
                for fut in not_done:
                    fut.cancel()
                LOGGER.warning(
                    "Timed out waiting %.2fs for %d in-flight inference future(s) during shutdown.",
                    wait_budget,
                    len(not_done),
                )

        self._executor.shutdown(wait=not bool(not_done), cancel_futures=True)
        self.registry.clear()

    @property
    def is_ready(self) -> bool:
        return self._initialized and not self._shutting_down and len(self.registry.list_verified()) > 0

    @property
    def device_name(self) -> str:
        return self._device_name

    def predict(
        self,
        *,
        image: Image.Image,
        request_id: str,
        model_id: Optional[str] = None,
    ) -> PredictionResponse:
        """Preprocess PIL image, execute verified model, validate outputs, and build response."""
        utils = load_inference_utils(self.settings.deploy_dir)

        t0 = time.perf_counter()
        with self._state_lock:
            if self._shutting_down:
                raise ModelUnavailableError("Inference service is shutting down.")
            registered: RegisteredModel = self.registry.get_verified(model_id)
            spec = registered.spec

            def _run_forward() -> Tuple[int, float, Optional[Dict[str, float]]]:
                input_tensor = utils.preprocess_pil_image(image, spec.preprocess_cfg).to(registered.device)
                with torch.no_grad():
                    raw_output = registered.module(input_tensor)

                if not isinstance(raw_output, torch.Tensor):
                    raise ValueError("Model returned unsupported non-tensor output.")

                if raw_output.ndim == 2 and raw_output.size(0) == 1:
                    logits = raw_output[0]
                elif raw_output.ndim == 1:
                    logits = raw_output
                else:
                    raise ValueError(f"Unsupported output tensor shape {tuple(raw_output.shape)}.")

                if logits.numel() != spec.num_classes:
                    raise ValueError(
                        f"Output class dimension ({logits.numel()}) does not match expected ({spec.num_classes})."
                    )
                if not bool(torch.isfinite(logits).all()):
                    raise ValueError("Model output contains non-finite values.")

                probs = torch.softmax(logits, dim=0)
                score_tensor, idx_tensor = torch.max(probs, dim=0)
                pred_idx = int(idx_tensor.item())
                confidence = float(score_tensor.item())

                if not (0 <= pred_idx < spec.num_classes):
                    raise ValueError("Predicted class index out of valid range.")
                if not (0.0 <= confidence <= 1.0):
                    raise ValueError("Computed confidence outside valid [0, 1] probability range.")

                prob_map: Optional[Dict[str, float]] = None
                if spec.label_mapping_verified and spec.labels and len(spec.labels) == spec.num_classes:
                    prob_map = {
                        spec.labels[i]: round(float(probs[i].item()), 6)
                        for i in range(spec.num_classes)
                    }

                return pred_idx, round(confidence, 6), prob_map

            try:
                future = self._executor.submit(_run_forward)
            except RuntimeError as exc:
                raise ModelUnavailableError("Inference service is shutting down.") from exc
            self._in_flight.add(future)
        future.add_done_callback(self._discard_future)
        try:
            pred_idx, confidence, prob_map = future.result(timeout=self.settings.inference_timeout_seconds)
        except FuturesTimeoutError as exc:
            future.cancel()
            LOGGER.error("Inference timeout for model '%s' (request_id=%s)", spec.model_id, request_id)
            raise InferenceExecutionError("Inference request timed out.") from exc
        except Exception as exc:
            LOGGER.error("Inference failed for model '%s' (request_id=%s): %s", spec.model_id, request_id, exc)
            raise InferenceExecutionError("Model inference failed while processing the image.") from exc

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        predicted_label: Optional[str] = None
        if spec.label_mapping_verified and spec.labels and 0 <= pred_idx < len(spec.labels):
            predicted_label = spec.labels[pred_idx]

        return PredictionResponse(
            request_id=request_id,
            model_id=spec.model_id,
            architecture=spec.architecture,
            predicted_index=pred_idx,
            predicted_label=predicted_label,
            label_mapping_verified=spec.label_mapping_verified,
            confidence=confidence,
            probabilities=prob_map,
            inference_time_ms=elapsed_ms,
            timestamp=datetime.now(timezone.utc),
            disclaimer=RESEARCH_DISCLAIMER,
        )
