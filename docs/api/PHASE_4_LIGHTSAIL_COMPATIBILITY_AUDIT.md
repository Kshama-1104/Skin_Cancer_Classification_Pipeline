# Phase 4 — AWS Lightsail Deployment Compatibility Audit (Corrected)

- **Audit Mode:** Read-Only Architectural, Security & Sizing Audit (no code, Dockerfiles, `.env`, Git state, or AWS resources modified)
- **Repository:** `C:\Users\2k23c\Downloads\Skin_Cancer_Classification_Pipeline`
- **Audited Branch / Commit:** `feature/phase-3-production-hardening` @ `2dd75d3202bfa73ceae30620cb3fbf994d0ca439` (`2dd75d3`)
- **Preferred Region:** Asia Pacific (Mumbai) `ap-south-1` (fallback to `ap-southeast-2` Sydney only if account restrictions block Mumbai)
- **Companion Decision Report:** [PHASE_4_ARCHITECTURE_DECISION.md](./PHASE_4_ARCHITECTURE_DECISION.md)

---

## 1. Executive Summary

The audited Phase 3 platform (`2dd75d3`) provides FastAPI HTTP endpoints, PostgreSQL 16 lease-coordinated background research jobs (`FOR UPDATE SKIP LOCKED`, `func.now()` server clock leases, atomic per-user quotas), and OS process isolation (`subprocess.Popen` + `SIGTERM`/`SIGKILL` tree termination).

**Verdict: FAIL for immediate un-refactored deployment to AWS Lightsail Container Services; PASS WITH CHANGES once storage, worker-role split, PostgreSQL TLS, and credential/secret delivery are refactored in Phase 4. When Lightsail Container tiers and lack of runtime IAM service roles are accurately factored in, Amazon ECS Fargate is recommended over Lightsail as the primary Phase 4 deployment target.**

The **primary hard blocker** is that [job_manager.py](../../api/app/research/job_manager.py) persists staged input archives (`inputs/input.zip`) and completed artifacts (`ResearchArtifact`) exclusively on local filesystem `research_storage_dir`. Because Lightsail Container Services provide only **20 GB of node-local ephemeral scratch disk**, prohibit persistent block storage attachments, and do not share local disk across nodes or separate Container Services, any container restart, redeploy, multi-node scale-out, or API/Worker service split will **lose staged jobs and break artifact downloads**. Refactoring `storage_root` into an Amazon S3 object storage abstraction (`boto3`) cleanly resolves this for both ECS Fargate and Lightsail.

---

## 2. Repository Baseline (Verified Read-Only)

| Component | Verified Observation | Source |
| :--- | :--- | :--- |
| **Git State** | Branch `feature/phase-3-production-hardening`, commit `2dd75d3`, clean working tree (`v1.0.0` untouched) | Local Git metadata |
| **Container Build** | `python:3.11-slim`, non-root `appuser`, CPU PyTorch + `scipy` + `scikit-learn`, measured image size **`2,002,370,430` bytes (~1.86 GiB)** | [api/Dockerfile](../../api/Dockerfile), `docker image inspect` |
| **Compose Topology** | Single `api` service + `postgres:16-alpine`; mounts `../VIT:/app/VIT:ro` and persistent `api_research_storage:/app/api_research_storage` | [api/docker-compose.yml](../../api/docker-compose.yml) |
| **App Lifespan** | Startup runs `InferenceService.initialize()` + `ResearchJobManager.start()` unconditionally inside the same process | [api/app/main.py](../../api/app/main.py) |
| **Worker Execution** | `ResearchJobManager` spawns one child `subprocess.Popen` (`python -m api.app.research.worker_process`) per active job (`research_worker_concurrency=2`) | [job_manager.py](../../api/app/research/job_manager.py), [worker_process.py](../../api/app/research/worker_process.py) |
| **DB & TLS Config** | `psycopg` (`psycopg3`) via SQLAlchemy 2.x with `pool_pre_ping=True`; `validate_runtime_security()` checks non-SQLite URL & secrets >= 32 chars in `production`/`staging`, **but does not require `sslmode`** and `Dockerfile` bundles no AWS RDS CA bundle | [session.py](../../api/app/db/session.py), [config.py](../../api/app/core/config.py) |
| **Migrations** | Reversible Alembic chain `0001_phase2_auth` -> `0002_phase3_research` -> `0003_phase3_hardening` | [0003_phase3_hardening.py](../../api/alembic/versions/0003_phase3_hardening.py) |
| **Auth & Quotas** | Argon2id + HS256 JWT + HMAC-SHA256 API keys (`research:read/write/execute`), `developer` blocked (`403`), atomic PostgreSQL `FOR UPDATE` per-user quotas, per-process `SlidingWindowRateLimiter` | [api_keys/service.py](../../api/app/api_keys/service.py), [router.py](../../api/app/research/router.py) |
| **Verified Weights** | `VIT/vit-87.88%/final_vit_pytorch.pt` measured **`13,085,163` bytes (~12.48 MiB)** (unmounted in `Dockerfile`; mounted via volume in `docker-compose.yml`) | [final_vit_pytorch.pt](../../VIT/vit-87.88%/final_vit_pytorch.pt) |

