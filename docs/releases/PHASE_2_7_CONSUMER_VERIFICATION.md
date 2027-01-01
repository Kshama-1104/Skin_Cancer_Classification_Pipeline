# Phase 2.7 — Independent Consumer & Supply-Chain Verification

**Status:** **`BLOCKED`** *(Awaiting Phase 2.6 approval and publication of signed `api-v1.2.7`.)*

## Verification Protocol (To Execute Against `api-v1.2.7` Digest)
1. Create an isolated empty `DOCKER_CONFIG` directory (zero stored credentials).
2. Pull by immutable digest: `docker pull --platform linux/amd64 ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api@sha256:<digest>`.
3. Verify keyless Cosign signature enforcing exact workflow identity regex (`refs/tags/api-v[0-9]+\.[0-9]+\.[0-9]+$`) and issuer `https://token.actions.githubusercontent.com`.
4. Verify GitHub artifact build provenance with `gh attestation verify`.
5. Retrieve and parse the SPDX-2.3 SBOM blob and confirm subject digest matches the `linux/amd64` manifest.
6. Confirm `OS=linux`, `ARCH=amd64`, `USER=appuser`, `APP_VERSION=1.2.7`, `TORCH_DEVICE=cpu`.
7. Start an isolated local container on `127.0.0.1:18002:8000`, verify `GET /health` (`200`), `GET /ready` (`200`), and Docker health status `healthy`.
8. Stop and remove only the temporary container and temporary `DOCKER_CONFIG` directory.

## SBOM Note
Buildx `sbom: true` generates an **unsigned** SPDX-2.3 in-toto JSON OCI attestation manifest. Adding Cosign image signing signs the image digest; it does **not** independently sign the Buildx SBOM blob. If signed SBOM attestations are required, add `actions/attest-sbom` (or `cosign attest --type spdxjson`) in a dedicated follow-up PR.
