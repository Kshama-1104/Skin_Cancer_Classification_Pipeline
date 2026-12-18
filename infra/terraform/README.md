# Phase 4 AWS ECS Fargate Infrastructure (`infra/terraform`)

This Terraform stack provisions the approved **ECS Fargate (`ap-southeast-2` Sydney, `X86_64`)** topology for the Skin Cancer Classification Platform API without embedding static AWS access keys or hardcoding database/JWT secrets. Remote S3 state is configured via partial backend configuration (`backend "s3" {}` in `versions.tf` + gitignored `backend.hcl`).

## Architecture Highlights

- **Compute (`ecs.tf`):**
  - **API Service (`0.5 vCPU / 2 GiB`, `X86_64`, default):** `RESEARCH_ROLE_MODE=api`, `ENABLE_EMBEDDED_RESEARCH_WORKER=false`, ALB target group healthcheck on `/ready`, container healthcheck on `/health` (image controlled independently via `var.api_image_tag`).
  - **Worker Service (`1 vCPU / 2 GiB`, `X86_64`, `RESEARCH_WORKER_CONCURRENCY=1`):** Dedicated `python -m api.app.research.worker_daemon` supervisor with `stopTimeout = 90`, CLI `--healthcheck`, **zero inbound network rules**, and independent `var.worker_image_tag` pinning.
  - **One-Shot Migration Task (`migrate`):** Runs `alembic -c /app/api/alembic.ini upgrade head` against private RDS before rolling service deployments (image controlled independently via `var.migrate_image_tag`).
- **IAM Separation (`iam.tf`):**
  - `ecs_task_execution`: pulls ECR images and injects Secrets Manager secrets (`DATABASE_URL`, `JWT_SECRET_KEY`, `API_KEY_PEPPER`) before container start.
  - `api_task`, `worker_task` & `migrate_task`: least-privilege short-lived STS task roles; `api_task` and `worker_task` are scoped strictly to bucket prefixes (`research/jobs/*`, `models/*`), while `migrate_task` holds no research S3 access.
- **Database (`rds.tf`):**
  - Encrypted PostgreSQL 16 (`db.t4g.micro` Single-AZ default, `20 GiB gp3`, 7-day automated backups) in isolated private DB subnets (`publicly_accessible = false`), `rds.force_ssl = 1`, connected using `sslmode=verify-full` and `/app/certs/rds-global-bundle.pem`.

## Option D — On-Demand Sprint Staging (`enable_ephemeral_runtime`)

`enable_ephemeral_runtime` (default `false`, disallowed `false` in `production`) separates the stack into two clean layers:
- **Persistent Foundation (`51` resources when `enable_ephemeral_runtime = false`):** VPC, 6 subnets, route tables, IGW, S3 Gateway endpoint (`18`), 4 Security Groups + 7 standalone/ALB rules (`11`), IAM roles & policies (`9`), KMS-encrypted private S3 bucket (`6`), ECR repository + lifecycle policy (`2`), KMS CMK + alias + 3 Secrets Manager secrets (`5`). Retains ECR images, S3 artifacts/logs/research data, and encrypted app secrets at **`~$2.41/mo`** idle (`ap-southeast-2` On-Demand).
- **Ephemeral Runtime (`+21` -> `72` resources when `enable_ephemeral_runtime = true`):** ALB + target group + listener (`3`, plus `+1` HTTPS listener if `acm_certificate_arn` set), RDS subnet group + PG16 parameter group + `db.t4g.micro` instance (`3`), ECS cluster + 3 task definitions + 3 log groups + API/worker services (`9`), and 6 CloudWatch metric alarms (`6`, plus `+2` SNS resources if `alarm_email` set).

### Sprint Startup & Teardown Procedure (Staging)
1. **Plan/Deploy Foundation (`51` resources):**
   `terraform apply -var-file=<staging.tfvars> -var="enable_ephemeral_runtime=false"`
   Push container image to ECR (`repository_url` output) and populate secret values (`database_url_secret_arn`, `jwt_secret_arn`, `api_key_pepper_secret_arn` — note: wait until RDS endpoint is up in step 2 before finalizing `DATABASE_URL` with `sslmode=verify-full&sslrootcert=/app/certs/rds-global-bundle.pem`).
2. **Spin Up Sprint Runtime (`72` resources):**
   `terraform apply -var-file=<staging.tfvars> -var="enable_ephemeral_runtime=true"`
   Populate `DATABASE_URL` secret with the live `rds_endpoint` (no secrets printed), run one-shot `migrate` ECS task (`alembic upgrade head`), and scale `api_desired_count=1` (and `worker_desired_count=1` when testing research jobs).
3. **Teardown Back to Idle Foundation (`72 -> 51` resources):**
   Disable `rds_deletion_protection` first (if enabled in sprint):
   `terraform apply -var-file=<staging.tfvars> -var="enable_ephemeral_runtime=true" -var="rds_deletion_protection=false"`
   Then revert cleanly to persistent foundation only (preserves ECR images, S3 artifacts, and KMS/Secrets Manager):
   `terraform apply -var-file=<staging.tfvars> -var="enable_ephemeral_runtime=false" -var="rds_deletion_protection=false"`
   *(Wait for RDS snapshot/deletion completion; confirm `ephemeral_runtime_enabled = false` and conditional outputs = `null`.)*

## Networking Modes (`enable_nat_gateway`)

### Option A — Zero-NAT Beta (`enable_nat_gateway = false`, Default)
- **Cost savings:** Avoids `~$42/mo` NAT Gateway + VPC Interface Endpoint charges while deploying ECS tasks in public subnets (`assign_public_ip = true`) paired with a free **S3 Gateway VPC Endpoint**.
- **Security Controls:**
  - `alb_sg`: allows TCP 80/443 from `alb_ingress_cidrs` only.
  - `api_sg`: accepts TCP `8000` **strictly from `alb_sg`** (direct internet traffic to ECS task public IPs is dropped at the ENI SG).
  - `worker_sg`: has **zero ingress rules** (completely unreachable from the internet).
  - `rds_sg`: resides exclusively inside isolated private DB subnets (`10.20.20.0/24`, `10.20.21.0/24`) with ingress TCP `5432` strictly from `api_sg` and `worker_sg`.

### Option B — Hardened Private-Subnet Production (`enable_nat_gateway = true`)
- Provisions a NAT Gateway in public subnet `0`, moves both API and Worker ECS services into private subnets (`10.20.10.0/24`, `10.20.11.0/24`) with `assign_public_ip = false`, and eliminates task public IPv4 addresses (`-$7.30/mo`, `+$42/mo` NAT Gateway).

## Remote State Initialization (`backend.hcl`)

`versions.tf` intentionally defines a partial `backend "s3" {}` block so account-specific state bucket names are never hardcoded in Git. Copy `backend.hcl.example` to gitignored `backend.hcl`, populate your S3 state bucket and key, and initialize with:

```bash
cd infra/terraform
cp backend.hcl.example backend.hcl
terraform init -backend-config=backend.hcl
```

For CI or offline validation without touching remote state, run `terraform init -backend=false`.

## Pre-Cutover Commands (Run Only After Explicit Deployment Authorization)

```bash
cd infra/terraform
cp backend.hcl.example backend.hcl
cp terraform.tfvars.example terraform.tfvars
terraform init -backend-config=backend.hcl
terraform fmt -check -recursive
terraform validate
terraform test
terraform plan -var-file=terraform.tfvars.example
```
