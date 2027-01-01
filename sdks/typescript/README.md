# Skin Cancer Classification AI TypeScript SDK

> **Release Status:** `skin-cancer-ai` `1.0.0` is **publicly available on npm** ([`npmjs.com/package/skin-cancer-ai`](https://www.npmjs.com/package/skin-cancer-ai)), targeting API `1.2.6`, licensed under Apache-2.0, and published with GitHub Actions Sigstore provenance.

> **Deployed Model Note:** The default staging model `mobilenet_v3_large_vit8788` uses the **`MobileNetV3Large`** architecture (`0 = benign`, `1 = malignant`). Despite `vit` in the identifier/checkpoint path, it is **not** a Vision Transformer.

> **Research-Only Notice:** All endpoints serve academic research and educational workflows only. Responses are **not** certified clinical diagnoses.

---

## Supported Runtimes & Zero Runtime Dependencies

- **Node.js:** `>= 20.0.0` (uses built-in `fetch`, `FormData`, `Blob`, `AbortController`, and `AbortSignal`)
- **Browsers & Edge Runtimes:** Supported cleanly via standard Web Platform APIs (`skin-cancer-ai` root entry contains zero `node:*` built-in imports)
- **Runtime dependencies:** **Zero** (`dependencies` is empty)
- **Module formats:** Dual ESM (`import`) and CommonJS (`require`) with bundled TypeScript `.d.ts` / `.d.cts` declarations

---

## Installation

### npm Installation

```bash
npm install skin-cancer-ai@1.0.0
```

Package page: [https://www.npmjs.com/package/skin-cancer-ai](https://www.npmjs.com/package/skin-cancer-ai)

### Local Installation *(Contributors / Development)*

```bash
# Install directly from the local SDK directory
npm install ./sdks/typescript

# Or pack locally and install from the generated tarball
cd sdks/typescript && npm run build && npm pack
```

---

## Configuration (Base URL, API Key & Environment Variables)

In Node.js (`>=20`), `SkinCancerAIClient` automatically reads `SKIN_CANCER_API_BASE_URL` and `SKIN_CANCER_API_KEY` when explicit options are omitted. In browser environments where `process` is absent, environment lookup safely resolves to `undefined` without throwing.

```bash
export SKIN_CANCER_API_BASE_URL="https://api.example.com"
export SKIN_CANCER_API_KEY="<YOUR_API_KEY>"
```

```ts
import { SkinCancerAIClient } from "skin-cancer-ai";

// Explicit configuration (required in browsers; overrides env vars in Node.js)
const client = new SkinCancerAIClient({
  baseURL: "https://api.example.com",
  apiKey: "<YOUR_API_KEY>", // Required only for POST /api/v1/predict (predict:write scope)
  timeoutMs: 30_000,
  maxRetries: 2,
});
```

**Important authentication boundary:** `Authorization: Bearer <apiKey>` is attached **strictly** to `POST /api/v1/predict`. Public `GET` endpoints (`/health`, `/ready`, `/api/v1/models`, `/api/v1/models/{model_id}`) never receive credentials.

---

## API Methods

- `client.health(options?)` -> `Promise<HealthResponse>` (`GET /health`)
- `client.ready(options?)` -> `Promise<ReadinessResponse>` (`GET /ready`; returns `ReadinessResponse` cleanly on both HTTP `200` and structured HTTP `503` payloads)
- `client.listModels(options?)` -> `Promise<ModelListResponse>` (`GET /api/v1/models`)
- `client.getModel(modelId, options?)` -> `Promise<ModelMetadata>` (`GET /api/v1/models/{model_id}`; trims outer whitespace, rejects blank values, `.` / `..`, `/`, `\`, `?`, `#`, and ASCII control characters locally, and encodes the ID as one RFC 3986 path segment)
- `client.predict(image, options?)` -> `Promise<PredictionResponse>` (`POST /api/v1/predict`)
- `client.toJSON()` -> Safe diagnostic summary with `apiKey` redacted as `"[REDACTED]"` or `null`

All wire response fields keep their FastAPI `snake_case` names (`model_id`, `predicted_label`, `inference_time_ms`, `request_id`, etc.) and are validated at runtime against required fields, ISO-8601 timestamps, nested structures, and documented numeric bounds—throwing `ServerError` on malformed payloads while ignoring unknown extra properties for forward compatibility.

---

## Image Upload Examples

### Node.js (Using `skin-cancer-ai/node`)

Local filesystem access lives exclusively in the `skin-cancer-ai/node` subpath (`imageFromFile`) so frontend bundlers do not trip on `node:fs` or `node:path`:

```ts
import { SkinCancerAIClient } from "skin-cancer-ai";
import { imageFromFile } from "skin-cancer-ai/node";

const client = new SkinCancerAIClient(); // reads SKIN_CANCER_API_BASE_URL & SKIN_CANCER_API_KEY
const image = await imageFromFile("./lesion.png");
const prediction = await client.predict(image, { modelId: "mobilenet_v3_large_vit8788" });
console.log(prediction.predicted_label, prediction.confidence);
```

### Browser / Cross-Runtime (`Blob`, `File`, `Uint8Array`, `ArrayBuffer`)

```ts
import { SkinCancerAIClient } from "skin-cancer-ai";

const client = new SkinCancerAIClient({
  baseURL: "https://api.example.com",
  apiKey: "<USER_SUPPLIED_SHORT_LIVED_OR_PROXY_KEY>",
});

// Upload a browser <input type="file"> File directly, or Blob / Uint8Array / ArrayBuffer
const prediction = await client.predict(file, { modelId: "mobilenet_v3_large_vit8788" });
```

> **Browser Usage Limitations:**
> - Never embed long-lived production API keys (`sk_live_*`) in client-side browser bundles; browser deployments should authenticate through a backend proxy or short-lived scoped credentials.
> - Cross-origin browser calls require the API server's `CORS_ALLOWED_ORIGINS` setting to include the frontend origin.
> - Do **not** import `skin-cancer-ai/node` in browser bundles; it uses `node:fs/promises` and `node:path`.

---

## Error Handling

All SDK errors extend `SkinCancerAIError` and include `statusCode`, `errorCode`, `requestId`, `detail`, and `retryAfter`, with Bearer tokens, `sk_live_`/`sk_test_` prefixes, and explicit `apiKey` values automatically redacted:

- `AuthenticationError` (`401` / `403`, or missing `apiKey` on `predict()`)
- `ValidationError` (`400`, `413`, `415`, `422`, invalid `baseURL`, blank `modelId`, or empty image payload)
- `NotFoundError` (`404`, e.g. `unknown_model`)
- `RateLimitError` (`429`, exposing numeric `retryAfter` seconds when provided)
- `ServerError` (`5xx`, or malformed/non-JSON API response)
- `APIConnectionError` (network/transport errors)
- `APITimeoutError` (request exceeded `timeoutMs`)
- `RequestAbortedError` (caller triggered `AbortController.abort()`)

---

## Timeout, Cancellation & Retry Semantics

- **End-to-End Attempt Timeout (`30_000 ms` default):** Configured via `timeoutMs` on `ClientOptions` or per-request `RequestOptions` and enforced via `AbortController` across connection setup, response headers, and body reading (standard `fetch` does not expose a separate TCP connect timeout). Node.js callers requiring custom socket/connection controls can inject a custom `options.fetch` implementation (for example backed by `undici`). Internal timeout timers and signal listeners are always cleaned up in `finally`.
- **Bounded `GET` Retries (`maxRetries: 2` default):** Applies strictly to idempotent `GET` requests (`health`, `ready`, `listModels`, `getModel`) on HTTP `429`, `502`, `503` (excluding structured `/ready` `ReadinessResponse`), `504`, network failures, and SDK timeouts, honoring `Retry-After` clamped to `maxRetryDelayMs` (`10_000 ms`).
- **No Automatic Retries on `POST /api/v1/predict`:** Inference requests execute **at most once** per call so clients never duplicate usage records or amplify rate-limit penalties.
- **Caller Cancellation:** Aborting via `AbortSignal` raises `RequestAbortedError` immediately and is never retried.

---

## Runnable Example & Local Verification Commands

[`examples/basicUsage.ts`](examples/basicUsage.ts) demonstrates CLI usage (`<image_path> [model_id]`), calling public endpoints without requiring `SKIN_CANCER_API_KEY`, gracefully skipping `predict()` when the key is unset, and structured error handling.

When integrating from an external consumer project installed from npm (or from a local build), import from `"skin-cancer-ai"` and `"skin-cancer-ai/node"`:

```bash
# Public endpoints only (no API key required)
export SKIN_CANCER_API_BASE_URL="https://api.example.com"
node --import tsx examples/basicUsage.ts path/to/lesion.png

# Full authenticated flow
export SKIN_CANCER_API_KEY="<YOUR_API_KEY>"
node --import tsx examples/basicUsage.ts path/to/lesion.png mobilenet_v3_large_vit8788
```

```bash
cd sdks/typescript
npm test
npm run typecheck
npm run build
npm pack --dry-run
```
