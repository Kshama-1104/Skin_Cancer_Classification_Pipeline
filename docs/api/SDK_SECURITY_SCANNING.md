# SDK Security Scanning & Vulnerability Governance

This document describes the automated dependency vulnerability scanning integrated into [`.github/workflows/sdks-ci.yml`](../../.github/workflows/sdks-ci.yml) for the Skin Cancer Classification AI Python, TypeScript, and Java SDKs.

---

## 1. Scanner Coverage & Dependency Scope

| SDK | Job Name | Scanner | Scanned Dependencies | Deterministic Input |
|---|---|---|---|---|
| **Python** (`sdks/python`) | `python-security` | `pip-audit==2.10.1` + OSV advisory CVSS enrichment | Resolved runtime dependencies (`httpx`, `pydantic`) and declared `[dev]` dependencies (`build`, `pytest`, `twine`, `setuptools`) and all transitive packages | Installed via `pip install -e ".[dev]"` from [pyproject.toml](../../sdks/python/pyproject.toml) (no separate unmanaged lockfile) |
| **TypeScript** (`sdks/typescript`) | `typescript-security` | `npm audit` | Full tree (`npm audit`) and production-only tree (`npm audit --omit=dev`), including all transitive dependencies | Committed [package-lock.json](../../sdks/typescript/package-lock.json) via `npm ci` |
| **Java** (`sdks/java`) | `java-security` | `org.owasp:dependency-check-maven:13.1.0` (`security-scan` profile) | Resolved compile, runtime, and `test` dependencies (`skipTestScope=false`), including transitive artifacts | Pinned versions in [pom.xml](../../sdks/java/pom.xml) |

Each security job runs independently of the multi-version test matrices (`python-sdk`, `typescript-sdk`, `java-sdk`) with minimal `contents: read` permissions and uploads machine-readable reports as workflow artifacts (`if: always()`).

---

## 2. Severity Thresholds & CI Failure Conditions

All three SDKs enforce a uniform blocking threshold for `HIGH` and `CRITICAL` vulnerabilities:

- **`CRITICAL` (`CVSS >= 9.0`) & `HIGH` (`CVSS >= 7.0`):** **Fail CI (`exit 1`)** across all three SDKs. Unfixed `HIGH`/`CRITICAL` vulnerabilities also block CI unless an explicit, narrowly scoped exception is approved.
- **`MEDIUM` / `MODERATE` (`CVSS 4.0–6.9`) & `LOW` (`CVSS 0.1–3.9`):** Reported in job output, workflow summaries, and uploaded artifacts without failing CI by default.
- **Scanner / Data-Source Failures:** Network outages, NVD/OSV download failures, lockfile errors, unexpected `pip-audit` dependency skips, or malformed JSON reports **always fail CI** rather than producing a silent false pass:
  - Python checks report existence, valid JSON, zero unexpected `skip_reason` entries, and fails closed (`UNKNOWN`) if severity cannot be classified from OSV.
  - TypeScript inspects both `npm-audit-full.json` and `npm-audit-prod.json` for `.error` and validates counts in addition to `--audit-level=high`.
  - Java enforces `<failOnError>true</failOnError>` alongside `<failBuildOnCVSS>7.0</failBuildOnCVSS>`.

---

## 3. Interpreting Vulnerability Reports

Downloaded CI artifacts:
1. `python-pip-audit-report` (`pip-audit-report.json`): Lists every resolved Python package, version, advisory ID (`PYSEC-*`, `GHSA-*`, `CVE-*`), aliases, and `fix_versions`. The workflow summary enriches each finding with CVSS v3 score and severity level from `https://api.osv.dev/v1/vulns/`.
2. `typescript-npm-audit-reports` (`npm-audit-full.json`, `npm-audit-prod.json`): Standard npm audit v2 JSON with per-advisory severity, affected dependency path, fix availability (`fixAvailable`), and aggregate counts.
3. `java-owasp-dependency-check-reports` (`dependency-check-report.json`, `dependency-check-report.html`): Lists each scanned JAR (`compile`, `runtime`, `test`), matched CPEs/PURLs, CVE identifiers, CVSS v3 base scores, and NVD/CISA KEV references.

---

## 4. Remediation Workflow

Prefer upgrading vulnerable dependencies over suppressing findings:

1. **Python (`sdks/python`):**
   - Check `fix_versions` in `pip-audit-report.json`.
   - Update version constraints in [pyproject.toml](../../sdks/python/pyproject.toml) (for runtime/dev dependencies) or environment setup if a newer compatible release resolves the advisory.
   - Re-run `pytest -v`, `pip-audit --skip-editable --format json`, `python -m build`, and `twine check`.
2. **TypeScript (`sdks/typescript`):**
   - Inspect affected direct or transitive packages from `npm audit`.
   - Update [package.json](../../sdks/typescript/package.json) or `overrides` deliberately (avoid blind `npm audit fix --force`), regenerate `package-lock.json` via `npm install`, and re-run `npm run typecheck`, `npm test`, `npm audit`, and `npm audit --omit=dev`.
3. **Java (`sdks/java`):**
   - Update the vulnerable version property or dependency coordinate in [pom.xml](../../sdks/java/pom.xml).
   - Re-run `mvn -B clean test verify` and `mvn -B -Psecurity-scan dependency-check:check`.

---

## 5. Exception & Suppression Governance

Suppressions are a last resort only when no fixed version exists or an advisory is proven non-applicable / false positive:
- **Exact Identifiers Only:** Scope suppressions to an exact CVE/GHSA/PYSEC ID and the exact affected package/CPE/GAV — never suppress an entire package or severity family globally.
- **Required Metadata:** Every exception must record:
  1. Exact vulnerability ID and affected dependency/version.
  2. Technical justification explaining why the SDK is unaffected or why no upgrade path exists.
  3. Named owner responsible for follow-up.
  4. Review / expiration date (no permanent unreviewed suppressions).
- **Empty Suppression Files Prohibited:** Do not keep an empty OWASP suppression XML or unused ignore rule when no active exception exists.

---

## 6. External Prerequisites & Known Limitations

- **NIST NVD API Rate Limits (Java):** OWASP Dependency-Check v13 queries NIST NVD API v2. Without an API key, uncached initial NVD downloads can take 20+ minutes and may hit NVD rate limits. Configure the optional GitHub Actions repository secret **`NVD_API_KEY`** (`nvdApiKeyEnvironmentVariable: NVD_API_KEY`) to accelerate updates and reduce throttling risk. Never hardcode or print `NVD_API_KEY`.
- **Sonatype OSS Index Warning (Java):** OWASP Dependency-Check 13.1.0 logs a warning that OSS Index requires authentication; NVD CVE and CISA Known Exploited Vulnerabilities (KEV) analyzers still execute and gate builds via `failOnError=true`.
- **PyPA / OSV Metadata Gaps (Python):** `pip-audit` JSON omits CVSS scores natively; CI enriches severity dynamically via OSV (`api.osv.dev`) and fails closed (`UNKNOWN`) if an advisory cannot be classified.
- **Live Cloud / Local Unaudited Dependencies:** Dependency scanners detect known published CVEs/advisories in package dependencies; they do not replace source-code review, transport security, or API runtime controls.
