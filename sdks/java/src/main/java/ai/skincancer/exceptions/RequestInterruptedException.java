package ai.skincancer.exceptions;

/**
 * Raised when the calling thread is interrupted while waiting on an HTTP call or retry backoff.
 * Restores {@link Thread#interrupt()} before throwing so callers observe the interruption cleanly.
 */
public class RequestInterruptedException extends SkinCancerAIException {
  private static final long serialVersionUID = 1L;

  public RequestInterruptedException(String message, Throwable cause, String secretToRedact) {
    super(message, null, "request_interrupted", null, null, null, cause, secretToRedact);
  }
}
