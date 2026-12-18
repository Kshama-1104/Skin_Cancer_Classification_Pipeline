# Phase 4 — AWS Architecture Decision Report (`ap-south-1` Mumbai vs `ap-southeast-2` Sydney)

- **Document Status:** Pre-Implementation Planning Decision Report (Read-Only Planning — zero code modified, zero AWS resources created)
- **Repository:** `C:\Users\2k23c\Downloads\Skin_Cancer_Classification_Pipeline`
- **Baseline Commit:** `feature/phase-3-production-hardening` @ `2dd75d3`
- **Corrected Audit Baseline:** [PHASE_4_LIGHTSAIL_COMPATIBILITY_AUDIT.md](./PHASE_4_LIGHTSAIL_COMPATIBILITY_AUDIT.md)
- **Preferred Region:** `ap-south-1` (Mumbai), falling back to `ap-southeast-2` (Sydney) only if account-level AWS holds/quotas block Mumbai provisioning

---

## 1. Executive Decision & Clear Recommendation

**Recommendation: Choose Amazon ECS Fargate (`ap-south-1` Mumbai) over AWS Lightsail Container Services as the Phase 4 deployment architecture.**

Earlier estimates favored Lightsail because Lightsail `Small` and `Medium` power tiers were misstated at double their actual RAM/vCPU (`Medium` was assumed to be `2 vCPU / 4 GB` for `$40/mo`, when it is actually `1 vCPU / 2 GB` for `$40/mo`), and because Lightsail was assumed to support runtime IAM role assumption via `principalArn`. Once corrected against official AWS specifications and measured Phase 3 RSS footprints (`463.7 MB` API peak; `352.0 MB` optimization / `~450–550 MB` evaluation child peak):

1. **Corrected Split Lightsail costs nearly as much as ECS Fargate (`~$112/mo` vs `~$117–$132/mo`)** once `Medium (1 vCPU, 2 GB, $40/mo)` tiers and an encrypted Managed PostgreSQL plan (`$30/mo`) are selected to avoid OOMKill risk and unencrypted PII/diagnostic storage.
2. **Lightsail lacks runtime IAM service/task roles**, forcing long-lived IAM user `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` credentials inside deployment environment variables to access Amazon S3 and Secrets Manager.
3. **ECS Fargate (`~$117–$132/mo` in zero-NAT strict-SG beta; `~$175/mo` in private-subnet NAT production)** costs **less per compute unit (`$37.87/mo` per `1 vCPU / 2 GB` x86 task vs `$40.00/mo` Lightsail `Medium`)**, decouples vCPU from RAM (e.g., `0.5 vCPU / 2 GB` API at `$22.33/mo`), provides zero-static-secret IAM `executionRoleArn` + `taskRoleArn` authentication, delivers KMS-encrypted RDS PostgreSQL (`~$17.95/mo`), includes native CloudWatch Logs/Alarms, supports scale-to-zero / autoscaling / Fargate Spot workers, and leaves a clean upgrade path to ECS EC2 GPUs (`g4dn`).

*Note:* Every Phase 4 Python application change (S3 storage abstraction, API/worker role split, PostgreSQL `sslmode=verify-full` + RDS CA bundle, Secrets Manager bootstrap) works identically across both ECS Fargate and Lightsail (or local Docker Compose / MinIO), so ECS Fargate adds deployment-IaC cleanliness without application lock-in.

---

## 2. Regional Evaluation: `ap-south-1` (Mumbai) vs `ap-southeast-2` (Sydney)

| Evaluation Dimension | `ap-south-1` (Mumbai) — **Preferred** | `ap-southeast-2` (Sydney) — **Fallback Only** |
| :--- | :--- | :--- |
| **Service Availability** | GA for ECS Fargate, RDS PostgreSQL, Amazon S3, Secrets Manager, ALB, ECR, CloudWatch, and Lightsail Container Services & Managed DBs | GA for all listed services |
| **User / API Latency** | Lowest RTT for India-based developers & clinical researchers (~`15–40 ms`) | High cross-ocean RTT from India (~`150–180 ms`) |
| **Data Residency** | Keeps skin-lesion test archives, developer accounts, and prediction metadata inside India | Places uploaded lesion archives and PII outside India |
| **Compute & ALB Pricing** | Lower AWS rates: Fargate x86 `$0.04256/vCPU-hr` + `$0.004655/GB-hr`; ALB `$0.0225/hr` | ~12–14% higher: Fargate x86 `$0.04856/vCPU-hr` + `$0.00532/GB-hr`; ALB `$0.0252/hr` (~`+$10–$15/mo` total on ECS) |
| **Account Restriction Risk** | Previous Lightsail issue in `ap-south-1` is likely an account-level quota/verification hold rather than regional absence; ECS/RDS are typically unaffected or require a standard AWS Support quota check | Use **only** if `ap-south-1` live preflight checks fail and AWS Support declines to lift a regional account restriction |
| **Lightsail Transfer Caveat** | Standard Lightsail instances/DBs receive 50% transfer allowance; overages `$0.13/GB` | Same 50% Lightsail transfer cut; overages higher at **`$0.17/GB`** |

