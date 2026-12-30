"""Isolated unit tests for the skin_cancer_ai Python SDK using httpx.MockTransport."""

from __future__ import annotations

import io
import json
import logging
import math
from pathlib import Path
from typing import Callable, List
from unittest.mock import patch

import httpx
import pytest

from skin_cancer_ai import (
    APIConnectionError,
    APITimeoutError,
    AuthenticationError,
    ENV_API_KEY,
    ENV_BASE_URL,
    HealthResponse,
    ModelListResponse,
    ModelMetadata,
    NotFoundError,
    PredictionResponse,
    RateLimitError,
    ReadinessResponse,
    ServerError,
    SkinCancerAIClient,
    ValidationError,
)


def _dummy_api_key() -> str:
    # Constructed dynamically to avoid static literal secret-scanner false positives.
    return "sk_" + "live_test00000000.syntheticmocktokenvalue123"


def _health_payload() -> dict:
    return {
        "status": "ok",
        "service": "Skin Cancer Classification AI Platform API",
        "version": "1.2.0",
        "environment": "staging",
        "timestamp": "2026-12-17T10:00:00Z",
    }


def _ready_payload(*, ready: bool = True) -> dict:
    return {
        "ready": ready,
        "status": "ready" if ready else "not_ready",
        "database": "connected" if ready else "error",
        "verified_models_count": 1 if ready else 0,
        "available_model_ids": ["mobilenet_v3_large_vit8788"] if ready else [],
        "device": "cpu",
        "timestamp": "2026-12-17T10:00:00Z",
        "detail": None if ready else "Database connection check failed.",
    }


def _model_metadata_payload() -> dict:
    return {
        "model_id": "mobilenet_v3_large_vit8788",
        "display_name": "MobileNetV3-Large (Binary Skin Lesion Classifier)",
        "architecture": "mobilenet_v3_large_256",
        "task": "binary_classification",
        "num_classes": 2,
        "labels": ["benign", "malignant"],
        "supported_image_formats": ["PNG", "JPG", "JPEG", "WEBP"],
        "input_dimensions": {"width": 224, "height": 224, "channels": 3},
        "preprocessing": {
            "mode": "resize_crop",
            "resize_size": 256,
            "image_size": 224,
            "normalize_mode": "imagenet",
            "mean": [0.485, 0.456, 0.406],
            "std": [0.229, 0.224, 0.225],
            "description": (
                "RGB conversion, shorter-edge resize 256, center crop 224x224."
            ),
        },
        "artifact_verification_status": "verified",
        "availability_status": "available",
        "is_default": True,
        "provenance": {
            "source_reference": "final_vit_pytorch.pt",
            "backend": "pytorch_state_dict",
            "version": "1.0.0",
            "sha256_checksum": (
                "5768d0cc2816a752db522cbae0216f22b48907f0c521004efc3c274a023b0589"
            ),
            "sha256_verified": True,
            "label_mapping_verified": True,
            "notes": "Verified 312-key MobileNetV3Large state_dict.",
        },
        "disclaimer": "Strictly for academic research only.",
    }


def _prediction_payload() -> dict:
    return {
        "request_id": "req-predict-001",
        "model_id": "mobilenet_v3_large_vit8788",
        "architecture": "mobilenet_v3_large_256",
        "predicted_index": 0,
        "predicted_label": "benign",
        "label_mapping_verified": True,
        "confidence": 0.912345,
        "probabilities": {"benign": 0.912345, "malignant": 0.087655},
        "inference_time_ms": 18.42,
        "timestamp": "2026-12-17T10:00:01Z",
        "disclaimer": "Strictly for academic research only.",
    }


def _parse_multipart_part(
    request: httpx.Request, field_name: str
) -> tuple[str | None, bytes]:
    """Decode multipart/form-data body deterministically for assertion checks."""
    content_type = request.headers.get("content-type", "")
    assert "multipart/form-data" in content_type
    boundary = content_type.split("boundary=")[-1].strip().strip('"').encode("ascii")
    chunks = request.content.split(b"--" + boundary)
    for chunk in chunks:
        if f'name="{field_name}"'.encode("ascii") in chunk and b"\r\n\r\n" in chunk:
            hdr_blob, body_blob = chunk.split(b"\r\n\r\n", 1)
            body_bytes = body_blob.rstrip(b"\r\n-")
            hdr_text = hdr_blob.decode("utf-8", errors="replace")
            filename = None
            if 'filename="' in hdr_text:
                filename = hdr_text.split('filename="', 1)[1].split('"', 1)[0]
            return filename, body_bytes
    raise AssertionError(f"Multipart field {field_name!r} not found in request body.")


