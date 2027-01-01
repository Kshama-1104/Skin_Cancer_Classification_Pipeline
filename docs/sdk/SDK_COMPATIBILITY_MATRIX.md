# SDK Compatibility Matrix (`1.0.0` GA vs API `1.2.6`)

| Capability | Python (`skin-cancer-ai==1.0.0`) | TypeScript (`skin-cancer-ai@1.0.0`) | Java (`io.github.kshama-1104:skin-cancer-ai:1.0.0`) |
| :--- | :---: | :---: | :---: |
| **Registry** | [PyPI](https://pypi.org/project/skin-cancer-ai/) | [npm](https://www.npmjs.com/package/skin-cancer-ai) | [Maven Central](https://repo.maven.apache.org/maven2/io/github/kshama-1104/skin-cancer-ai/1.0.0/) |
| **Supported Runtimes** | Python `>=3.10` (`3.10`–`3.13`) | Node.js `>=20`, browsers/edge | Java `17+` |
| **Supply-Chain Signing** | OIDC Trusted Publishing | Sigstore provenance (`npm stage publish`) | GPG RSA-4096 (`.asc`) |
| **Auth Boundary** | `Bearer` strictly on `POST /api/v1/predict` | `Bearer` strictly on `POST /api/v1/predict` | `Bearer` strictly on `POST /api/v1/predict` |
| **Retry Policy** | Bounded `GET`-only (`POST` at-most-once) | Bounded `GET`-only (`POST` at-most-once) | Bounded `GET`-only (`POST` at-most-once) |
| **Unit Tests** | `92/92` pytest | `38/38` vitest | `26/26` Maven (Temurin 17) |
| **Clean Consumer Install** | **PASS** | **PASS** | **PASS** (empty local repo) |
| **Live AWS Staging `POST /api/v1/predict`** | **PASS** (`0.728702` `malignant`) | **PASS** (`0.728702` `malignant`) | **PASS** (`0.728702` `malignant`) |
