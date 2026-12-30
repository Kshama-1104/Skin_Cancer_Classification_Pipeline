"""Synchronous HTTP client for the Skin Cancer Classification AI Platform API."""

from __future__ import annotations

from contextlib import ExitStack
import io
import logging
import math
import mimetypes
import os
from pathlib import Path
import time
from typing import Any, BinaryIO, Callable, Dict, Optional, Tuple, TypeVar, Union
from urllib.parse import quote, urlparse

import httpx
from pydantic import BaseModel, ValidationError as PydanticValidationError

from skin_cancer_ai._version import __version__
from skin_cancer_ai.exceptions import (
    APIConnectionError,
    APITimeoutError,
    AuthenticationError,
    NotFoundError,
    RateLimitError,
    ServerError,
    SkinCancerAIError,
    ValidationError,
    redact_secrets,
)
from skin_cancer_ai.models import (
    ErrorResponse,
    HealthResponse,
    ModelListResponse,
    ModelMetadata,
    PredictionResponse,
    ReadinessResponse,
)

LOGGER = logging.getLogger("skin_cancer_ai")

ENV_BASE_URL = "SKIN_CANCER_API_BASE_URL"
ENV_API_KEY = "SKIN_CANCER_API_KEY"

_RETRYABLE_STATUS_CODES = frozenset({429, 502, 503, 504})
_DEFAULT_TIMEOUT = httpx.Timeout(timeout=30.0, connect=5.0)
_CONTENT_TYPES_BY_SUFFIX = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}

ImageInput = Union[str, os.PathLike[str], bytes, BinaryIO]
_ModelT = TypeVar("_ModelT", bound=BaseModel)


def _normalize_base_url(raw_url: str) -> str:
    cleaned = raw_url.strip().rstrip("/")
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValidationError(
            "base_url must be a valid HTTP or HTTPS URL (for example, 'https://api.example.com')."
        )
    if parsed.username or parsed.password:
        raise ValidationError("base_url must not contain embedded URL credentials.")
    if parsed.query or parsed.fragment:
        raise ValidationError(
            "base_url must not contain query parameters or URL fragments."
        )
    return cleaned


def _parse_retry_after(headers: httpx.Headers) -> Optional[int]:
    raw = headers.get("retry-after")
    if raw is None:
        return None
    token = raw.strip()
    if not token:
        return None
    try:
        parsed = float(token)
    except ValueError:
        return None
    if not math.isfinite(parsed):
        return None
    return max(0, int(parsed))


