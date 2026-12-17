package ai.skincancer.exceptions;

/**
 * Raised on HTTP 400/413/415/422 errors or invalid local client configuration and upload inputs.
 */
public class ValidationException extends SkinCancerAIException {
  private static final long serialVersionUID = 1L;

  public ValidationException(String message) {
    super(message);
  }

  public ValidationException(String message, Throwable cause) {
    super(message, null, null, null, null, null, cause, null);
  }

  public ValidationException(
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
