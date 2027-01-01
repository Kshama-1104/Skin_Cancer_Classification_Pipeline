# GHCR Final Audit Report — Public API Container Distribution

- **Repository:** `Kshama-1104/Skin_Cancer_Classification_Pipeline`
- **Baseline commit:** `d96ee2f64fd7d69d977e78ffec7fdb32afa0be8a`
- **Audit branch:** `docs/ghcr-finalization` (local; not pushed or merged pending approval)
- **Package:** `ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api`

## 1. Requirement Verification Matrix

| Requirement | Result | Evidence |
| :--- | :---: | :--- |
| **Package visibility and access** | **PASS** | Anonymous Registry v2 bearer pull (`https://ghcr.io/token?service=ghcr.io&scope=repository:...:pull`) succeeded for tags, manifests, and config blobs. *(Note: `gh api /users/.../packages/...` returned `403` because the local `gh` token lacks `read:packages` scope.)* |
| **Release tags** | **PASS** | Live tags verified: `1.2.6`, `1.2.7`, and Cosign tag `sha256-7557e2e31722cbe424935966ed2850189160c92e0b6809fc0511967604389b45`. No mutable `latest` tag exists. Matching Git tags: `api-v1.2.6`, `api-v1.2.7`. |
| **Immutable digests** | **PASS** | `1.2.7`: index `sha256:7557e2e31722cbe424935966ed2850189160c92e0b6809fc0511967604389b45`, `linux/amd64` `sha256:ad3dc439b095cf40de8c205c03888ca9f3a2a2d9a359afbd7ec3c998091f881f`, attestation `sha256:2f071dfff808d41587254c33bd0a176c847f62b320e5512e9972d4d6e5a8d147`. `1.2.6`: index `sha256:9f0873997ee84cb0730c59b0691be670b8c9a838bdda41eac1a428f4f7f57e36`. |
| **Clean Docker pull** | **PASS** | Previously verified with isolated empty `--config` directory (`docker --config <empty> pull --platform linux/amd64 ...@sha256:7557e2e31722cbe424935966ed2850189160c92e0b6809fc0511967604389b45`). |
| **Container startup** | **PASS** | Non-root `appuser`, port `8000/tcp`, Docker `HEALTHCHECK=healthy`. |
| **API health** | **PASS** | Verified on `1.2.7`: `GET /health` `200` (`version: "1.2.7"`), `GET /ready` `200` (`mobilenet_v3_large_vit8788`, `cpu`), `GET /api/v1/models` `200`, unauthenticated `POST /api/v1/predict` `401`, all 8 security headers present. |
| **Security audit** | **BLOCKED (scanners unavailable)** | `8/8` GitHub Actions in `publish-ghcr.yml` pinned to full 40-char SHAs; least-privilege permissions (`permissions: {}` top-level). Local `trivy`, `syft`, `grype`, `checkov`, `pip-audit`, and `zap` are not installed on this workstation (not claimed as passed). |
| **Signature verification** | **PASS (`1.2.7`)** | Official Cosign `v3.1.7` (SHA-256 `be12bfd0f59136ea1c044edbca976a15b448a931239c58e020edc90dd6721695`): exit `0`, claims validated, transparency log verified offline, CA cert verified. (`1.2.6` remains unsigned historical.) |
| **Provenance verification** | **PASS (`1.2.7`)** | `gh attestation verify oci://... --repo Kshama-1104/Skin_Cancer_Classification_Pipeline --predicate-type https://slsa.dev/provenance/v1` → exit `0`. |
| **SBOM** | **PASS (`1.2.7`)** | `gh attestation verify oci://... --repo Kshama-1104/Skin_Cancer_Classification_Pipeline --predicate-type https://spdx.dev/Document` → exit `0` (`SPDX-2.3`, `212` packages, `subject_matches_amd64: true`). |
| **SDK compatibility** | **PASS** | Python `skin-cancer-ai==1.0.0` (PyPI), TypeScript `skin-cancer-ai@1.0.0` (npm), and Java `io.github.kshama-1104:skin-cancer-ai:1.0.0` (Maven Central) verified earlier against live staging API `1.2.6` (`POST /api/v1/predict`, `predict:write`, `mobilenet_v3_large_vit8788`). No SDKs modified or republished. |
| **Installation documentation** | **PASS** | Added [GHCR_INSTALLATION.md](GHCR_INSTALLATION.md) with anonymous/authenticated pulls, digest pinning, verification commands, env var placeholders, and troubleshooting. |
| **Deployment documentation** | **PASS** | Added [GHCR_DEPLOYMENT.md](GHCR_DEPLOYMENT.md) covering standalone Docker, Compose, sizing, health checks, logging, and digest-based rollback. |
| **CI/CD validation** | **PASS** | `.github/workflows/publish-ghcr.yml` validated (`validate_repo.py` YAML check + `8/8` full 40-char SHA pins + `verify_ghcr_consumer.py` tests `8/8 OK`). Note: `publish-ghcr.yml` already includes Cosign v3 fix merged in PR #46. |

## 2. Unchanged Components (Preserved)

- Published SDKs: Python `skin-cancer-ai==1.0.0`, TypeScript `skin-cancer-ai@1.0.0`, Java `io.github.kshama-1104:skin-cancer-ai:1.0.0`.
- Existing GHCR tags & manifests: `1.2.6` (unsigned historical), `1.2.7` (signed), and Cosign signature tag.
- AWS ECS Fargate staging (`skin-cancer-ai-staging-api:5`, `1.2.6`, `2/2 HEALTHY` across `ap-southeast-2a`/`2b`), RDS PostgreSQL (`skin-cancer-ai-staging-pg`), ALB, IAM, SGs, and Secrets Manager.
- Model architecture/weights (`MobileNetV3Large`, `final_vit_pytorch.pt`) and API contracts.

## 3. Issues Fixed in Documentation

- Fixed `README.md` `gh attestation verify` command (removed mutually exclusive `--owner` flag when `--repo` is specified; `gh` v2.106.1 rejects both together).
- Updated `README.md` GHCR section to link directly to `GHCR_INSTALLATION.md`, `GHCR_DEPLOYMENT.md`, `GHCR_RELEASE_MATRIX.md`, and `GHCR_FINAL_AUDIT_REPORT.md`, and reflect signed `api-v1.2.7` (Cosign + SLSA v1 + signed SPDX-2.3 SBOM) while preserving `api-v1.2.6` as unsigned historical.

## 4. Remaining Issues & Required Approvals

- **Vulnerability scanner gap:** `trivy` / `syft` / `grype` / `checkov` / `pip-audit` are unavailable locally; run in CI or an environment with scanners installed if a fresh CVE report is required for `1.2.7`.
- **GitHub Packages API scope:** Local `gh` token lacks `read:packages` scope (anonymous Registry v2 checks passed directly).
- **Approval required:** Pushing branch `docs/ghcr-finalization` and opening/merging a documentation PR to `main`.
- **No new GHCR release needed:** `api-v1.2.7` is already published, signed, attested, and consumer-verified.
