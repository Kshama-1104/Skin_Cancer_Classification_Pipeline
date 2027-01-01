# Performance Testing Guide (Phase 3)

## 1. Baseline Staging Measurements (`api:5` `1.2.6`, `0.5 vCPU / 2 GiB`, CPU PyTorch)
Single-request live staging observations using `skin cancer checker/1.png` (`42,250` B) — **not** a scalability benchmark:

| Target | Server Inference (ms) | Client Roundtrip (ms) |
| :--- | :---: | :---: |
| Direct AWS API (`1.2.6`) | `38.475` | `1012.82` |
| Python SDK `1.0.0` (PyPI) | `31.628` | `11530.66` *(includes first cold TLS/DNS/client setup)* |
| TypeScript SDK `1.0.0` (npm) | `34.226` | `2179.20` |
| Java SDK `1.0.0` (Maven Central) | `30.839` | `4238.33` |

## 2. Recommended Repeatable Load Matrix (Before Production)
- **Endpoints:** `/health`, `/ready`, `/api/v1/models`, `POST /api/v1/predict` (valid image, invalid image, missing/invalid key).
- **Metrics to capture:** p50 / p95 / p99 server inference latency separately from total client round-trip time, HTTP error rate (`4xx`/`5xx`), `429` rate-limit accuracy, ECS CPU/memory utilization, and RDS connection count.
- **Safety:** Use only non-identifiable test fixtures, never run load tests against production without explicit authorization, and respect configured rate limits (`60/60s` per principal, `120/60s` per IP on `/predict`).
