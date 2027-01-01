# Phase 2.6 to Phase 5 Baseline Audit

> **Reconciliation Note (`2027-01-01`):** Historical baseline originally captured at `577edf232247212c40a2e8f1f2efffc463ab4036` (post-PR #39). Current verified `origin/main` is **`e810372c6276ae13eaffefb2023c4b25f69184f0`** (post-PR #50 & PR #51). See [`PHASE_2_6_TO_5_EXECUTION_TRACKER.md`](PHASE_2_6_TO_5_EXECUTION_TRACKER.md) for current milestone statuses and post-merge CI evidence. Live AWS ECS/RDS/ALB/CloudWatch state below reflects historical audit points and should be revalidated before any production change.

- **Audit Date (UTC):** `2027-01-01`
- **Repository:** `Kshama-1104/Skin_Cancer_Classification_Pipeline`
- **Original Baseline `origin/main` (historical):** `577edf232247212c40a2e8f1f2efffc463ab4036` (includes merged PR #39)
- **Current Verified `origin/main`:** `e810372c6276ae13eaffefb2023c4b25f69184f0` (includes merged PRs #39–#51)
- **Historical AWS Staging Snapshot (`ap-southeast-2`, needs revalidation before prod changes):** `skin-cancer-ai-staging-api:5` (`ACTIVE`), `skin-cancer-ai-staging-worker:3` (`ACTIVE`, `desired=0`, `running=0`).

## 1. Completed Milestones & Supporting Evidence

| Milestone | Status | Verified Evidence |
| :--- | :---: | :--- |
| Deployed API `1.2.6` (`api/app/`) | **DONE** | Live on ECS Fargate `ap-southeast-2`, `APP_VERSION=1.2.6`, `MobileNetV3Large` (`mobilenet_v3_large_vit8788`, `0=benign`, `1=malignant`). |
| PostgreSQL `scapi_app` separation + rotation | **DONE** | `LOGIN`, `NOINHERIT`, TLS `1.3` `verify-full`, rotated & verified (`acb2a512-1c15-4c1b-a363-7a44044cfa85`), exposed CloudWatch stream deleted. |
| Python SDK `1.0.0` GA (PyPI) | **DONE** | Published via OIDC Trusted Publishing (run `52831736428`), clean consumer install verified. |
| TypeScript SDK `1.0.0` GA (npm) | **DONE** | Published via `npm stage publish` with Sigstore provenance, clean consumer install verified. |
| Java SDK `1.0.0` GA (Maven Central) | **DONE** | Published GPG-signed (RSA-4096), all 9 repo files HTTP `200`, clean empty-repo Temurin 17 install verified. |
| Four-way live staging `POST /api/v1/predict` | **DONE** | Direct API (`HTTP 200`), Python `1.0.0`, TypeScript `1.0.0`, Java `1.0.0` all returned `mobilenet_v3_large_vit8788` / `malignant` / `0.728702`; temp key revoked (`HTTP 401`); temp QA user deactivated & locked; SG restored exact match. |
| Phase 2 / 2.1 / 2.2 / 2.3 GHCR `1.2.6` | **DONE** | Published via `api-v1.2.6` tag (run `53145911933`), digest `sha256:9f0873997ee84cb0730c59b0691be670b8c9a838bdda41eac1a428f4f7f57e36`, anonymous pull & `/health` + `/ready` verified. *(Unsigned Buildx OCI attestations only — no Cosign signature.)* |
| Phase 2.4 Digest-pinned README (PR #38) | **DONE** | Merged into `main` (`bed5f09`). |
| Phase 2.5 Keyless Signing Workflow (PR #39) | **DONE** | Merged into `main` (`577edf2`): `id-token: write`, `attestations: write`, `actions/attest-build-provenance@v4.2.2`, `sigstore/cosign-installer@v4.1.4`, release-tag-only validation (`GITHUB_REF_TYPE == "tag"` and `GITHUB_REF == "refs/tags/${API_TAG}"`). |

## 2. Incomplete / Approval-Gated Milestones

1. **Phase 2.6 — First Signed GHCR Release (`api-v1.2.7`):** **Awaiting explicit approval** to create and push annotated tag `api-v1.2.7` on `577edf232247212c40a2e8f1f2efffc463ab4036`.
2. **Phase 2.7 — Independent Consumer Verification of Signed `api-v1.2.7`:** Blocked on Phase 2.6 release tag push.
3. **Phase 3 — Production AWS Infrastructure Hardening:** Documentation & runbooks completed in this package; live AWS changes (HTTPS/ACM TLS listener, Multi-AZ RDS, `desired >= 2` API tasks, production domain/CORS) require separate approval and budget authorization.
4. **Phase 4 — SDK Ecosystem Docs:** Matrix, testing strategy, release guide, and developer guide authored here; published `1.0.0` packages remain untouched.
5. **Phase 5 — Final Integration & Release Readiness:** Complete evidence-based audit authored here (`NOT READY` for production until HTTPS/Multi-AZ/signed release gates close).

## 3. Codebase Distinctions & Risks
- **`api/app/`** is the deployed AWS staging API (`POST /api/v1/predict`, enforces `predict:write` scope).
- **`backend/app/`** is an earlier scaffold (**not** deployed to AWS staging).
- **Existing `api-v1.2.6` GHCR image** remains immutable and **unsigned** (do not describe as signed).
- **Residual container advisories:** `4` unpatched Debian `util-linux` HIGH findings accepted as non-reachable staging risk in `1.2.6` (`CRITICAL: 0`, `0` secrets).
