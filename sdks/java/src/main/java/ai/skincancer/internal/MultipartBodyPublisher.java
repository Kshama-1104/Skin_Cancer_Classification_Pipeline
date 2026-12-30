package ai.skincancer.internal;

import ai.skincancer.exceptions.ValidationException;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.UncheckedIOException;
import java.net.http.HttpRequest;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Iterator;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.NoSuchElementException;
import java.util.UUID;

/**
 * Builds RFC 7578 {@code multipart/form-data} HTTP request bodies without external HTTP dependencies.
 * Supports local {@link Path} files (streamed and auto-closed), raw {@code byte[]}, and caller-owned
 * {@link InputStream} sources (streamed without closing caller streams).
 */
public final class MultipartBodyPublisher {
  private static final int STREAM_CHUNK_BYTES = 64 * 1024;
  private static final int MAX_CONSECUTIVE_ZERO_READS = 100;
  private static final Map<String, String> CONTENT_TYPES_BY_EXT =
      Map.of(
          ".png", "image/png",
          ".jpg", "image/jpeg",
          ".jpeg", "image/jpeg",
          ".webp", "image/webp");

  private final String boundary;
  private final String contentTypeHeader;
  private final HttpRequest.BodyPublisher bodyPublisher;
  private final AutoCloseable cleanupResource;

  private MultipartBodyPublisher(
      String boundary,
      HttpRequest.BodyPublisher bodyPublisher,
      AutoCloseable cleanupResource
  ) {
    this.boundary = boundary;
    this.contentTypeHeader = "multipart/form-data; boundary=" + boundary;
    this.bodyPublisher = bodyPublisher;
    this.cleanupResource = cleanupResource;
  }

  public String boundary() {
    return boundary;
  }

  public String contentTypeHeader() {
    return contentTypeHeader;
  }

  public HttpRequest.BodyPublisher bodyPublisher() {
    return bodyPublisher;
  }

  public void closeManagedResources() {
    if (cleanupResource != null) {
      try {
        cleanupResource.close();
      } catch (Exception ignored) {
        // Best-effort cleanup of SDK-opened file stream.
      }
    }
  }

  public static String guessContentType(String filename) {
    if (filename == null) {
      return "application/octet-stream";
    }
    int dot = filename.lastIndexOf('.');
    if (dot >= 0) {
      String ext = filename.substring(dot).toLowerCase(Locale.ROOT);
      String matched = CONTENT_TYPES_BY_EXT.get(ext);
      if (matched != null) {
        return matched;
      }
    }
    return "application/octet-stream";
  }

  public static MultipartBodyPublisher forPath(
      Path imagePath, String modelId
  ) {
    return forPath(imagePath, null, null, modelId);
  }

  public static MultipartBodyPublisher forPath(
      Path imagePath, String filenameOverride, String contentTypeOverride, String modelId
  ) {
    if (imagePath == null) {
      throw new ValidationException("imagePath must not be null.");
    }
    if (filenameOverride != null && filenameOverride.isBlank()) {
      throw new ValidationException("filename cannot be blank when provided.");
    }
    if (contentTypeOverride != null && contentTypeOverride.isBlank()) {
      throw new ValidationException("contentType cannot be blank when provided.");
    }
    if (!Files.isRegularFile(imagePath)) {
      Path name = imagePath.getFileName();
      throw new ValidationException(
          "Image file not found: " + (name != null ? name.toString() : "unknown"));
    }

    long fileSize;
    try {
      fileSize = Files.size(imagePath);
    } catch (IOException exc) {
      throw new ValidationException("Unable to inspect image file size.", exc);
    }
    if (fileSize <= 0) {
      throw new ValidationException("Image file is empty.");
    }

    String defaultName =
        imagePath.getFileName() != null ? imagePath.getFileName().toString() : "lesion.png";
    String resolvedFilename =
        filenameOverride != null ? sanitizeHeaderParam(filenameOverride.trim()) : sanitizeHeaderParam(defaultName);
    String resolvedContentType = normalizeContentType(contentTypeOverride, resolvedFilename);

    String boundary = newBoundary();
    byte[] prefix = buildImagePrefix(boundary, resolvedFilename, resolvedContentType);
    byte[] suffix = buildSuffix(boundary, modelId);
    long totalLength = (long) prefix.length + fileSize + (long) suffix.length;

    InputStream managedStream;
    try {
      managedStream = Files.newInputStream(imagePath);
    } catch (IOException exc) {
      throw new ValidationException("Unable to open image file for reading.", exc);
    }

    Iterable<byte[]> chunks = () -> new StreamChunkIterator(prefix, null, managedStream, suffix, true);
    HttpRequest.BodyPublisher publisher =
        HttpRequest.BodyPublishers.fromPublisher(
            HttpRequest.BodyPublishers.ofByteArrays(chunks),
            totalLength);
    return new MultipartBodyPublisher(boundary, publisher, managedStream);
  }

