# Production Readiness Assessment (Phase 3)

**Overall Decision:** **`NOT READY`** *(Staging is verified end-to-end; production requires the approved AWS infrastructure upgrades below.)*

## 1. Current Staging State vs. Production Requirements

| Area | Staging (Verified) | Production Requirement | Gap Status |
| :--- | :--- | :--- | :---: |
| **API Runtime** | `api/app/` `1.2.6`, `MobileNetV3Large` (`mobilenet_v3_large_vit8788`, `0=benign`, `1=malignant`) | Same hardened non-root image, pinned by immutable digest | **READY** |
| **Ingress / TLS** | ALB `HTTP:80` only (`SslPolicy: null`), `/32` allowlist | ACM certificate, `HTTPS:443`, `80 -> 443` redirect, explicit `CORS_ALLOWED_ORIGINS` | **APPROVAL REQUIRED** |
| **ECS Availability** | `desired=1`, `running=1` (`worker=0`) | `desired >= 2` across >=2 AZs, autoscaling policy | **APPROVAL REQUIRED** |
| **Database HA** | RDS PG `16.13`, `MultiAZ: false`, TLS `1.3` `verify-full`, 7-day backup | `MultiAZ: true`, tested PITR restore drill | **APPROVAL REQUIRED** |
| **DB Least Privilege** | `scapi_app` (`LOGIN`, `NOINHERIT`), rotated `AWSCURRENT` | Same role separation + automated rotation runbook | **READY** |
| **Monitoring** | `6/6` CloudWatch alarms in `OK` state | Add latency p95, 4xx/5xx ratio alarms, SNS notification topic | **PROPOSED** |
| **Container Supply Chain** | `1.2.6` (`CRITICAL: 0`, `0` secrets, unsigned Buildx OCI) | Signed `api-v1.2.7+` via Phase 2.5 workflow | **AWAITING `api-v1.2.7`** |