---

## 3. Lightsail Compatibility Matrix

Classification counts: **4 `PASS`** | **6 `PASS WITH CHANGES`** | **2 `FAIL`** | **1 `UNVERIFIED`** (13 total).

| # | Capability / Requirement | Classification | Detailed Audit Finding & Required Remediation |
| :--- | :--- | :---: | :--- |
| 1 | Separate API and worker container services | **PASS WITH CHANGES** | Lightsail supports private worker container services (omit `publicEndpoint` -> public URL returns `404`), **but** [main.py](../../api/app/main.py) unconditionally starts `ResearchJobManager` embedded in FastAPI and shares no local disk across services. Add `RESEARCH_ROLE_MODE` / `ENABLE_EMBEDDED_RESEARCH_WORKER` toggle + dedicated worker entrypoint + Amazon S3 storage. |
| 2 | Worker process isolation & timeout termination | **PASS** | `subprocess.Popen(..., start_new_session=True)` + `os.killpg(..., SIGTERM -> SIGKILL)` cleanly terminates child compute processes inside Linux containers (`python:3.11-slim`). Linux also supports optional `resource.setrlimit(RLIMIT_AS)` when `RESEARCH_PROCESS_MEMORY_LIMIT_MB` is set. |
| 3 | CPU & memory constraints (power tiers) | **PASS WITH CHANGES** | Official AWS Lightsail Container tiers provide **`Small` = `0.5 vCPU shared, 1 GB ($15/mo)`**, **`Medium` = `1 vCPU, 2 GB ($40/mo)`**, **`Large` = `2 vCPU, 4 GB ($80/mo)`**. `1 GB` (`Small`) is unsafe for bursty inference headroom (`463.7 MB` API peak) and worker subprocesses; split deployment requires **`Medium` (`$40/mo`)** for API and **`Medium` (`concurrency=1`, `$40/mo`)** or **`Large` (`concurrency=2`, `$80/mo`)** for Worker, with `OMP_NUM_THREADS=1`. |
| 4 | Persistent artifact & job storage using existing local-disk code | **FAIL** | Lightsail Container Services have **only 20 GB ephemeral scratch disk per node** and cannot attach EBS/EFS disks. Local paths under `/app/api_research_storage` in [job_manager.py](../../api/app/research/job_manager.py) are wiped on crash, scale, or redeploy. Must be replaced with Amazon S3 before cloud deployment. |
| 5 | Job recovery across restarts (with Amazon S3) | **PASS WITH CHANGES** | DB leases (`lease_expires_at`, `func.now()`, `SKIP LOCKED`, CAS) already survive container restarts safely **once** staged `input.zip` is persisted in Amazon S3 rather than container-local `workspace/inputs/input.zip` and stale cleanup removes S3 objects on expiry/cancellation. |
| 6 | PostgreSQL connectivity & TLS verification | **PASS WITH CHANGES** | Managed PostgreSQL (Lightsail Managed Databases or Amazon RDS) supports TLS using AWS regional/global RDS CA bundles, and `psycopg3` supports `sslmode=verify-full&sslrootcert=...` in `DATABASE_URL`. Code must enforce `sslmode` in `production`/`staging` inside [config.py](../../api/app/core/config.py) and bundle the AWS RDS CA certificate in [api/Dockerfile](../../api/Dockerfile). |
| 7 | Container-to-database private networking | **PASS** | Lightsail Managed Databases support Private mode reachable from same-region Lightsail services; on ECS Fargate, Amazon RDS sits in private subnets accessible exclusively via Security Groups. |
| 8 | Secure secret retrieval & IAM hygiene | **PASS WITH CHANGES** | **Lightsail does not support runtime IAM service roles, task roles, or EC2 instance profiles for containers** (`principalArn` only governs control-plane ECR private image pulls). Accessing Amazon S3 and AWS Secrets Manager from Lightsail requires dedicated **scoped, rotatable IAM user access keys** (leaving bootstrap keys in Lightsail deployment env history), whereas **ECS Fargate** injects secrets cleanly via `executionRoleArn` and supplies short-lived STS tokens via `taskRoleArn`. |
| 9 | HTTPS endpoint & custom domain support | **PASS** | Lightsail provides managed `*.cs.amazonlightsail.com` TLS + up to 4 custom domains; ECS Fargate pairs with Application Load Balancer (ALB) + AWS Certificate Manager (ACM) TLS and optional AWS WAF. |
| 10 | Health checks & graceful container shutdown | **PASS** | Health checks target `/health` and `/ready` (once verified checkpoint `final_vit_pytorch.pt` is packaged in image or fetched from S3), and `uvicorn` + `ResearchJobManager.shutdown()` handle `SIGTERM` cleanly. |
| 11 | Logs, monitoring, alarms & database backups | **PASS WITH CHANGES** | Lightsail provides real-time `GetContainerLog` merged across nodes and 7-day automatic Managed DB snapshots + PITR, **but** lacks native CloudWatch Logs retention policies, Log Insights, and Container Insights metric alarms unless an external log shipper is built. |
| 12 | GPU upgrade path & autoscaling on Lightsail | **FAIL** | Lightsail Container Services and VPS instances are strictly CPU-only (no GPU plans) and offer manual node scaling rather than queue-depth/CPU autoscaling. Any GPU PyTorch inference/training migration requires moving to ECS EC2 (`g4dn`) or EKS. |
| 13 | Account-specific `ap-south-1` availability | **UNVERIFIED** | Official AWS docs confirm Lightsail Container Services and ECS/RDS are GA in **both** `ap-south-1` (Mumbai) and `ap-southeast-2` (Sydney). Account-specific blocks in `ap-south-1` typically stem from new-account verification holds or zeroed Lightsail service quotas rather than regional support gaps, and must be checked against the live AWS account when authorized. |

