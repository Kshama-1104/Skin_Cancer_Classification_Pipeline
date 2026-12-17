package ai.skincancer.internal;

import java.util.Collection;
import java.util.Collections;
import java.util.regex.Pattern;

/**
 * Utilities for scrubbing Bearer tokens, API-key prefixes, and explicit credential strings
 * from error messages, details, and diagnostic {@code toString()} output.
 */
public final class SecretRedactor {
  private static final Pattern BEARER_PATTERN =
      Pattern.compile("(?i)(Bearer\\s+)[A-Za-z0-9._-]+");
  private static final Pattern API_KEY_PATTERN =
      Pattern.compile("\\bsk_(?:live|test)_[A-Za-z0-9._-]+\\b");

  private SecretRedactor() {}

  public static String redact(String text, String secret) {
    if (text == null) {
      return null;
    }
    return redact(text, secret == null ? Collections.emptyList() : Collections.singletonList(secret));
  }

  public static String redact(String text, Collection<String> secrets) {
    if (text == null) {
      return null;
    }
    String cleaned = text;
    if (secrets != null) {
      for (String secret : secrets) {
        if (secret != null && secret.length() >= 4) {
          cleaned = cleaned.replace(secret, "[REDACTED]");
        }
      }
    }
    cleaned = BEARER_PATTERN.matcher(cleaned).replaceAll("$1[REDACTED]");
    cleaned = API_KEY_PATTERN.matcher(cleaned).replaceAll("[REDACTED_API_KEY]");
    return cleaned;
  }
}