  public static MultipartBodyPublisher forBytes(
      byte[] imageBytes, String filename, String contentType, String modelId
  ) {
    if (imageBytes == null || imageBytes.length == 0) {
      throw new ValidationException("Image bytes payload must not be empty.");
    }
    String resolvedName = normalizeFilename(filename);
    String resolvedType = normalizeContentType(contentType, resolvedName);
    byte[] payloadCopy = Arrays.copyOf(imageBytes, imageBytes.length);

    String boundary = newBoundary();
    byte[] prefix = buildImagePrefix(boundary, resolvedName, resolvedType);
    byte[] suffix = buildSuffix(boundary, modelId);
    long totalLength = (long) prefix.length + (long) payloadCopy.length + (long) suffix.length;

    List<byte[]> parts = List.of(prefix, payloadCopy, suffix);
    HttpRequest.BodyPublisher publisher =
        HttpRequest.BodyPublishers.fromPublisher(
            HttpRequest.BodyPublishers.ofByteArrays(parts),
            totalLength);
    return new MultipartBodyPublisher(boundary, publisher, null);
  }

  public static MultipartBodyPublisher forInputStream(
      InputStream imageStream, String filename, String contentType, String modelId
  ) {
    if (imageStream == null) {
      throw new ValidationException("imageStream must not be null.");
    }

    byte[] firstChunk;
    try {
      firstChunk = readFirstNonEmptyChunk(imageStream);
    } catch (IOException exc) {
      throw new ValidationException("Unable to read from image stream.", exc);
    }
    if (firstChunk.length == 0) {
      throw new ValidationException("Image stream must not be empty.");
    }

    String resolvedName = normalizeFilename(filename);
    String resolvedType = normalizeContentType(contentType, resolvedName);

    String boundary = newBoundary();
    byte[] prefix = buildImagePrefix(boundary, resolvedName, resolvedType);
    byte[] suffix = buildSuffix(boundary, modelId);

    Iterable<byte[]> chunks = () -> new StreamChunkIterator(prefix, firstChunk, imageStream, suffix, false);
    HttpRequest.BodyPublisher publisher = HttpRequest.BodyPublishers.ofByteArrays(chunks);
    // Do NOT close caller-owned InputStream.
    return new MultipartBodyPublisher(boundary, publisher, null);
  }

  private static String newBoundary() {
    return "----SkinCancerAIFormBoundary" + UUID.randomUUID().toString().replace("-", "");
  }

  private static String normalizeFilename(String filename) {
    String candidate = (filename == null || filename.isBlank()) ? "lesion.png" : filename.trim();
    return sanitizeHeaderParam(candidate);
  }

  private static String normalizeContentType(String contentType, String resolvedName) {
    if (contentType != null && !contentType.isBlank()) {
      return sanitizeHeaderValue(contentType.trim());
    }
    return guessContentType(resolvedName);
  }

  private static String sanitizeHeaderParam(String raw) {
    return raw.replace("\"", "_").replace("\r", "").replace("\n", "");
  }

  private static String sanitizeHeaderValue(String raw) {
    return raw.replace("\r", "").replace("\n", "");
  }

