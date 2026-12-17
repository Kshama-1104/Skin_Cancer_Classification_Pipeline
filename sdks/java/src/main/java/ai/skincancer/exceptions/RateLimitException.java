package ai.skincancer.exceptions;

/**
 * Raised on HTTP 429 rate-limit or quota-exceeded responses.
 */
public class RateLimitException extends SkinCancerAIException {
  private static final long serialVersionUID = 1L;

  public RateLimitException(
      String message,
      Integer statusCode,
      String errorCode,
      String requestId,
      String detail,
      Integer retryAfterSeconds,
      Throwable cause,
      String secretToRedact
  ) {
    super(message, statusCode, errorCode, requestId, detail, retryAfterSeconds, cause, secretToRedact);
  }
}
