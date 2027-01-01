# Security Hardening Guide (Phase 3)

## 1. Implemented & Verified Controls (`api/app/` `1.2.6`)
- **Authentication & API-key scopes:** `POST /api/v1/predict` requires `Authorization: Bearer <api_key>` with `predict:write` scope (`403` on missing scope, `401` on invalid/revoked/expired keys).
- **Constant-time HMAC-SHA256 verification:** Raw keys are never persisted; rotation preserves and re-validates scopes against `ROLE_ALLOWED_SCOPES`.
- **Database least privilege:** Runtime API connects as `scapi_app` (`LOGIN`, `NOINHERIT`, no DDL, TLS `1.3` `verify-full`); owner role `skincancer` separated for migrations.
- **Container hardening:** Pinned `python:3.11-slim` digest, `shadow` security upgrade, `perl-base` purged, non-root `appuser`, `uvicorn --no-server-header`, pinned RDS CA bundle SHA-256.
- **HTTP security headers:** `x-content-type-options: nosniff`, `x-frame-options: DENY`, `referrer-policy: no-referrer`, strict CSP, `permissions-policy`.
- **Rate limiting:** Fail-closed PostgreSQL atomic sliding-window counters (`0004_rate_limit_counters`).
- **Exception hygiene:** Always normalize `postgresql+psycopg://` → `postgresql://` and log only `type(exc).__name__` (never raw DSNs or tracebacks).

## 2. Distinction Between Codebase Trees
- **`api/app/`:** Deployed AWS staging API (`POST /api/v1/predict`, scope-enforced).
- **`backend/app/`:** Earlier scaffold (**not** deployed to AWS staging).

## 3. Approval-Required AWS Hardening
- Provision ACM certificate, `HTTPS:443` listener, `80 -> 443` redirect, and real `CORS_ALLOWED_ORIGINS`.
- Rebuild base image when Debian releases patches for the `4` non-reachable `util-linux` HIGH findings.
