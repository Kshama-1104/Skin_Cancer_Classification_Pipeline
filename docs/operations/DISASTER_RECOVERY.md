# Disaster Recovery & Incident Response Runbook (Phase 3)

## 1. Immutable Image Rollback
- **ECS (AWS ECR):** Re-pin `api_image_tag` in gitignored `staging.tfvars` to the previous known-good immutable tag (e.g., `1.2.5` or `1.2.3`) and apply a reviewed saved Terraform plan (`skip_destroy = true`, ECS circuit breaker auto-rollback enabled).
- **GHCR consumers:** Pin containers by immutable digest (`@sha256:<previous-digest>`). Never overwrite published version tags.

## 2. Database Backup & Recovery
- Automated RDS backups: `7`-day retention (`StorageEncrypted: true`, `DeletionProtection: true`).
- **Production recommendation:** Enable `MultiAZ: true` and schedule periodic restore drills to an isolated scratch instance.

## 3. Coordinated `scapi_app` Credential Rotation
1. Generate a 48-char CSPRNG password in memory (never print or log).
2. Stage `AWSPENDING` on `skin-cancer-ai-staging/database-url`.
3. Run `ALTER ROLE scapi_app WITH PASSWORD %L` via owner/master connection over TLS `verify-full`.
4. Verify a fresh `scapi_app` connection with the new password over TLS `verify-full` and confirm least-privilege role flags (`rolcanlogin=true`, `rolinherit=false`, non-superuser).
5. Promote `AWSPENDING` → `AWSCURRENT`, remove the `AWSPENDING` label, and run `aws ecs update-service --force-new-deployment`.
6. Confirm ECS `services-stable` and ALB target group `healthy`.

## 4. Log Credential Exposure Cleanup
1. Preserve non-sensitive incident metadata (task ID, stream name, rotation timestamp, CloudTrail access timestamps).
2. Only **after** credential rotation and API rollout succeed, delete the specific affected CloudWatch log stream (`aws logs delete-log-stream`).
3. Verify the stream no longer exists via `describe-log-streams`.
