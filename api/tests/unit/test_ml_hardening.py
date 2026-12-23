"""Regression tests for ML-01 (thread-safe image validation) and ML-02 (bounded graceful shutdown)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import io
import threading
import time
import warnings

from PIL import Image
import pytest
import torch
import torch.nn as nn

from api.app.core.exceptions import (
    ImageDimensionsExceededError,
    ModelUnavailableError,
)
from api.app.services.image_service import ImageValidationService
from api.app.services.inference_service import InferenceService
from api.tests.conftest import (
    build_unit_settings,
    make_image_bytes,
    register_mock_model,
)


class _SignalingSlowNet(nn.Module):
    def __init__(self, started: threading.Event, release: threading.Event) -> None:
        super().__init__()
        self.started = started
        self.release = release
        self.completed = False

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        self.started.set()
        self.release.wait(timeout=5.0)
        self.completed = True
        return torch.tensor([[1.5, 0.2]], dtype=x.dtype, device=x.device)


def test_concurrent_image_validation_preserves_per_service_pixel_limits_and_globals() -> None:
    """ML-01/BUG-06: concurrent decodes with different max_image_pixels must not race or leak global state."""
    original_limit = Image.MAX_IMAGE_PIXELS
    original_filters = list(warnings.filters)

    strict_svc = ImageValidationService(build_unit_settings(max_image_pixels=1_000, max_image_dimension=200))
    permissive_svc = ImageValidationService(build_unit_settings(max_image_pixels=50_000, max_image_dimension=300))

    # 100x100 = 10,000 pixels: must fail strict_svc (1,000) and pass permissive_svc (50,000)
    payload = make_image_bytes("PNG", size=(100, 100))
    barrier = threading.Barrier(8)

    def _run(idx: int) -> str:
        barrier.wait(timeout=5.0)
        if idx % 2 == 0:
            for _ in range(10):
                with pytest.raises(ImageDimensionsExceededError):
                    strict_svc.validate_and_decode(filename="large.png", raw_bytes=payload)
            return "strict_ok"
        for _ in range(10):
            validated = permissive_svc.validate_and_decode(filename="large.png", raw_bytes=payload)
            assert validated.width == 100 and validated.height == 100
        return "permissive_ok"

    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(_run, range(8)))

    assert outcomes.count("strict_ok") == 4
    assert outcomes.count("permissive_ok") == 4
    assert Image.MAX_IMAGE_PIXELS == original_limit
    assert warnings.filters == original_filters


def test_magic_byte_fallback_enforces_pixel_limit_under_global_guard() -> None:
    """ML-01: non-allowed format fallback probe also executes under MAX_IMAGE_PIXELS and warning guard."""
    original_limit = Image.MAX_IMAGE_PIXELS
    # BMP fails magic-byte check (hits fallback Image.open branch) and exceeds pixel limit
    bmp_bytes = make_image_bytes("BMP", size=(80, 80))  # 6,400 pixels
    svc = ImageValidationService(build_unit_settings(max_image_pixels=1_000))

    with pytest.raises(ImageDimensionsExceededError):
        svc.validate_and_decode(filename="huge.png", raw_bytes=bmp_bytes)

    assert Image.MAX_IMAGE_PIXELS == original_limit


def test_shutdown_waits_for_in_flight_inference_before_clearing_registry() -> None:
    """ML-02: shutdown() drains active forward pass before clearing registry and blocks new calls."""
    started = threading.Event()
    release = threading.Event()
    net = _SignalingSlowNet(started, release)

    service = InferenceService(build_unit_settings(inference_timeout_seconds=5.0))
    register_mock_model(service.registry, model_id="slow_mock", module=net)
    service._initialized = True
    img = Image.open(io.BytesIO(make_image_bytes("PNG", (32, 32)))).convert("RGB")

    pred_holder: dict[str, object] = {}
    pred_errors: list[BaseException] = []

    def _call_predict() -> None:
        try:
            pred_holder["resp"] = service.predict(image=img, request_id="drain-1")
        except BaseException as exc:  # pragma: no cover
            pred_errors.append(exc)

    req_thread = threading.Thread(target=_call_predict)
    req_thread.start()
    assert started.wait(timeout=5.0), "inference did not enter forward pass"

    shutdown_done = threading.Event()

    def _call_shutdown() -> None:
        service.shutdown(grace_seconds=2.0)
        shutdown_done.set()

    shut_thread = threading.Thread(target=_call_shutdown)
    shut_thread.start()

    # Shutdown must immediately mark service unavailable while still waiting on active forward pass
    deadline = time.monotonic() + 2.0
    while service.is_ready and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not service.is_ready
    assert not shutdown_done.is_set()
    assert len(service.registry.list_verified()) == 1

    with pytest.raises(ModelUnavailableError):
        service.predict(image=img, request_id="after-shutdown-start")

    release.set()
    req_thread.join(timeout=5.0)
    shut_thread.join(timeout=5.0)

    assert not pred_errors
    assert net.completed is True
    assert "resp" in pred_holder
    assert shutdown_done.is_set()
    assert service.registry.list_verified() == []


def test_shutdown_grace_timeout_is_bounded_for_stuck_inference() -> None:
    """ML-02: shutdown() returns promptly once grace_seconds expires even if a forward thread is stuck."""
    started = threading.Event()
    release = threading.Event()
    net = _SignalingSlowNet(started, release)

    service = InferenceService(build_unit_settings(inference_timeout_seconds=5.0))
    register_mock_model(service.registry, model_id="stuck_mock", module=net)
    service._initialized = True
    img = Image.open(io.BytesIO(make_image_bytes("PNG", (32, 32)))).convert("RGB")

    t = threading.Thread(
        target=lambda: service.predict(image=img, request_id="stuck-1"),
        daemon=True,
    )
    t.start()
    assert started.wait(timeout=5.0)

    t0 = time.monotonic()
    service.shutdown(grace_seconds=0.15)
    elapsed = time.monotonic() - t0

    assert elapsed < 1.5
    assert not service.is_ready
    assert service.registry.list_verified() == []
    release.set()
    t.join(timeout=2.0)
