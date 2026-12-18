# AI Platform API Reference (Phases 1, 2 & 3)

Base URL (local default): `http://127.0.0.1:8000`  
Swagger UI: `http://127.0.0.1:8000/docs`

> **Research-Only Notice:** All inference, enhancement, optimization, and evaluation endpoints serve academic research workflows only and must not be used for clinical diagnosis.

---

## 1. Endpoints Overview

| Method | Path | Auth | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/health` | Public | Process liveness check |
| `GET` | `/ready` | Public | Readiness check (`database` + verified model availability) |
| `GET` | `/api/v1/models` | Public | List verified, runnable models |
| `GET` | `/api/v1/models/{model_id}` | Public | Metadata for one verified model (`404` if unknown) |
| `POST` | `/api/v1/auth/register` | Public (rate-limited) | Register a `developer` account |
| `POST` | `/api/v1/auth/login` | Public (rate-limited) | Authenticate and issue access + refresh tokens |
| `POST` | `/api/v1/auth/refresh` | Public (rate-limited) | Rotate refresh token (with reuse detection) |
| `POST` | `/api/v1/auth/logout` | Bearer JWT | Revoke active refresh session family |
| `GET` | `/api/v1/auth/me` | Bearer JWT | Get authenticated user profile |
| `POST` | `/api/v1/api-keys` | Bearer JWT | Generate API key (raw secret returned ONCE) |
| `GET` | `/api/v1/api-keys` | Bearer JWT | List owned API keys (no secrets/hashes) |
| `GET` | `/api/v1/api-keys/{key_id}` | Bearer JWT | Inspect owned API key metadata |
| `POST` | `/api/v1/api-keys/{key_id}/rotate` | Bearer JWT | Revoke old key and issue replacement key |
| `DELETE` | `/api/v1/api-keys/{key_id}` | Bearer JWT | Revoke owned API key immediately |
| `GET` | `/api/v1/usage/me` | Bearer JWT | Paginated authenticated request logs (`limit` <= 100) |
| `GET` | `/api/v1/usage/me/summary` | Bearer JWT | Aggregated per-user usage counts and latency |
| `POST` | `/api/v1/predict` | Bearer API Key (`predict:write`) | Run real PyTorch skin lesion classification |
| `GET` | `/api/v1/research/enhancement/presets` | JWT or API Key (`research:read`, `researcher`/`admin`) | List verified repository HPO enhancement presets |
| `POST` | `/api/v1/research/enhancement` | JWT or API Key (`research:execute`, `researcher`/`admin`) | Deterministic 11-parameter single-image enhancement |
| `POST` | `/api/v1/research/enhancement/batch` | JWT or API Key (`research:execute`, `researcher`/`admin`) | Submit async batch ZIP enhancement job |
| `GET` | `/api/v1/research/optimization/algorithms` | JWT or API Key (`research:read`, `researcher`/`admin`) | List supported metaheuristics, weights, and bounds |
| `POST` | `/api/v1/research/optimization` | JWT or API Key (`research:execute`, `researcher`/`admin`) | Submit bounded async metaheuristic HPO job |
| `POST` | `/api/v1/research/evaluate` | JWT or API Key (`research:execute`, `researcher`/`admin`) | Submit async dataset evaluation job for a verified model |
| `GET` | `/api/v1/research/benchmarks` | JWT or API Key (`research:read`, `researcher`/`admin`) | List protocol-tagged historical research track benchmarks |
| `POST` | `/api/v1/research/compare` | JWT or API Key (`research:write`, `researcher`/`admin`) | Protocol-strict comparison of runs and benchmarks |
| `GET` | `/api/v1/research/jobs/{job_id}` | JWT or API Key (`research:read`, owner or `admin`) | Poll persistent job status and progress |
| `GET` | `/api/v1/research/jobs/{job_id}/results` | JWT or API Key (`research:read`, owner or `admin`) | Retrieve completed job results and artifacts |
| `POST` | `/api/v1/research/jobs/{job_id}/cancel` | JWT or API Key (`research:write`, owner or `admin`) | Request cancellation of queued or running job |
| `GET` | `/api/v1/research/jobs/{job_id}/artifacts/{artifact_id}` | JWT or API Key (`research:read`, owner or `admin`) | Download private artifact with ownership checks |
| `GET` | `/api/v1/admin/users` | Bearer JWT (`admin`) | List platform users |
| `PATCH` | `/api/v1/admin/users/{user_id}` | Bearer JWT (`admin`) | Update user role or activation status |
| `GET` | `/api/v1/admin/usage/summary` | Bearer JWT (`admin`) | Platform-wide usage metadata summary |

---

## 2. Authentication Endpoints

### `POST /api/v1/auth/register`

- **Request:** `{"email": "dev@example.org", "password": "StrongPassword123", "full_name": "Dev User"}`
- Extra fields (such as `role`) are forbidden (`422`). Public registration always sets `role = "developer"`.
- **Responses:** `201 Created` (`UserResponse`), `409 Conflict` (duplicate normalized email), `422 Unprocessable Entity`, `429 Too Many Requests`.

### `POST /api/v1/auth/login`

- **Request:** `{"email": "dev@example.org", "password": "StrongPassword123"}`
- **Response (`200 OK`):**
```json
{
  "access_token": "<jwt>",
  "refresh_token": "<jwt>",
  "token_type": "bearer",
  "expires_in_seconds": 900,
  "user": {
    "id": "b1a7...",
    "email": "dev@example.org",
    "full_name": "Dev User",
    "role": "developer",
    "is_active": true,
    "is_verified": false,
    "created_at": "2026-12-08T00:00:00Z",
    "last_login_at": "2026-12-08T00:00:01Z"
  }
}
```
- Unknown emails and wrong passwords return the same generic `401` (`"Invalid email or password."`).

### `POST /api/v1/auth/refresh`

- **Request:** `{"refresh_token": "<refresh_jwt>"}`
- Rotates the session row (`replaced_by_id` + `revoked_at`) and issues a new token pair.
- Replaying an already-rotated or revoked refresh token revokes the entire `family_id` and returns `401`.

### `POST /api/v1/auth/logout`

- **Headers:** `Authorization: Bearer <access_token>`
- **Request (optional body):** `{"refresh_token": "<refresh_jwt>"}` (if omitted, revokes all active refresh sessions for the user).

### `GET /api/v1/auth/me`

- **Headers:** `Authorization: Bearer <access_token>`
- Returns sanitized `UserResponse` (`200 OK`).

---

## 3. API Key Endpoints

### `POST /api/v1/api-keys`

- **Request:** `{"name": "prod-service", "scopes": ["predict:write"], "expires_in_days": 90}`
- **Response (`201 Created`):** Includes `"api_key": "sk_live_<prefix>.<secret>"` **once**. Never persisted or returned again.

### `GET /api/v1/api-keys` & `GET /api/v1/api-keys/{key_id}`

- Returns metadata (`id`, `name`, `key_prefix`, `scopes`, `is_active`, `created_at`, `last_used_at`, `expires_at`, `revoked_at`). Accessing another user's key returns `403`.

### `POST /api/v1/api-keys/{key_id}/rotate` & `DELETE /api/v1/api-keys/{key_id}`

- `rotate` revokes the previous key (`is_active=false`, `revoked_at` set), preserves historical `usage_records`, and issues a replacement secret once.
- `DELETE` revokes the key immediately (`401` on subsequent `/api/v1/predict` calls).

---

## 4. Protected Inference (`POST /api/v1/predict`)

- **Headers:** `Authorization: Bearer sk_live_<prefix>.<secret>` (requires `predict:write` scope).
- **Body (`multipart/form-data`):** `image` (PNG, JPG, JPEG, WEBP <= 16 MB), optional `model_id`.
- Records one `UsageRecord` per request (both `200` and `4xx`/`5xx`) without storing image bytes or secrets.

---

## 5. Usage Endpoints

### `GET /api/v1/usage/me?limit=20&offset=0`

- Returns `{ "total": ..., "limit": 20, "offset": 0, "records": [...] }` scoped strictly to the authenticated user (`limit` 1..100).

### `GET /api/v1/usage/me/summary`

- Returns `total_requests`, `successful_requests`, `failed_requests`, `total_usage_units`, `average_inference_time_ms`, `by_model`, and `by_api_key`.

---

## 6. Standardized Error Envelope

```json
{
  "error_code": "authentication_failed",
  "message": "Invalid API key.",
  "request_id": "6c6f65e4-9d8a-4e2d-84a6-9b48db2a1d1f",
  "detail": null
}
```
