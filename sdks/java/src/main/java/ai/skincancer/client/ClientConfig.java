package ai.skincancer.client;

import ai.skincancer.exceptions.ValidationException;
import java.net.URI;
import java.time.Duration;
import java.util.Objects;
import java.util.function.Function;

/**
 * Immutable, validated configuration for {@link SkinCancerAIClient}.
 */
public final class ClientConfig {
  public static final String ENV_BASE_URL = "SKIN_CANCER_API_BASE_URL";
  public static final String ENV_API_KEY = "SKIN_CANCER_API_KEY";

  public static final Duration DEFAULT_REQUEST_TIMEOUT = Duration.ofSeconds(30);
  public static final Duration DEFAULT_CONNECT_TIMEOUT = Duration.ofSeconds(5);
  public static final int DEFAULT_MAX_RETRIES = 2;
  public static final Duration DEFAULT_RETRY_BACKOFF = Duration.ofMillis(250);
  public static final Duration DEFAULT_MAX_RETRY_DELAY = Duration.ofSeconds(10);

  private final String baseUrl;
  private final String apiKey;
  private final Duration requestTimeout;
  private final Duration connectTimeout;
  private final int maxRetries;
  private final Duration retryBackoff;
  private final Duration maxRetryDelay;

  private ClientConfig(
      String baseUrl,
      String apiKey,
      Duration requestTimeout,
      Duration connectTimeout,
      int maxRetries,
      Duration retryBackoff,
      Duration maxRetryDelay
  ) {
    this.baseUrl = baseUrl;
    this.apiKey = apiKey;
    this.requestTimeout = requestTimeout;
    this.connectTimeout = connectTimeout;
    this.maxRetries = maxRetries;
    this.retryBackoff = retryBackoff;
    this.maxRetryDelay = maxRetryDelay;
  }

  public static Builder builder() {
    return new Builder();
  }

  public String baseUrl() {
    return baseUrl;
  }

  public String apiKey() {
    return apiKey;
  }

  public Duration requestTimeout() {
    return requestTimeout;
  }

  public Duration connectTimeout() {
    return connectTimeout;
  }

  public int maxRetries() {
    return maxRetries;
  }

  public Duration retryBackoff() {
    return retryBackoff;
  }

  public Duration maxRetryDelay() {
    return maxRetryDelay;
  }

  @Override
  public String toString() {
    String keyState = apiKey == null ? "null" : "'[REDACTED]'";
    return "ClientConfig{"
        + "baseUrl='"
        + baseUrl
        + '\''
        + ", apiKey="
        + keyState
        + ", requestTimeout="
        + requestTimeout
        + ", connectTimeout="
        + connectTimeout
        + ", maxRetries="
        + maxRetries
        + ", retryBackoff="
        + retryBackoff
        + ", maxRetryDelay="
        + maxRetryDelay
        + '}';
  }

  static String normalizeBaseUrl(String rawUrl) {
    if (rawUrl == null || rawUrl.isBlank()) {
      throw new ValidationException(
          "API base URL is required; configure baseUrl(...) or set " + ENV_BASE_URL + ".");
    }
    String cleaned = rawUrl.trim().replaceAll("/+$", "");
    URI parsed;
    try {
      parsed = URI.create(cleaned);
    } catch (IllegalArgumentException exc) {
      throw new ValidationException(
          "baseUrl must be a valid HTTP or HTTPS URL (for example, 'https://api.example.com').",
          exc);
    }

    String scheme = parsed.getScheme();
    String host = parsed.getHost();
    if (scheme == null
        || (!scheme.equalsIgnoreCase("http") && !scheme.equalsIgnoreCase("https"))
        || host == null
        || host.isBlank()) {
      throw new ValidationException(
          "baseUrl must be a valid HTTP or HTTPS URL (for example, 'https://api.example.com').");
    }
    if (parsed.getRawUserInfo() != null || parsed.getUserInfo() != null) {
      throw new ValidationException("baseUrl must not contain embedded URL credentials.");
    }
    if (parsed.getRawQuery() != null || parsed.getRawFragment() != null) {
      throw new ValidationException("baseUrl must not contain query parameters or fragments.");
    }
    return cleaned;
  }

  public static final class Builder {
    private String baseUrl;
    private String apiKey;
    private Duration requestTimeout = DEFAULT_REQUEST_TIMEOUT;
    private Duration connectTimeout = DEFAULT_CONNECT_TIMEOUT;
    private int maxRetries = DEFAULT_MAX_RETRIES;
    private Duration retryBackoff = DEFAULT_RETRY_BACKOFF;
    private Duration maxRetryDelay = DEFAULT_MAX_RETRY_DELAY;
    private Function<String, String> envLookup = System::getenv;

    private Builder() {}

    public Builder baseUrl(String baseUrl) {
      this.baseUrl = baseUrl;
      return this;
    }

    public Builder apiKey(String apiKey) {
      this.apiKey = apiKey;
      return this;
    }

    public Builder requestTimeout(Duration requestTimeout) {
      this.requestTimeout = Objects.requireNonNull(requestTimeout, "requestTimeout must not be null");
      return this;
    }

    public Builder connectTimeout(Duration connectTimeout) {
      this.connectTimeout = Objects.requireNonNull(connectTimeout, "connectTimeout must not be null");
      return this;
    }

    public Builder maxRetries(int maxRetries) {
      this.maxRetries = maxRetries;
      return this;
    }

    public Builder retryBackoff(Duration retryBackoff) {
      this.retryBackoff = Objects.requireNonNull(retryBackoff, "retryBackoff must not be null");
      return this;
    }

    public Builder maxRetryDelay(Duration maxRetryDelay) {
      this.maxRetryDelay = Objects.requireNonNull(maxRetryDelay, "maxRetryDelay must not be null");
      return this;
    }

    Builder envLookup(Function<String, String> envLookup) {
      this.envLookup = Objects.requireNonNull(envLookup, "envLookup must not be null");
      return this;
    }

    public ClientConfig build() {
      String rawBase = baseUrl != null ? baseUrl : envLookup.apply(ENV_BASE_URL);
      String normalizedBase = normalizeBaseUrl(rawBase);

      String rawKey = apiKey != null ? apiKey : envLookup.apply(ENV_API_KEY);
      String trimmedKey = (rawKey != null && !rawKey.isBlank()) ? rawKey.trim() : null;

      if (requestTimeout.isZero() || requestTimeout.isNegative()) {
        throw new ValidationException("requestTimeout must be positive.");
      }
      if (connectTimeout.isZero() || connectTimeout.isNegative()) {
        throw new ValidationException("connectTimeout must be positive.");
      }
      if (maxRetries < 0) {
        throw new ValidationException("maxRetries must be >= 0.");
      }
      if (retryBackoff.isNegative()) {
        throw new ValidationException("retryBackoff must be >= 0.");
      }
      if (maxRetryDelay.isNegative()) {
        throw new ValidationException("maxRetryDelay must be >= 0.");
      }

      return new ClientConfig(
          normalizedBase,
          trimmedKey,
          requestTimeout,
          connectTimeout,
          maxRetries,
          retryBackoff,
          maxRetryDelay);
    }
  }
}