**Regional Decision Rule:** Deploy first to **`ap-south-1` (Mumbai)**. Before provisioning Phase 4 infrastructure later, run read-only live AWS preflight checks (`aws sts get-caller-identity`, ECS/RDS/VPC/S3 quota verification in `ap-south-1`). Trigger fallback to `ap-southeast-2` strictly if `ap-south-1` reports a hard account-level service block.

---

## 3. Recalculated Workload Sizing & Realistic Memory Headroom

Based on measured Phase 3 RSS footprints (`Windows x64`, CPU PyTorch `2.15.0+cpu`, `api-api:latest` ~`1.86 GiB`, `final_vit_pytorch.pt` ~`12.48 MiB`):

| Workload Component | Steady / Peak Measured RSS | Burst / Concurrent Margin Needed | Unsafe Tier (Too Tight) | Recommended Production / Beta Size | Realistic Free Headroom |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **API Service** (`MobileNetV3` loaded + FastAPI, `worker` disabled) | `462.7 MB` steady / `463.7 MB` peak | Concurrent multipart `<= 32 MB` uploads, image tensor decodes (`+150–300 MB`), glibc arenas (`+15%`) | `1 GB` (`Lightsail Small`) leaves `<350 MB` burst margin | **Lightsail `Medium`** (`1 vCPU, 2 GB`) or **ECS Fargate `1 vCPU, 2 GB`** *(or `0.5 vCPU, 2 GB` low-QPS beta)* | **`~1.2–1.5 GB` free** |
| **Worker Service (`concurrency=1`)** (`worker_daemon` + 1 `subprocess.Popen`) | Opt child `352.0 MB`; Eval child est. `450–550 MB` + daemon `~70 MB` | Zip extraction to `workspace`, SciPy/NumPy arrays, single PyTorch forward pass (`+100–200 MB`) | `1 GB` (`Lightsail Small`) risks OOMKill on PyTorch eval jobs | **Lightsail `Medium`** (`1 vCPU, 2 GB`) or **ECS Fargate `1 vCPU, 2 GB`** | **`~1.1–1.3 GB` free** |
| **Worker Service (`concurrency=2`)** (`worker_daemon` + 2 simultaneous `subprocess.Popen`) | 2 eval children `~900–1,100 MB` + daemon `~70 MB` + buffers `~150 MB` = **`~1.12–1.32 GB`** | CPU contention thrashing when 2 SciPy/PyTorch jobs share 1 vCPU | `1 vCPU, 2 GB` starves CPU and crowds burst RAM | **Lightsail `Large`** (`2 vCPU, 4 GB`) or **ECS Fargate `2 vCPU, 4 GB`** | **`~2.5+ GB` free** (1 vCPU/slot) |
| **PostgreSQL Database** (Auth + API keys + Usage + Research leases) | Connection pools (`pool_size` API + Worker) + indexes + WAL | Must enforce **encryption at rest** & **`sslmode=verify-full`** | Lightsail `$15` `1 GB` plan lacks storage encryption | **RDS `db.t4g.micro` (`2 vCPU, 1 GiB`)** or **`db.t4g.small` (`2 GiB`)**; **Lightsail DB `2 GB Encrypted` (`$30/mo`)** | KMS-encrypted, automated snapshots |

---

## 4. Credential Delivery & IAM Hygiene: Lightsail Access Keys vs ECS Task Roles

