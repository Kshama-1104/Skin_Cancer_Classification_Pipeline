package ai.skincancer.exceptions;

/**
 * Raised when the SDK fails to connect to or exchange HTTP traffic with the API server.
 */
public class ApiConnectionException extends SkinCancerAIException {
  private static final long serialVersionUID = 1L;

  public ApiConnectionException(String message, Throwable cause, String secretToRedact) {
    super(message, null, null, null, null, null, cause, secretToRedact);
  }
}
