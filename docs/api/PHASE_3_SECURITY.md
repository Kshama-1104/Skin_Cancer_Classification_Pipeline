# Phase 3 Research Security & Authorization Controls

---

## 1. Role-Based Access Control (RBAC) & API Key Scopes

Phase 2 authorization rules are preserved without weakening `developer` restrictions:

| Role | Permitted Scopes | Research API Access |
| :--- | :--- | :--- |
| `developer` | `predict:write`, `models:read`, `usage:read` | Forbidden (`403`) on all `/api/v1/research/*` routes and `research:*` scopes |
| `researcher` | Phase 2 scopes + `research:read`, `research:write`, `research:execute` | Full access scoped to own jobs, evaluation runs, and private artifacts |
| `admin` | All `researcher` scopes + `admin:read` | Platform research access |

Endpoint scope mapping:
- `research:read`: `GET /research/enhancement/presets`, `GET /research/optimization/algorithms`, `GET /research/benchmarks`, `GET /research/jobs/{job_id}`, `GET /research/jobs/{job_id}/results`, `GET /research/jobs/{job_id}/artifacts/{artifact_id}`
- `research:write`: `POST /research/compare`, `POST /research/jobs/{job_id}/cancel`
- `research:execute`: `POST /research/enhancement`, `POST /research/enhancement/batch`, `POST /research/optimization`, `POST /research/evaluate`

Both JWT Bearer tokens and `sk_live_...` API keys are supported via `require_research_principal`, enforcing active user checks, active/unexpired API key verification, role allowlists, and exact scope enforcement. `ALLOW_UNAUTHENTICATED_PREDICT_IN_DEV` does **not** bypass research endpoints.

---

## 2. Upload, Archive & Storage Protections

Implemented in [api/app/research/security.py](../../api/app/research/security.py):
- **Archive & File Caps:** Rejects empty uploads (`400`), oversized compressed archives (`research_max_archive_bytes`, `413`), excessive uncompressed total bytes (`research_max_archive_uncompressed_bytes`, `413`), suspicious compression ratios (`> 100x` above 1 MB, `413`), excessive entry counts (`research_max_archive_files` / `research_max_opt_images` / `research_max_eval_images`, `422`), and individual files exceeding `max_upload_bytes` (`413`).
- **Path Traversal, ZipSlip & Symlink Prevention:** Rejects backslashes, colons, leading slashes, NUL bytes, hidden dotfiles (`.` prefix), parent traversal (`..`), and POSIX symlink entries (`stat.S_IFLNK`). Verifies `target.resolve().is_relative_to(dest_root)` for extraction and `safe_resolve_storage_path` for artifacts.
- **Image Content Verification:** Every archive image is decoded and validated in memory using `ImageValidationService` (magic bytes, `PIL.Image.verify()`, extension allowlist `PNG/JPG/JPEG/WEBP`, `DecompressionBombWarning` guard, max pixel & dimension bounds).
- **No Arbitrary Server Paths:** Evaluation APIs accept only registered verified `model_id` identifiers and uploaded authenticated ZIP datasets; raw local filesystem paths (`--model`, `--test-dir`) are never accepted from API payloads.
- **Ownership & Privacy:** `research_jobs`, `research_artifacts`, and `evaluation_runs` enforce `record.user_id == principal.user.id` (with `admin` override). Storage directory mode is restricted (`0o700` on POSIX), backed by persistent named Docker volume `api_research_storage`, and raw images or uploaded datasets are never logged.

---

## 3. Per-Tenant Quotas, Compute Rate Limits & Process Isolation

- **Atomic Quotas (`ResearchJobManager.submit_job`):** On PostgreSQL, acquires a row-level lock (`SELECT id FROM users WHERE id = :uid FOR UPDATE`) before counting queued jobs (`research_max_user_queued_jobs`), active running jobs (`research_max_user_active_jobs`), and non-expired retained artifact bytes (`research_max_user_artifact_bytes`), returning HTTP `429` (`quota_exceeded`) on violations without TOCTOU races.
- **Compute Rate Limiting:** `SlidingWindowRateLimiter` throttles `/research/enhancement`, `/research/enhancement/batch`, `/research/optimization`, and `/research/evaluate` (`research_rate_limit_requests` per `research_rate_limit_window_seconds`, HTTP `429` with `Retry-After`).
- **Process Resource & Isolation Guarantees / Limitations:**
  - Child execution runs in an isolated OS process (`subprocess.Popen`), allowing real OS termination (`SIGTERM` -> `SIGKILL` on Linux; `TerminateProcess` on Windows) upon wall-clock deadline or cancellation without passing DB credentials or JWT/API-key secrets to the child.
  - On POSIX Linux Docker hosts, setting `RESEARCH_PROCESS_MEMORY_LIMIT_MB` applies `resource.setrlimit(resource.RLIMIT_AS, ...)` in the child; on Windows hosts, `resource.setrlimit` is unavailable and memory is governed by OS/Docker cgroup limits rather than Python `resource`.