---

## 4. Official AWS Capability & Pricing Verification

Verified against official AWS documentation and pricing pages (`aws.amazon.com/lightsail/pricing/`, `docs.aws.amazon.com`):

1. **Lightsail Container Service Power Tiers (Per Node / Month):**
   - `nano`: `0.25 vCPU` (shared), `512 MB` RAM — **`$7.00/mo`**
   - `micro`: `0.25 vCPU` (shared), `1 GB` RAM — **`$10.00/mo`**
   - `small`: `0.5 vCPU` (shared), `1 GB` RAM — **`$15.00/mo`**
   - `medium`: **`1 vCPU`**, **`2 GB` RAM** — **`$40.00/mo`**
   - `large`: **`2 vCPU`**, **`4 GB` RAM** — **`$80.00/mo`**
   - `xlarge`: **`4 vCPU`**, **`8 GB` RAM** — **`$160.00/mo`**
   - *Data Transfer:* Container Services include `500 GB/mo` outbound data transfer per service (pooled across nodes). Overage rates depend on region (`$0.13/GB` in `ap-south-1` Mumbai; `$0.17/GB` in `ap-southeast-2` Sydney). Lightsail virtual servers and managed database plans in `ap-south-1` and `ap-southeast-2` cut bundled transfer allowances by 50% compared to US regions.
2. **Lightsail IAM & Service Role Reality Check:**
   - Lightsail Container Services expose `ContainerServiceECRImagePullerRole.principalArn` on the control plane exclusively so Lightsail's container host agent can pull private Amazon ECR images.
   - Lightsail **does not support service roles, IAM task roles (`AWS_CONTAINER_CREDENTIALS_RELATIVE_URI`), or EC2 instance profiles (`IMDS`)** inside running containers. Container application code (`boto3`) cannot assume an IAM role automatically in Lightsail; programmatic access to Amazon S3 or AWS Secrets Manager requires IAM user access keys.
3. **Lightsail Managed PostgreSQL (`ap-south-1`):**
   - Standard `1 GB` RAM (`1 core`, `40 GB SSD`): **`$15/mo`** (**no storage encryption**).
   - Standard `2 GB` RAM (`1 core`, `80 GB SSD`): **`$30/mo`** (**encrypted at rest**).
   - High Availability `1 GB` RAM: **`$30/mo`**.

---

## 5. Resource Sizing Analysis (Measured vs Estimated)

### A. Measured Local Footprints (Windows x64, `api/.venv`, CPU PyTorch `2.15.0+cpu`)

| Measurement Target | Measured Value | Scope / Conditions |
| :--- | :--- | :--- |
| Container image `api-api:latest` | **1.86 GiB (`2,002,370,430` B)** | Full `python:3.11-slim` API + `torch` + `scipy` + `sklearn` |
| Model checkpoint `final_vit_pytorch.pt` | **12.48 MiB (`13,085,163` B)** | Binary `mobilenet_v3_large_256` state dict |
| Base Python process RSS | **27.1 MB** | Empty Python 3.11 interpreter |
| FastAPI API (no loaded model) | **394.1 MB** | App + SQLAlchemy + libraries imported |
| FastAPI API + loaded `MobileNetV3` + 1 inference | **462.7 MB** (peak **463.7 MB**) | Loaded state dict + single `512x512` `resize_crop` forward pass |
| Standalone optimization worker (`no PyTorch`) | **352.0 MB** peak | 8 × `512x512` PNGs, `hybrid_adaptive` (`pop_size=12`, `max_iter=5`) |

