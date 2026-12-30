package ai.skincancer.client;

import ai.skincancer.exceptions.ApiConnectionException;
import ai.skincancer.exceptions.ApiTimeoutException;
import ai.skincancer.exceptions.AuthenticationException;
import ai.skincancer.exceptions.NotFoundException;
import ai.skincancer.exceptions.RateLimitException;
import ai.skincancer.exceptions.RequestInterruptedException;
import ai.skincancer.exceptions.ServerException;
import ai.skincancer.exceptions.SkinCancerAIException;
import ai.skincancer.exceptions.ValidationException;
import ai.skincancer.internal.JsonCodec;
import ai.skincancer.internal.MultipartBodyPublisher;
import ai.skincancer.internal.SecretRedactor;
import ai.skincancer.internal.UrlEncoding;
import ai.skincancer.models.ErrorResponse;
import ai.skincancer.models.HealthResponse;
import ai.skincancer.models.ModelListResponse;
import ai.skincancer.models.ModelMetadata;
import ai.skincancer.models.PredictionResponse;
import ai.skincancer.models.ReadinessResponse;
import com.fasterxml.jackson.databind.JsonNode;
import java.io.IOException;
import java.io.InputStream;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpHeaders;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.net.http.HttpTimeoutException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.time.Duration;
import java.util.Objects;
import java.util.Optional;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.Function;

/**
 * Thread-safe Java 17+ client for the Skin Cancer Classification AI Platform API.
 */
public final class SkinCancerAIClient implements AutoCloseable {
  public static final String SDK_VERSION = "0.1.0";
  private static final String USER_AGENT = "skin-cancer-ai-java/" + SDK_VERSION;
  private static final Set<Integer> RETRYABLE_STATUS_CODES = Set.of(429, 502, 503, 504);

  @FunctionalInterface
  interface Sleeper {
    void sleep(Duration duration) throws InterruptedException;
  }

  private final ClientConfig config;
  private final HttpClient httpClient;
  private final ExecutorService managedExecutor;
  private final Sleeper sleeper;
  private final AtomicBoolean closed = new AtomicBoolean(false);

  private SkinCancerAIClient(
      ClientConfig config,
      HttpClient customHttpClient,
      Sleeper customSleeper
  ) {
    this.config = Objects.requireNonNull(config, "config must not be null");
    if (customHttpClient != null) {
      this.httpClient = customHttpClient;
      this.managedExecutor = null;
    } else {
      this.managedExecutor =
          Executors.newCachedThreadPool(
              runnable -> {
                Thread t = new Thread(runnable, "skin-cancer-ai-http");
                t.setDaemon(true);
                return t;
              });
      this.httpClient =
          HttpClient.newBuilder()
              .connectTimeout(config.connectTimeout())
              .version(preferredHttpVersion(config.baseUrl()))
              .executor(managedExecutor)
              .build();
    }
    this.sleeper = customSleeper != null ? customSleeper : duration -> Thread.sleep(duration.toMillis());
  }

  public static Builder builder() {
    return new Builder();
  }

  public ClientConfig config() {
    return config;
  }

  public String baseUrl() {
    return config.baseUrl();
  }

  public boolean isClosed() {
    return closed.get();
  }

  /**
   * Check API process liveness via {@code GET /health}.
   */
  public HealthResponse health() {
    HttpResponse<String> response = executeGetWithRetries("/health", false);
    if (response.statusCode() >= 400) {
      throw raiseForErrorResponse(response);
    }
    return decodeBody(response, HealthResponse.class);
  }

  /**
   * Check database and verified model readiness via {@code GET /ready}.
   * Returns a {@link ReadinessResponse} on both HTTP 200 and structured HTTP 503 readiness payloads.
   */
  public ReadinessResponse ready() {
    HttpResponse<String> response = executeGetWithRetries("/ready", true);
    int status = response.statusCode();
    if (status == 200 || (status == 503 && isStructuredReadinessPayload(response.body()))) {
      return decodeBody(response, ReadinessResponse.class);
    }
    throw raiseForErrorResponse(response);
  }

  /**
   * List verified runnable models via {@code GET /api/v1/models}.
   */
  public ModelListResponse listModels() {
    HttpResponse<String> response = executeGetWithRetries("/api/v1/models", false);
    if (response.statusCode() >= 400) {
      throw raiseForErrorResponse(response);
    }
    return decodeBody(response, ModelListResponse.class);
  }

  /**
   * Retrieve metadata for one verified model via {@code GET /api/v1/models/{model_id}}.
   */
  public ModelMetadata getModel(String modelId) {
    String cleaned = UrlEncoding.validateModelId(modelId);
    String encodedId = UrlEncoding.encodePathSegment(cleaned);
    HttpResponse<String> response = executeGetWithRetries("/api/v1/models/" + encodedId, false);
    if (response.statusCode() >= 400) {
      throw raiseForErrorResponse(response);
    }
    return decodeBody(response, ModelMetadata.class);
  }

