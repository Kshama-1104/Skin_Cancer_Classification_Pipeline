# GHCR Final Security Vulnerability Audit Report — `api-v1.2.7`

> **Mode:** Read-only image audit against the published immutable GHCR digest. No image, tag, attestation, AWS resource, ECS service, or SDK package was modified.

## 1. Target Image & Tool Versions

- **Image:** `ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api@sha256:7557e2e31722cbe424935966ed2850189160c92e0b6809fc0511967604389b45`
- **`linux/amd64` manifest:** `sha256:ad3dc439b095cf40de8c205c03888ca9f3a2a2d9a359afbd7ec3c998091f881f`
- **Attestation manifest:** `sha256:2f071dfff808d41587254c33bd0a176c847f62b320e5512e9972d4d6e5a8d147`
- **Detected OS:** Debian `13.8` (`trixie`), `86` Debian OS packages reported by Trivy
- **Scan window (UTC):** `2027-01-01T18:49:31Z` → `2027-01-01T18:57:47Z`

| Tool | Version | Official Artifact SHA-256 Verified |
| :--- | :--- | :--- |
| **Trivy** | `0.77.0` | `a9edb7f1fa8cc1617368dc9012a949448f37e0649f3995028bf15d0915115ceb` |
| **Syft** | `1.58.0` | `ded1dc54ffa38b527ec49d075ae3725ed1b772582c0388a848cfdaebbae73d5f` |
| **Grype** | `0.124.0` | `e9d699622f579ee1b0d59b2bac2a1acdde839a47f7fe38226310c694c278bcbb` |

## 2. Executive Summary Table

| Check | Result | Evidence |
| :--- | :---: | :--- |
| **Trivy image scan** | **PASS** | `TRIVY_EXIT=0`; `0` CRITICAL, `16` unique HIGH (`fix=NONE`, Debian 13), `61` unique MEDIUM, `35` unique LOW, `21` UNKNOWN (`242` total rows / `133` unique CVEs) |
| **Syft SBOM** | **PASS** | `SYFT_EXIT=0`; SPDX-2.3 (`186` packages) + CycloneDX `1.7` (`847` components incl. `661` file entries) |
| **SBOM comparison** | **PASS** | Syft `v1.58.0` SPDX-2.3 (`186` packages) vs. attested Buildx/Anchore SPDX-2.3 (`212` packages); delta of `26` reflects cataloger/representation differences |
| **Grype image scan** | **PASS** | `GRYPE_IMG_EXIT=0`; `0` CRITICAL, `21` unique HIGH (`fix=NONE`, Debian 13 / `gzip`), `80` unique MEDIUM, `8` unique LOW, `28` NEGLIGIBLE (`267` matches / `137` unique IDs) |
| **Grype SBOM scan** | **PASS (with FP note)** | `GRYPE_SBOM_EXIT=0`; `438` matches / `186` unique IDs; reports `1` unique CRITICAL (`shadow` `CVE-2017-12424`) caused by SPDX distro-context loss warning (`1 packages from EOL distro "debian "`) — **false positive** vs. Debian 13 patched `1:4.17.5-0+deb13u1` |
| **Critical CVEs (direct image)** | **`0`** | Trivy `0` / Grype image `0` |
| **High CVEs (unique, direct image)** | **`16` Trivy / `21` Grype** | All Debian 13 OS / binary packages with **`fix=NONE`** (no upstream Debian fix released yet) |
| **Secret detection** | **PASS** | Trivy `vuln,secret`: **`0` secrets found** |

## 3. Severity Breakdown

### Trivy `v0.77.0` (Image Scan)
- **Total rows:** `242` (`133` unique CVEs)
- **By type & severity (rows):**
  - `debian`: `HIGH: 53`, `MEDIUM: 97`, `LOW: 70`, `UNKNOWN: 21`
  - `python-pkg`: **`MEDIUM: 1`** (`pillow==13.0.0`, `CVE-2026-137940`, `fix=NONE`)
- **Unique CVEs:** `CRITICAL: 0`, `HIGH: 16`, `MEDIUM: 61`, `LOW: 35`, `UNKNOWN: 21`

### Grype `v0.124.0` (Direct Image Scan)
- **Total matches:** `267` (`137` unique IDs)
- **By type & severity (matches):**
  - `deb`: `HIGH: 71`, `MEDIUM: 104`, `LOW: 13`, `NEGLIGIBLE: 59`
  - `binary`: `HIGH: 2`, `MEDIUM: 13`, `LOW: 2`, `NEGLIGIBLE: 2`
  - `python`: **`MEDIUM: 1`** (`pillow==13.0.0`, `GHSA-rr9w-vmjp-9cg9`, `fix=NONE`)
- **Unique IDs:** `CRITICAL: 0`, `HIGH: 21`, `MEDIUM: 80`, `LOW: 8`, `NEGLIGIBLE: 28`