def test_client_initialization_and_custom_base_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(ENV_BASE_URL, raising=False)
    monkeypatch.delenv(ENV_API_KEY, raising=False)

    with pytest.raises(ValidationError):
        SkinCancerAIClient()

    with pytest.raises(ValidationError):
        SkinCancerAIClient(base_url="ftp://invalid.example.com")

    with pytest.raises(ValidationError):
        SkinCancerAIClient(base_url="https://user:pass@api.example.com")

    with pytest.raises(ValidationError):
        SkinCancerAIClient(base_url="https://api.example.com", max_retries=-1)

    dummy_key = _dummy_api_key()
    monkeypatch.setenv(ENV_BASE_URL, "https://staging-api.example.org///")
    monkeypatch.setenv(ENV_API_KEY, dummy_key)

    with SkinCancerAIClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200))
    ) as client:
        assert client.base_url == "https://staging-api.example.org"
        assert dummy_key not in repr(client)
        assert "[REDACTED]" in repr(client)


def test_api_key_header_behavior_only_on_predict() -> None:
    seen_headers: List[tuple[str, str, str | None]] = []
    dummy_key = _dummy_api_key()

    def handler(request: httpx.Request) -> httpx.Response:
        seen_headers.append(
            (request.method, request.url.path, request.headers.get("authorization"))
        )
        if request.url.path == "/health":
            return httpx.Response(200, json=_health_payload())
        if request.url.path == "/ready":
            return httpx.Response(200, json=_ready_payload())
        if request.url.path == "/api/v1/models":
            return httpx.Response(
                200,
                json={
                    "default_model_id": "mobilenet_v3_large_vit8788",
                    "count": 1,
                    "models": [_model_metadata_payload()],
                },
            )
        if request.url.path == "/api/v1/predict":
            return httpx.Response(200, json=_prediction_payload())
        return httpx.Response(404)

    with SkinCancerAIClient(
        base_url="https://api.example.org",
        api_key=dummy_key,
        transport=httpx.MockTransport(handler),
    ) as client:
        client.health()
        client.ready()
        client.list_models()
        client.predict(b"\x89PNG\r\n\x1a\nfake-bytes")

    assert seen_headers == [
        ("GET", "/health", None),
        ("GET", "/ready", None),
        ("GET", "/api/v1/models", None),
        ("POST", "/api/v1/predict", f"Bearer {dummy_key}"),
    ]

    with SkinCancerAIClient(
        base_url="https://api.example.org",
        transport=httpx.MockTransport(lambda r: httpx.Response(200)),
    ) as no_auth_client:
        with pytest.raises(AuthenticationError, match="API key"):
            no_auth_client.predict(b"\x89PNG\r\n\x1a\nfake-bytes")


def test_health_and_readiness_endpoints_including_503_not_ready() -> None:
    calls = {"ready": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200, json=_health_payload())
        if request.url.path == "/ready":
            calls["ready"] += 1
            if calls["ready"] == 1:
                return httpx.Response(200, json=_ready_payload(ready=True))
            return httpx.Response(503, json=_ready_payload(ready=False))
        return httpx.Response(404)

    with SkinCancerAIClient(
        base_url="https://api.example.org",
        transport=httpx.MockTransport(handler),
    ) as client:
        health = client.health()
        assert isinstance(health, HealthResponse)
        assert health.status == "ok"
        assert health.environment == "staging"

        ok_ready = client.ready()
        assert isinstance(ok_ready, ReadinessResponse)
        assert ok_ready.ready is True
        assert ok_ready.available_model_ids == ["mobilenet_v3_large_vit8788"]

        not_ready = client.ready()
        assert not_ready.ready is False
        assert not_ready.status == "not_ready"
        assert not_ready.database == "error"
        # Structured 503 readiness payload must not trigger pointless GET retries.
        assert calls["ready"] == 2


def test_list_and_get_model_metadata() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/models":
            return httpx.Response(
                200,
                json={
                    "default_model_id": "mobilenet_v3_large_vit8788",
                    "count": 1,
                    "models": [_model_metadata_payload()],
                },
            )
        if request.url.path == "/api/v1/models/mobilenet_v3_large_vit8788":
            return httpx.Response(200, json=_model_metadata_payload())
        return httpx.Response(
            404,
            json={
                "error_code": "unknown_model",
                "message": "Model 'missing' is not registered.",
                "request_id": "r-404",
            },
        )

    with SkinCancerAIClient(
        base_url="https://api.example.org",
        transport=httpx.MockTransport(handler),
    ) as client:
        listed = client.list_models()
        assert isinstance(listed, ModelListResponse)
        assert listed.count == 1
        assert listed.default_model_id == "mobilenet_v3_large_vit8788"

        meta = client.get_model("mobilenet_v3_large_vit8788")
        assert isinstance(meta, ModelMetadata)
        assert meta.architecture == "mobilenet_v3_large_256"
        assert meta.labels == ["benign", "malignant"]
        assert meta.provenance.sha256_verified is True

        with pytest.raises(ValidationError):
            client.get_model("   ")
        with pytest.raises(ValidationError):
            client.get_model("bad/id")
        with pytest.raises(NotFoundError) as exc_info:
            client.get_model("missing")
        assert exc_info.value.status_code == 404
        assert exc_info.value.error_code == "unknown_model"
        assert exc_info.value.request_id == "r-404"


