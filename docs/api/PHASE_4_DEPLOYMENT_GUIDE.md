# Phase 4 AWS ECS Fargate Deployment Guide

> **Safety Notice:** Phase 4 prepares deployment configuration and Infrastructure-as-Code (`infra/terraform/`) locally. **Do not provision AWS resources or run `terraform apply` without explicit authorization.**

---

## 1. Architecture Summary (`ap-south-1` Mumbai, `X86_64`)

1. **Separated Containers:**
   - **API Service (`RESEARCH_ROLE_MODE=api`, `ENABLE_EMBEDDED_RESEARCH_WORKER=false`):** `1 vCPU / 2 GiB` Fargate task behind an internet-facing ALB (`drop_invalid_header_fields = true`), running FastAPI inference (`/api/v1/predict`), auth, API key management, usage tracking, and non-blocking job submission / S3 artifact streaming.
   - **Worker Service (`RESEARCH_ROLE_MODE=worker`, `RESEARCH_WORKER_CONCURRENCY=1`):** `1 vCPU / 2 GiB` private Fargate task with **zero inbound security-group rules**, running [worker_daemon.py](../../api/app/research/worker_daemon.py), PostgreSQL lease claiming (`FOR UPDATE SKIP LOCKED`), isolated child `subprocess.Popen` execution, and graceful `SIGTERM` shutdown (`stopTimeout = 90`).
   - **Migrations Task:** One-shot ECS Fargate task running `alembic -c /app/api/alembic.ini upgrade head` prior to rolling API/Worker updates.
2. **Storage & Database:**
   - **Amazon S3 (`STORAGE_BACKEND=s3`):** Private KMS-encrypted bucket via [storage.py](../../api/app/research/storage.py) for `jobs/{job_id}/workspace/inputs/input.zip` and `jobs/{job_id}/artifacts/*` with streaming uploads/downloads, SHA-256 verification, ownership metadata checks, and stale multipart cleanup.
   - **Amazon RDS for PostgreSQL 16 (`db.t4g.micro`, KMS encrypted):** Isolated inside private DB subnets (`publicly_accessible = false`), `rds.force_ssl = 1`, verified with `sslmode=verify-full` and `/app/certs/rds-global-bundle.pem`.
3. **Secrets & Model Bootstrap:**
   - ECS `execution_role_arn` injects `DATABASE_URL`, `JWT_SECRET_KEY`, and `API_KEY_PEPPER` directly from AWS Secrets Manager (`secrets:` block), with optional SDK bootstrap in [secrets.py](../../api/app/core/secrets.py).
   - Model weights verify SHA-256 prior to registration via bundled verified checkpoint (`VIT/vit-87.88%/final_vit_pytorch.pt`, `12.48 MiB`) or S3 bootstrap in [model_bootstrap.py](../../api/app/services/model_bootstrap.py).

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

## 3. Future AWS Provisioning Workflow (Run Only After Approval)

```bash
# 1. Verify AWS identity & quotas in ap-south-1 (Mumbai)
aws sts get-caller-identity --region ap-south-1

# 2. Configure remote Terraform state and copy variables
cd infra/terraform
cp terraform.tfvars.example terraform.tfvars
terraform init
terraform fmt -check -recursive
terraform validate
terraform plan -var-file=terraform.tfvars

# 3. Apply infrastructure (requires explicit authorization)
terraform apply -var-file=terraform.tfvars

# 4. Populate Secrets Manager JSON secrets (replace placeholders out-of-band)
aws secretsmanager put-secret-value --region ap-south-1 --secret-id skin-cancer-ai-production/database-url --secret-string "postgresql+psycopg://skincancer:PASSWORD@RDS_HOST:5432/skin_cancer_api?sslmode=verify-full"
aws secretsmanager put-secret-value --region ap-south-1 --secret-id skin-cancer-ai-production/jwt-secret-key --secret-string "<64-char-random>"
aws secretsmanager put-secret-value --region ap-south-1 --secret-id skin-cancer-ai-production/api-key-pepper --secret-string "<64-char-random>"

# 5. Build & push immutable x86_64 image to ECR, then run Alembic migration task and roll ECS services
docker build --platform linux/amd64 --build-arg APP_VERSION=<IMAGE_TAG> -f api/Dockerfile -t <ECR_URL>:<IMAGE_TAG> .
aws ecr get-login-password --region ap-south-1 | docker login --username AWS --password-stdin <ECR_URL>
docker push <ECR_URL>:<IMAGE_TAG>
aws ecs run-task --region ap-south-1 --cluster skin-cancer-ai-production-cluster --task-definition skin-cancer-ai-production-migrate --launch-type FARGATE --network-configuration "..."
aws ecs update-service --region ap-south-1 --cluster skin-cancer-ai-production-cluster --service skin-cancer-ai-production-api --force-new-deployment
aws ecs update-service --region ap-south-1 --cluster skin-cancer-ai-production-cluster --service skin-cancer-ai-production-worker --force-new-deployment
```