AWS documentation confirms **Lightsail Container Services do not support attaching custom IAM service roles, ECS task roles (`taskRoleArn`), or EC2 instance profiles (`IMDS`)** inside containers (`principalArn` applies only to Lightsail's control-plane ECR image puller, not runtime container AWS SDK calls).

### Supported Credential Delivery Options for S3 & Secrets Manager

1. **On Lightsail — Dedicated Least-Privilege IAM Users + Rotatable Access Keys + Secrets Manager Bootstrap:**
   - **Design:** Create two separate IAM Users (`app-api-lightsail`, `app-worker-lightsail`). Scope API user strictly to `s3:PutObject`/`GetObject` under `inputs/*`, read-only `s3:GetObject` under `artifacts/*`, and `secretsmanager:GetSecretValue` on the API secret ARN. Scope Worker user to `s3:GetObject` on `inputs/*`, `s3:PutObject`/`DeleteObject` on `artifacts/*`, and `secretsmanager:GetSecretValue` on the Worker secret ARN.
   - **Secret Fetch Pattern:** Application boot retrieves `DATABASE_URL`, `JWT_SECRET_KEY`, and `API_KEY_PEPPER` from AWS Secrets Manager via `boto3` so application secrets are not stored in Lightsail deployment JSON.
   - **Residual Security Gap:** The bootstrap `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` for those IAM users **must still reside in plaintext inside Lightsail Container deployment `environment` JSON**, visible in `lightsail:GetContainerServiceDeployments` history, and remain valid long-term (`AKIA...`) until manually/script-rotated via dual-key rotation every 30–90 days.
2. **On ECS Fargate — Native `executionRoleArn` + `taskRoleArn` (Zero Long-Lived Credentials):**
   - **Pre-Boot Secret Injection (`executionRoleArn`):** ECS Fargate uses `executionRoleArn` (bound to `ecs-tasks.amazonaws.com`) to pull ECR images and fetch `DATABASE_URL`, `JWT_SECRET_KEY`, and `API_KEY_PEPPER` from AWS Secrets Manager **before** the Python process starts, injecting them directly into container memory without any IAM keys on disk or in task JSON.
   - **Runtime S3 Access (`taskRoleArn`):** Separate `apiTaskRole` and `workerTaskRole` are injected via ECS task metadata (`AWS_CONTAINER_CREDENTIALS_RELATIVE_URI`). `boto3` automatically receives **short-lived AWS STS credentials (`ASIA...`, rotated every few hours)** with zero `AWS_ACCESS_KEY_ID` environment variables anywhere.

### Security Comparison Matrix

| Security Criterion | Lightsail (`Scoped Rotatable IAM User Keys`) | ECS Fargate (`executionRoleArn` + `taskRoleArn`) |
| :--- | :--- | :--- |
| **Credential Lifetime** | Long-lived `AKIA...` static IAM keys until rotated | Short-lived ephemeral `ASIA...` STS tokens (auto-refreshed) |
| **Secrets in Control-Plane History** | **Yes** — bootstrap `AWS_SECRET_ACCESS_KEY` visible in deployment config history | **No** — only secret ARNs referenced; zero credentials in task definitions |
| **Rotation Operations** | Requires custom dual-key (`2` active key slots) CI/Lambda rotation workflow | Zero operational rotation for IAM tokens; DB/JWT rotation cleanly handled via Secrets Manager + ECS force-new-deployment |
| **Blast Radius Isolation** | Separate IAM users help, but leaked env vars expose valid S3+Secrets keys from any host until revoked | Credentials are bound to task role endpoints (`169.254.170.2`) and separate per task family |
| **Secret Masking & Audit** | Application-level `boto3` fetch works, but bootstrap auth relies on static key | Native ECS `secrets:` support + CloudTrail STS role-session attribution |

---

## 5. Lightsail vs ECS Fargate Architecture & Monthly Cost Estimates (`ap-south-1` Mumbai)

All ECS rates use verified `ap-south-1` On-Demand pricing (`730 hrs/month`): Fargate Linux `x86_64` `$0.04256/vCPU-hr` & `$0.004655/GB-hr` (plus `ARM64` alternative `$0.03405/vCPU-hr` & `$0.00372/GB-hr`), ALB `$0.0225/hr` + LCU, RDS PostgreSQL `Single-AZ` `db.t4g.micro` `$0.021/hr` / `db.t4g.small` `$0.042/hr` + `gp3` (`~$0.131/GB-mo`), public IPv4 `$0.005/hr` (`$3.65/mo` per IP), NAT Gateway `$0.056/hr` (`$40.88/mo`), S3 Standard `$0.025/GB-mo`, Secrets Manager `$0.40/secret/mo`, ECR `$0.10/GB-mo`, CloudWatch Logs `$0.50/GB` ingested.

### Architecture Comparison & Cost Table (`ap-south-1` Mumbai)

| Architecture Option | Compute Sizing (`API` + `Worker`) | Database & Storage | Monthly Cost (`USD`) | Security & Operations Assessment |
| :--- | :--- | :--- | :---: | :--- |
| **1. Lightsail Split (Minimum Headroom, `concurrency=1`)** | API `Medium` (`1 vCPU, 2 GB`, `$40`) + Worker `Medium` private (`1 vCPU, 2 GB`, `$40`) | Lightsail DB `2 GB` Encrypted (`$30`) + Amazon S3 (`~$1`) + Secrets Manager (`$1.20`) | **`~$112 / mo`** | Static IAM keys in deployment env; manual scaling only; no native CloudWatch Logs/Alarms or WAF; CPU-only. *(Note: `$97/mo` only if using `$15/mo` unencrypted DB—**not recommended**).* |
| **2. Lightsail Split (`concurrency=2` Headroom)** | API `Medium` (`$40`) + Worker `Large` private (`2 vCPU, 4 GB`, `$80`) | Lightsail DB `2 GB` Encrypted (`$30`) + S3/Secrets/ECR (`~$3`) | **`~$153 / mo`** | Costs more than ECS Fargate Beta while retaining static IAM user keys and Lightsail observability gaps. |
| **3A. ECS Fargate Zero-NAT Strict-SG Beta (`x86_64`)** — **Recommended Initial Target** | API `1 vCPU, 2 GB` (`$37.87`) + Worker `1 vCPU, 2 GB` (`$37.87`, `concurrency=1`) *(or API `0.5 vCPU, 2 GB` `$22.33`)* | RDS `db.t4g.micro` KMS-encrypted + `20 GB gp3` (`~$17.95`) + S3 + Secrets Mgr + ECR + CW Logs (`~$5`) + ALB 2-AZ w/ 2 IPs (`~$25.73`) + 2 Task public IPs (`$7.30`) | **`~$132 / mo`** *(or **`~$116 / mo`** on `ARM64` or `0.5 vCPU` API)* | **Zero static IAM keys** (`executionRoleArn` + `taskRoleArn`); public subnets protected by strict Task SGs (API accepts ingress **only** from ALB SG; Worker accepts **zero inbound** traffic; RDS stays in **isolated private subnets**); native CloudWatch + ACM + WAF-ready. |
| **3B. ECS Fargate Hardened Private-Subnet Production (`x86_64`)** | API `1 vCPU, 2 GB` (`$37.87`) + Worker `1 vCPU, 2 GB` (`$37.87`) *(upgrade Worker to `2 vCPU, 4 GB` `$75.73` for `concurrency=2`)* | RDS `db.t4g.small` (`2 GiB`, KMS-encrypted, `~$33.28`) + ALB (`~$25.73`) + `1` NAT Gateway (`~$42`) + S3/SM/ECR/CW (`~$5`) | **`~$182 / mo`** *(`~$220/mo` for `concurrency=2` Worker)* | Full private-subnet isolation (tasks have **no public IPv4s**); zero internet ingress path to workloads; trivial `1`-line Terraform toggle from **3A -> 3B** when strict compliance/audit starts. |

### Explicit Cost Assumptions

1. **730 hours/month continuous uptime:** Assumes 24×7 API + 24×7 Worker (`x86_64` to match current CI/local image architecture without cross-arch PyTorch edge cases; `ARM64/Graviton` saves ~20% compute if multi-arch builds are enabled).
2. **Traffic & Storage Baseline (`Beta`):** `<= 20 GB` S3 artifact/input storage, `<= 10 GB/mo` internet egress, `<= 3` Secrets Manager entries (`$0.40` each), `~3–4 GB/mo` CloudWatch log ingestion, `1–2` retained ECR image tags (`~2–4 GB`).
3. **Single-AZ Database for Controlled Beta:** Both Lightsail `$30` and RDS `db.t4g.micro`/`small` estimates assume Single-AZ + automated daily backups. Enabling Multi-AZ HA doubles RDS compute/storage (`+$18–$33/mo`).
4. **ALB + VPC Public IPv4 Transparency:** AWS bills `$0.005/hr` (`$3.65/mo`) per active public IPv4 (2-AZ ALB ENIs consume 2 public IPs = `$7.30/mo`). Option **3A** uses 2 task public IPs (`$7.30/mo`) instead of a `$42/mo` NAT Gateway while keeping RDS isolated in private subnets; Option **3B** flips tasks to private subnets behind a NAT Gateway (`+$34.70/mo` net) with no code changes.
5. **Mumbai -> Sydney Fallback Delta:** Switching Option **3A** to `ap-southeast-2` adds `~$10–$15/mo` due to higher Fargate/ALB unit rates (`~12–14%`).
6. **Taxes Excluded:** Estimates exclude applicable Indian GST / taxes.

---

## 6. Ordered Phase 4 Implementation Plan & Dependencies (Awaiting Approval)

*No implementation will start until approved.* Once approved, work proceeds on a clean Phase 4 branch cut from `feature/phase-3-production-hardening` (`2dd75d3`):

| Order | Task | Key Scope / Target Files | Upstream Dependencies |
| :---: | :--- | :--- | :--- |
| **T1** | **Object Storage Abstraction (`S3` + Local)** | Introduce `ArtifactStorageBackend` (`LocalFilesystemStorageBackend` + `S3StorageBackend` using `boto3`, streaming upload/download, SSE-S3/KMS, multipart abort on fail) in `api/app/research/storage.py`; refactor `ResearchJobManager` & artifact download streaming in [job_manager.py](../../api/app/research/job_manager.py) and [router.py](../../api/app/research/router.py) so `input.zip` and artifacts have no local-disk cross-container dependency | None (foundation for everything else) |
| **T2** | **API / Worker Role Separation** | Add `RESEARCH_ROLE_MODE` (`all \| api \| worker`) + `ENABLE_EMBEDDED_RESEARCH_WORKER` in [config.py](../../api/app/core/config.py) & [main.py](../../api/app/main.py); create dedicated `python -m api.app.research.worker_daemon` supervisor entrypoint with `/health` / PID readiness & graceful `SIGTERM` lease release | **T1** (Worker reads/writes S3 inputs & artifacts cleanly) |
| **T3** | **PostgreSQL TLS & RDS CA Verification** | Enforce non-empty `sslmode` (`require` or `verify-full`) + CA validation in `Settings.validate_runtime_security()` for `staging`/`production` ([config.py](../../api/app/core/config.py), [session.py](../../api/app/db/session.py)); bundle AWS RDS `global-bundle.pem` cleanly in [api/Dockerfile](../../api/Dockerfile) | None (parallel with **T1/T2**) |
| **T4** | **Secrets Manager Loader & Runtime Tuning** | Add optional startup AWS Secrets Manager loader (`AWS_SECRETS_MANAGER_SECRET_ID`) in [config.py](../../api/app/core/config.py) so local `.env`, ECS `executionRoleArn` secret injection, and optional `boto3` bootstrap all work seamlessly; tune `OMP_NUM_THREADS=1`, `MKL_NUM_THREADS=1`, and verified `final_vit_pytorch.pt` packaging/S3 checksum bootstrap | **T2**, **T3** |
| **T5** | **ECS Fargate + Lightsail IaC / Manifests** | Author **primary** ECS Fargate IaC (Terraform/CDK modules: VPC with zero-NAT Beta vs private-NAT Prod toggle, ALB + ACM HTTPS, ECS API + Worker task definitions with `executionRoleArn` & `taskRoleArn`, RDS PostgreSQL 16 KMS, S3 private bucket, Secrets Manager, CloudWatch Logs + Alarms) + optional **Lightsail** fallback templates cleanly parameterized | **T1**, **T2**, **T3**, **T4** |
| **T6** | **Local Multi-Container Verification Suite** | Add integration tests (MinIO S3-compatible service + separate `api` and `worker` containers + PostgreSQL TLS + Alembic `0001->0003` + end-to-end `/predict` & `/research` job lease recovery across container restart) + update docs & pre-cutover checklist | **T1–T5** |

---

## 7. Pre-Cutover Checklist (Before Any Real AWS Provisioning)

1. Confirm target choice: **ECS Fargate (`ap-south-1` Mumbai, Option 3A Beta or 3B Private-NAT)** vs Lightsail fallback.
2. Confirm AWS account preflight in `ap-south-1` (`aws sts get-caller-identity`, VPC/ECS/RDS/S3 quotas clean).
3. Register or verify ACM TLS certificate + custom domain DNS record (optional for ALB HTTPS).
4. Provision secrets in Secrets Manager (`DATABASE_URL` with `sslmode=verify-full`, `JWT_SECRET_KEY`, `API_KEY_PEPPER`)—never commit credentials into Git.
5. Complete **T1–T6** locally and verify all Phase 1–3 tests plus Phase 4 S3/TLS/split-worker tests pass before running `terraform apply` or creating any billable AWS resource.
