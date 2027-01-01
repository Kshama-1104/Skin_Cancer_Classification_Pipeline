# Final System Architecture (Phase 5)

```mermaid
flowchart TB
  subgraph Consumers["Consumers & Developers"]
    PY["Python SDK 1.0.0\n(PyPI LIVE)"]
    TS["TypeScript SDK 1.0.0\n(npm LIVE)"]
    JV["Java SDK 1.0.0\n(Maven Central LIVE)"]
    DC["GHCR Image Consumer\nghr.io/kshama-1104/...-api"]
  end

  subgraph GitHub["GitHub Supply Chain"]
    CI["CI (13/13 checks)"]
    GHCR_WF["publish-ghcr.yml\n(tag-only, OIDC Cosign + Provenance)"]
    GHCR["GHCR Registry\n1.2.6 LIVE (unsigned)\n1.2.7+ ready (signed)"]
  end

  subgraph AWS["AWS Staging (ap-southeast-2)"]
    ALB["ALB HTTP:80 (/32 Allowlist)"]
    API["ECS Fargate api:5 (1/1)\nAPP_VERSION=1.2.6\nMobileNetV3Large"]
    WRK["ECS Fargate worker:3 (0/0)"]
    RDS["RDS PostgreSQL 16.13\nscapi_app (NOINHERIT, TLS 1.3)"]
    ECR["AWS ECR (Deployment Registry)"]
    SM["Secrets Manager"]
  end

  PY & TS & JV --> ALB --> API --> RDS
  ECR -.-> API
  SM -.-> API
  CI --> GHCR_WF --> GHCR
  GHCR --> DC
```

- **Deployed Model:** `MobileNetV3Large` (`mobilenet_v3_large_vit8788`, `0=benign`, `1=malignant`; **not** a Vision Transformer).
- **Research Disclaimer:** Academic research and educational workflows only — not clinical diagnoses.
