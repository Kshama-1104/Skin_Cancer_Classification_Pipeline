# Developer Guide

## 1. Repository Layout
- `api/app/` — Deployed FastAPI + PyTorch `MobileNetV3Large` API (`1.2.6`, `POST /api/v1/predict`, `predict:write` scope).
- `backend/app/` — Earlier platform scaffold (**not** deployed to AWS staging).
- `sdks/python/`, `sdks/typescript/`, `sdks/java/` — Published `1.0.0` GA client SDKs.
- `infra/terraform/` — AWS ECS Fargate, ALB, RDS, S3, Secrets Manager, and CloudWatch stack.
- `.github/workflows/` — CI, SDK publishing, and GHCR distribution workflows.

## 2. Local Quick Commands
- **Repo validator:** `python -B scripts/validate_repo.py`
- **Pull API container (immutable digest):** `docker pull --platform linux/amd64 ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api@sha256:9f0873997ee84cb0730c59b0691be670b8c9a838bdda41eac1a428f4f7f57e36`
- **Install SDKs:**
  - Python: `pip install skin-cancer-ai`
  - TypeScript: `npm install skin-cancer-ai`
  - Java: Maven dependency `io.github.kshama-1104:skin-cancer-ai:1.0.0`

> **Research-Only Notice:** All model outputs are for academic research and educational use only — not clinical diagnoses.
