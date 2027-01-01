# Phase 2.6 — First Cryptographically Signed GHCR Release (`api-v1.2.7`)

**Status:** **`AWAITING APPROVAL`** *(Tag `api-v1.2.7` has NOT been created or pushed.)*

## 1. Pre-Release Gate Verification (Completed)
- **Merged workflow on `main`:** `.github/workflows/publish-ghcr.yml` at `577edf232247212c40a2e8f1f2efffc463ab4036` (PR #39).
- **Verified controls:**
  - Tag-only execution (`GITHUB_REF_TYPE == "tag"` and `GITHUB_REF == "refs/tags/${API_TAG}"`).
  - Strict SemVer tag validation (`^api-v([0-9]+\.[0-9]+\.[0-9]+)$`).
  - Minimal job permissions (`contents: read`, `packages: write`, `id-token: write`, `attestations: write`; top-level `{}`).
  - `6/6` actions pinned to full 40-char commit SHAs.
  - Fail-closed digest validation (`^sha256:[0-9a-f]{64}$`).
  - `actions/attest-build-provenance@v4.2.2` (`push-to-registry: true`).
  - `sigstore/cosign-installer@v4.1.4` + `cosign sign --yes` on immutable digest.
  - Preflight immutability guard (`docker buildx imagetools inspect`).
- **Existing `api-v1.2.6` status:** Unchanged and **unsigned** (`sha256:9f0873997ee84cb0730c59b0691be670b8c9a838bdda41eac1a428f4f7f57e36`).

## 2. Release Approval Request
- **Exact tag to create:** `api-v1.2.7` (annotated)
- **Target commit SHA:** `577edf232247212c40a2e8f1f2efffc463ab4036`
- **Why appropriate:** Latest merged `main` commit including Phase 2.5 keyless signing, PR #39 tag-only restriction, all Phase 1–2.4 docs, and API `1.2.6` hardened source.
- **Expected image:** `ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api:1.2.7` (with Cosign signature + GitHub provenance attestation + Buildx SPDX-2.3 SBOM).
- **Expected AWS impact:** **None** (AWS ECR / ECS untouched).
- **Rollback considerations:** GHCR tags are immutable; any issue discovered after push is addressed in `api-v1.2.8` rather than overwriting `1.2.7`.

## 3. Post-Approval Verification Commands
```bash
cosign verify \
  ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api@sha256:<actual-digest> \
  --certificate-identity-regexp '^https://github\.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/\.github/workflows/publish-ghcr\.yml@refs/tags/api-v[0-9]+\.[0-9]+\.[0-9]+$' \
  --certificate-oidc-issuer 'https://token.actions.githubusercontent.com'

gh attestation verify \
  oci://ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api@sha256:<actual-digest> \
  --owner Kshama-1104 \
  --repo Kshama-1104/Skin_Cancer_Classification_Pipeline
```
