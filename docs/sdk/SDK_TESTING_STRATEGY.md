# SDK Testing Strategy (Phase 4)

## 1. Automated CI Tiers (Zero Production Credentials Required)
- **Unit & Mock HTTP Tests:** `sdks/python/tests/` (`92` pytest tests), `sdks/typescript/tests/` (`38` vitest tests), `sdks/java/src/test/` (`26` JUnit 5 tests). Covers auth isolation, invalid inputs, non-finite numeric rejection, `401`/`403`/`404`/`429`/`5xx` mapping, `Retry-After`, timeouts, and `GET`-only retries.
- **Static & Security Scans (CI):** `mypy --strict`, Ruff, `pip-audit`, `tsc --noEmit`, `npm audit`, Maven compile + OWASP Dependency-Check (`NVD_API_KEY`).
- **Consumer Artifact Verification:** Clean venv install (PyPI), clean directory ESM/CJS install (npm), empty local Maven repo resolve/compile/run (Maven Central).
- **Live Staging Smoke Tests (On-Demand, Authorized Only):** Execute against AWS staging using a temporary 1-day `predict:write`-only key, non-identifiable fixture (`skin cancer checker/1.png`), immediate revocation (`401` verify), and exact SG restoration.