def test_multipart_prediction_upload_variants_and_file_cleanup(tmp_path: Path) -> None:
    sample_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR-mock-png"
    img_file = tmp_path / "sample_lesion.png"
    img_file.write_bytes(sample_bytes)

    captured_requests: List[tuple[str | None, bytes, bytes | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/predict"
        filename, image_bytes = _parse_multipart_part(request, "image")
        model_id_bytes: bytes | None = None
        if b'name="model_id"' in request.content:
            _, model_id_bytes = _parse_multipart_part(request, "model_id")
        captured_requests.append((filename, image_bytes, model_id_bytes))
        return httpx.Response(200, json=_prediction_payload())

    opened_streams: List[io.BufferedReader] = []
    real_open: Callable[..., io.BufferedReader] = Path.open  # type: ignore[assignment]

    def spy_open(self: Path, *args, **kwargs):
        handle = real_open(self, *args, **kwargs)
        opened_streams.append(handle)
        return handle

    dummy_key = _dummy_api_key()
    with SkinCancerAIClient(
        base_url="https://api.example.org",
        api_key=dummy_key,
        transport=httpx.MockTransport(handler),
    ) as client:
        with patch.object(Path, "open", spy_open):
            res_path = client.predict(img_file)
        assert len(opened_streams) == 1
        assert opened_streams[0].closed is True
        assert isinstance(res_path, PredictionResponse)
        assert res_path.predicted_label == "benign"
        assert res_path.probabilities == {"benign": 0.912345, "malignant": 0.087655}

        res_bytes = client.predict(
            sample_bytes, model_id="mobilenet_v3_large_vit8788", filename="custom.webp"
        )
        assert res_bytes.model_id == "mobilenet_v3_large_vit8788"

        caller_stream = io.BytesIO(sample_bytes)
        res_io = client.predict(caller_stream, filename="stream_lesion.jpg")
        assert res_io.request_id == "req-predict-001"
        assert caller_stream.closed is False
        caller_stream.close()

    assert captured_requests == [
        ("sample_lesion.png", sample_bytes, None),
        ("custom.webp", sample_bytes, b"mobilenet_v3_large_vit8788"),
        ("stream_lesion.jpg", sample_bytes, None),
    ]


@pytest.mark.parametrize(
    ("status_code", "error_code", "expected_exc"),
    [
        (401, "authentication_failed", AuthenticationError),
        (403, "forbidden", AuthenticationError),
        (400, "invalid_image", ValidationError),
        (413, "upload_too_large", ValidationError),
        (415, "unsupported_format", ValidationError),
        (422, "image_dimensions_exceeded", ValidationError),
        (404, "unknown_model", NotFoundError),
        (500, "inference_failure", ServerError),
        (503, "model_unavailable", ServerError),
    ],
)
def test_http_error_mapping_preserves_metadata(
    status_code: int,
    error_code: str,
    expected_exc: type[Exception],
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code,
            headers={"x-request-id": "hdr-req-99"},
            json={
                "error_code": error_code,
                "message": "Controlled failure summary.",
                "request_id": "body-req-99",
                "detail": "Safe detail info.",
            },
        )

    with SkinCancerAIClient(
        base_url="https://api.example.org",
        api_key=_dummy_api_key(),
        max_retries=0,
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(expected_exc) as exc_info:  # type: ignore[arg-type]
            client.predict(b"\x89PNG\r\n\x1a\nfake")

    err = exc_info.value
    assert err.status_code == status_code  # type: ignore[attr-defined]
    assert err.error_code == error_code  # type: ignore[attr-defined]
    assert err.request_id == "body-req-99"  # type: ignore[attr-defined]
    assert err.detail == "Safe detail info."  # type: ignore[attr-defined]


def test_local_prediction_validation_rejects_empty_and_missing_inputs(
    tmp_path: Path,
) -> None:
    empty_file = tmp_path / "empty.png"
    empty_file.write_bytes(b"")

    with SkinCancerAIClient(
        base_url="https://api.example.org",
        api_key=_dummy_api_key(),
        transport=httpx.MockTransport(lambda r: httpx.Response(200)),
    ) as client:
        with pytest.raises(ValidationError):
            client.predict(tmp_path / "missing.png")
        with pytest.raises(ValidationError):
            client.predict(empty_file)
        with pytest.raises(ValidationError):
            client.predict(b"")
        with pytest.raises(ValidationError):
            client.predict(b"\x89PNG\r\n\x1a\n", model_id="   ")


def test_get_rate_limit_retries_respects_retry_after_and_bounds() -> None:
    attempts = {"count": 0}
    sleeps: List[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] <= 2:
            return httpx.Response(
                429,
                headers={"Retry-After": "4"},
                json={
                    "error_code": "rate_limit_exceeded",
                    "message": "Slow down",
                    "request_id": "req-rl",
                },
            )
        return httpx.Response(200, json=_health_payload())

    with SkinCancerAIClient(
        base_url="https://api.example.org",
        max_retries=2,
        max_retry_delay_seconds=10.0,
        sleep_fn=sleeps.append,
        transport=httpx.MockTransport(handler),
    ) as client:
        res = client.health()

    assert res.status == "ok"
    assert attempts["count"] == 3
    assert sleeps == [4.0, 4.0]

    # When retries exhaust on persistent 429, raise RateLimitError with retry_after.
    exhausted_sleeps: List[float] = []
    exhausted_calls = {"count": 0}

    def always_429(request: httpx.Request) -> httpx.Response:
        exhausted_calls["count"] += 1
        return httpx.Response(
            429,
            headers={"Retry-After": "12"},
            json={
                "error_code": "rate_limit_exceeded",
                "message": "Rate limited",
                "request_id": "req-429",
            },
        )

    with SkinCancerAIClient(
        base_url="https://api.example.org",
        max_retries=2,
        max_retry_delay_seconds=5.0,
        sleep_fn=exhausted_sleeps.append,
        transport=httpx.MockTransport(always_429),
    ) as client:
        with pytest.raises(RateLimitError) as exc_info:
            client.list_models()

    assert exhausted_calls["count"] == 3
    assert exhausted_sleeps == [5.0, 5.0]  # Clamped to max_retry_delay_seconds
    assert exc_info.value.retry_after == 12
    assert exc_info.value.status_code == 429


def test_predict_never_retries_on_429_5xx_timeout_or_connection_error() -> None:
    for exc_or_resp in (
        httpx.Response(
            429,
            headers={"Retry-After": "7"},
            json={"error_code": "rate_limit_exceeded", "message": "429"},
        ),
        httpx.Response(503, json={"error_code": "model_unavailable", "message": "503"}),
        httpx.ConnectError("connection refused"),
        httpx.ReadTimeout("read timed out"),
    ):
        calls = {"count": 0}
        sleeps: List[float] = []

        def handler(
            request: httpx.Request, item=exc_or_resp, counter=calls
        ) -> httpx.Response:
            counter["count"] += 1
            if isinstance(item, Exception):
                raise item
            return item

        with SkinCancerAIClient(
            base_url="https://api.example.org",
            api_key=_dummy_api_key(),
            max_retries=3,
            sleep_fn=sleeps.append,
            transport=httpx.MockTransport(handler),
        ) as client:
            with pytest.raises(
                (RateLimitError, ServerError, APIConnectionError, APITimeoutError)
            ):
                client.predict(b"\x89PNG\r\n\x1a\nfake")

        assert calls["count"] == 1
        assert sleeps == []


def test_get_connection_failure_timeout_and_retry_limits() -> None:
    conn_calls = {"count": 0}
    conn_sleeps: List[float] = []

    def conn_fail(request: httpx.Request) -> httpx.Response:
        conn_calls["count"] += 1
        raise httpx.ConnectError("DNS lookup failed")

    with SkinCancerAIClient(
        base_url="https://api.example.org",
        max_retries=2,
        retry_backoff_seconds=0.5,
        sleep_fn=conn_sleeps.append,
        transport=httpx.MockTransport(conn_fail),
    ) as client:
        with pytest.raises(APIConnectionError):
            client.health()

    assert conn_calls["count"] == 3
    assert conn_sleeps == [0.5, 1.0]

    timeout_calls = {"count": 0}

    def timeout_fail(request: httpx.Request) -> httpx.Response:
        timeout_calls["count"] += 1
        raise httpx.ReadTimeout("Timed out")

    with SkinCancerAIClient(
        base_url="https://api.example.org",
        timeout=httpx.Timeout(timeout=12.0, connect=3.0),
        max_retries=1,
        sleep_fn=lambda _: None,
        transport=httpx.MockTransport(timeout_fail),
    ) as client:
        assert client._client.timeout.read == 12.0
        assert client._client.timeout.connect == 3.0
        with pytest.raises(APITimeoutError):
            client.list_models()

    assert timeout_calls["count"] == 2


def test_context_manager_and_explicit_cleanup() -> None:
    client = SkinCancerAIClient(
        base_url="https://api.example.org",
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, json=_health_payload())
        ),
    )
    with client as ctx:
        assert ctx is client
        assert client.is_closed is False
        assert client.health().status == "ok"

    assert client.is_closed is True
    with pytest.raises(RuntimeError, match="closed"):
        client.health()

    # Caller-managed httpx.Client stays open after SkinCancerAIClient closes.
    external = httpx.Client(
        base_url="https://api.example.org",
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, json=_health_payload())
        ),
    )
    try:
        managed = SkinCancerAIClient(
            base_url="https://api.example.org", http_client=external
        )
        managed.close()
        assert managed.is_closed is True
        assert external.is_closed is False
    finally:
        external.close()


