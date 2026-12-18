# Phase 3 Research Services Architecture

This document describes the architecture for the five Phase 3 research modules integrated into `api/`.

---

## 1. Component Overview

```mermaid
flowchart LR
    Client["Research Client (JWT or API Key)"] --> Router["/api/v1/research/* Router"]
    Router --> SyncEnh["Single Image Enhancement (enhancement.py)"]
    Router --> CmpSvc["Protocol-Strict Comparison & Benchmarks"]
    Router --> JobMgr["ResearchJobManager (PostgreSQL + Bounded Pool)"]
    JobMgr --> PG[("PostgreSQL: research_jobs, research_artifacts, evaluation_runs")]
    JobMgr --> BatchEnh["Batch ZIP Enhancement Worker"]
    JobMgr --> OptWorker["Hybrid Metaheuristic Worker (PSO/GWO/WOA/GA/HHO)"]
    JobMgr --> EvalWorker["Checkpoint Evaluation Worker (ModelRegistry + sklearn)"]
```

---

## 2. PostgreSQL Persistence & Worker Design (No Redis/Celery)

- **Tables Added (Alembic `0002_phase3_research` + `0003_phase3_hardening`):**
  - `research_jobs`: persistent queue & execution state (`queued`, `running`, `completed`, `failed`, `cancelled`), `progress_percent`, `current_stage`, `cancel_requested`, `worker_id`, `worker_pid`, `attempt_count`, `max_attempts`, `lease_expires_at`, `expires_at`, sanitized `error_code` / `error_message`, timestamps, and JSON parameters/results.
  - `research_artifacts`: private artifact metadata (`artifact_type`, safe `filename`, `content_type`, `storage_rel_path`, `size_bytes`, `sha256_checksum`, indexed `expires_at`) linked via FK to `research_jobs` and `users`.
  - `evaluation_runs`: persisted model evaluation metrics paired with full protocol metadata (`dataset_id`, `dataset_sha256`, `num_classes`, `split_protocol`, `evaluation_split`, `preprocessing`, `stochastic_val_aug`, `checkpoint_sha256`).
  - `usage_records`: extended with `operation_type` and `job_id` FK.
- **Process-Isolated Lease Worker (`api/app/research/job_manager.py` & `worker_process.py`):**
  - Bounded `ThreadPoolExecutor(max_workers=settings.research_worker_concurrency)` supervisor pool spawning **one isolated child OS process (`python -m api.app.research.worker_process`) per active job** (`research_worker_execution_mode="process"`).
  - **Atomic Job Claiming & Server-Time Leases:** Uses PostgreSQL `func.now()` + `SELECT ... FOR UPDATE SKIP LOCKED` + conditional compare-and-swap (`WHERE id = :id AND status = 'queued' AND cancel_requested = false`), recording `worker_id` and `lease_expires_at = db_now + research_lease_seconds`.
  - **Independent Heartbeat & Lease Recovery:** Parent supervisor renews `heartbeat_at` / `lease_expires_at` every `research_heartbeat_interval_seconds` using CAS `WHERE id = :id AND status = 'running' AND worker_id = :wid`, independent of task progress callbacks. Startup and periodic `recover_stale_jobs()` only reclaim jobs whose `lease_expires_at <= db_now` using `SKIP LOCKED` + CAS on `(status, worker_id, heartbeat_at)`, protecting healthy peer instances.
  - **Enforceable Timeout & Cancellation:** When `research_job_timeout_seconds` expires or `cancel_requested` is set, parent touches the `CANCELLED` sentinel, sends `SIGTERM` / `proc.terminate()`, waits `research_timeout_grace_seconds`, and forcefully terminates the child process tree (`os.killpg(..., SIGKILL)` on Linux / `proc.kill()` on Windows) and awaits exit before freeing the concurrency slot.
  - **Persistent Storage & Bounded Periodic Cleanup:** [api/docker-compose.yml](../../api/docker-compose.yml) mounts named volume `api_research_storage` at `/app/api_research_storage`. `cleanup_expired_artifacts()` runs periodically in bounded batches (`research_cleanup_batch_limit`) skipping active `queued`/`running` jobs and pruning empty `jobs/` directories.
