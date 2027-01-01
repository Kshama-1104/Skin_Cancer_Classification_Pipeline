# GHCR `v1.2.8` Security Remediation & Candidate Report

> **Release Gate:** Candidate prepared locally (`skin-cancer-ai-api:candidate-v1.2.8`). **No `v1.2.8` GHCR tag, Git tag, GitHub release, or AWS ECS deployment has been created.** Existing signed `api-v1.2.7` (`sha256:7557e2e31722cbe424935966ed2850189160c92e0b6809fc0511967604389b45`) and all published `1.0.0` GA SDKs remain untouched.

## 1. Baseline & Changes Implemented

- **Base branch commit:** `aa6e3ce8d683362a956fba7b85a2bd9eba920a1b` (includes PR #47 exception-redaction hardening, PR #48 GHCR docs, PR #49 `v1.2.7` security report).
- **Branch:** `security/ghcr-v1.2.8-remediation`
- **Dockerfile base-image digest refresh (`api/Dockerfile`):**
  - **Before:** `python:3.11-slim@sha256:d53230baf257e695b3d3096b8bfe47bb24ebde171eb74b9d3c5164cf017849cf`
  - **After:** `python:3.11-slim@sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d` (`= python:3.11-slim-trixie`)
- **Application hardening included in candidate:** PR #47 (`api/app/main.py`) — `handle_unexpected_error` now logs only `request_id` and `type(exc).__name__` (never raw exception text).
- **Python dependency check (`pillow`):**
  - **Before / After:** `pillow==13.0.0` (**unchanged** — confirmed `13.0.0` is still the latest release on PyPI; **no upstream fix exists** for `CVE-2026-137940` / `GHSA-rr9w-vmjp-9cg9`).
  - **Reachability:** Previously assessed unreachable (`ImageMath` unused; TIFF rejected by upload format allowlist).

## 2. Candidate Image Build & Runtime Verification

- **Local candidate tag:** `skin-cancer-ai-api:candidate-v1.2.8` (`APP_VERSION=1.2.8-rc1`, unsigned local build)
- **Local manifest list digest:** `sha256:76e7c267090b900528dadcdedef19be76197ba8e812ba660db6845dd6e6727e3`
- **Uncompressed local image size:** `1,996,283,831` B (`~1.86 GiB`)
- **Runtime checks (all `PASS`):**
  - `DOCKER_HEALTHCHECK`: **`healthy`**
  - `RUNTIME_USER`: **`appuser`** (non-root)
  - `GET /health`: **`HTTP 200`** (`version: "1.2.8-rc1"`)
  - `GET /ready`: **`HTTP 200`** (`ready: true`, `mobilenet_v3_large_vit8788`, `cpu`)
  - `GET /api/v1/models`: **`HTTP 200`** (`X-Request-ID`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, strict `Content-Security-Policy`, `Cache-Control: no-store`)
  - Unauthenticated `POST /api/v1/predict`: **`HTTP 401`**

## 3. Security Rescan Comparison (`v1.2.7` vs. `candidate-v1.2.8`)

Scanned with official SHA-256-verified **Trivy `0.77.0`**, **Syft `1.58.0`**, and **Grype `0.124.0`**:

| Metric | `api-v1.2.7` | `candidate-v1.2.8` | Delta |
| :--- | :---: | :---: | :---: |
| **Trivy unique CVEs (`rows`)** | `133` (`242`) | `133` (`242`) | **`0` resolved / `0` new** |
| **Trivy `CRITICAL` / `HIGH` / `MEDIUM` / `LOW` / `UNKNOWN`** | `0 / 16 / 61 / 35 / 21` | `0 / 16 / 61 / 35 / 21` | Unchanged (`fix=NONE`) |
| **Trivy secrets detected** | `0` | `0` | `0` |
| **Grype image unique IDs (`matches`)** | `137` (`267`) | `137` (`267`) | **`0` resolved / `0` new** |
| **Grype image `CRITICAL` / `HIGH` / `MEDIUM` / `LOW` / `NEGLIGIBLE`** | `0 / 21 / 80 / 8 / 28` | `0 / 21 / 80 / 8 / 28` | Unchanged (`fix=NONE`) |
| **Grype SBOM scan (`syft.spdx.json`)** | `186` unique (`438` matches, `1` FP `CRITICAL`) | `186` unique (`438` matches, `1` FP `CRITICAL`) | Same SPDX distro-loss FP (`shadow` `CVE-2017-12424`) |
| **Syft SPDX-2.3 / CycloneDX `1.7`** | `186` pkgs / `847` comps | `186` pkgs / `847` comps | Unchanged |
| **Python runtime (`pip`/`pypi`)** | `0 CRIT / 0 HIGH / 1 MED` (`pillow`) | `0 CRIT / 0 HIGH / 1 MED` (`pillow`) | Unchanged (`fix=NONE`) |

### Why Zero CVEs Were Resolved
All `16` (Trivy) / `21` (Grype) `HIGH` findings and the `1` Python `MEDIUM` (`pillow==13.0.0`) currently have **`fix=NONE`** upstream in Debian 13 (`trixie`) and PyPI. Docker Buildx cached layer `#6` (`apt-get upgrade`) cleanly because the newer `python:3.11-slim` index resolved to the same Debian `13.8` OS package versions currently available.

## 4. Release Readiness Recommendation

- **Recommendation:** **`HOLD v1.2.8`** until either:
  1. Upstream Debian 13 (`trixie`) or `pillow` releases security patches for `libsqlite3-0`, `libssl3t64`, `libc-bin`, `bsdutils`, or `pillow`, **OR**
  2. You explicitly wish to cut `v1.2.8` solely to ship the **PR #47 exception-logging redaction** (`api/app/main.py`) in a signed GHCR image (currently only `main` has PR #47; `api-v1.2.7` was tagged before PR #47).
- **Existing `api-v1.2.7` remains valid, signed, and healthy for public distribution.**
- **Note on distroless/Wolfi:** Deferred — PyTorch CPU wheels and `libgomp`/glibc runtime expectations require a dedicated compatibility spike before switching away from `python:3.11-slim`.
