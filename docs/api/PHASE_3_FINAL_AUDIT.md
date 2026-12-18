# Phase 3 Research API — Final Production-Readiness Audit

- **Repository Branch:** `feature/phase-3-research-api`
- **Audited Commit:** `6d6cc9e3a79df7fff4448298a77fca3299e1d80f` (`6d6cc9e`)
- **Audit Scope:** Read-only code, migration, container, and test-coverage inspection across `api/app/research/`, `api/app/db/`, `api/app/core/`, `api/alembic/`, `api/Dockerfile`, `api/docker-compose.yml`, and `api/tests/`.

---

## 1. Executive Summary

Phase 3 delivers all five approved research modules backed by PostgreSQL persistence (`research_jobs`, `research_artifacts`, `evaluation_runs`, plus extended `usage_records`), genuine algorithmic reuse (`skin_cancer_pipeline.optimization`, `skin_cancer_pipeline.experiment`), strict RBAC/API-key scope enforcement, archive traversal/ZIP-bomb validation, and protocol-partitioned model comparisons. While the implemented code cleanly passes all 45 unit/integration/PostgreSQL/real-model tests in a single-process test topology, an independent line-by-line audit identified **one Critical multi-instance concurrency bug**, **three High reliability/deployment/DoS risks**, and significant **multi-worker/timeout/cancellation testing gaps**.

- **Overall Verdict:** **Suitable for single-instance academic or controlled internal staging deployments** once persistent volume storage is mounted; **NOT yet ready for multi-instance or untrusted multi-tenant production traffic** until Critical and High findings below are remediated.

---

## 2. Verified Implementation Details

