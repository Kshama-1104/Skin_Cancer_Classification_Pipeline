# GHCR Deployment Guide — Skin Cancer Classification AI Platform API

> **Distribution vs. Cloud Deployment:** GHCR (`ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api`) is the **public container distribution channel**. AWS ECS Fargate staging (`ap-southeast-2`) deploys separately from **AWS ECR** (`skin-cancer-ai-staging-api:1.2.6`, revision `:5`).

## 1. Standalone Local Docker Deployment

```bash
docker run -d --name skin-cancer-api \
  --restart unless-stopped \
  -p 127.0.0.1:8000:8000 \
  --memory 2g --cpus 1 \
  ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api@sha256:7557e2e31722cbe424935966ed2850189160c92e0b6809fc0511967604389b45
```

- Runs as non-root **`appuser`** (`UID` created with `useradd --system`).
- Exposes **`8000/tcp`** (bind to `127.0.0.1` locally or behind a TLS-terminating reverse proxy).
- Includes a built-in Docker `HEALTHCHECK` (`GET http://127.0.0.1:8000/health`, `interval=30s`, `timeout=5s`, `start-period=15s`, `retries=3`).
- Bundles the verified `MobileNetV3Large` checkpoint (`VIT/vit-87.88%/final_vit_pytorch.pt`, SHA-256 `5768d0cc2816a752db522cbae0216f22b48907f0c521004efc3c274a023b0589`) and AWS RDS global CA bundle (`/app/certs/rds-global-bundle.pem`).

## 2. Docker Compose Stack (Full API + PostgreSQL + MinIO + Worker)

The repository provides [api/docker-compose.yml](api/docker-compose.yml) for local multi-service development (PostgreSQL 16, MinIO object storage, Alembic `migrate` job, `api`, and `worker`):

```bash
docker compose -f api/docker-compose.yml up -d
```

To run the published GHCR image instead of building locally, override `image:` in a local compose override file (`docker-compose.override.yml`, gitignored) pinned to a verified digest:

```yaml
services:
  api:
    image: ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api@sha256:7557e2e31722cbe424935966ed2850189160c92e0b6809fc0511967604389b45
    build: !reset null
```

Never hardcode real passwords, `JWT_SECRET_KEY`, or `API_KEY_PEPPER` inside Compose files.

## 3. Resource Requirements & Storage

- **Minimum:** `512` CPU units (`0.5 vCPU`), `2 GiB` RAM (matches live AWS staging ECS task sizing).
- **Recommended for concurrent load:** `1 vCPU`, `2 GiB` RAM, CPU-only PyTorch (`OMP_NUM_THREADS=1`, `MKL_NUM_THREADS=1`).
- **Compressed image size:** `~422.9 MiB` (`443,447,166` bytes for `1.2.7`).
- **Persistent storage:** Stateless for inference requests when using S3/MinIO; mount `/app/api_research_storage` only if using local research artifact storage.

## 4. Logging & Health Monitoring

- **Health endpoint (liveness):** `GET /health` → `HTTP 200` (`status: "ok"`, `version`).
- **Readiness endpoint (DB + model):** `GET /ready` → `HTTP 200` (`ready: true`, `verified_models_count: 1`).
- **Structured JSON logs:** Set `LOG_JSON=true`. Unhandled exceptions log only `request_id` and `error_type` (never raw exception text or credentials).

```bash
docker logs --tail 50 -f skin-cancer-api
```

## 5. Updating Versions & Digest-Based Rollback

```bash
# 1. Pull and verify the new digest BEFORE stopping the running container
docker pull --platform linux/amd64 \
  ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api@sha256:<NEW_DIGEST>

# 2. Roll back instantly to a previously verified immutable digest (e.g. 1.2.7)
docker stop skin-cancer-api && docker rm skin-cancer-api
docker run -d --name skin-cancer-api --restart unless-stopped \
  -p 127.0.0.1:8000:8000 \
  ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api@sha256:7557e2e31722cbe424935966ed2850189160c92e0b6809fc0511967604389b45
```

## 6. Production Deployment Considerations

- Terminate TLS (`HTTPS:443`) at a reverse proxy or load balancer (ALB + ACM in AWS).
- Run at least 2 replicas across Availability Zones with `/ready` health checks.
- Enforce `DB_SSL_MODE=verify-full` and least-privilege PostgreSQL credentials.
- Configure explicit `CORS_ALLOWED_ORIGINS` (never `*`).
- Pin container images by immutable `@sha256:...` digest, never by mutable tags.
