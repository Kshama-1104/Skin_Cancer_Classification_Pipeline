package ai.skincancer.exceptions;

import ai.skincancer.internal.SecretRedactor;
import java.util.Collections;

/**
 * Base runtime exception for errors raised by the Skin Cancer Classification AI Java SDK.
 */
public class SkinCancerAIException extends RuntimeException {
  private static final long serialVersionUID = 1L;

  private final Integer statusCode;
  private final String errorCode;
  private final String requestId;
  private final String detail;
  private final Integer retryAfterSeconds;

  public SkinCancerAIException(String message) {
    this(message, null, null, null, null, null, null, null);
  }

  public SkinCancerAIException(
      String message,
      Integer statusCode,
      String errorCode,
      String requestId,
      String detail,
      Integer retryAfterSeconds,
      Throwable cause,
      String secretToRedact
  ) {
    super(SecretRedactor.redact(message, secretToRedact), cause);
    this.statusCode = statusCode;
    this.errorCode = errorCode;
    this.requestId = requestId;
    this.detail =
        detail == null
            ? null
            : SecretRedactor.redact(
                detail,
                secretToRedact == null
                    ? Collections.emptyList()
                    : Collections.singletonList(secretToRedact));
    this.retryAfterSeconds = retryAfterSeconds;
  }

  public Integer getStatusCode() {
    return statusCode;
  }

  public String getErrorCode() {
    return errorCode;
  }

  public String getRequestId() {
    return requestId;
  }

  public String getDetail() {
    return detail;
  }

  public Integer getRetryAfterSeconds() {
    return retryAfterSeconds;
  }

  @Override
  public String toString() {
    StringBuilder sb = new StringBuilder(getClass().getSimpleName());
    sb.append("(message=").append(getMessage());
    if (statusCode != null) {
      sb.append(", statusCode=").append(statusCode);
    }
    if (errorCode != null) {
      sb.append(", errorCode=").append(errorCode);
    }
    if (requestId != null) {
      sb.append(", requestId=").append(requestId);
    }
    if (retryAfterSeconds != null) {
      sb.append(", retryAfterSeconds=").append(retryAfterSeconds);
    }
    sb.append(')');
    return sb.toString();
  }
}
