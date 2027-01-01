# Final Security Audit (Phase 5)

- **Date (UTC):** `2027-01-01`
- **Scope:** API `1.2.6`, AWS staging (`ap-southeast-2`), PostgreSQL `scapi_app`, SDKs `1.0.0`, GHCR pipeline (PR #39).

## Findings Summary

| ID | Severity | Area | Status | Notes |
| :--- | :---: | :--- | :---: | :--- |
| **SEC-01** | **HIGH** | ALB Ingress TLS | **Open (Infra Approval)** | Staging ALB serves `HTTP:80` only (`SslPolicy: null`). Provision ACM + `HTTPS:443` before production. |
| **SEC-02** | **MEDIUM** | Existing GHCR `1.2.6` Image | **Accepted (Immutable)** | Published prior to Phase 2.5; unsigned Buildx OCI attestations only. `api-v1.2.7+` will be keyless-signed. |
| **SEC-03** | **MEDIUM** | Container `util-linux` Advisories | **Monitoring** | `4` unpatched non-reachable Debian HIGH findings (`CRITICAL: 0`, `0` secrets). |
| **SEC-04** | **LOW** | Unsigned Buildx SBOM | **Open (Optional)** | Image signature does not independently sign the Buildx SPDX-2.3 blob; add `actions/attest-sbom` if required. |
| **SEC-05** | **CLOSED** | CloudWatch `scapi_app` DSN Exposure | **Remediated** | Password rotated & verified (`acb2a512`), API redeployed, exposed log stream deleted & verified absent. |
| **SEC-06** | **CLOSED** | API-Key Scope Enforcement | **Verified** | Deployed `api/app/` enforces `predict:write` scope (`403` on missing) and constant-time HMAC-SHA256. |
| **SEC-07** | **CLOSED** | OIDC Branch Signing Risk | **Remediated (PR #39)** | `publish-ghcr.yml` fails closed unless `GITHUB_REF_TYPE == "tag"` and `GITHUB_REF == "refs/tags/${API_TAG}"`. |
