# Phase 3 Production Hardening & Remediation Summary

This document records the engineering remediation of findings from [PHASE_3_FINAL_AUDIT.md](PHASE_3_FINAL_AUDIT.md) on branch `feature/phase-3-production-hardening`.

---

## 1. Worker Lifecycle, Leases & Heartbeat Guarantees

1. **Unique Worker Identity:** Each `ResearchJobManager` instance generates `worker-<os_pid>-<hex10>`.
2. **Database Server Clock & Leases:** On PostgreSQL, `_db_utcnow` queries `func.now()` directly so lease expiration does not drift due to host clock skew. `_claim_next_job` sets `status='running'`, `worker_id`, `started_at`, `heartbeat_at`, and `lease_expires_at = db_now + research_lease_seconds` via `FOR UPDATE SKIP LOCKED` + conditional `UPDATE ... WHERE status = 'queued' AND cancel_requested = false`.
3. **Independent Periodic Heartbeat:** While the child worker runs, the parent supervisor renews `heartbeat_at` and `lease_expires_at` every `research_heartbeat_interval_seconds` using CAS `WHERE id = :job_id AND status = 'running' AND worker_id = :worker_id`. If CAS affects `0` rows (external cancel or lease loss), the parent immediately kills the child process.
4. **Lease Recovery Guarantees & Multi-Instance Limitations:**
   - Startup and periodic `recover_stale_jobs()` only inspect rows with `lease_expires_at <= db_now` (using `SKIP LOCKED` + CAS on `(status, worker_id, heartbeat_at)`), never reclaiming jobs owned by healthy peer instances.
   - **Multi-Instance Operational Requirement:** Two API containers running against a shared PostgreSQL database **must share the same writable persistent storage volume** at `RESEARCH_STORAGE_DIR` (e.g., RWX PVC or shared host mount) so staged inputs and downloadable artifacts remain accessible regardless of which container handles submission vs polling/download. With container-local Docker named volumes per host, multi-host deployments still require shared storage.

---

## 2. Enforceable Execution Timeouts & Process Isolation

- **Architecture:** `research_worker_execution_mode="process"` (default) executes each claimed job inside a dedicated child OS process (`python -m api.app.research.worker_process`) spawned in its own process group (`start_new_session=True` on POSIX; `CREATE_NEW_PROCESS_GROUP` on Windows).
- **Termination Mechanics:** Upon hitting `research_job_timeout_seconds` or `cancel_requested`:
  1. Writes `CANCELLED` sentinel file into the private workspace and terminates (`SIGTERM` on POSIX / `proc.terminate()` on Windows).
  2. Waits up to `research_timeout_grace_seconds` (default `2.0s`).
  3. Force-kills process group / process (`SIGKILL` via `os.killpg` on POSIX / `proc.kill()` on Windows) and awaits `proc.wait()` **before** freeing the outer concurrency slot or cleaning up the workspace.
- **OS Resource Limit Caveats:**
  - Wall-clock deadline and OS process termination are enforced on both Windows and Linux Docker hosts.
  - On POSIX Linux Docker hosts, configuring `RESEARCH_PROCESS_MEMORY_LIMIT_MB` enforces `resource.setrlimit(resource.RLIMIT_AS, ...)` in the child; CPU shares and container-wide memory limits remain enforced by Docker cgroups, whereas Windows development hosts do not expose POSIX `resource.setrlimit`.

---

## 3. Storage Persistence, Quotas & Non-Blocking Validation

- **Docker Compose Volume ([api/docker-compose.yml](../../api/docker-compose.yml)):** Mounts named volume `api_research_storage:/app/api_research_storage` alongside `api_postgres_data`. Both staged queued inputs and completed artifacts survive `docker compose up -d --force-recreate api`.
- **Atomic Quotas & Rate Limits:** `submit_job` locks the owning `users` row (`FOR UPDATE` on PostgreSQL, per-user lock fallback on SQLite) before checking `research_max_user_queued_jobs`, `research_max_user_active_jobs`, and `research_max_user_artifact_bytes` (HTTP `429 quota_exceeded`), paired with `SlidingWindowRateLimiter` on compute endpoints.
- **Streaming Preflight:** Submission handlers use `await asyncio.to_thread(preflight_validate_image_zip, ...)` without creating duplicate temp directories on disk, rejecting depth `> 3` evaluation subdirectories cleanly and computing canonical `dataset_sha256`.
- **Periodic Bounded Cleanup:** `_dispatch_loop` executes `cleanup_expired_artifacts(batch_limit=research_cleanup_batch_limit)` every `research_cleanup_interval_seconds`, skipping rows attached to `queued`/`running` jobs, removing expired files safely, and pruning empty `jobs/` directories.

---

## 4. Scientific Comparison & Evaluation Fixes

- **Full Pairwise & Content-Hash Checks ([comparison_service.py](../../api/app/research/comparison_service.py)):** Verifies all $O(n^2)$ pairs and includes `EvaluationRun.dataset_sha256` in protocol signatures so differing datasets under the same user label string cannot be marked comparable.
- **Non-Finite Logits Protection ([evaluation_service.py](../../api/app/research/evaluation_service.py)):** Explicitly rejects `NaN` or `Inf` logits via `torch.isfinite(logits).all()` prior to softmax or metric aggregation.
