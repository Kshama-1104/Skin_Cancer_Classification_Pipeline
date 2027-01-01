# GHCR Release Matrix — Skin Cancer Classification AI Platform API

Package: **`ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api`** (public, `linux/amd64`, Apache-2.0)

| Version | GHCR Tag | Git Tag | Source Commit | Created (UTC) | Compressed Size | OCI Index Digest | `linux/amd64` Manifest | Attestation Manifest | Cosign Signed | GitHub SLSA Provenance | Signed SPDX SBOM | Verification Status |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| **`1.2.7`** | `:1.2.7` | `api-v1.2.7` | `7bce4eff8fbb4c33372d21157ceda9b4d4317625` | `2027-01-01T15:03:53Z` | `443,447,166` B | `sha256:7557e2e31722cbe424935966ed2850189160c92e0b6809fc0511967604389b45` | `sha256:ad3dc439b095cf40de8c205c03888ca9f3a2a2d9a359afbd7ec3c998091f881f` | `sha256:2f071dfff808d41587254c33bd0a176c847f62b320e5512e9972d4d6e5a8d147` | **YES** (`v3.1.7`, tlog verified) | **YES** (`EXIT 0`) | **YES** (`SPDX-2.3`, `212` pkgs, `EXIT 0`) | **`PASS`** (`verify_ghcr_consumer.py` exit `0`) |
| **`1.2.6`** | `:1.2.6` | `api-v1.2.6` | `64c0191c980334f43a3ac83da356b05cb29fe16b` | `2027-01-01T13:36:42Z` | `443,449,504` B | `sha256:9f0873997ee84cb0730c59b0691be670b8c9a838bdda41eac1a428f4f7f57e36` | `sha256:158912bb7ba09c3148aac857eb52f4090bfc406076046b29a2a9e034c690f8f0` | `sha256:dad63f2d98e39c009eb735eff254df4f7061e129a04b27bd56d9b549d2be5ddc` | **NO** *(unsigned historical)* | **NO** *(Buildx unsigned only)* | **NO** *(Buildx unsigned `212` pkgs)* | **Historical** (`FAIL` strict verifier — expected) |

## Additional Registry Tag

- **`sha256-7557e2e31722cbe424935966ed2850189160c92e0b6809fc0511967604389b45`** (`sha256:1030196584003fe104886725ed8e5aad1d77334bc41bcb9289a3e67d101110df`): Sigstore/Cosign signature/bundle artifact tag associated with `1.2.7`.
- **No mutable `latest` tag** is published.

## Differences Between `1.2.6`, `1.2.7`, and Live AWS ECS

- **AWS ECS staging (`skin-cancer-ai-staging-api:5`, `ap-southeast-2`):** Currently runs **AWS ECR** `skin-cancer-ai-staging-api:1.2.6` (`2/2 HEALTHY` across `ap-southeast-2a`/`2b`).
- **GHCR `1.2.6`:** First GHCR distribution image; built before Phase 2.5 keyless signing (unsigned historical release, preserved untouched).
- **GHCR `1.2.7`:** First cryptographically signed & attested GHCR release (`publish-ghcr.yml` run `53155764920`) with keyless Cosign signature, Rekor transparency-log proof, GitHub SLSA v1 provenance attestation, and GitHub SPDX-2.3 SBOM attestation.

## Published SDK Compatibility (`1.0.0` GA)

| SDK | Package / Coordinates | Registry | Compatible API |
| :--- | :--- | :--- | :--- |
| Python | `skin-cancer-ai==1.0.0` | PyPI | `1.2.6` / `1.2.7` (`POST /api/v1/predict`, `predict:write`) |
| TypeScript | `skin-cancer-ai@1.0.0` | npm (Sigstore provenance) | `1.2.6` / `1.2.7` |
| Java | `io.github.kshama-1104:skin-cancer-ai:1.0.0` | Maven Central (GPG RSA-4096) | `1.2.6` / `1.2.7` |