def test_secret_redaction_in_errors_repr_and_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    dummy_key = _dummy_api_key()
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if request.url.path == "/health":
            return httpx.Response(
                503,
                json={"error_code": "service_unavailable", "message": "Temporary 503"},
            )
        return httpx.Response(
            401,
            json={
                "error_code": "authentication_failed",
                "message": f"Rejected credential Bearer {dummy_key} for user",
                "request_id": "req-sec-1",
                "detail": f"Token {dummy_key} invalid",
            },
        )

    caplog.set_level(logging.DEBUG, logger="skin_cancer_ai")
    with SkinCancerAIClient(
        base_url="https://api.example.org",
        api_key=dummy_key,
        max_retries=1,
        sleep_fn=lambda _: None,
        transport=httpx.MockTransport(handler),
    ) as client:
        assert dummy_key not in repr(client)
        with pytest.raises(ServerError):
            client.health()
        with pytest.raises(AuthenticationError) as exc_info:
            client.predict(b"\x89PNG\r\n\x1a\nfake")

    err = exc_info.value
    assert dummy_key not in err.message
    assert dummy_key not in (err.detail or "")
    assert dummy_key not in str(err)
    assert dummy_key not in repr(err)
    assert "[REDACTED]" in err.message
    for rec in caplog.records:
        assert dummy_key not in rec.getMessage()


