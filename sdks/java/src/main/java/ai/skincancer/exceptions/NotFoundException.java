package ai.skincancer.exceptions;

/**
 * Raised on HTTP 404 resource lookup errors (for example {@code unknown_model}).
 */
public class NotFoundException extends SkinCancerAIException {
  private static final long serialVersionUID = 1L;

  public NotFoundException(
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
