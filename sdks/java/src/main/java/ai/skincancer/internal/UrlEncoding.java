package ai.skincancer.internal;

import ai.skincancer.exceptions.ValidationException;
import java.nio.charset.StandardCharsets;

/**
 * RFC 3986 path-segment validation and UTF-8 percent-encoding utilities.
 */
public final class UrlEncoding {
  private static final char[] HEX = "0123456789ABCDEF".toCharArray();

  private UrlEncoding() {}

  /**
   * Validate that {@code modelId} represents a single safe identifier segment without path
   * traversal, query/fragment delimiters, or ASCII control characters.
   */
  public static String validateModelId(String modelId) {
    if (modelId == null) {
      throw new ValidationException("modelId must be a non-empty string.");
    }
    String cleaned = modelId.trim();
    if (cleaned.isEmpty()) {
      throw new ValidationException("modelId must be a non-empty string.");
    }
    if (".".equals(cleaned) || "..".equals(cleaned)) {
      throw new ValidationException("modelId must not be '.' or '..'.");
    }
    for (int i = 0; i < cleaned.length(); i++) {
      char ch = cleaned.charAt(i);
      if (ch <= 0x1F || ch == 0x7F) {
        throw new ValidationException("modelId must not contain ASCII control characters.");
      }
      if (ch == '/' || ch == '\\' || ch == '?' || ch == '#') {
        throw new ValidationException(
            "modelId must not contain path separators or query characters.");
      }
    }
    return cleaned;
  }

  /**
   * Encode {@code segment} as one RFC 3986 UTF-8 path segment, preserving only unreserved
   * characters {@code [A-Za-z0-9._~-]} and uppercase-encoding all other UTF-8 bytes.
   */
  public static String encodePathSegment(String segment) {
    byte[] bytes = segment.getBytes(StandardCharsets.UTF_8);
    StringBuilder sb = new StringBuilder(bytes.length);
    for (byte b : bytes) {
      int unsigned = b & 0xFF;
      if (isUnreserved(unsigned)) {
        sb.append((char) unsigned);
      } else {
        sb.append('%');
        sb.append(HEX[(unsigned >>> 4) & 0x0F]);
        sb.append(HEX[unsigned & 0x0F]);
      }
    }
    return sb.toString();
  }

  private static boolean isUnreserved(int ch) {
    return (ch >= 'A' && ch <= 'Z')
        || (ch >= 'a' && ch <= 'z')
        || (ch >= '0' && ch <= '9')
        || ch == '-'
        || ch == '.'
        || ch == '_'
        || ch == '~';
  }
}
