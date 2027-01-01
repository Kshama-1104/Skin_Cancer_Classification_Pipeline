# Skin Cancer Classification AI Python SDK

> **Release Status:** `skin-cancer-ai` `1.0.0` is **publicly available on PyPI** ([`pypi.org/project/skin-cancer-ai`](https://pypi.org/project/skin-cancer-ai/)), targeting API `1.2.6`, licensed under Apache-2.0, and published via GitHub Actions OIDC Trusted Publishing.

> **Deployed Model Note:** The default staging model `mobilenet_v3_large_vit8788` uses the **`MobileNetV3Large`** architecture (`0 = benign`, `1 = malignant`). Despite `vit` in the identifier/checkpoint path, it is **not** a Vision Transformer.

> **Research-Only Notice:** All endpoints serve academic research and educational workflows only. Responses are **not** certified clinical diagnoses.

---

## Supported Python Versions & Dependencies

- **Python:** `>= 3.10` (`3.10`, `3.11`, `3.12`, `3.13`)
- **Runtime dependencies:** `httpx >= 0.27.0, < 1.0.0`, `pydantic >= 2.8.0, < 3.0.0`
- **Typing:** Ships PEP 561 `py.typed` marker with Pydantic v2 response models.

---

## Installation

### PyPI Installation

```bash
pip install skin-cancer-ai
# Or pin explicitly:
pip install skin-cancer-ai==1.0.0
```

Package page: [https://pypi.org/project/skin-cancer-ai/](https://pypi.org/project/skin-cancer-ai/)

### Local Installation *(Contributors / Development)*

```bash
# Editable install from the repository root
pip install -e ./sdks/python

# Or install from a locally built wheel (after building locally)
pip install ./sdks/python/dist/skin_cancer_ai-1.0.0-py3-none-any.whl
```

---

## Configuration (Base URL & API Key)

The client reads `SKIN_CANCER_API_BASE_URL` and `SKIN_CANCER_API_KEY` automatically when explicit arguments are omitted. Never hardcode or commit API keys in source control.

```bash
# Example environment configuration (staging or production URL)
export SKIN_CANCER_API_BASE_URL="https://api.example.com"
export SKIN_CANCER_API_KEY="<YOUR_API_KEY>"
```

**Important authentication note:** `POST /api/v1/predict` authenticates with `Authorization: Bearer <api_key>` (requiring the `predict:write` scope). The SDK attaches the `Authorization` header strictly to prediction requests and never sends credentials on public `GET` routes (`/health`, `/ready`, `/api/v1/models`, `/api/v1/models/{model_id}`).

---

## Quick Start

```python
from pathlib import Path
from skin_cancer_ai import (
    AuthenticationError,
    NotFoundError,
    RateLimitError,
    SkinCancerAIClient,
    SkinCancerAIError,
    ValidationError,
)

# Uses SKIN_CANCER_API_BASE_URL and SKIN_CANCER_API_KEY from environment
with SkinCancerAIClient() as client:
    # 1. Health & readiness checks
    health = client.health()
    print(health.status, health.version, health.environment)

    readiness = client.ready()
    print("ready:", readiness.ready, "database:", readiness.database)

    # 2. Model discovery & metadata
    catalog = client.list_models()
    print("default model:", catalog.default_model_id, "count:", catalog.count)

    model = client.get_model(catalog.default_model_id or "mobilenet_v3_large_vit8788")
    print(model.architecture, model.labels, model.provenance.sha256_verified)

    # 3. Prediction from a local image file
    try:
        prediction = client.predict(Path("lesion.png"), model_id=model.model_id)
        print(
            "label:", prediction.predicted_label,
            "confidence:", prediction.confidence,
            "request_id:", prediction.request_id,
        )
    except AuthenticationError as exc:
        print("Check API key / scope:", exc)
    except RateLimitError as exc:
        print(f"Rate limited; retry after {exc.retry_after}s")
    except (ValidationError, NotFoundError) as exc:
        print("Invalid request or model:", exc.error_code, exc.message)
    except SkinCancerAIError as exc:
        print("API error:", exc)
```

---

## Base URL Examples (Staging vs. Production)

```python
# Explicitly targeting a local or staging endpoint
staging_client = SkinCancerAIClient(
    base_url="http://127.0.0.1:8000",
    api_key="<YOUR_STAGING_API_KEY>",
)

# Explicitly targeting a TLS-enabled production endpoint
prod_client = SkinCancerAIClient(
    base_url="https://api.yourdomain.example",
    api_key="<YOUR_PRODUCTION_API_KEY>",
)
```

---

## Timeouts, Retries & Side-Effect Safety

- **Default Timeout:** `30.0s` total (`5.0s` connect), customizable via `timeout=15.0` or `httpx.Timeout(...)`.
- **Model ID Validation & Encoding (`get_model`):** Outer whitespace is trimmed; blank strings, `.` / `..`, `/`, `\`, `?`, `#`, and ASCII control characters are rejected locally with `ValidationError`, and valid IDs are percent-encoded as a single RFC 3986 path segment (`urllib.parse.quote(id, safe="-._~")`).
- **Runtime Schema Validation:** Responses are validated strictly at runtime using Pydantic v2 (`extra="ignore"`, `allow_inf_nan=False`), enforcing contract numeric bounds, rejecting missing required fields or non-finite floats (`NaN`/`Infinity`) with `ServerError`, preserving nullable fields, and ignoring unknown future properties.
- **Bounded GET Retries (`max_retries=2` default):** Idempotent `GET` calls (`health`, `ready`, `list_models`, `get_model`) retry on transient transport errors, timeouts, and HTTP `429`/`502`/`503`/`504`, honoring numeric `Retry-After` headers clamped to `max_retry_delay_seconds` (default `10.0s`) or exponential backoff (`retry_backoff_seconds * 2**attempt`).
- **No Automatic Retries on `POST /api/v1/predict`:** Inference requests (`predict()`) execute at most **one** HTTP request per call—even on HTTP `429` or `5xx`—so clients never incur duplicate usage records or amplify rate-limit penalties.
- **`GET /ready` `503` Handling:** When the server returns `HTTP 503` with structured readiness JSON (`ready=False`, `status="not_ready"`), `client.ready()` returns that `ReadinessResponse` object cleanly instead of raising. Non-readiness `503` responses raise `ServerError`.
- **Resource Cleanup:** Always use `with SkinCancerAIClient(...) as client:` or call `client.close()`.

---

## Exception Hierarchy

Every SDK exception inherits from `SkinCancerAIError` and exposes `status_code`, `error_code`, `request_id`, `detail`, `retry_after`, and `message` with Bearer tokens and `sk_live_`/`sk_test_` key patterns automatically scrubbed:

- `AuthenticationError` — HTTP `401` / `403`, or missing `api_key` on `predict()`
- `ValidationError` — HTTP `400` / `413` / `415` / `422`, or invalid local client arguments / missing files
- `NotFoundError` — HTTP `404` (`unknown_model`, `not_found`)
- `RateLimitError` — HTTP `429` (`rate_limit_exceeded`, `quota_exceeded`, with `retry_after`)
- `ServerError` — HTTP `5xx` or invalid response payload
- `APIConnectionError` — Network/DNS/socket errors
- `APITimeoutError` — Request or connect timeouts

---

## Runnable Example & Local Tests

See [`examples/basic_usage.py`](examples/basic_usage.py) for a complete runnable script using `SKIN_CANCER_API_BASE_URL` and `SKIN_CANCER_API_KEY`.

```bash
cd sdks/python
pytest -v tests
```
