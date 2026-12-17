package ai.skincancer.exceptions;

/**
 * Raised on HTTP 401/403 authentication, verification, or scope errors, or missing API keys.
 */
public class AuthenticationException extends SkinCancerAIException {
  private static final long serialVersionUID = 1L;

  public AuthenticationException(String message, String errorCode) {
    super(message, null, errorCode, null, null, null, null, null);
  }

  public AuthenticationException(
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