@pytest.mark.parametrize(
    ("raw_id", "expected_segment"),
    [
        ("mobilenet_v3_large_vit8788", "mobilenet_v3_large_vit8788"),
        ("  mobilenet_v3_large_vit8788  ", "mobilenet_v3_large_vit8788"),
        ("my model", "my%20model"),
        ("modèle", "mod%C3%A8le"),
        ("a%20b", "a%2520b"),
        ("m:1+2@v1", "m%3A1%2B2%40v1"),
    ],
)
def test_get_model_encodes_single_rfc3986_path_segment(
    raw_id: str, expected_segment: str
) -> None:
    seen_raw_paths: List[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_raw_paths.append(request.url.raw_path.decode("ascii"))
        return httpx.Response(200, json=_model_metadata_payload())

    with SkinCancerAIClient(
        base_url="https://api.example.org",
        transport=httpx.MockTransport(handler),
    ) as client:
        client.get_model(raw_id)

    assert seen_raw_paths == [f"/api/v1/models/{expected_segment}"]


@pytest.mark.parametrize(
    "invalid_id",
    ["", "   ", ".", "..", "a/b", "a\\b", "a?b", "a#b", "bad\nmodel"],
)
def test_get_model_rejects_invalid_model_ids(invalid_id: str) -> None:
    calls = {"count": 0}

    def handler(_: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(200, json=_model_metadata_payload())

    with SkinCancerAIClient(
        base_url="https://api.example.org",
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ValidationError):
            client.get_model(invalid_id)

    assert calls["count"] == 0


def test_runtime_response_validation_rejects_malformed_and_preserves_extra() -> None:
    def _call_health(payload: dict) -> HealthResponse:
        with SkinCancerAIClient(
            base_url="https://api.example.org",
            transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload)),
        ) as c:
            return c.health()

    def _call_model(payload: dict) -> ModelMetadata:
        with SkinCancerAIClient(
            base_url="https://api.example.org",
            transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload)),
        ) as c:
            return c.get_model("mobilenet_v3_large_vit8788")

    def _call_predict(payload: dict) -> PredictionResponse:
        with SkinCancerAIClient(
            base_url="https://api.example.org",
            api_key=_dummy_api_key(),
            transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload)),
        ) as c:
            return c.predict(b"\x89PNG\r\n\x1a\nfake")

    # 1. Missing required keys
    bad_health = _health_payload()
    bad_health.pop("status")
    with pytest.raises(ServerError):
        _call_health(bad_health)

    bad_model = _model_metadata_payload()
    bad_model.pop("input_dimensions")
    with pytest.raises(ServerError):
        _call_model(bad_model)

    bad_pred = _prediction_payload()
    bad_pred.pop("confidence")
    with pytest.raises(ServerError):
        _call_predict(bad_pred)

    # 2. Wrong primitive types & invalid timestamp
    with pytest.raises(ServerError):
        _call_health({**_health_payload(), "timestamp": "not-a-timestamp"})
    with pytest.raises(ServerError):
        with SkinCancerAIClient(
            base_url="https://api.example.org",
            transport=httpx.MockTransport(
                lambda _: httpx.Response(
                    200, json={**_ready_payload(), "verified_models_count": "NaN"}
                )
            ),
        ) as c:
            c.ready()

    # 3. Invalid nested metadata
    nested_bad = _model_metadata_payload()
    nested_bad["input_dimensions"]["width"] = "wide"
    with pytest.raises(ServerError):
        _call_model(nested_bad)

    nested_bad2 = _model_metadata_payload()
    nested_bad2["preprocessing"]["mean"] = "not-a-list"
    with pytest.raises(ServerError):
        _call_model(nested_bad2)

    # 4. Invalid prediction numeric bounds & explicit None in non-nullable fields
    for field, bad_val in [
        ("predicted_index", -1),
        ("confidence", 1.2),
        ("confidence", -0.1),
        ("inference_time_ms", -5.0),
        ("model_id", None),
        ("confidence", None),
    ]:
        with pytest.raises(ServerError):
            _call_predict({**_prediction_payload(), field: bad_val})

    # 5. Valid nullable fields (omitted & explicit None) + unknown extra fields ignored
    pred_ok = _call_predict(
        {
            "request_id": "r1",
            "model_id": "m1",
            "architecture": "arch",
            "predicted_index": 0,
            "label_mapping_verified": False,
            "confidence": 0.5,
            "inference_time_ms": 1.0,
            "timestamp": "2026-12-17T10:00:00Z",
            "disclaimer": "Research use only.",
            "future_extra_field": {"nested": True},
        }
    )
    assert pred_ok.predicted_label is None
    assert pred_ok.probabilities is None

    meta_ok = _call_model(
        {
            **_model_metadata_payload(),
            "labels": None,
            "future_field": "ignored",
            "provenance": {
                "source_reference": "ref",
                "backend": "torchscript",
                "version": "1.0",
                "sha256_verified": True,
                "label_mapping_verified": False,
                "unknown_nested": 42,
            },
        }
    )
    assert meta_ok.labels is None
    assert meta_ok.provenance.sha256_checksum is None
    assert meta_ok.provenance.notes is None