### Trivy vs. Grype Comparison (Direct Image Scans, Unique IDs)
- **Overlap (both scanners):** `118`
- **Trivy only:** `15`
- **Grype only:** `19`
- **Reason for differences:** Vendor severity/advisory mapping differences (`CVE-*` vs. `GHSA-*`, Debian `UNKNOWN` vs. Grype `NEGLIGIBLE`), plus Grype's `binary` cataloger flagging `gzip==1.13` (`CVE-2026-41992`) and `gcc-14` / `libssl3t64` advisories.

## 4. Notable HIGH Findings (All `fix=NONE` in Debian 13)

| Ecosystem | Package | Installed Version | CVE(s) | Scanner(s) | Fixed Version |
| :--- | :--- | :--- | :--- | :--- | :---: |
| Debian | `bsdutils` | `1:2.41.5-0+deb13u1` | `CVE-2026-76642`, `78408`, `78409`, `78410` | Trivy + Grype | `NONE` |
| Debian | `libsqlite3-0` | `3.46.1-7+deb13u2` | `CVE-2026-119373`, `119374`, `119379`, `119586`, `154739`, `154740`, `159452` | Trivy + Grype | `NONE` |
| Debian | `libc-bin` | `2.41-12+deb13u6` | `CVE-2026-146838` (both), `146837` (Grype) | Trivy + Grype | `NONE` |
| Debian | `libacl1` | `2.3.2-2+b1` | `CVE-2026-54369` (both), `54370` (Grype) | Trivy + Grype | `NONE` |
| Debian | `libncursesw6` | `6.5+20250216-2` | `CVE-2025-69720` | Trivy + Grype | `NONE` |
| Debian | `dpkg` | `1.22.22` | `CVE-2026-91094` | Trivy | `NONE` |
| Debian | `libsystemd0` | `257.13-1~deb13u1` | `CVE-2026-16742` | Trivy | `NONE` |
| Debian | `libssl3t64` | `3.5.10-1~deb13u1` | `CVE-2026-120664`, `72896` | Grype | `NONE` |
| Debian | `gcc-14` | `14.2.0-19` | `CVE-2026-95619`, `102010` | Grype | `NONE` |
| Binary | `gzip` | `1.13` | `CVE-2026-41992` | Grype | `NONE` |

## 5. Runtime Python Dependencies vs. OS Packages

- **Python runtime (`pip` / `pypi`):** **`0` CRITICAL, `0` HIGH, `1` MEDIUM** (`pillow==13.0.0`, `CVE-2026-137940` / `GHSA-rr9w-vmjp-9cg9`, `fix=NONE`). Previously assessed as unreachable (`ImageMath` unused; TIFF rejected by upload allowlist).
- **Build-only tools (`pip`, `ensurepip`, `perl-base`):** Already stripped in `api/Dockerfile`.
- **Container hardening verified:** Non-root runtime `appuser`, pinned `python:3.11-slim` base digest, RDS CA bundle SHA-256 verified, `0` embedded secrets detected.

## 6. Syft SBOM Comparison

- **Syft `v1.58.0` SPDX-2.3:** `186` packages (`deb: 91`, `pypi: 82`, `generic: 4`, `application: 8`, `operating-system: 1`).
- **Syft `v1.58.0` CycloneDX `1.7`:** `847` components (includes `661` individual file entries).
- **Previously attested GHCR SPDX-2.3 SBOM (`actions/attest`):** `212` packages.
- **Assessment:** Expected `26`-package variance due to Anchore `sbom-action` vs. standalone Syft `v1.58.0` cataloger defaults. Existing attested SBOM was **not** modified.

## 7. Remediation Recommendations (For a Future Release Branch)

1. **Refresh base image digest & rebuild** on a separate branch once Debian 13 (`trixie`) publishes patched releases for `libsqlite3-0`, `libssl3t64`, `libc-bin`, and `bsdutils`.
2. **Consider distroless / Chainguard / Wolfi base evaluation** if policy requires near-zero OS-level unpatched `HIGH` findings.
3. **Monitor `pillow`** for a patched release addressing `CVE-2026-137940` / `GHSA-rr9w-vmjp-9cg9` (`fix=NONE` today).
4. **Do not rely on raw SPDX-to-Grype scanning alone** for Debian 13 without verifying distro qualifier preservation (`shadow` `CVE-2017-12424` false positive observed in SBOM-only scan).

## 8. Final Security Assessment

- **Direct image scans (`Trivy v0.77.0` + `Grype v0.124.0`):** **`0` CRITICAL vulnerabilities, `0` secrets, `0` CRITICAL/HIGH Python runtime CVEs.**
- **Residual risk:** `16` (Trivy) / `21` (Grype) unique Debian 13 OS/binary `HIGH` advisories with **`fix=NONE`** and `1` unreachable `MEDIUM` Python advisory (`pillow==13.0.0`, `fix=NONE`).
- **No image is claimed vulnerability-free.** Findings should be re-scanned periodically as Debian 13 security updates publish.
