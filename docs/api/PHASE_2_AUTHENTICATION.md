# Phase 2 Authentication, API Keys, RBAC & Usage Architecture

This document describes the Phase 2 implementation inside `api/app/` built atop Phase 1.

---

## 1. Database Schema (`api/app/db/models.py`)

Managed by SQLAlchemy 2.x and Alembic ([0001_phase2_auth.py](../../api/alembic/versions/0001_phase2_auth.py)):

1. **`users`**
   - `id` (`UUID` PK), `email` (`VARCHAR(320)`, unique indexed, lowercase normalized), `password_hash` (`VARCHAR(255)` Argon2id), `full_name`, `role` (`developer` | `researcher` | `admin`, check constraint), `is_active`, `is_verified`, `created_at`, `updated_at`, `last_login_at`.
2. **`refresh_token_sessions`**
   - `id` (`UUID` PK), `user_id` (FK `users.id` CASCADE), `token_hash` (unique SHA-256 hex digest), `family_id` (`UUID` indexed), `expires_at`, `revoked_at`, `created_at`, `replaced_by_id` (self-FK).
3. **`api_keys`**
   - `id` (`UUID` PK), `user_id` (FK `users.id` CASCADE), `name`, `key_prefix` (unique indexed), `key_hash` (unique HMAC-SHA256 hex digest), `scopes` (`JSON`), `is_active`, `created_at`, `last_used_at`, `expires_at`, `revoked_at`.
4. **`usage_records`**
   - `id` (`UUID` PK), `request_id`, `user_id` (FK `users.id` SET NULL), `api_key_id` (FK `api_keys.id` SET NULL), `endpoint`, `model_id`, `http_method`, `response_status`, `inference_time_ms`, `usage_units`, `created_at`.
   - Enforces `UNIQUE (request_id, endpoint)` to prevent duplicate counting on retries/middleware errors.

---

## 2. Authentication & Refresh-Token Reuse Detection (`api/app/auth/`)

- **Password Hashing:** `argon2-cffi` Argon2id (`time_cost=2, memory_cost=65536, parallelism=2`) with password strength checks (`8..128` chars, letter + digit).
- **JWT Claims:** Explicit `HS256` signing (`ALLOWED_JWT_ALGORITHMS = ("HS256",)`), validating `sub`, `role`, `type`, `jti`, `exp`, `iat`, `iss`, and `aud`.
- **Rotation & Reuse Detection:**
  - Each `POST /api/v1/auth/login` creates a `RefreshTokenSession` with a new `family_id`.
  - Each `POST /api/v1/auth/refresh` verifies the SHA-256 hash in DB, creates a successor session in the same `family_id`, and marks the old row with `revoked_at` and `replaced_by_id`.
  - Presenting an already-rotated or revoked refresh token immediately revokes every active session in `family_id`, commits that revocation, and returns `401`.
- **Rate Limiting:** Sliding-window per-IP rate limiting on `/api/v1/auth/register`, `/api/v1/auth/login`, and `/api/v1/auth/refresh` returning `429` with `Retry-After`.

---

## 3. API Key Lifecycle (`api/app/api_keys/`)

- **Format:** `<API_KEY_PREFIX><12_hex_chars>.<32_byte_urlsafe_secret>` generated via `secrets.token_hex` + `secrets.token_urlsafe`.
- **Storage:** Only `key_prefix` and `HMAC-SHA256(raw_key, API_KEY_PEPPER)` are persisted. Verification uses `hmac.compare_digest`.
- **Protection of `/api/v1/predict`:** Requires `Authorization: Bearer <api_key>` with `predict:write` scope (`ALLOW_UNAUTHENTICATED_PREDICT_IN_DEV` defaults to `false` and is forbidden in `staging`/`production`). Updates `last_used_at` and records a `UsageRecord` for both `200` and failed (`4xx`/`5xx`) requests.

---

## 4. Role-Based Access Control (RBAC)

- **Public registration:** Strictly creates `developer` accounts (`RegisterRequest` uses `extra="forbid"` to reject role fields).
- **`developer`:** Own profile, own API keys (`predict:write`, `models:read`, `usage:read`), protected prediction, own usage.
- **`researcher`:** Developer capabilities plus `research:read` scope eligibility; assigned via controlled admin process.
- **`admin`:** Controlled user listing/activation/role management (`/api/v1/admin/users`) and platform metadata usage summary (`/api/v1/admin/usage/summary`), enforced via `require_roles("admin")`.

---

## 5. Known Limitations

- Auth rate limiting currently uses an in-memory per-process sliding window (`SlidingWindowRateLimiter`); multi-worker deployments behind a load balancer will enforce limits per worker unless paired with a shared store (e.g., Redis) in a later infrastructure phase.
- Email verification (`is_verified`) is modeled in the database and controllable by admins, while outbound SMTP email dispatch is outside Phase 2 scope.
