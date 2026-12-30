# Phase 4 AWS ECS Fargate Deployment Guide (`ap-southeast-2`, Staging `1.2.6`)

> **Safety Notice:** Provisioning AWS resources, pushing ECR images, or running `terraform apply` requires explicit authorization. Always apply reviewed saved plans (`terraform plan -out=...`) and never commit `backend.hcl`, `*.tfvars`, `.env`, credentials, or private account IDs.
>
> **Academic Research & Non-Clinical Disclaimer:** Strictly for academic research and educational use only. Not a certified medical device and must not be used for clinical diagnosis, medical screening, or patient care. Confidence values represent model softmax probabilities on research weights, not clinical diagnostic certainty or medical risk.

---

## 1. Architecture Summary (`ap-southeast-2` Sydney, `X86_64`)

1. **Separated Containers (Current Staging API `1.2.6`; Worker/Migrate `1.2.5`):**
   - **API Service (`RESEARCH_ROLE_MODE=api`, `ENABLE_EMBEDDED_RESEARCH_WORKER=false`):** Staging runs `0.5 vCPU / 2 GiB` (`api_cpu = 512`, `api_memory = 2048`, `api_desired_count = 1`; Terraform default `api_cpu = 1024`) behind an internet-facing ALB (`drop_invalid_header_fields = true`), running FastAPI (`uvicorn --no-server-header`) for inference (`/api/v1/predict`), auth, API key management, usage tracking, and non-blocking job submission / S3 artifact streaming.
   - **Worker Service (`RESEARCH_ROLE_MODE=worker`, `RESEARCH_WORKER_CONCURRENCY=1`):** `1 vCPU / 2 GiB` private Fargate task definition with **zero inbound security-group rules**, running [worker_daemon.py](../../api/app/research/worker_daemon.py), PostgreSQL lease claiming (`FOR UPDATE SKIP LOCKED`), isolated child `subprocess.Popen` execution (allowlisted env, `_env_file=None`, bounded `readline(4096)` draining), and graceful `SIGTERM` shutdown (`stopTimeout = 90`). **Staging keeps `worker_desired_count = 0`** until worker execution is explicitly enabled.
   - **Migrations Task:** One-shot ECS Fargate task (`512 / 1024`) running `alembic -c /app/api/alembic.ini upgrade head` prior to rolling API/Worker updates (current head: `0004_rate_limit_counters`; zero schema migrations added in `1.2.5`/`1.2.6`).
   - **Version Propagation (`APP_VERSION`):** `api/Dockerfile` injects build-time `ARG APP_VERSION` / `ENV APP_VERSION`, and ECS `infra/terraform/ecs.tf` overrides `APP_VERSION = trimspace(var.api_image_tag)` on the API container so `/health` and `/openapi.json` report `"1.2.6"`.
2. **Storage, Database & TLS Pinning:**
   - **Amazon S3 (`STORAGE_BACKEND=s3`):** Private KMS-encrypted bucket via [storage.py](../../api/app/research/storage.py) (`aws:kms` CMK, public access blocked, TLS-only policy, Gateway VPC Endpoint) for `jobs/{job_id}/workspace/inputs/input.zip` and `jobs/{job_id}/artifacts/*` with streaming uploads/downloads, SHA-256 verification, ownership checks, and incomplete multipart cleanup.
   - **Amazon RDS for PostgreSQL 16 (`db.t4g.micro`, KMS encrypted):** Isolated inside private DB subnets (`publicly_accessible = false`, `deletion_protection = true`), `rds.force_ssl = 1`, verified with `sslmode=verify-full` and `/app/certs/rds-global-bundle.pem`.
   - **Pinned RDS Global CA Bundle:** `api/Dockerfile` verifies `global-bundle.pem` against SHA-256 `90a6f1a7978a1b1b096dca6c57511ca48d3b8cf052f8e704baf358f34ea2f21b` (`114` CA certs, `0444`) at image build time. Refresh and review this digest intentionally when AWS rotates the bundle.
3. **Container Hardening (`1.2.5`):**
   - Pinned base image: `python:3.11-slim@sha256:d53230baf257e695b3d3096b8bfe47bb24ebde171eb74b9d3c5164cf017849cf` (`3.11.18-slim-trixie`, `linux/amd64`).
   - Debian security updates fetched over **HTTPS** (`https://deb.debian.org`), asserting `passwd` and `login.defs` `>= 1:4.17.5-0+deb13u1` (DSA-6714-1 / `CVE-2026-150246`).
   - `dpkg --purge --force-remove-essential perl-base` removes unused `perl-base` as the final root step before `USER appuser` (zero runtime refs or reverse `Depends`), eliminating unpatched Debian `perl` source-package CVEs (`CVE-2026-151128`, `CVE-2026-151129`).
   - Published `1.2.6` (deployed on `api:5`) immutable digests: OCI index `sha256:34a2c9b20610cb38dd2af91c8b8197297b0af03f08c71e6fcf19c4f0065603c4`, `linux/amd64` manifest `sha256:edc8284aeaa31b4dcfd64114ec385abefe3450906fa5b627e08e5e5596c85872` (`443,408,237` B compressed). ECR Basic `scanOnPush`: **`CRITICAL: 0, HIGH: 4, MEDIUM: 5, UNDEFINED: 3`** (prior `1.2.5` digests preserved: `sha256:21751633...` / `sha256:94115a12...`).