  /**
   * Run skin lesion classification inference using a local image file and default model.
   * Authenticated with Bearer API key; never automatically retried.
   */
  public PredictionResponse predict(Path imagePath) {
    return predict(imagePath, null);
  }

  /**
   * Run skin lesion classification inference using a local image file and optional model ID.
   * Authenticated with Bearer API key; never automatically retried.
   */
  public PredictionResponse predict(Path imagePath, String modelId) {
    return predict(imagePath, null, null, modelId);
  }

  /**
   * Run skin lesion classification inference using a local image file with explicit filename and
   * MIME content-type overrides and default model. Null overrides infer values from {@code imagePath}.
   * Authenticated with Bearer API key; never automatically retried.
   */
  public PredictionResponse predict(Path imagePath, String filename, String contentType) {
    return predict(imagePath, filename, contentType, null);
  }

  /**
   * Run skin lesion classification inference using a local image file with explicit filename, MIME
   * content-type, and optional model ID overrides. Null overrides infer values from {@code imagePath}.
   * Authenticated with Bearer API key; never automatically retried.
   */
  public PredictionResponse predict(
      Path imagePath, String filename, String contentType, String modelId
  ) {
    ensureOpenAndApiKey();
    String cleanedModelId = normalizeOptionalModelId(modelId);
    MultipartBodyPublisher multipart =
        MultipartBodyPublisher.forPath(imagePath, filename, contentType, cleanedModelId);
    try {
      return executePredictPost(multipart);
    } finally {
      multipart.closeManagedResources();
    }
  }

  /**
   * Run skin lesion classification inference from in-memory bytes and default model.
   * Authenticated with Bearer API key; never automatically retried.
   */
  public PredictionResponse predict(byte[] imageBytes, String filename) {
    return predict(imageBytes, filename, null, null);
  }

  /**
   * Run skin lesion classification inference from in-memory bytes with explicit metadata.
   * Authenticated with Bearer API key; never automatically retried.
   */
  public PredictionResponse predict(
      byte[] imageBytes, String filename, String contentType, String modelId
  ) {
    ensureOpenAndApiKey();
    String cleanedModelId = normalizeOptionalModelId(modelId);
    MultipartBodyPublisher multipart =
        MultipartBodyPublisher.forBytes(imageBytes, filename, contentType, cleanedModelId);
    return executePredictPost(multipart);
  }

  /**
   * Run skin lesion classification inference from a caller-owned {@link InputStream}.
   * Does not close the supplied stream. Authenticated with Bearer API key; never retried.
   */
  public PredictionResponse predict(
      InputStream imageStream, String filename, String contentType, String modelId
  ) {
    ensureOpenAndApiKey();
    String cleanedModelId = normalizeOptionalModelId(modelId);
    MultipartBodyPublisher multipart =
        MultipartBodyPublisher.forInputStream(imageStream, filename, contentType, cleanedModelId);
    return executePredictPost(multipart);
  }

  @Override
  public void close() {
    if (closed.compareAndSet(false, true)) {
      if (httpClient instanceof AutoCloseable closeableClient) {
        try {
          closeableClient.close();
        } catch (Exception ignored) {
          // Best-effort shutdown on Java 21+ HttpClient.
        }
      }
      if (managedExecutor != null) {
        managedExecutor.shutdownNow();
      }
    }
  }

  @Override
  public String toString() {
    return "SkinCancerAIClient{" + "config=" + config + ", closed=" + closed.get() + '}';
  }

  private void ensureOpen() {
    if (closed.get()) {
      throw new IllegalStateException("SkinCancerAIClient is closed and cannot send requests.");
    }
  }

  private void ensureOpenAndApiKey() {
    ensureOpen();
    if (config.apiKey() == null || config.apiKey().isBlank()) {
      throw new AuthenticationException(
          "An API key is required for predictions; configure apiKey(...) or set "
              + ClientConfig.ENV_API_KEY
              + ".",
          "authentication_failed");
    }
  }

  private static String normalizeOptionalModelId(String modelId) {
    if (modelId == null) {
      return null;
    }
    return UrlEncoding.validateModelId(modelId);
  }

  static HttpClient.Version preferredHttpVersion(String baseUrl) {
    // Avoid plaintext h2c Upgrade headers that servers like uvicorn/httptools reject with HTTP 400.
    return baseUrl.regionMatches(true, 0, "http://", 0, 7)
        ? HttpClient.Version.HTTP_1_1
        : HttpClient.Version.HTTP_2;
  }