def _guess_content_type(filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix in _CONTENT_TYPES_BY_SUFFIX:
        return _CONTENT_TYPES_BY_SUFFIX[suffix]
    guessed, _ = mimetypes.guess_type(filename)
    return guessed or "application/octet-stream"


class SkinCancerAIClient:
    """Synchronous client for the Skin Cancer Classification AI Platform API.

    Args:
        base_url: API root URL (falls back to ``SKIN_CANCER_API_BASE_URL`` env var).
        api_key: Bearer API key for ``POST /api/v1/predict`` (falls back to
            ``SKIN_CANCER_API_KEY`` env var). Never attached to public endpoints.
        timeout: Request timeout in seconds or explicit ``httpx.Timeout``. Defaults to
            30s total / 5s connect.
        max_retries: Maximum retry attempts on transient failures for **idempotent GET**
            endpoints only (default ``2``). Non-idempotent ``POST /api/v1/predict``
            requests are never automatically retried.
        retry_backoff_seconds: Base exponential backoff delay for retries without
            ``Retry-After``.
        max_retry_delay_seconds: Upper bound on any sleep induced by ``Retry-After`` or
            exponential backoff.
        transport: Optional ``httpx.BaseTransport`` (for isolated testing/custom
            adapters).
        http_client: Optional caller-managed ``httpx.Client``.
        sleep_fn: Optional sleep callable used between retries (primarily for testing).
    """

    def __init__(
        self,
        *,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        timeout: Union[float, httpx.Timeout] = _DEFAULT_TIMEOUT,
        max_retries: int = 2,
        retry_backoff_seconds: float = 0.25,
        max_retry_delay_seconds: float = 10.0,
        transport: Optional[httpx.BaseTransport] = None,
        http_client: Optional[httpx.Client] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        raw_base_url = (
            base_url if base_url is not None else os.environ.get(ENV_BASE_URL, "")
        )
        if not raw_base_url or not raw_base_url.strip():
            raise ValidationError(
                f"API base URL is required; pass base_url=... or set {ENV_BASE_URL}."
            )
        self._base_url = _normalize_base_url(raw_base_url)

        resolved_key = api_key if api_key is not None else os.environ.get(ENV_API_KEY)
        self._api_key = (
            resolved_key.strip() if resolved_key and resolved_key.strip() else None
        )

        if max_retries < 0:
            raise ValidationError("max_retries must be >= 0.")
        if retry_backoff_seconds < 0:
            raise ValidationError("retry_backoff_seconds must be >= 0.")
        if max_retry_delay_seconds < 0:
            raise ValidationError("max_retry_delay_seconds must be >= 0.")

        self._max_retries = int(max_retries)
        self._retry_backoff_seconds = float(retry_backoff_seconds)
        self._max_retry_delay_seconds = float(max_retry_delay_seconds)
        self._sleep = sleep_fn
        self._closed = False

        if http_client is not None:
            self._client = http_client
            self._owns_client = False
        else:
            self._client = httpx.Client(
                base_url=self._base_url,
                timeout=timeout,
                transport=transport,
                headers={
                    "Accept": "application/json",
                    "User-Agent": f"skin-cancer-ai-python/{__version__}",
                },
            )
            self._owns_client = True

    @property
    def base_url(self) -> str:
        """Configured API base URL without trailing slash."""
        return self._base_url

    @property
    def is_closed(self) -> bool:
        """Whether ``close()`` has been called on this client."""
        return self._closed

    def __repr__(self) -> str:
        key_state = "'[REDACTED]'" if self._api_key else "None"
        return (
            f"SkinCancerAIClient(base_url={self._base_url!r}, "
            f"api_key={key_state}, max_retries={self._max_retries!r})"
        )

    def __enter__(self) -> "SkinCancerAIClient":
        if self._closed:
            raise RuntimeError("Cannot enter context with a closed SkinCancerAIClient.")
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def close(self) -> None:
        """Close underlying HTTP connections owned by this client."""
        self._closed = True
        if self._owns_client:
            self._client.close()

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("SkinCancerAIClient is closed and cannot send requests.")

    def _compute_retry_delay(self, attempt: int, retry_after: Optional[int]) -> float:
        if retry_after is not None:
            delay = float(retry_after)
        else:
            delay = self._retry_backoff_seconds * (2**attempt)
        return min(self._max_retry_delay_seconds, max(0.0, delay))

    def _raise_for_error_response(self, response: httpx.Response) -> None:
        status = response.status_code
        request_id = response.headers.get("x-request-id")
        retry_after = _parse_retry_after(response.headers)
        error_code: Optional[str] = None
        detail: Optional[str] = None
        message = f"API request failed with HTTP {status}."

        try:
            payload = response.json()
        except ValueError:
            payload = None

        if isinstance(payload, dict):
            try:
                parsed = ErrorResponse.model_validate(payload)
                error_code = parsed.error_code
                message = parsed.message
                detail = parsed.detail
                request_id = parsed.request_id or request_id
            except PydanticValidationError:
                raw_msg = payload.get("message") or payload.get("detail")
                if isinstance(raw_msg, str) and raw_msg.strip():
                    message = raw_msg.strip()

        kwargs: Dict[str, Any] = {
            "status_code": status,
            "error_code": error_code,
            "request_id": request_id,
            "detail": detail,
            "retry_after": retry_after,
            "secrets": (self._api_key,),
        }

        if status in (401, 403):
            raise AuthenticationError(message, **kwargs)
        if status == 404:
            raise NotFoundError(message, **kwargs)
        if status == 429:
            raise RateLimitError(message, **kwargs)
        if status in (400, 413, 415, 422):
            raise ValidationError(message, **kwargs)
        if status >= 500:
            raise ServerError(message, **kwargs)
        raise SkinCancerAIError(message, **kwargs)

    def _request_with_retry(
        self,
        method: str,
        path: str,
        *,
        headers: Optional[Dict[str, str]] = None,
        allow_retry: bool,
    ) -> httpx.Response:
        self._ensure_open()
        max_attempts = (self._max_retries + 1) if allow_retry else 1

        for attempt in range(max_attempts):
            is_last = attempt >= max_attempts - 1
            try:
                response = self._client.request(method, path, headers=headers)
            except httpx.TimeoutException as exc:
                safe_msg = redact_secrets(
                    f"Request to {path} timed out: {exc}",
                    secrets=(self._api_key,),
                )
                if not is_last:
                    delay = self._compute_retry_delay(attempt, None)
                    LOGGER.warning(
                        "Transient timeout on %s %s (attempt %d/%d); retrying in %.2fs",
                        method,
                        path,
                        attempt + 1,
                        max_attempts,
                        delay,
                    )
                    self._sleep(delay)
                    continue
                raise APITimeoutError(safe_msg, secrets=(self._api_key,)) from exc
            except httpx.TransportError as exc:
                safe_msg = redact_secrets(
                    f"Connection error on {method} {path}: {exc}",
                    secrets=(self._api_key,),
                )
                if not is_last:
                    delay = self._compute_retry_delay(attempt, None)
                    LOGGER.warning(
                        "Transient connection failure on %s %s "
                        "(attempt %d/%d); retrying in %.2fs",
                        method,
                        path,
                        attempt + 1,
                        max_attempts,
                        delay,
                    )
                    self._sleep(delay)
                    continue
                raise APIConnectionError(safe_msg, secrets=(self._api_key,)) from exc

            # GET /ready intentionally returns HTTP 503 with ReadinessResponse JSON.
            if (
                method == "GET"
                and path == "/ready"
                and response.status_code == 503
                and self._is_structured_readiness_payload(response)
            ):
                return response

            if (
                allow_retry
                and response.status_code in _RETRYABLE_STATUS_CODES
                and not is_last
            ):
                retry_after = _parse_retry_after(response.headers)
                delay = self._compute_retry_delay(attempt, retry_after)
                LOGGER.warning(
                    "Transient HTTP %d on %s %s (attempt %d/%d); retrying in %.2fs",
                    response.status_code,
                    method,
                    path,
                    attempt + 1,
                    max_attempts,
                    delay,
                )
                self._sleep(delay)
                continue

            return response

        raise APIConnectionError(
            f"Exhausted retries calling {method} {path}.", secrets=(self._api_key,)
        )

    @staticmethod
    def _is_structured_readiness_payload(response: httpx.Response) -> bool:
        try:
            data = response.json()
        except ValueError:
            return False
        if not isinstance(data, dict):
            return False
        return "ready" in data and "database" in data

    def _decode_json_model(
        self, response: httpx.Response, model_cls: type[_ModelT]
    ) -> _ModelT:
        try:
            payload = response.json()
        except ValueError as exc:
            raise ServerError(
                f"API returned non-JSON payload (HTTP {response.status_code}).",
                status_code=response.status_code,
                request_id=response.headers.get("x-request-id"),
                secrets=(self._api_key,),
            ) from exc

        try:
            return model_cls.model_validate(payload)
        except PydanticValidationError as exc:
            raise ServerError(
                f"API response failed schema validation for {model_cls.__name__}.",
                status_code=response.status_code,
                request_id=response.headers.get("x-request-id"),
                secrets=(self._api_key,),
            ) from exc

    def health(self) -> HealthResponse:
        """Check API process liveness via ``GET /health``."""
        response = self._request_with_retry("GET", "/health", allow_retry=True)
        if response.status_code >= 400:
            self._raise_for_error_response(response)
        return self._decode_json_model(response, HealthResponse)

    def ready(self) -> ReadinessResponse:
        """Check database and verified model readiness via ``GET /ready``.

        Returns a ``ReadinessResponse`` for both HTTP 200 (ready) and structured
        HTTP 503 (``ready=False``) readiness payloads.
        """
        response = self._request_with_retry("GET", "/ready", allow_retry=True)
        if response.status_code == 200:
            return self._decode_json_model(response, ReadinessResponse)
        if response.status_code == 503 and self._is_structured_readiness_payload(
            response
        ):
            return self._decode_json_model(response, ReadinessResponse)
        self._raise_for_error_response(response)
        raise AssertionError("unreachable")  # pragma: no cover

    def list_models(self) -> ModelListResponse:
        """List verified runnable models via ``GET /api/v1/models``."""
        response = self._request_with_retry("GET", "/api/v1/models", allow_retry=True)
        if response.status_code >= 400:
            self._raise_for_error_response(response)
        return self._decode_json_model(response, ModelListResponse)

    def get_model(self, model_id: str) -> ModelMetadata:
        """Retrieve metadata for one model via ``GET /api/v1/models/{model_id}``."""
        if not isinstance(model_id, str):
            raise ValidationError("model_id must be a non-empty string.")
        cleaned_id = model_id.strip()
        if not cleaned_id:
            raise ValidationError("model_id must be a non-empty string.")
        if cleaned_id in (".", ".."):
            raise ValidationError("model_id must not be '.' or '..'.")
        if any(ord(ch) <= 0x1F or ord(ch) == 0x7F for ch in cleaned_id):
            raise ValidationError("model_id must not contain ASCII control characters.")
        if any(sep in cleaned_id for sep in ("/", "\\", "?", "#")):
            raise ValidationError(
                "model_id must not contain path separators or query characters."
            )
        encoded_id = quote(cleaned_id, safe="-._~")
        response = self._request_with_retry(
            "GET",
            f"/api/v1/models/{encoded_id}",
            allow_retry=True,
        )
        if response.status_code >= 400:
            self._raise_for_error_response(response)
        return self._decode_json_model(response, ModelMetadata)

    def _prepare_upload_stream(
        self,
        image: ImageInput,
        *,
        stack: ExitStack,
        filename: Optional[str],
        content_type: Optional[str],
    ) -> Tuple[str, BinaryIO, str]:
        if isinstance(image, (str, os.PathLike)):
            path = Path(image)
            if not path.is_file():
                raise ValidationError(f"Image file not found: {path.name}")
            if path.stat().st_size == 0:
                raise ValidationError("Image file is empty.")
            resolved_name = filename or path.name
            resolved_ct = content_type or _guess_content_type(resolved_name)
            file_stream = stack.enter_context(path.open("rb"))
            return resolved_name, file_stream, resolved_ct

        if isinstance(image, (bytes, bytearray)):
            raw = bytes(image)
            if not raw:
                raise ValidationError("Image bytes payload must not be empty.")
            resolved_name = filename or "lesion.png"
            resolved_ct = content_type or _guess_content_type(resolved_name)
            bytes_stream = io.BytesIO(raw)
            stack.enter_context(bytes_stream)
            return resolved_name, bytes_stream, resolved_ct

        if hasattr(image, "read") and callable(image.read):
            inferred_name = getattr(image, "name", None)
            base_name = (
                Path(inferred_name).name
                if isinstance(inferred_name, str) and inferred_name
                else "lesion.png"
            )
            resolved_name = filename or base_name
            resolved_ct = content_type or _guess_content_type(resolved_name)
            return resolved_name, image, resolved_ct

        raise ValidationError(
            "image must be a file path (str/PathLike), bytes, "
            "or readable binary file-like object."
        )

    def predict(
        self,
        image: ImageInput,
        model_id: Optional[str] = None,
        *,
        filename: Optional[str] = None,
        content_type: Optional[str] = None,
    ) -> PredictionResponse:
        """Run skin lesion classification inference via ``POST /api/v1/predict``.

        ``POST /api/v1/predict`` uses ``Authorization: Bearer <api_key>``
        (scope ``predict:write``) and is never automatically retried to avoid duplicate
        billing/usage records or rate-limit amplification.
        """
        self._ensure_open()
        if not self._api_key:
            raise AuthenticationError(
                "An API key is required for predictions; "
                f"pass api_key=... or set {ENV_API_KEY}.",
                error_code="authentication_failed",
            )

        cleaned_model_id: Optional[str] = None
        if model_id is not None:
            if not isinstance(model_id, str):
                raise ValidationError("model_id must be a non-empty string.")
            cleaned_model_id = model_id.strip()
            if not cleaned_model_id:
                raise ValidationError("model_id cannot be blank when provided.")

        with ExitStack() as stack:
            upload_name, stream, upload_ct = self._prepare_upload_stream(
                image,
                stack=stack,
                filename=filename,
                content_type=content_type,
            )
            files = {"image": (upload_name, stream, upload_ct)}
            data = (
                {"model_id": cleaned_model_id} if cleaned_model_id is not None else None
            )
            headers = {"Authorization": f"Bearer {self._api_key}"}

            try:
                response = self._client.post(
                    "/api/v1/predict",
                    files=files,
                    data=data,
                    headers=headers,
                )
            except httpx.TimeoutException as exc:
                safe_msg = redact_secrets(
                    f"Prediction request timed out: {exc}",
                    secrets=(self._api_key,),
                )
                raise APITimeoutError(safe_msg, secrets=(self._api_key,)) from exc
            except httpx.TransportError as exc:
                safe_msg = redact_secrets(
                    f"Connection error during prediction request: {exc}",
                    secrets=(self._api_key,),
                )
                raise APIConnectionError(safe_msg, secrets=(self._api_key,)) from exc

        if response.status_code >= 400:
            self._raise_for_error_response(response)
        return self._decode_json_model(response, PredictionResponse)