  private static byte[] buildImagePrefix(String boundary, String filename, String contentType) {
    String header =
        "--"
            + boundary
            + "\r\n"
            + "Content-Disposition: form-data; name=\"image\"; filename=\""
            + sanitizeHeaderParam(filename)
            + "\"\r\n"
            + "Content-Type: "
            + sanitizeHeaderValue(contentType)
            + "\r\n\r\n";
    return header.getBytes(StandardCharsets.UTF_8);
  }

  private static byte[] buildSuffix(String boundary, String modelId) {
    StringBuilder sb = new StringBuilder();
    sb.append("\r\n");
    if (modelId != null) {
      sb.append("--").append(boundary).append("\r\n");
      sb.append("Content-Disposition: form-data; name=\"model_id\"\r\n\r\n");
      sb.append(modelId).append("\r\n");
    }
    sb.append("--").append(boundary).append("--\r\n");
    return sb.toString().getBytes(StandardCharsets.UTF_8);
  }

  private static byte[] readFirstNonEmptyChunk(InputStream stream) throws IOException {
    ByteArrayOutputStream out = new ByteArrayOutputStream();
    byte[] buf = new byte[STREAM_CHUNK_BYTES];
    int total = 0;
    int zeroReads = 0;
    while (total < STREAM_CHUNK_BYTES) {
      int read = stream.read(buf, 0, buf.length - total);
      if (read == -1) {
        break;
      }
      if (read > 0) {
        out.write(buf, 0, read);
        total += read;
        zeroReads = 0;
      } else if (++zeroReads >= MAX_CONSECUTIVE_ZERO_READS) {
        throw new IOException("Image stream returned 0 bytes repeatedly without EOF.");
      }
    }
    return out.toByteArray();
  }

  private static final class StreamChunkIterator implements Iterator<byte[]> {
    private final byte[] prefix;
    private final byte[] firstChunk;
    private final InputStream stream;
    private final byte[] suffix;
    private final boolean closeStreamOnFinish;

    private final List<byte[]> queued = new ArrayList<>(2);
    private boolean prefixSent;
    private boolean firstSent;
    private boolean streamDone;
    private boolean suffixSent;

    private StreamChunkIterator(
        byte[] prefix,
        byte[] firstChunk,
        InputStream stream,
        byte[] suffix,
        boolean closeStreamOnFinish
    ) {
      this.prefix = prefix;
      this.firstChunk = firstChunk;
      this.stream = stream;
      this.suffix = suffix;
      this.closeStreamOnFinish = closeStreamOnFinish;
      this.firstSent = firstChunk == null;
    }

    @Override
    public boolean hasNext() {
      if (!queued.isEmpty()) {
        return true;
      }
      if (!prefixSent) {
        queued.add(prefix);
        prefixSent = true;
        return true;
      }
      if (!firstSent) {
        queued.add(firstChunk);
        firstSent = true;
        return true;
      }
      if (!streamDone) {
        byte[] buf = new byte[STREAM_CHUNK_BYTES];
        int zeroReads = 0;
        try {
          while (true) {
            int read = stream.read(buf);
            if (read > 0) {
              queued.add(read == buf.length ? buf : Arrays.copyOf(buf, read));
              return true;
            }
            if (read < 0) {
              streamDone = true;
              closeManagedIfNeeded();
              break;
            }
            if (++zeroReads >= MAX_CONSECUTIVE_ZERO_READS) {
              streamDone = true;
              closeManagedIfNeeded();
              throw new UncheckedIOException(
                  new IOException(
                      "Image stream returned 0 bytes repeatedly without EOF during multipart upload."));
            }
          }
        } catch (IOException exc) {
          streamDone = true;
          closeManagedIfNeeded();
          throw new IllegalStateException("Failed reading image stream during multipart upload.", exc);
        }
      }
      if (!suffixSent) {
        queued.add(suffix);
        suffixSent = true;
        return true;
      }
      return false;
    }

    @Override
    public byte[] next() {
      if (!hasNext()) {
        throw new NoSuchElementException();
      }
      return queued.remove(0);
    }

    private void closeManagedIfNeeded() {
      if (closeStreamOnFinish) {
        try {
          stream.close();
        } catch (IOException ignored) {
          // Best-effort close on SDK-owned file stream.
        }
      }
    }
  }
}
