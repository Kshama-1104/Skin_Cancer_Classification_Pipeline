# SDK Release Guide (Phase 4)

## 1. Versioning Policy
- Follow Semantic Versioning (`MAJOR.MINOR.PATCH`). Never overwrite or republish an existing immutable version (`1.0.0`).
- Bump versions **only** for real compatibility, security, or feature changes.
- API image tags (`api-vMAJOR.MINOR.PATCH`) are strictly separate from SDK package versions (`1.0.0`).

## 2. Publishing Workflows (Manual Dispatch, Least-Privilege, SHA-Pinned)
- **Python (TestPyPI / PyPI):** `.github/workflows/publish-python-testpypi.yml` and `.github/workflows/publish-python-pypi.yml` (`SOURCE_DATE_EPOCH` + job-output SHA-256 verification + OIDC Trusted Publishing; `pypi` requires reviewer `Kshama-1104`).
- **TypeScript (npm):** `.github/workflows/publish-ts-npm.yml` (`npm stage publish` on Node `>=22.14` / npm `>=11.15`, `npm` environment reviewer `Kshama-1104`).
- **Java (Maven Central):** `.github/workflows/publish-java-maven.yml` (single-pass `mvn -B -Prelease clean deploy`, `autoPublish=false`, GPG RSA-4096 fingerprint check + `gpg --verify` on all 4 `target/*.asc`, `maven-central` reviewer `Kshama-1104`).