- **Enhancement Service ([enhancement_service.py](../../api/app/research/enhancement_service.py)):** Directly invokes `skin_cancer_pipeline.optimization.enhancement.enhance_image_array` (pure-NumPy HSV `V`-channel CLAHE + RGB pipeline) and `compute_image_quality_metrics` with deterministic seeding (`seed`, default `42`), preserving all 11 documented parameter ranges via `EnhancementParametersInput` ([schemas.py](../../api/app/research/schemas.py#L17-L33)) and loading repository HPO presets from `skin cancer metaheriquest/`.
- **Optimization Service ([optimization_service.py](../../api/app/research/optimization_service.py)):** Exposes all 7 verified optimizers (`pso`, `gwo`, `woa`, `ga`, `hho`, `hybrid_sequential`, `hybrid_adaptive`), preserves `[0, 1]^11` bounds, forwards `stagnation_patience` to `AdaptiveHybridController`, reuses `ImageEnhancementObjective` (`entropy=0.45`, `contrast=0.30`, `edge=0.25`) and `render_convergence_svg` / `run_parameter_sensitivity`, and excludes `run_enhancement_ablation` and model training.
- **Evaluation Service ([evaluation_service.py](../../api/app/research/evaluation_service.py)):** Evaluates only registered verified server-side models (`ModelRegistry.get_verified`) over staged `<class_name>/<image>` archives via deterministic `preprocess_pil_image`. Computes accuracy, macro/weighted precision/recall/F1, `CrossEntropyLoss` average loss, confusion matrix + SVG, `classification_report`, `roc_auc`, binary `sensitivity`/`specificity` (defaulting `benign` negative / `malignant` positive or explicit overrides), and ROC curve points only when all classes appear in `y_true`.
- **Comparison Service ([comparison_service.py](../../api/app/research/comparison_service.py)):** Attaches `RESEARCH_DISCLAIMER` and honest validation/split caveats, enforces `EvaluationRun` ownership, and groups runs strictly by `(dataset_id, num_classes, split_protocol, input_preprocessing, evaluation_split, stochastic_val_aug)` without blending incompatible Tracks 1–5 onto one leaderboard.
- **Database & Migrations ([models.py](../../api/app/db/models.py#L109-L252), [0002_phase3_research.py](../../api/alembic/versions/0002_phase3_research.py)):** Clean UUID PKs, `CASCADE`/`SET NULL` FKs, status/type `CHECK` constraints, composite `(user_id, created_at)` and `(status, created_at)` indexes, and reversible Alembic `upgrade`/`downgrade`.

---

## 3. Worker Reliability Findings (Audits 1 & 2)

1. **[Critical] Multi-Instance Startup Stale-Job Recovery Race ([job_manager.py](../../api/app/research/job_manager.py#L103), `recover_stale_jobs` L134–172):**
   - `ResearchJobManager.start()` calls `self.recover_stale_jobs(stale_after_seconds=0.0)`. Because `threshold == 0.0`, the grace check `if hb is not None and hb > cutoff and threshold > 0: continue` (L150) is bypassed completely.
   - If Instance A restarts (e.g., rolling deploy or auto-scaling) while Instance B is actively executing a job, Instance A reclaims **every** `status="running"` row immediately—either requeueing it into `"queued"` (triggering duplicate concurrent execution on another instance) or failing it (`"stale_job_recovered"`) if container-local `input.zip` is invisible to Instance A (`_staged_inputs_exist` L454–461).
   - Furthermore, `recover_stale_jobs` uses an unlocked `SELECT` followed by direct ORM mutations (L145–171) rather than PostgreSQL `FOR UPDATE SKIP LOCKED` or an atomic `UPDATE ... WHERE status = 'running' AND worker_id = :wid AND heartbeat_at = :hb`.
2. **[High] Timeouts Do Not Terminate Underlying Computation ([job_manager.py](../../api/app/research/job_manager.py#L390-L416)):**
   - `_run_with_timeout` executes each claimed job inside a nested single-thread `ThreadPoolExecutor` (`inner_pool`) and waits via `fut.result(timeout=self.settings.research_job_timeout_seconds)`.
   - On `FuturesTimeoutError`, `_run_with_timeout` sets `cancel_ev`, marks the DB job `failed` (`"job_timeout"`), calls `inner_pool.shutdown(wait=False)`, and releases the outer `_executor` concurrency slot. Because Python threads cannot be forcibly terminated, any C++/SciPy/PyTorch forward pass or un-instrumented loop (such as `extract_and_validate_image_zip` inside `_execute_claimed_job`) continues consuming CPU and memory in an orphaned zombie thread. Repeated timeouts can bypass `research_worker_concurrency`.
3. **[High] No Background Heartbeat During Long Steps & No Periodic Artifact Expiry Sweep ([job_manager.py](../../api/app/research/job_manager.py#L104-L198, L428-L439)):**
   - `heartbeat_at` is updated only when `on_progress` runs (`_update_progress` L428–439). Long pauses between callbacks (large `pop_size` iterations, slow image decoding, or container CPU throttling) make live jobs appear stale if `research_job_stale_seconds` is tightened.
   - `cleanup_expired_artifacts()` runs only once during `start()` (L104), so long-running processes without restarts never purge expired files on disk and retain empty `jobs/{job_id}/` directories.
4. **[Low-Medium] Atomic Claiming Assessment ([job_manager.py](../../api/app/research/job_manager.py#L336-L374)):**
   - For PostgreSQL, `_claim_next_job` combines `select(...).with_for_update(skip_locked=True)` with conditional `update(ResearchJob).where(id == candidate_id, status == "queued", cancel_requested.is_(False))`. Two healthy concurrent workers will not claim the same `queued` job at rest, and terminal jobs (`completed`, `failed`, `cancelled`) cannot be re-claimed.
   - Shutdown (`shutdown()` L118–129) signals `cancel_ev` for active futures and waits up to 5s on the dispatcher thread plus `ThreadPoolExecutor.shutdown(wait=True, cancel_futures=True)`, leaving running tasks that ignore `cancel_ev` able to delay shutdown.

---

## 4. Security Findings (Audits 3 & Resource Isolation)

1. **[High] Missing Per-User Queued Job Quota & Compute Endpoint Rate Limiting ([router.py](../../api/app/research/router.py#L239-L552), [job_manager.py](../../api/app/research/job_manager.py#L200-L245)):**
   - No per-user cap limits how many active/queued jobs (up to 32 MB ZIP each) a researcher can submit, nor is `SlidingWindowRateLimiter` applied to `/api/v1/research/*` compute routes. An authenticated user or compromised researcher API key can exhaust disk storage under `research_storage_dir` and starve the global job queue for all other users.
2. **[Medium] Event-Loop Blocking & Double Archive Decoding During Preflight ([router.py](../../api/app/research/router.py#L269-L293, L388-L407, L485-L525)):**
   - Async routes `/enhancement/batch`, `/optimization`, and `/evaluate` read up to 32 MB (`archive.read(...)`) and synchronously invoke `extract_and_validate_image_zip` inside the `async def` coroutine without `asyncio.to_thread(...)`, temporarily blocking Uvicorn's event loop on large archives, then write `input.zip` so `_execute_claimed_job` extracts/decodes every image a second time.
3. **[Verified Secure] Auth, RBAC, Scopes, Ownership, IDOR & Archive Defenses:**
   - `require_research_principal` ([dependencies.py](../../api/app/research/dependencies.py#L36-L84)) validates either HMAC-SHA256 API keys or HS256 JWTs, enforces active account/key checks, blocks `developer` (`403`) without weakening Phase 2 (`ROLE_ALLOWED_SCOPES` in [service.py](../../api/app/api_keys/service.py#L30-L50)), ignores `allow_unauthenticated_predict_in_dev`, and cleanly separates `research:read`, `research:write`, and `research:execute`.
   - Ownership checks (`job.user_id != user.id and user.role != "admin"` in `get_job_for_user` L250 and `run.user_id != current_user.id` in `compare_runs_and_benchmarks` L294) prevent IDOR across status, results, cancellation, artifact downloads, and comparisons.
   - `extract_and_validate_image_zip` ([security.py](../../api/app/research/security.py#L84-L194)) blocks ZipSlip, symlinks (`S_IFLNK`), encrypted ZIPs, traversal/hidden/Windows paths, compression ratios `> 100x` (>1 MB), declared/actual byte budgets, file counts, and invalid image magic bytes; raw filesystem paths are never accepted by API schemas.
   - `UsageService.record_request` ([usage/service.py](../../api/app/usage/service.py#L29-L70)) deduplicates on `(request_id, endpoint)` and is omitted on `/jobs/{id}`, `/results`, and artifact downloads so polling/retries never double-count usage.
4. **[Low] Minor Schema Error Verbosity ([router.py](../../api/app/research/router.py#L92, L97, L377, L483)):**
   - Wrapping Pydantic `ValidationError` via `f"...: {exc}"` surfaces Pydantic error formatting and documentation URLs in HTTP `422` detail strings; `POST /research/jobs/{job_id}/cancel` does not record a `UsageRecord` audit entry.

---

## 5. Scientific Correctness Findings (Audit 4)

1. **[Medium] Partial Pairwise Checks & Unverified Dataset Equality in Comparisons ([comparison_service.py](../../api/app/research/comparison_service.py#L244-L271, L339-L371)):**
   - `incompatible_pairs` compares `items[1:]` only against `items[0]` (L341–352), omitting pairwise incompatibility entries among later heterogeneous items `[B, C]` even though `comparable_groups` partitions them correctly.
   - User `EvaluationRun` compatibility keys on the self-declared `dataset_id` string without checking dataset content digest or `num_samples`, meaning two runs evaluated on different uploaded image sets labeled with the same `dataset_id` string will appear as `overall_comparable = True`.
2. **[Medium] Rigid Depth Expectation in Labeled ZIP Organizer ([security.py](../../api/app/research/security.py#L197-L235)):**
   - Archives with depth >= 4 (e.g., `dataset/val/benign/img.png`) unwrap only the first segment (`"dataset"`) and collapse all classes into `"val"` (L211–215), failing with `< 2` classes. Mixed-depth subfolders under one class (`benign/sub/a.png`) split classes on `parts[-2]`.
3. **[Low] Evaluation Edge-Case Hygiene ([evaluation_service.py](../../api/app/research/evaluation_service.py#L79-L83, L126-L135)):**
   - Unlike `InferenceService.predict` ([inference_service.py](../../api/app/services/inference_service.py#L96-L97)), `execute_evaluation_job` does not explicitly guard `torch.isfinite(logits).all()` prior to softmax/loss calculation, relying on `sklearn` downstream failure instead of a domain exception.
   - `_downsample_roc_points` (L79–82) maps `np.inf` ROC thresholds from `roc_curve` to `1.0`, slightly conflating the synthetic `+inf` start threshold with score `1.0`.
4. **[Verified Sound] Reused Math & Disclaimers:**
   - Enhancement parity vs `enhance_image_array`, all 11 parameter bounds, optimizer seeding, no-reference fitness math, confusion matrix alignment, binary sensitivity/specificity positive-class assignment (`malignant` positive / `benign` negative default + explicit override), missing-class `roc_auc=None` protection, and honest validation/split caveats are verified sound.

---

## 6. Deployment & Database Findings (Audit 5)

1. **[High] Missing Persistent Volume for `api_research_storage` ([api/docker-compose.yml](../../api/docker-compose.yml#L39-L42)):**
   - Only `../VIT:/app/VIT:ro` and `../models:/models:ro` are mounted to `api`, and `api_postgres_data` only backs PostgreSQL. Any container recreation (`docker compose up -d --force-recreate api`) erases staged job inputs and completed user artifacts under `/app/api_research_storage`, breaking requeued jobs and artifact downloads.
2. **[Low] Unindexed Expiry Columns & Missing Worker Readiness Telemetry:**
   - `research_jobs.expires_at` and `research_artifacts.expires_at` ([models.py](../../api/app/db/models.py#L140, L174)) lack DB indexes for periodic sweep queries.
   - `/ready` ([health.py](../../api/app/api/v1/endpoints/health.py#L38-L69)) verifies PostgreSQL and `ModelRegistry` readiness, but does not verify `research_job_manager` dispatcher liveness or writable `resolved_research_storage_dir`.
   - `api/Dockerfile` bundles `skin_cancer_pipeline` and runs cleanly as non-root `appuser` (`uvicorn ... --port 8000`); running `--workers > 1` or multiple replicas would currently trigger the Critical multi-instance startup recovery race.

---

## 7. Missing Tests (Audit 6)

| Scenario | Current Coverage Status | Gap Summary |
| :--- | :--- | :--- |
| Two concurrent workers | **Missing** | Only sequential `claim_and_run_once_for_tests` and single-manager `TestClient` tested; no multi-worker parallel claiming contention test against PostgreSQL. |
| Two API instances | **Missing** | No test running two `ResearchJobManager` instances simultaneously against PostgreSQL (would expose the `stale_after_seconds=0.0` reclaim bug). |
| Worker process crash | **Simulated only** | Tested via manual SQLite `status="running"` row insertion (`stale_after_seconds=5.0`), not an actual process termination or PostgreSQL crash test. |
| Stale-job recovery | **Partial** | Verified on SQLite with `stale_after_seconds=5.0`; `start()`'s `stale_after_seconds=0.0` multi-instance interaction untested. |
| Timeout while running | **Missing** | Zero tests verifying `research_job_timeout_seconds` expiration marks DB `failed` (`"job_timeout"`) or testing zombie thread behavior. |
| Cancellation during optimization | **Partial** | Only cancelling a `queued` job via `request_cancel` is tested; cooperative `JobCancelledSignal` mid-execution on a `running` job is untested. |
| Duplicate job execution race | **Partial** | Sequential re-claim on completed job tested; simultaneous race between two claiming threads/processes untested. |
| Cross-user artifact access | **Covered (minor gap)** | HTTP `403` verified for `/jobs/{id}`, `/artifacts/{aid}`, and `/compare`; HTTP-level `403` assertions for `/results` and `/cancel` omitted (covered via unit `get_job_for_user`). |
| ZIP extraction attacks | **Unit-only** | ZipSlip, symlinks, file count, bad extension, and oversized bytes tested directly on `security.py`, not via HTTP `POST` routes nor true high-ratio compressed stream decompression mid-read. |
| Database interruption | **Missing** | No test simulating transient PostgreSQL connection loss during `_update_progress` or completion commit. |

---

## 8. Ranked Issues Summary

| Severity | Issue | Location |
| :--- | :--- | :--- |
| **Critical** | Startup `recover_stale_jobs(stale_after_seconds=0.0)` unconditionally reclaims live jobs running on other instances without locking/CAS | [job_manager.py#L103](../../api/app/research/job_manager.py#L103), [L134-L172](../../api/app/research/job_manager.py#L134-L172) |
| **High** | `ThreadPoolExecutor` timeout marks DB `failed` without terminating active CPU/C++ computation, leaking worker threads past concurrency cap | [job_manager.py#L400-L416](../../api/app/research/job_manager.py#L400-L416) |
| **High** | Missing persistent Docker named volume for `/app/api_research_storage` loses staged inputs & artifacts across container recreations | [api/docker-compose.yml#L39-L42](../../api/docker-compose.yml#L39-L42) |
| **High** | No per-user active/queued job quota or compute rate limit (disk/queue DoS risk); no background heartbeat updater thread | [router.py#L239-L552](../../api/app/research/router.py#L239-L552), [job_manager.py#L428-L439](../../api/app/research/job_manager.py#L428-L439) |
| **Medium** | Double ZIP decompression and blocking sync PIL parsing inside `async def` submission handlers | [router.py#L269-L293](../../api/app/research/router.py#L269-L293), [L388-L407](../../api/app/research/router.py#L388-L407), [L485-L525](../../api/app/research/router.py#L485-L525) |
| **Medium** | `compare_runs_and_benchmarks` checks pairs only against `items[0]` and trusts self-reported `dataset_id` strings without content/sample checks | [comparison_service.py#L244-L271](../../api/app/research/comparison_service.py#L244-L271), [L339-L371](../../api/app/research/comparison_service.py#L339-L371) |
| **Medium** | Artifact TTL cleanup runs only on startup (`start()`), leaving expired files in long-running processes and empty `jobs/` folders | [job_manager.py#L104](../../api/app/research/job_manager.py#L104), [L174-L198](../../api/app/research/job_manager.py#L174-L198) |
| **Medium** | Labeled dataset organizer breaks on depth >= 4 wrappers or nested class subdirectories | [security.py#L197-L235](../../api/app/research/security.py#L197-L235) |
| **Medium** | Missing explicit `torch.isfinite(logits).all()` guard before softmax/loss in evaluation loop | [evaluation_service.py#L126-L135](../../api/app/research/evaluation_service.py#L126-L135) |
| **Low** | Missing worker/storage readiness telemetry in `/ready`; unindexed `expires_at`; verbose Pydantic errors; no `GET /research/jobs` list route | [health.py#L38-L69](../../api/app/api/v1/endpoints/health.py#L38-L69), [models.py#L140](../../api/app/db/models.py#L140), [router.py#L92](../../api/app/research/router.py#L92) |

---

## 9. Production-Readiness Verdict

**Conditional Fail for Multi-Instance / Production Deployment.**
Passing the 45 single-node tests verifies functional correctness of single-process workflows, enhancement parity, metric math, auth/RBAC enforcement, and PostgreSQL schema migrations, **not** multi-worker resilience or runaway-compute isolation. Single-instance controlled deployments can operate after mounting persistent volume storage; production horizontal scaling requires the fixes below first.

---

## 10. Recommended Remediation Before Phase 4

1. **Fix Stale-Job Recovery & Multi-Worker Heartbeats:** Replace `stale_after_seconds=0.0` in `start()` with `stale_after_seconds=self.settings.research_job_stale_seconds`, add a lightweight periodic heartbeat loop while a job runs, and claim/reclaim stale rows atomically using `FOR UPDATE SKIP LOCKED` + compare-and-swap on `(status, worker_id, heartbeat_at)`.
2. **Enforce True Process Isolation for Timeouts:** Execute heavy optimization, batch enhancement, and model evaluation inside an isolated subprocess (`multiprocessing` / `ProcessPoolExecutor` or dedicated worker container) so exceeding `research_job_timeout_seconds` forcefully terminates the child process (`SIGTERM`/`SIGKILL`) and reclaims CPU/RAM immediately.
3. **Add Persistent Volume & Periodic Artifact Sweep:** Mount a shared Docker volume (`research_storage:/app/api_research_storage`) in `api/docker-compose.yml`, index `expires_at`, and trigger `cleanup_expired_artifacts()` periodically alongside empty directory pruning.
4. **Bound Per-User Queues & Offload Preflight I/O:** Enforce a configurable max active/queued jobs per user + compute rate limiter, validate ZIPs via `asyncio.to_thread`, and extract once cleanly instead of twice.
5. **Harden Comparison & Close Testing Gaps:** Store a dataset archive/sample SHA-256 fingerprint on `EvaluationRun`, compute full $O(n^2)$ pairwise incompatibility checks in `/compare`, and add automated integration tests for two-worker PostgreSQL claiming, mid-run cancellation, real timeout termination, mid-stream ZIP bombs, and simulated DB disconnect recovery.

---

## Remediation Addendum (`feature/phase-3-production-hardening`)

All Critical, High, and Medium findings above were addressed on `feature/phase-3-production-hardening` (Alembic `0003_phase3_hardening`). See [PHASE_3_HARDENING_AUDIT.md](PHASE_3_HARDENING_AUDIT.md) for verified two-worker PostgreSQL leases, OS subprocess termination evidence, Docker persistent-volume checks, and remaining multi-instance operational requirements.