@pytest.mark.parametrize(
    ("mutator",),
    [
        (lambda d: d.__setitem__("num_classes", 0),),
        (lambda d: d.__setitem__("num_classes", -1),),
        (lambda d: d["input_dimensions"].__setitem__("width", 0),),
        (lambda d: d["input_dimensions"].__setitem__("width", -5),),
        (lambda d: d["input_dimensions"].__setitem__("height", 0),),
        (lambda d: d["input_dimensions"].__setitem__("height", -3),),
        (lambda d: d["input_dimensions"].__setitem__("channels", 0),),
        (lambda d: d["input_dimensions"].__setitem__("channels", -1),),
        (lambda d: d["preprocessing"].__setitem__("resize_size", 0),),
        (lambda d: d["preprocessing"].__setitem__("resize_size", -2),),
        (lambda d: d["preprocessing"].__setitem__("image_size", 0),),
        (lambda d: d["preprocessing"].__setitem__("image_size", -4),),
    ],
)
def test_model_metadata_rejects_non_positive_numeric_bounds(
    mutator: Callable[[dict], None],
) -> None:
    payload = _model_metadata_payload()
    mutator(payload)

    with SkinCancerAIClient(
        base_url="https://api.example.org",
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload)),
    ) as client:
        with pytest.raises(ServerError):
            client.get_model("mobilenet_v3_large_vit8788")


