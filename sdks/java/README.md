# Skin Cancer Classification AI Java SDK

> **Release Status:** `io.github.kshama-1104:skin-cancer-ai:1.0.0` is **publicly available on Maven Central** ([`repo.maven.apache.org`](https://repo.maven.apache.org/maven2/io/github/kshama-1104/skin-cancer-ai/1.0.0/)), targeting API `1.2.6`, licensed under Apache-2.0, and GPG-signed (RSA-4096).

> **Deployed Model Note:** The default staging model `mobilenet_v3_large_vit8788` uses the **`MobileNetV3Large`** architecture (`0 = benign`, `1 = malignant`). Despite `vit` in the identifier/checkpoint path, it is **not** a Vision Transformer.

> **Research-Only Notice:** All API endpoints serve academic research and educational workflows only and are **not** certified clinical diagnostics.

---

## Requirements & Coordinates

- **Java:** **Java 17 (LTS)** or newer
- **Maven coordinates:**
  - `groupId`: `io.github.kshama-1104`
  - `artifactId`: `skin-cancer-ai`
  - `version`: `1.0.0`
- **HTTP & Runtime Dependencies:** Uses built-in `java.net.http.HttpClient` and RFC 7578 multipart streaming with `jackson-databind` + `jackson-datatype-jsr310` (all Apache License 2.0).

---

## Installation

### Maven Central Installation

```xml
<dependency>
  <groupId>io.github.kshama-1104</groupId>
  <artifactId>skin-cancer-ai</artifactId>
  <version>1.0.0</version>
</dependency>
```

Artifacts: [https://repo.maven.apache.org/maven2/io/github/kshama-1104/skin-cancer-ai/1.0.0/](https://repo.maven.apache.org/maven2/io/github/kshama-1104/skin-cancer-ai/1.0.0/)

### Local Build *(Contributors / Development)*

Build and test locally using Java 17 (or Docker `maven:3.9-eclipse-temurin-17`):

```bash
cd sdks/java
mvn clean test package
```

---

## Configuration & Environment Variables

`SkinCancerAIClient.builder()` reads `SKIN_CANCER_API_BASE_URL` and `SKIN_CANCER_API_KEY` automatically when explicit `.baseUrl(...)` or `.apiKey(...)` calls are omitted:

```bash
export SKIN_CANCER_API_BASE_URL="https://api.example.com"
export SKIN_CANCER_API_KEY="<YOUR_API_KEY>"
```

```java
import ai.skincancer.client.SkinCancerAIClient;
import java.time.Duration;

try (SkinCancerAIClient client = SkinCancerAIClient.builder()
    .baseUrl("https://api.example.com")
    .apiKey("<YOUR_API_KEY>")
    .requestTimeout(Duration.ofSeconds(30))
    .connectTimeout(Duration.ofSeconds(5))
    .maxRetries(2)
    .maxRetryDelay(Duration.ofSeconds(10))
    .build()) {
  // ...
}
```

- **Authentication isolation:** `Authorization: Bearer <apiKey>` is attached **exclusively** to `POST /api/v1/predict` (`predict:write` scope). Public `GET` endpoints never receive API credentials.
- **Validation:** Non-HTTP(S) URLs, missing hosts, and embedded URL credentials (`https://user:pass@...`) are rejected with `ValidationException`.

---

## Public API Methods

- `health()` -> `HealthResponse` (`GET /health`)
- `ready()` -> `ReadinessResponse` (`GET /ready`; returns `ReadinessResponse` cleanly on both HTTP `200` and structured HTTP `503` readiness payloads)
- `listModels()` -> `ModelListResponse` (`GET /api/v1/models`)
- `getModel(String modelId)` -> `ModelMetadata` (`GET /api/v1/models/{model_id}`; trims outer whitespace, rejects blank values, `.` / `..`, `/`, `\`, `?`, `#`, and ASCII control characters locally, and encodes the ID as one RFC 3986 path segment)
- `predict(Path imagePath)` / `predict(Path imagePath, String modelId)` -> `PredictionResponse`
- `predict(Path imagePath, String filename, String contentType)` / `predict(Path imagePath, String filename, String contentType, String modelId)` -> `PredictionResponse` (`null` overrides infer values from `imagePath`; explicit overrides must be non-blank)
- `predict(byte[] imageBytes, String filename)` / `predict(byte[] imageBytes, String filename, String contentType, String modelId)` -> `PredictionResponse`
- `predict(InputStream imageStream, String filename, String contentType, String modelId)` -> `PredictionResponse` (streams without closing caller-owned `InputStream`)
- `close()` (`AutoCloseable` resource cleanup)

All responses are strictly validated at runtime before returning (checking required JSON fields, ISO-8601 timestamps, nested objects, and documented numeric bounds, raising `ServerException` on malformed payloads while ignoring unknown extra keys for forward compatibility).

---

## Prediction Upload Examples

```java
// 1. Upload from a Path (with optional modelId or filename/MIME override)
PredictionResponse fromFile = client.predict(Path.of("lesion.png"), "mobilenet_v3_large_vit8788");
PredictionResponse withOverride =
    client.predict(Path.of("raw_upload.bin"), "lesion.png", "image/png", "mobilenet_v3_large_vit8788");

// 2. Upload from in-memory bytes
byte[] jpegBytes = ...;
PredictionResponse fromBytes = client.predict(jpegBytes, "lesion.jpg", "image/jpeg", null);

// 3. Upload from a caller-owned InputStream (caller remains responsible for closing it)
try (InputStream in = Files.newInputStream(Path.of("lesion.webp"))) {
  PredictionResponse fromStream = client.predict(in, "lesion.webp", "image/webp", null);
}
```

See [`examples/BasicUsage.java`](examples/BasicUsage.java) for a complete runnable CLI example (`<image_path> [model_id]`) using try-with-resources and environment variables (public checks run without an API key; `predict()` runs only when `SKIN_CANCER_API_KEY` is set).

---

## Error Handling, Timeouts & Retry Policy

All SDK errors extend unchecked `SkinCancerAIException` (`getStatusCode()`, `getErrorCode()`, `getRequestId()`, `getDetail()`, `getRetryAfterSeconds()`):

- `AuthenticationException` (`401` / `403`, or missing `apiKey` on `predict`)
- `ValidationException` (`400`, `413`, `415`, `422`, invalid configuration, or empty/missing files)
- `NotFoundException` (`404`)
- `RateLimitException` (`429`, including parsed `Retry-After` seconds)
- `ServerException` (`5xx`, or malformed JSON)
- `ApiConnectionException` (network/transport failures)
- `ApiTimeoutException` (connect/request timeout exceeded)
- `RequestInterruptedException` (`InterruptedException`, preserving the thread interrupt flag)

### Retry Semantics

- **Idempotent `GET` retries (`maxRetries = 2` default):** Retries HTTP `429`, `502`, `503` (excluding structured `/ready` JSON), `504`, transient connection errors, and `GET` timeouts, honoring numeric `Retry-After` clamped to `maxRetryDelay` (`10s` default) or exponential backoff (`250ms * 2^attempt`).
- **Zero Automatic `POST /api/v1/predict` Retries:** Inference requests execute **strictly once** per call—even after timeouts, connection errors, `429`, or `5xx`—so callers never create duplicate usage records or amplify rate limits.
- **Secret Redaction:** `SecretRedactor` automatically strips Bearer tokens, `sk_live_`/`sk_test_` tokens, and the configured API key from exception messages, details, and `toString()`.

---

## License & Release Readiness Prerequisites

Licensed under the Apache License, Version 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE). Both files are embedded as `META-INF/LICENSE` and `META-INF/NOTICE` inside the main JAR, sources JAR, and Javadoc JAR.

### Release Packaging, Signing & Central Portal Configuration

`pom.xml` isolates GPG artifact signing (`maven-gpg-plugin` `3.2.7`) and Sonatype Central Portal deployment (`central-publishing-maven-plugin` `0.12.0`) inside an opt-in Maven profile (`-Prelease`). Ordinary local builds (`mvn clean test package` or `mvn clean verify`) do **not** require GPG keys or Central Portal tokens and never upload artifacts.

To validate signing locally or prepare a separately authorized Maven Central release:

1. **Sonatype Namespace Verification:** Ensure namespace `ai.skincancer` (`skincancer.ai`) is verified and approved under your Sonatype Central Portal account.
2. **GPG Key & Passphrase (External Only):** Configure a GPG signing key locally and supply the passphrase externally via environment variable or active `gpg-agent` (never store passphrases in `pom.xml` or `settings.xml`):

```bash
export MAVEN_GPG_PASSPHRASE="<YOUR_GPG_PASSPHRASE>"
# Optional if multiple secret keys exist: -Dgpg.keyname=<KEY_FINGERPRINT>
mvn clean verify -Prelease
```

3. **Central Portal Authentication (External `settings.xml`, Separate Release Authorization Required):** Configure `<server><id>central</id>...</server>` in user-local `~/.m2/settings.xml` with your Central Portal user token username/password. `autoPublish` defaults to `false` so bundles stage cleanly for review before release.