  private PredictionResponse executePredictPost(MultipartBodyPublisher multipart) {
    HttpRequest request =
        HttpRequest.newBuilder(URI.create(config.baseUrl() + "/api/v1/predict"))
            .version(preferredHttpVersion(config.baseUrl()))
            .timeout(config.requestTimeout())
            .header("Accept", "application/json")
            .header("Authorization", "Bearer " + config.apiKey())
            .header("Content-Type", multipart.contentTypeHeader())
            .header("User-Agent", USER_AGENT)
            .POST(multipart.bodyPublisher())
            .build();

    HttpResponse<String> response;
    try {
      response = httpClient.send(request, HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
    } catch (InterruptedException exc) {
      Thread.currentThread().interrupt();
      throw new RequestInterruptedException(
          "Prediction request interrupted while awaiting response.", exc, config.apiKey());
    } catch (HttpTimeoutException exc) {
      throw new ApiTimeoutException(
          "Prediction request timed out after " + config.requestTimeout().toMillis() + "ms.",
          exc,
          config.apiKey());
    } catch (IOException exc) {
      String detailMsg =
          SecretRedactor.redact(
              "Connection error during prediction request: " + exc.getMessage(), config.apiKey());
      throw new ApiConnectionException(detailMsg, exc, config.apiKey());
    }

    if (response.statusCode() >= 400) {
      throw raiseForErrorResponse(response);
    }
    return decodeBody(response, PredictionResponse.class);
  }

  private HttpResponse<String> executeGetWithRetries(String path, boolean allowStructuredReady503) {
    ensureOpen();
    int maxAttempts = config.maxRetries() + 1;

    for (int attempt = 0; attempt < maxAttempts; attempt++) {
      boolean isLast = attempt >= maxAttempts - 1;
      HttpRequest request =
          HttpRequest.newBuilder(URI.create(config.baseUrl() + path))
              .version(preferredHttpVersion(config.baseUrl()))
              .timeout(config.requestTimeout())
              .header("Accept", "application/json")
              .header("User-Agent", USER_AGENT)
              .GET()
              .build();

      HttpResponse<String> response;
      try {
        response = httpClient.send(request, HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
      } catch (InterruptedException exc) {
        Thread.currentThread().interrupt();
        throw new RequestInterruptedException(
            "Request GET " + path + " was interrupted.", exc, config.apiKey());
      } catch (HttpTimeoutException exc) {
        if (!isLast) {
          sleepBeforeRetry(path, attempt, null);
          continue;
        }
        throw new ApiTimeoutException(
            "Request GET " + path + " timed out after " + config.requestTimeout().toMillis() + "ms.",
            exc,
            config.apiKey());
      } catch (IOException exc) {
        if (!isLast) {
          sleepBeforeRetry(path, attempt, null);
          continue;
        }
        String detailMsg =
            SecretRedactor.redact(
                "Connection error on GET " + path + ": " + exc.getMessage(), config.apiKey());
        throw new ApiConnectionException(detailMsg, exc, config.apiKey());
      }

      if (allowStructuredReady503
          && response.statusCode() == 503
          && isStructuredReadinessPayload(response.body())) {
        return response;
      }

      if (RETRYABLE_STATUS_CODES.contains(response.statusCode()) && !isLast) {
        Integer retryAfter = parseRetryAfterSeconds(response.headers());
        sleepBeforeRetry(path, attempt, retryAfter);
        continue;
      }

      return response;
    }

    throw new ApiConnectionException("Exhausted retries calling GET " + path + ".", null, config.apiKey());
  }

  private void sleepBeforeRetry(String path, int attempt, Integer retryAfterSeconds) {
    Duration delay = computeRetryDelay(attempt, retryAfterSeconds);
    if (delay.isZero() || delay.isNegative()) {
      return;
    }
    try {
      sleeper.sleep(delay);
    } catch (InterruptedException exc) {
      Thread.currentThread().interrupt();
      throw new RequestInterruptedException(
          "Interrupted during retry backoff for GET " + path + ".", exc, config.apiKey());
    }
  }

  private Duration computeRetryDelay(int attempt, Integer retryAfterSeconds) {
    Duration raw;
    if (retryAfterSeconds != null) {
      raw = Duration.ofSeconds(retryAfterSeconds);
    } else {
      long multiplier = 1L << Math.min(30, attempt);
      raw = config.retryBackoff().multipliedBy(multiplier);
    }
    if (raw.compareTo(config.maxRetryDelay()) > 0) {
      return config.maxRetryDelay();
    }
    return raw.isNegative() ? Duration.ZERO : raw;
  }

  private static Integer parseRetryAfterSeconds(HttpHeaders headers) {
    Optional<String> raw = headers.firstValue("retry-after");
    if (raw.isEmpty()) {
      return null;
    }
    String token = raw.get().trim();
    if (token.isEmpty()) {
      return null;
    }
    try {
      double parsed = Double.parseDouble(token);
      if (Double.isFinite(parsed)) {
        return Math.max(0, (int) parsed);
      }
    } catch (NumberFormatException ignored) {
      return null;
    }
    return null;
  }

  private static boolean isStructuredReadinessPayload(String body) {
    JsonNode obj = JsonCodec.tryParseObject(body);
    return obj != null && obj.has("ready") && obj.get("ready").isBoolean() && obj.has("database");
  }

  private <T> T decodeBody(HttpResponse<String> response, Class<T> targetClass) {
    String body = response.body();
    if (body == null || body.isBlank()) {
      throw new ServerException(
          "API returned empty JSON payload (HTTP " + response.statusCode() + ").",
          response.statusCode(),
          null,
          response.headers().firstValue("x-request-id").orElse(null),
          null,
          null,
          null,
          config.apiKey());
    }
    try {
      return JsonCodec.decodeValidated(body, targetClass);
    } catch (IOException | JsonCodec.SchemaValidationException | IllegalArgumentException exc) {
      throw new ServerException(
          "API response validation failed for "
              + targetClass.getSimpleName()
              + ": "
              + exc.getMessage(),
          response.statusCode(),
          null,
          response.headers().firstValue("x-request-id").orElse(null),
          null,
          null,
          exc,
          config.apiKey());
    }
  }

  private SkinCancerAIException raiseForErrorResponse(HttpResponse<String> response) {
    int status = response.statusCode();
    String requestId = response.headers().firstValue("x-request-id").orElse(null);
    Integer retryAfter = parseRetryAfterSeconds(response.headers());
    String errorCode = null;
    String detail = null;
    String message = "API request failed with HTTP " + status + ".";

    JsonNode node = JsonCodec.tryParseObject(response.body());
    if (node != null) {
      ErrorResponse parsed = JsonCodec.tryParseValidatedErrorResponse(node);
      if (parsed != null) {
        errorCode = parsed.errorCode();
        message = parsed.message();
        detail = parsed.detail();
        if (parsed.requestId() != null && !parsed.requestId().isBlank()) {
          requestId = parsed.requestId();
        }
      } else {
        JsonNode fallbackMsg = node.hasNonNull("message") ? node.get("message") : node.get("detail");
        if (fallbackMsg != null && fallbackMsg.isTextual() && !fallbackMsg.asText().isBlank()) {
          message = fallbackMsg.asText().trim();
        }
      }
    }

    if (status == 401 || status == 403) {
      return new AuthenticationException(
          message, status, errorCode, requestId, detail, retryAfter, null, config.apiKey());
    }
    if (status == 404) {
      return new NotFoundException(
          message, status, errorCode, requestId, detail, retryAfter, null, config.apiKey());
    }
    if (status == 429) {
      return new RateLimitException(
          message, status, errorCode, requestId, detail, retryAfter, null, config.apiKey());
    }
    if (status == 400 || status == 413 || status == 415 || status == 422) {
      return new ValidationException(
          message, status, errorCode, requestId, detail, retryAfter, null, config.apiKey());
    }
    if (status >= 500) {
      return new ServerException(
          message, status, errorCode, requestId, detail, retryAfter, null, config.apiKey());
    }
    return new SkinCancerAIException(
        message, status, errorCode, requestId, detail, retryAfter, null, config.apiKey());
  }

  public static final class Builder {
    private final ClientConfig.Builder configBuilder = ClientConfig.builder();
    private HttpClient customHttpClient;
    private Sleeper customSleeper;

    private Builder() {}

    public Builder baseUrl(String baseUrl) {
      configBuilder.baseUrl(baseUrl);
      return this;
    }

    public Builder apiKey(String apiKey) {
      configBuilder.apiKey(apiKey);
      return this;
    }

    public Builder requestTimeout(Duration requestTimeout) {
      configBuilder.requestTimeout(requestTimeout);
      return this;
    }

    public Builder connectTimeout(Duration connectTimeout) {
      configBuilder.connectTimeout(connectTimeout);
      return this;
    }

    public Builder maxRetries(int maxRetries) {
      configBuilder.maxRetries(maxRetries);
      return this;
    }

    public Builder retryBackoff(Duration retryBackoff) {
      configBuilder.retryBackoff(retryBackoff);
      return this;
    }

    public Builder maxRetryDelay(Duration maxRetryDelay) {
      configBuilder.maxRetryDelay(maxRetryDelay);
      return this;
    }

    Builder envLookup(Function<String, String> envLookup) {
      configBuilder.envLookup(envLookup);
      return this;
    }

    Builder httpClient(HttpClient httpClient) {
      this.customHttpClient = httpClient;
      return this;
    }

    Builder sleeper(Sleeper sleeper) {
      this.customSleeper = sleeper;
      return this;
    }

    public SkinCancerAIClient build() {
      return new SkinCancerAIClient(configBuilder.build(), customHttpClient, customSleeper);
    }
  }
}
