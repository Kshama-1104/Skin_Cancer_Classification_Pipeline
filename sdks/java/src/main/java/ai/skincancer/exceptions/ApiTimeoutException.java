package ai.skincancer.exceptions;

/**
 * Raised when an HTTP request exceeds the configured connect or request timeout.
 */
public class ApiTimeoutException extends SkinCancerAIException {
  private static final long serialVersionUID = 1L;

  public ApiTimeoutException(String message, Throwable cause, String secretToRedact) {
    super(message, null, null, null, null, null, cause, secretToRedact);
  }
}