*Note:* Linux container RSS typically runs within ±10–15% of Windows Working Set depending on `MALLOC_ARENA_MAX` and OpenMP/MKL thread pools (`OMP_NUM_THREADS=1`).

### B. Recalculated Split Sizing & Realistic Memory Headroom

1. **API Service (`MobileNetV3` + FastAPI + Multipart Uploads):**
   - Steady-state RSS: **`~463 MB`**. Under bursty concurrent requests (multiple `512x512`–`2048x2048` image decodes, `<= 32 MB` zip uploads, SQLAlchemy pools, Python arenas), transient RSS rises to **`~650–850 MB`**.
   - `1 GB` tier (`Lightsail Small $15` / `Fargate 0.5 vCPU + 1 GB`): Leaves only `~170–370 MB` burst margin—high risk of Linux cgroup OOMKill (`Exit 137`).
   - **Recommended API Tier:** **`1 vCPU / 2 GB RAM`** (`Lightsail Medium $40/mo` or `Fargate 1 vCPU / 2 GB $37.87/mo`; optional budget `Fargate 0.5 vCPU / 2 GB $22.33/mo` in low-QPS beta) -> **`~1.15–1.5+ GB` realistic headroom**.
2. **Worker Service (Isolated `subprocess.Popen` Children):**
   - Supervisor loop (`worker_daemon`): **`~60–80 MB`**.
   - Optimization child (`no PyTorch`): **`352.0 MB` peak**; PyTorch evaluation/comparison child (`MobileNetV3` + dataset batch): *estimated* **`~450–550 MB` peak**.
   - **`research_worker_concurrency=1`:** Peak **`~620–720 MB`** (`supervisor + 1 child + decode buffers`). Fits comfortably on **`1 vCPU / 2 GB RAM`** (`Lightsail Medium $40/mo` or `Fargate 1 vCPU / 2 GB $37.87/mo`) with **`~1.25+ GB` headroom**.
   - **`research_worker_concurrency=2`:** Worst-case two simultaneous evaluation children reach **`~1.12–1.32 GB` peak** (`+` 2 CPU-heavy processes thrash on a single vCPU). Recommended sizing for `concurrency=2` is **`2 vCPU / 4 GB RAM`** (`Lightsail Large $80/mo` or `Fargate 2 vCPU / 4 GB $75.73/mo`).

---

## 6. Critical Blockers Summary (Unchanged Code Gaps)

1. **Local Filesystem Coupling (`storage_root`):** [job_manager.py](../../api/app/research/job_manager.py) writes `input.zip`, `ResearchArtifact` files, and `EvaluationRun` outputs to local disk, breaking across restarts, node scaling, and split API/Worker deployments.
2. **Single-Process API + Worker Coupling:** [main.py](../../api/app/main.py) unconditionally launches `ResearchJobManager` inside every API container.
3. **Database TLS Enforcement, Secret Bootstrap & Model Packaging:** [config.py](../../api/app/core/config.py) and [session.py](../../api/app/db/session.py) must enforce PostgreSQL `sslmode` (`verify-full` / `require`) in `staging`/`production`; [api/Dockerfile](../../api/Dockerfile) must bundle the AWS RDS CA trust bundle (`global-bundle.pem`) and verified checkpoint/S3 bootstrap; [config.py](../../api/app/core/config.py) / startup must support AWS Secrets Manager retrieval cleanly when enabled.

---

## 7. Security Assessment Summary

- **Credential Delivery (`Lightsail` vs `ECS Fargate`):** Without IAM task roles, Lightsail forces static IAM user `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` pairs in Lightsail deployment environment metadata just to call Secrets Manager or S3. ECS Fargate removes static IAM credentials completely via `executionRoleArn` (Secrets Manager pre-boot injection) and `taskRoleArn` (short-lived STS tokens for S3).
- **Database TLS & Encryption at Rest:** Enforce `sslmode=verify-full` with AWS RDS `global-bundle.pem` inside [api/Dockerfile](../../api/Dockerfile) and require KMS/storage encryption on managed PostgreSQL (`$30/mo` on Lightsail vs included on RDS `db.t4g.micro`).
- **Per-Node Rate Limiting:** `SlidingWindowRateLimiter` in [rate_limit.py](../../api/app/auth/rate_limit.py) remains process-local memory; scaling API replicas `> 1` splits buckets per task until Redis is introduced in a later phase.

---

## 8. Next Step

All cost recalculations, `ap-south-1` vs `ap-southeast-2` regional tradeoffs, Lightsail vs ECS Fargate credential/security comparisons, ordered Phase 4 tasks, and the clear architectural recommendation are detailed in [PHASE_4_ARCHITECTURE_DECISION.md](./PHASE_4_ARCHITECTURE_DECISION.md).