def test_list_models_and_ready_numeric_lower_bounds() -> None:
    # count = -1 rejected; count = 0 with empty models accepted
    with SkinCancerAIClient(
        base_url="https://api.example.org",
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                json={"default_model_id": None, "count": -1, "models": []},
            )
        ),
    ) as client:
        with pytest.raises(ServerError):
            client.list_models()

    with SkinCancerAIClient(
        base_url="https://api.example.org",
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                json={"default_model_id": None, "count": 0, "models": []},
            )
        ),
    ) as client:
        empty_list = client.list_models()
        assert empty_list.count == 0
        assert empty_list.models == []

    # verified_models_count = -1 rejected; verified_models_count = 0 accepted
    with SkinCancerAIClient(
        base_url="https://api.example.org",
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200, json={**_ready_payload(ready=False), "verified_models_count": -1}
            )
        ),
    ) as client:
        with pytest.raises(ServerError):
            client.ready()

    with SkinCancerAIClient(
        base_url="https://api.example.org",
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json=_ready_payload(ready=False))
        ),
    ) as client:
        not_ready = client.ready()
        assert not_ready.verified_models_count == 0


def test_positive_and_zero_boundary_values_accepted() -> None:
    meta_payload = _model_metadata_payload()
    meta_payload["num_classes"] = 1
    meta_payload["input_dimensions"] = {"width": 1, "height": 1, "channels": 1}
    meta_payload["preprocessing"]["resize_size"] = 1
    meta_payload["preprocessing"]["image_size"] = 1
    meta_payload["preprocessing"]["mean"] = [0.0, 0.0, 0.0]
    meta_payload["preprocessing"]["std"] = [0.0, 1.0, 0.5]

    pred_payload = _prediction_payload()
    pred_payload["predicted_index"] = 0
    pred_payload["confidence"] = 0.0
    pred_payload["inference_time_ms"] = 0.0
    pred_payload["probabilities"] = {"benign": 0.0, "malignant": 1.0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/api/v1/models/"):
            return httpx.Response(200, json=meta_payload)
        if request.url.path == "/api/v1/predict":
            return httpx.Response(200, json=pred_payload)
        return httpx.Response(404)

    with SkinCancerAIClient(
        base_url="https://api.example.org",
        api_key=_dummy_api_key(),
        transport=httpx.MockTransport(handler),
    ) as client:
        meta = client.get_model("mobilenet_v3_large_vit8788")
        assert meta.num_classes == 1
        assert meta.input_dimensions.width == 1
        assert meta.input_dimensions.height == 1
        assert meta.input_dimensions.channels == 1
        assert meta.preprocessing.resize_size == 1
        assert meta.preprocessing.image_size == 1
        assert meta.preprocessing.mean == [0.0, 0.0, 0.0]

        pred = client.predict(b"\x89PNG\r\n\x1a\nfake")
        assert pred.predicted_index == 0
        assert pred.confidence == 0.0
        assert pred.inference_time_ms == 0.0
        assert pred.probabilities == {"benign": 0.0, "malignant": 1.0}


def test_canonical_optional_defaults_and_required_fields() -> None:
    # Canonical FastAPI schemas (api/app/schemas/model.py) define defaults:
    # InputDimensionsSchema.channels = 3 and ModelMetadataResponse.is_default = False.
    omitted_defaults_payload = _model_metadata_payload()
    omitted_defaults_payload.pop("is_default")
    omitted_defaults_payload["input_dimensions"].pop("channels")

    with SkinCancerAIClient(
        base_url="https://api.example.org",
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json=omitted_defaults_payload)
        ),
    ) as client:
        meta = client.get_model("mobilenet_v3_large_vit8788")
        assert meta.is_default is False
        assert meta.input_dimensions.channels == 3

    # Explicit None for non-nullable fields with defaults must still be rejected.
    for mutator in (
        lambda d: d.__setitem__("is_default", None),
        lambda d: d["input_dimensions"].__setitem__("channels", None),
    ):
        bad_payload = _model_metadata_payload()
        mutator(bad_payload)
        with SkinCancerAIClient(
            base_url="https://api.example.org",
            transport=httpx.MockTransport(
                lambda _, p=bad_payload: httpx.Response(200, json=p)
            ),
        ) as client:
            with pytest.raises(ServerError):
                client.get_model("mobilenet_v3_large_vit8788")

    # Omitted required fields across response models must fail with ServerError.
    required_model_cases = [
        lambda d: d.pop("num_classes"),
        lambda d: d["input_dimensions"].pop("width"),
        lambda d: d["input_dimensions"].pop("height"),
        lambda d: d["preprocessing"].pop("resize_size"),
        lambda d: d["preprocessing"].pop("image_size"),
        lambda d: d.pop("provenance"),
    ]
    for mutator in required_model_cases:
        missing_payload = _model_metadata_payload()
        mutator(missing_payload)
        with SkinCancerAIClient(
            base_url="https://api.example.org",
            transport=httpx.MockTransport(
                lambda _, p=missing_payload: httpx.Response(200, json=p)
            ),
        ) as client:
            with pytest.raises(ServerError):
                client.get_model("mobilenet_v3_large_vit8788")

    for ready_key in ("ready", "verified_models_count", "available_model_ids"):
        bad_ready = _ready_payload()
        bad_ready.pop(ready_key)
        with SkinCancerAIClient(
            base_url="https://api.example.org",
            transport=httpx.MockTransport(
                lambda _, p=bad_ready: httpx.Response(200, json=p)
            ),
        ) as client:
            with pytest.raises(ServerError):
                client.ready()

    for list_key in ("count", "models"):
        bad_list: dict[str, object] = {
            "default_model_id": None,
            "count": 0,
            "models": [],
        }
        bad_list.pop(list_key)
        with SkinCancerAIClient(
            base_url="https://api.example.org",
            transport=httpx.MockTransport(
                lambda _, p=bad_list: httpx.Response(200, json=p)
            ),
        ) as client:
            with pytest.raises(ServerError):
                client.list_models()

    for pred_key in ("predicted_index", "confidence", "inference_time_ms"):
        bad_pred = _prediction_payload()
        bad_pred.pop(pred_key)
        with SkinCancerAIClient(
            base_url="https://api.example.org",
            api_key=_dummy_api_key(),
            transport=httpx.MockTransport(
                lambda _, p=bad_pred: httpx.Response(200, json=p)
            ),
        ) as client:
            with pytest.raises(ServerError):
                client.predict(b"\x89PNG\r\n\x1a\nfake")