4. **Secrets & Model Bootstrap:**
   - ECS `execution_role_arn` injects `DATABASE_URL`, `JWT_SECRET_KEY`, and `API_KEY_PEPPER` directly from AWS Secrets Manager (`secrets:` block), with optional SDK bootstrap in [secrets.py](../../api/app/core/secrets.py).
   - Model weights verify SHA-256 prior to registration via bundled verified checkpoint (`VIT/vit-87.88%/final_vit_pytorch.pt`, `12.48 MiB`, SHA-256 `5768d0cc2816a752db522cbae0216f22b48907f0c521004efc3c274a023b0589`) or S3 bootstrap in [model_bootstrap.py](../../api/app/services/model_bootstrap.py). Note: despite its historical `vit-87.88%` folder name, the checkpoint is a 312-key `mobilenet_v3_large` `state_dict` (`0=benign`, `1=malignant`), transparently disclosed in API metadata.
5. **Distributed Rate Limits & Quotas (`0004_rate_limit_counters`):**
   - PostgreSQL-backed atomic sliding-window counters (`RATE_LIMIT_FAIL_CLOSED=true`), with `TRUSTED_PROXY_CIDRS` set to `var.vpc_cidr` (`10.20.0.0/16`) on the API task:
     - **Auth endpoints:** `20 req / 60s` (`AUTH_RATE_LIMIT_REQUESTS` / `AUTH_RATE_LIMIT_WINDOW_SECONDS`).
     - **Prediction endpoint:** `60 req / 60s` per principal and `120 req / 60s` per IP (`PREDICT_RATE_LIMIT_REQUESTS` / `PREDICT_RATE_LIMIT_IP_REQUESTS` / `PREDICT_RATE_LIMIT_WINDOW_SECONDS`).
     - **API key management:** `10 req / 60s` (`API_KEY_RATE_LIMIT_REQUESTS` / `API_KEY_RATE_LIMIT_WINDOW_SECONDS`); max `10` active API keys per user (`MAX_ACTIVE_API_KEYS_PER_USER`).

---

## 2. Local Multi-Container Verification (Docker Compose + MinIO + PostgreSQL 16)

```bash
# Build and start PostgreSQL 16, MinIO S3, Alembic migrate, API (api role), and Worker (worker role)
docker compose -f api/docker-compose.yml up -d --build

# Check health & readiness
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/ready

# Run unit + live PostgreSQL/MinIO/Compose integration tests
api\.venv\Scripts\python.exe -m pytest -c api/pytest.ini api/tests -v

# Clean tear-down without wiping volumes (or add -v to reset)
docker compose -f api/docker-compose.yml down
```

---

## 3. Staging AWS Deployment Workflow (`ap-southeast-2`, Run Only After Approval)

```bash
# 1. Verify AWS identity (never print account IDs or session tokens) in ap-southeast-2 (Sydney)
aws sts get-caller-identity --region ap-southeast-2

# 2. Configure remote Terraform state and staging variables (both gitignored; never commit)
cd infra/terraform
cp backend.hcl.example backend.hcl
cp terraform.tfvars.example staging.tfvars
# In staging.tfvars pin:
#   environment          = "staging"
#   api_image_tag        = "1.2.6"
#   worker_image_tag     = "1.2.5"
#   migrate_image_tag    = "1.2.5"
#   api_cpu              = 512
#   api_memory           = 2048
#   api_desired_count    = 1
#   worker_desired_count = 0
terraform init -backend-config=backend.hcl
terraform fmt -check -recursive
terraform validate
terraform plan -var-file=staging.tfvars -out=stage_126.tfplan

# 3. Inspect JSON plan before applying (confirm only expected ECS task def / service changes)
terraform show -json stage_126.tfplan
terraform apply stage_126.tfplan

# 4. Populate Secrets Manager values out-of-band on fresh environments (replace placeholders)
aws secretsmanager put-secret-value --region ap-southeast-2 --secret-id skin-cancer-ai-staging/database-url --secret-string "postgresql+psycopg://skincancer:<PASSWORD>@<RDS_HOST>:5432/skin_cancer_api?sslmode=verify-full&sslrootcert=/app/certs/rds-global-bundle.pem"
aws secretsmanager put-secret-value --region ap-southeast-2 --secret-id skin-cancer-ai-staging/jwt-secret-key --secret-string "<64-char-random>"
aws secretsmanager put-secret-value --region ap-southeast-2 --secret-id skin-cancer-ai-staging/api-key-pepper --secret-string "<64-char-random>"

# 5. Build, scan, and push immutable x86_64 image to ECR (use ephemeral Docker --config)
docker build --platform linux/amd64 --build-arg APP_VERSION=1.2.6 -f api/Dockerfile -t <ECR_URL>:1.2.6 .
# Verify 0 CRITICAL in Trivy + ECR scanOnPush before rollout
# Only run migrate task when a new Alembic revision exists (1.2.5/1.2.6 stay at 0004_rate_limit_counters):
aws ecs run-task --region ap-southeast-2 --cluster skin-cancer-ai-staging-cluster --task-definition skin-cancer-ai-staging-migrate --launch-type FARGATE --network-configuration "<SUBNETS_AND_SG>"
aws ecs update-service --region ap-southeast-2 --cluster skin-cancer-ai-staging-cluster --service skin-cancer-ai-staging-api --force-new-deployment
# Keep worker_desired_count = 0 in staging unless research worker testing is explicitly authorized.
```

