# GHCR Installation Guide — Skin Cancer Classification AI Platform API

> **Research Disclaimer:** Strictly for academic research and educational use only. Not a certified medical device and must not be used for clinical diagnosis, medical screening, or patient care. The bundled model (`mobilenet_v3_large_vit8788`) is **`MobileNetV3Large`** (`0 = benign`, `1 = malignant`), **not** a Vision Transformer.

## 1. Package Overview

- **Registry:** GitHub Container Registry (`ghcr.io`)
- **Package:** `ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api`
- **Repository:** `https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline`
- **Visibility:** **Public** (verified via anonymous Registry v2 bearer pull)
- **Platform:** `linux/amd64`
- **Runtime User:** `appuser` (non-root)
- **Exposed Port:** `8000/tcp`
- **License:** Apache-2.0

## 2. Available Verified Versions

| Version | Tag | Immutable Index Digest | Supply-Chain Status |
| :--- | :--- | :--- | :--- |
| **`1.2.7`** *(Recommended)* | `:1.2.7` | `sha256:7557e2e31722cbe424935966ed2850189160c92e0b6809fc0511967604389b45` | Cosign keyless signed + SLSA v1 provenance + signed SPDX-2.3 SBOM |
| **`1.2.6`** *(Historical)* | `:1.2.6` | `sha256:9f0873997ee84cb0730c59b0691be670b8c9a838bdda41eac1a428f4f7f57e36` | Unsigned Buildx OCI manifests only *(matches current AWS staging ECS `api:5`)* |

No mutable `latest` tag is published. Always prefer **digest-pinned** references for reproducible deployments.

## 3. Prerequisites

- Docker Desktop or Docker Engine `>= 24.0` (with `linux/amd64` execution or emulation).
- Optional for cryptographic verification:
  - [Sigstore Cosign](https://github.com/sigstore/cosign) (`v3.x` recommended).
  - [GitHub CLI (`gh`)](https://cli.github.com/) (`>= 2.60`).

## 4. Pull Commands

### Anonymous Pull (Public — No Token Required)

```bash
# Recommended: digest-pinned pull for signed release 1.2.7
docker pull --platform linux/amd64 \
  ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api@sha256:7557e2e31722cbe424935966ed2850189160c92e0b6809fc0511967604389b45

# By version tag
docker pull --platform linux/amd64 \
  ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api:1.2.7
```

### Authenticated Pull (Optional — Corporate Rate Limits / Mirrors)

```bash
echo "$GITHUB_PAT" | docker login ghcr.io -u <github-username> --password-stdin
docker pull --platform linux/amd64 \
  ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api@sha256:7557e2e31722cbe424935966ed2850189160c92e0b6809fc0511967604389b45
```

A classic PAT with `read:packages` scope is sufficient if authentication is ever required. Never pass tokens directly on the command line or commit them to Git.

## 5. Verify Signature, Provenance & SBOM (`1.2.7+`)

```bash
IMG="ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api@sha256:7557e2e31722cbe424935966ed2850189160c92e0b6809fc0511967604389b45"

# 1. Cosign keyless signature + Rekor transparency log
cosign verify "$IMG" \
  --certificate-identity-regexp '^https://github\.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/\.github/workflows/publish-ghcr\.yml@refs/tags/api-v[0-9]+\.[0-9]+\.[0-9]+$' \
  --certificate-oidc-issuer 'https://token.actions.githubusercontent.com'

# 2. GitHub OIDC-signed SLSA v1 provenance
gh attestation verify "oci://$IMG" \
  --repo Kshama-1104/Skin_Cancer_Classification_Pipeline \
  --predicate-type https://slsa.dev/provenance/v1

# 3. GitHub OIDC-signed SPDX-2.3 SBOM
gh attestation verify "oci://$IMG" \
  --repo Kshama-1104/Skin_Cancer_Classification_Pipeline \
  --predicate-type https://spdx.dev/Document

# 4. Repository fail-closed consumer verifier (zero third-party Python deps)
python scripts/verify_ghcr_consumer.py \
  --digest sha256:7557e2e31722cbe424935966ed2850189160c92e0b6809fc0511967604389b45 \
  --expected-commit 7bce4eff8fbb4c33372d21157ceda9b4d4317625 \
  --expected-version 1.2.7
```

## 6. Run Locally & Health Check

```bash
docker run -d --name skin-cancer-api \
  -p 127.0.0.1:8000:8000 \
  ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api@sha256:7557e2e31722cbe424935966ed2850189160c92e0b6809fc0511967604389b45

# Wait for built-in HEALTHCHECK
docker inspect --format '{{.State.Health.Status}}' skin-cancer-api

# Check public endpoints
curl -sf http://127.0.0.1:8000/health
curl -sf http://127.0.0.1:8000/ready
curl -sf http://127.0.0.1:8000/api/v1/models
```

## 7. Key Environment Variables (Placeholders Only)

| Variable | Purpose | Default / Example |
| :--- | :--- | :--- |
| `ENVIRONMENT` | Runtime mode | `development` / `staging` / `production` |
| `APP_VERSION` | Reported API version | Set at build time (`1.2.7`) |
| `DATABASE_URL` | SQLAlchemy PostgreSQL DSN | `postgresql+psycopg://USER:PASS@HOST:5432/DB` |
| `DB_SSL_MODE` | PostgreSQL TLS mode | `verify-full` (recommended in cloud) |
| `DB_SSL_ROOT_CERT` | CA bundle path | `/app/certs/rds-global-bundle.pem` (bundled) |
| `JWT_SECRET_KEY` | JWT signing secret (`>=32` chars) | `<CHANGE_ME>` |
| `API_KEY_PEPPER` | HMAC-SHA256 API-key pepper (`>=32` chars) | `<CHANGE_ME>` |
| `CORS_ALLOWED_ORIGINS` | Explicit comma-separated origins | `https://your-frontend.example` (never `*`) |
| `TORCH_DEVICE` | Inference device | `cpu` |
| `LOG_JSON` | Structured JSON logging | `true` |

## 8. Authenticated Prediction Example

`POST /api/v1/predict` requires an API key with **`predict:write`** scope. Unauthenticated requests return `HTTP 401`.

```bash
curl -X POST http://127.0.0.1:8000/api/v1/predict \
  -H "Authorization: Bearer <YOUR_API_KEY>" \
  -F "image=@/path/to/sample.png"
```

## 9. Shutdown & Cleanup

```bash
docker stop skin-cancer-api
docker rm skin-cancer-api
```

## 10. Troubleshooting

- **`no matching manifest`:** Pass `--platform linux/amd64` on Apple Silicon / ARM64 hosts.
- **`HTTP 401` on `/api/v1/predict`:** Expected when no valid `Authorization: Bearer <api_key>` with `predict:write` scope is supplied.
- **`gh attestation verify` flag error:** Do **not** pass both `--owner` and `--repo`; pass `--repo Kshama-1104/Skin_Cancer_Classification_Pipeline` only.
- **`1.2.6` fails signature check:** Expected — `1.2.6` is an unsigned historical release. Use `1.2.7` (`sha256:7557e2e31722cbe424935966ed2850189160c92e0b6809fc0511967604389b45`) for verified signatures and attestations.