@pytest.mark.parametrize(
    "bad_value", [math.nan, math.inf, -math.inf, "NaN", "Infinity", "-Infinity"]
)
@pytest.mark.parametrize(
    "target", ["confidence", "inference_time_ms", "probabilities", "mean", "std"]
)
def test_non_finite_floats_rejected_across_all_float_fields(
    bad_value: float | str, target: str
) -> None:
    if target in ("mean", "std"):
        payload = _model_metadata_payload()
        payload["preprocessing"][target] = [0.5, bad_value, 0.25]
        raw_json = json.dumps(payload, allow_nan=True).encode("utf-8")

        with SkinCancerAIClient(
            base_url="https://api.example.org",
            transport=httpx.MockTransport(
                lambda _: httpx.Response(
                    200, content=raw_json, headers={"content-type": "application/json"}
                )
            ),
        ) as client:
            with pytest.raises(ServerError):
                client.get_model("mobilenet_v3_large_vit8788")
        return

    payload = _prediction_payload()
    if target == "probabilities":
        payload["probabilities"] = {"benign": 0.5, "malignant": bad_value}
    else:
        payload[target] = bad_value
    raw_json = json.dumps(payload, allow_nan=True).encode("utf-8")

    with SkinCancerAIClient(
        base_url="https://api.example.org",
        api_key=_dummy_api_key(),
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200, content=raw_json, headers={"content-type": "application/json"}
            )
        ),
    ) as client:
        with pytest.raises(ServerError):
            client.predict(b"\x89PNG\r\n\x1a\nfake")


@pytest.mark.parametrize(
    "bad_url",
    [
        "https://api.example.com?foo=bar",
        "https://api.example.com#frag",
        "https://api.example.com/v1?x=1#y",
    ],
)
def test_base_url_rejects_query_and_fragment(bad_url: str) -> None:
    with pytest.raises(ValidationError):
        SkinCancerAIClient(base_url=bad_url)


@pytest.mark.parametrize(
    "bad_retry_after", ["inf", "-inf", "nan", "Infinity", "-Infinity"]
)
def test_non_finite_retry_after_header_ignored_without_overflow(
    bad_retry_after: str,
) -> None:
    calls = {"count": 0}
    sleeps: List[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(
            429,
            headers={"Retry-After": bad_retry_after},
            json={"error_code": "rate_limit_exceeded", "message": "Rate limited"},
        )

    with SkinCancerAIClient(
        base_url="https://api.example.org",
        max_retries=1,
        retry_backoff_seconds=0.25,
        sleep_fn=sleeps.append,
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(RateLimitError) as exc_info:
            client.health()

    assert calls["count"] == 2
    assert sleeps == [0.25]
    assert exc_info.value.retry_after is None


@pytest.mark.parametrize("bad_model_id", [123, ["mobilenet"], True])
def test_predict_rejects_non_string_model_id(bad_model_id: object) -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(200, json=_prediction_payload())

    with SkinCancerAIClient(
        base_url="https://api.example.org",
        api_key=_dummy_api_key(),
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ValidationError):
            client.predict(b"\x89PNG\r\n\x1a\nfake", model_id=bad_model_id)  # type: ignore[arg-type]

    assert calls["count"] == 0
