# Phase 4 Security Controls & Hardening Architecture

This document summarizes the security controls enforced by Phase 4 AWS deployment preparation ([config.py](../../api/app/core/config.py), [session.py](../../api/app/db/session.py), [storage.py](../../api/app/research/storage.py), [logging.py](../../api/app/core/logging.py), and [infra/terraform/README.md](../../infra/terraform/README.md)).

## 1. Secret Management & Log Redaction
- **Zero Static AWS Credentials in Production:** `Settings.validate_runtime_security()` blocks `S3_ACCESS_KEY_ID` / `S3_SECRET_ACCESS_KEY` when `ENVIRONMENT=production`; ECS tasks authenticate exclusively via short-lived STS `task_role_arn` roles (`api_task` and `worker_task`).
- **Pre-Boot Secret Injection:** `ecs_task_execution` injects `DATABASE_URL`, `JWT_SECRET_KEY`, and `API_KEY_PEPPER` from AWS Secrets Manager into container environment memory prior to process start; optional [secrets.py](../../api/app/core/secrets.py) supports explicit SDK lookup without logging values.
- **Log Redaction Filter:** `SensitiveDataFilter` in [logging.py](../../api/app/core/logging.py) scrubs PostgreSQL URI passwords, `Bearer` JWTs, `sk_live_` API keys, and key/value secret strings across plain and structured JSON logs.

## 2. Database & Object Storage Security
- **Mandatory PostgreSQL `sslmode=verify-full`:** Staging/production startup fails closed unless `sslmode=verify-full` and a valid PEM CA bundle (`/app/certs/rds-global-bundle.pem`) are present ([config.py](../../api/app/core/config.py), [session.py](../../api/app/db/session.py)). RDS deploys with `rds.force_ssl = 1`, `publicly_accessible = false`, and KMS storage encryption.
- **Private Encrypted S3 Bucket:** Public access blocked at bucket level, TLS-only bucket policy (`aws:SecureTransport == false` denied), KMS SSE encryption enabled, ownership (`user_id`, `job_id`) + SHA-256 verified on reads/downloads, atomic multipart upload abort on failure, and lifecycle expiration on incomplete uploads.

## 3. Process Isolation & Lease Safety
- **API vs Worker Boundary:** Production/staging API startup enforces `RESEARCH_ROLE_MODE=api` and disables embedded workers (`ENABLE_EMBEDDED_RESEARCH_WORKER=false`).
- **Child Exit Before Lease Release:** In [job_manager.py](../../api/app/research/job_manager.py), `_terminate_process_tree()` verifies `proc.poll() is not None` (`SIGTERM -> SIGKILL`); if a child process fails to exit, `_supervise_process_job()` retains the running lease until timeout expiry rather than allowing duplicate execution.

## 4. Network Isolation (Zero-NAT Beta vs NAT Production)
- **Zero-NAT Beta (`enable_nat_gateway = false`):** Reduces baseline monthly AWS cost (`~$42/mo` saved) while enforcing zero direct internet access at the ENI level: `api_sg` accepts TCP `8000` only from `alb_sg`, `worker_sg` has zero inbound rules, S3 uses a free Gateway VPC Endpoint, and RDS resides in isolated private DB subnets.
- **Private-Subnet Production (`enable_nat_gateway = true`):** Moves ECS tasks into private subnets (`assign_public_ip = false`) with zero configuration changes to application code.