---

## 4. Rollback Procedure

ECS task definitions use `skip_destroy = true`, so prior revisions remain registered in ECS and prior immutable ECR tags (e.g., `1.2.3`) remain available. Both API and Worker services enable ECS deployment circuit breaker with automatic rollback.

1. **Automated Failure Rollback:** If the new API task fails `/health` or ALB `/ready` checks during rollout, the ECS circuit breaker automatically rolls the service back to the previous healthy task definition revision.
2. **Manual Terraform Rollback (Preferred — avoids state drift):**
   - Set `api_image_tag`, `worker_image_tag`, and `migrate_image_tag` in `staging.tfvars` back to the last known good immutable tag (e.g., `"1.2.3"`), keeping `api_cpu = 512` and `worker_desired_count = 0`.
   - Generate and inspect a saved plan (`terraform plan -var-file=staging.tfvars -out=rollback.tfplan`), then run `terraform apply rollback.tfplan`.
   - Verify `/health`, `/ready`, ALB target health (`healthy`), and RDS status (`available`).
3. **Database Schema Note:** `1.2.5` and `1.2.6` add **zero** Alembic migrations beyond `0004_rate_limit_counters`. Do **not** run `alembic downgrade` against staging/production databases containing live data.

---

## 5. Known Limitations (`1.2.6`)

- **`pillow==13.0.0` (`CVE-2026-137940` / `GHSA-rr9w-vmjp-9cg9`, `4.7 MEDIUM`, waived):** No upstream fix exists (`fix_versions=[]`). Double-unreachable in this service: zero `ImageMath` references across `api/app`, `skin_cancer_pipeline`, and `deploy`, and `image_service.py` strictly blocks TIFF via PNG/JPEG/WEBP magic-byte and format allowlisting.
- **Residual OS Advisories (`1.2.6` ECR Basic Scan: `CRITICAL: 0, HIGH: 4, MEDIUM: 5, UNDEFINED: 3`):** Remaining `HIGH` findings are unpatched non-reachable Debian 13 `util-linux` advisories (accepted for staging; `1.2.5` previously reported `CRITICAL: 0, HIGH: 4, MEDIUM: 2`). Zero `perl`, zero `shadow`, and zero secret findings remain. Trivy `0.76.2` reports `CRITICAL: 0` across OS and Python layers.
- **PyTorch `torch.jit.*` Deprecations:** `torch==2.13.0` emits deprecation warnings on `torch.jit.load`/`script`/`trace`; non-blocking for `1.2.6`, tracked for future migration to `torch.export`/`torch.compile`.
- **Staging TLS & CORS:** Staging currently exposes ALB `HTTP:80` restricted to a single CIDR (`acm_certificate_arn = ""`); attach an ACM certificate for `HTTPS:443` and replace the placeholder `CORS_ALLOWED_ORIGINS` value (`https://app.example.org`) before enabling external browser clients.
- **Worker Parked:** `worker_desired_count = 0` in staging; async research jobs queued while parked remain unprocessed until the worker service is scaled up.
- **SDK Publication Pending:** Python, TypeScript, and Java SDKs (`0.1.0`) pass local build/test/consumer validation on `release/1.2.5-staging` but remain **unpublished** pending PyPI, npm, and Maven Central/GPG credentials.
- **Legacy `vit-87.88%` Checkpoint Directory Name:** `VIT/vit-87.88%/final_vit_pytorch.pt` is a `mobilenet_v3_large` `state_dict` (not a ViT); keep metadata disclosures intact.
