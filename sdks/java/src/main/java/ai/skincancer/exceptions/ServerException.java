package ai.skincancer.exceptions;

/**
 * Raised on HTTP 5xx server failures or malformed/unparseable JSON responses.
 */
public class ServerException extends SkinCancerAIException {
  private static final long serialVersionUID = 1L;

  public ServerException(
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
