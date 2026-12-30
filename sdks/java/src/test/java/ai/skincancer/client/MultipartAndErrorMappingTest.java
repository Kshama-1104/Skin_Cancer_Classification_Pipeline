package ai.skincancer.client;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import ai.skincancer.exceptions.AuthenticationException;
import ai.skincancer.exceptions.NotFoundException;
import ai.skincancer.exceptions.RateLimitException;
import ai.skincancer.exceptions.ServerException;
import ai.skincancer.exceptions.SkinCancerAIException;
import ai.skincancer.exceptions.ValidationException;
import ai.skincancer.internal.MultipartBodyPublisher;
import ai.skincancer.internal.SecretRedactor;
import ai.skincancer.models.PredictionResponse;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpHandler;
import com.sun.net.httpserver.HttpServer;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.io.UncheckedIOException;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.stream.Stream;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.Arguments;
import org.junit.jupiter.params.provider.MethodSource;

class MultipartAndErrorMappingTest {
  private final List<HttpServer> servers = new ArrayList<>();

  @TempDir
  Path tempDir;

  @AfterEach
  void tearDown() {
    for (HttpServer server : servers) {
      server.stop(0);
    }
    servers.clear();
  }

  private static String dummyApiKey() {
    return "sk_" + "live_multipart0000.syntheticmocktokenvalue789";
  }

  private String startServer(HttpHandler handler) throws IOException {
    HttpServer server =
        HttpServer.create(new InetSocketAddress(InetAddress.getLoopbackAddress(), 0), 0);
    server.createContext("/", handler);
    server.start();
    servers.add(server);
    return "http://127.0.0.1:" + server.getAddress().getPort();
  }

  private static void sendJson(HttpExchange exchange, int status, String json) throws IOException {
    byte[] bytes = json.getBytes(StandardCharsets.UTF_8);
    exchange.getResponseHeaders().set("Content-Type", "application/json");
    exchange.sendResponseHeaders(status, bytes.length);
    try (OutputStream out = exchange.getResponseBody()) {
      out.write(bytes);
    }
  }

  @Test
  void sendsValidRfc7578MultipartBodiesForPathBytesAndCallerOwnedStream() throws Exception {
    List<String> capturedBodies = new ArrayList<>();
    List<String> capturedContentTypes = new ArrayList<>();

    String baseUrl =
        startServer(
            exchange -> {
              capturedContentTypes.add(exchange.getRequestHeaders().getFirst("Content-Type"));
              byte[] raw = exchange.getRequestBody().readAllBytes();
              capturedBodies.add(new String(raw, StandardCharsets.ISO_8859_1));
              sendJson(
                  exchange,
                  200,
                  """
                  {
                    "request_id": "req-upload",
                    "model_id": "mobilenet_v3_large_vit8788",
                    "architecture": "mobilenet_v3_large_256",
                    "predicted_index": 0,
                    "predicted_label": "benign",
                    "label_mapping_verified": true,
                    "confidence": 0.91,
                    "probabilities": {"benign": 0.91, "malignant": 0.09},
                    "inference_time_ms": 10.0,
                    "timestamp": "2026-12-17T10:00:00Z",
                    "disclaimer": "Research use only."
                  }
                  """);
            });

    byte[] pngSignature = new byte[] {(byte) 0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A};
    Path imagePath = tempDir.resolve("lesion.png");
    Files.write(imagePath, pngSignature);

    AtomicBoolean callerStreamClosed = new AtomicBoolean(false);
    ByteArrayInputStream callerStream =
        new ByteArrayInputStream(pngSignature) {
          @Override
          public void close() throws IOException {
            callerStreamClosed.set(true);
            super.close();
          }
        };

    try (SkinCancerAIClient client =
        SkinCancerAIClient.builder().baseUrl(baseUrl).apiKey(dummyApiKey()).build()) {
      PredictionResponse r1 = client.predict(imagePath, "mobilenet_v3_large_vit8788");
      assertEquals("benign", r1.predictedLabel());

      PredictionResponse r2 = client.predict(pngSignature, "raw.jpg");
      assertEquals("req-upload", r2.requestId());

      PredictionResponse r3 =
          client.predict(callerStream, "stream.webp", "image/webp", "mobilenet_v3_large_vit8788");
      assertEquals("benign", r3.predictedLabel());
    }

    assertFalse(callerStreamClosed.get(), "SDK must not close caller-owned InputStream");
    assertEquals(3, capturedBodies.size());

    assertTrue(capturedContentTypes.get(0).startsWith("multipart/form-data; boundary="));
    assertTrue(capturedBodies.get(0).contains("name=\"image\"; filename=\"lesion.png\""));
    assertTrue(capturedBodies.get(0).contains("Content-Type: image/png"));
    assertTrue(capturedBodies.get(0).contains("name=\"model_id\""));
    assertTrue(capturedBodies.get(0).contains("mobilenet_v3_large_vit8788"));

    assertTrue(capturedBodies.get(1).contains("filename=\"raw.jpg\""));
    assertTrue(capturedBodies.get(1).contains("Content-Type: image/jpeg"));
    assertFalse(capturedBodies.get(1).contains("name=\"model_id\""));

    assertTrue(capturedBodies.get(2).contains("filename=\"stream.webp\""));
    assertTrue(capturedBodies.get(2).contains("Content-Type: image/webp"));
    assertTrue(capturedBodies.get(2).contains("mobilenet_v3_large_vit8788"));
  }

  @Test
  void rejectsInvalidOrEmptyImageInputsLocally() throws Exception {
    Path missingFile = tempDir.resolve("missing.png");
    Path emptyFile = tempDir.resolve("empty.png");
    Files.write(emptyFile, new byte[0]);

    try (SkinCancerAIClient client =
        SkinCancerAIClient.builder()
            .baseUrl("https://api.example.com")
            .apiKey(dummyApiKey())
            .build()) {
      assertThrows(ValidationException.class, () -> client.predict((Path) null));
      assertThrows(ValidationException.class, () -> client.predict(missingFile));
      assertThrows(ValidationException.class, () -> client.predict(tempDir));
      assertThrows(ValidationException.class, () -> client.predict(emptyFile));
      assertThrows(ValidationException.class, () -> client.predict(new byte[0], "a.png"));
      assertThrows(
          ValidationException.class,
          () -> client.predict(new ByteArrayInputStream(new byte[0]), "a.png", "image/png", null));
      assertThrows(
          ValidationException.class,
          () -> client.predict(new byte[] {1, 2}, "a.png", null, "   "));
      Path validFile = tempDir.resolve("valid.png");
      Files.write(validFile, new byte[] {1, 2, 3});
      for (String badModelId :
          List.of("bad\nmodel", "bad\r\nmodel", "bad\tmodel", "bad\u0000model", ".", "..", "a/b", "a\\b", "a?b", "a#b")) {
        assertThrows(
            ValidationException.class,
            () -> client.predict(new byte[] {1, 2}, "a.png", null, badModelId));
        assertThrows(
            ValidationException.class,
            () -> client.predict(validFile, badModelId));
        assertThrows(
            ValidationException.class,
            () -> client.predict(new ByteArrayInputStream(new byte[] {1, 2}), "a.png", "image/png", badModelId));
      }
    }
  }

  static Stream<Arguments> errorCases() {
    return Stream.of(
        Arguments.of(400, "invalid_image", ValidationException.class),
        Arguments.of(401, "authentication_failed", AuthenticationException.class),
        Arguments.of(403, "forbidden", AuthenticationException.class),
        Arguments.of(404, "unknown_model", NotFoundException.class),
        Arguments.of(413, "upload_too_large", ValidationException.class),
        Arguments.of(415, "unsupported_format", ValidationException.class),
        Arguments.of(422, "image_dimensions_exceeded", ValidationException.class),
        Arguments.of(429, "rate_limit_exceeded", RateLimitException.class),
        Arguments.of(500, "inference_failure", ServerException.class),
        Arguments.of(503, "model_unavailable", ServerException.class));
  }

  @ParameterizedTest
  @MethodSource("errorCases")
  void mapsAllApiErrorStatusesAndPreservesMetadata(
      int status, String errorCode, Class<? extends SkinCancerAIException> expectedType
  ) throws Exception {
    String baseUrl =
        startServer(
            exchange -> {
              exchange.getResponseHeaders().set("X-Request-ID", "req-hdr-1");
              if (status == 429) {
                exchange.getResponseHeaders().set("Retry-After", "9");
              }
              sendJson(
                  exchange,
                  status,
                  """
                  {
                    "error_code": "%s",
                    "message": "Failure %s",
                    "request_id": "req-body-1",
                    "detail": "Safe detail"
                  }
                  """
                      .formatted(errorCode, errorCode));
            });

    try (SkinCancerAIClient client =
        SkinCancerAIClient.builder()
            .baseUrl(baseUrl)
            .apiKey(dummyApiKey())
            .maxRetries(0)
            .build()) {
      SkinCancerAIException caught =
          assertThrows(
              SkinCancerAIException.class,
              () -> client.predict(new byte[] {1, 2, 3}, "sample.png"));
      assertInstanceOf(expectedType, caught);
      assertEquals(status, caught.getStatusCode());
      assertEquals(errorCode, caught.getErrorCode());
      assertEquals("req-body-1", caught.getRequestId());
      assertEquals("Safe detail", caught.getDetail());
      if (status == 429) {
        assertEquals(9, caught.getRetryAfterSeconds());
      }
    }
  }

  @Test
  void redactsBearerTokensApiKeyPrefixesAndConfiguredKey() throws Exception {
    String key = dummyApiKey();
    String scrubbed = SecretRedactor.redact("Failed using Bearer " + key + " and " + key, key);
    assertFalse(scrubbed.contains(key));
    assertTrue(scrubbed.contains("[REDACTED]"));

    String baseUrl =
        startServer(
            exchange ->
                sendJson(
                    exchange,
                    401,
                    """
                    {
                      "error_code": "authentication_failed",
                      "message": "Rejected Bearer %s",
                      "detail": "Invalid credential %s"
                    }
                    """
                        .formatted(key, key)));

    try (SkinCancerAIClient client =
        SkinCancerAIClient.builder().baseUrl(baseUrl).apiKey(key).maxRetries(0).build()) {
      AuthenticationException ex =
          assertThrows(
              AuthenticationException.class,
              () -> client.predict(new byte[] {1, 2, 3}, "sample.png"));
      assertFalse(ex.getMessage().contains(key));
      assertFalse(ex.getDetail().contains(key));
      assertFalse(ex.toString().contains(key));
    }
  }

  @Test
  void supportsPathPredictionFilenameAndContentTypeOverridesAndRejectsBlankOverrides()
      throws Exception {
    List<String> capturedBodies = new ArrayList<>();
    String baseUrl =
        startServer(
            exchange -> {
              byte[] raw = exchange.getRequestBody().readAllBytes();
              capturedBodies.add(new String(raw, StandardCharsets.ISO_8859_1));
              sendJson(
                  exchange,
                  200,
                  """
                  {
                    "request_id": "req-path-ovr",
                    "model_id": "mobilenet_v3_large_vit8788",
                    "architecture": "mobilenet_v3_large_256",
                    "predicted_index": 0,
                    "predicted_label": "benign",
                    "label_mapping_verified": true,
                    "confidence": 0.90,
                    "probabilities": {"benign": 0.90, "malignant": 0.10},
                    "inference_time_ms": 9.2,
                    "timestamp": "2026-12-17T10:00:00Z",
                    "disclaimer": "Research use only."
                  }
                  """);
            });

    byte[] pngSignature = new byte[] {(byte) 0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A};
    Path imagePath = tempDir.resolve("upload.png");
    Files.write(imagePath, pngSignature);

    try (SkinCancerAIClient client =
        SkinCancerAIClient.builder().baseUrl(baseUrl).apiKey(dummyApiKey()).build()) {
      // Filename override only (MIME inferred from overridden .jpg extension)
      client.predict(imagePath, "custom.jpg", null);
      // Content-Type override only (filename inferred from Path)
      client.predict(imagePath, null, "image/webp");
      // Explicit filename + contentType + modelId
      client.predict(imagePath, "  renamed.webp  ", "  image/webp  ", "  mobilenet_v3_large_vit8788  ");
      // Null overrides infer from Path
      client.predict(imagePath, null, null, null);

      // Invalid blank overrides rejected cleanly before dispatch
      assertThrows(ValidationException.class, () -> client.predict(imagePath, "   ", null));
      assertThrows(ValidationException.class, () -> client.predict(imagePath, null, "   "));
    }

    assertEquals(4, capturedBodies.size());
    assertTrue(capturedBodies.get(0).contains("name=\"image\"; filename=\"custom.jpg\""));
    assertTrue(capturedBodies.get(0).contains("Content-Type: image/jpeg"));
    assertFalse(capturedBodies.get(0).contains("name=\"model_id\""));

    assertTrue(capturedBodies.get(1).contains("name=\"image\"; filename=\"upload.png\""));
    assertTrue(capturedBodies.get(1).contains("Content-Type: image/webp"));

    assertTrue(capturedBodies.get(2).contains("name=\"image\"; filename=\"renamed.webp\""));
    assertTrue(capturedBodies.get(2).contains("Content-Type: image/webp"));
    assertTrue(capturedBodies.get(2).contains("name=\"model_id\""));
    assertTrue(capturedBodies.get(2).contains("mobilenet_v3_large_vit8788"));

    assertTrue(capturedBodies.get(3).contains("name=\"image\"; filename=\"upload.png\""));
    assertTrue(capturedBodies.get(3).contains("Content-Type: image/png"));
  }

  @Test
  void boundsZeroByteReadsInMultipartStreamWithoutStackOverflow() {
    InputStream alwaysZero =
        new InputStream() {
          @Override
          public int read() {
            return 0;
          }

          @Override
          public int read(byte[] b, int off, int len) {
            return 0;
          }
        };
    assertThrows(
        ValidationException.class,
        () -> MultipartBodyPublisher.forInputStream(alwaysZero, "zero.png", "image/png", null));

    // Returns a full initial 64 KiB chunk (so forInputStream succeeds), then returns 0 forever on body streaming.
    InputStream chunkThenZero =
        new InputStream() {
          private boolean sentFirst;

          @Override
          public int read() {
            return 0;
          }

          @Override
          public int read(byte[] b, int off, int len) {
            if (!sentFirst) {
              sentFirst = true;
              b[off] = (byte) 0x89;
              return len;
            }
            return 0;
          }
        };
    MultipartBodyPublisher pub =
        MultipartBodyPublisher.forInputStream(chunkThenZero, "stall.png", "image/png", null);
    java.util.concurrent.CompletableFuture<Void> done = new java.util.concurrent.CompletableFuture<>();
    pub.bodyPublisher()
        .subscribe(
            new java.util.concurrent.Flow.Subscriber<>() {
              @Override
              public void onSubscribe(java.util.concurrent.Flow.Subscription s) {
                s.request(Long.MAX_VALUE);
              }

              @Override
              public void onNext(java.nio.ByteBuffer item) {}

              @Override
              public void onError(Throwable throwable) {
                done.completeExceptionally(throwable);
              }

              @Override
              public void onComplete() {
                done.complete(null);
              }
            });
    Throwable cause =
        assertThrows(java.util.concurrent.ExecutionException.class, done::get).getCause();
    assertInstanceOf(UncheckedIOException.class, cause);
  }

  @Test
  void redactsApiKeyFromGetConnectionErrors() throws Exception {
    String key = dummyApiKey();
    HttpClient failingClient =
        new HttpClient() {
          @Override public java.util.Optional<java.net.CookieHandler> cookieHandler() { return java.util.Optional.empty(); }
          @Override public java.util.Optional<java.time.Duration> connectTimeout() { return java.util.Optional.empty(); }
          @Override public Redirect followRedirects() { return Redirect.NEVER; }
          @Override public java.util.Optional<java.net.ProxySelector> proxy() { return java.util.Optional.empty(); }
          @Override public javax.net.ssl.SSLContext sslContext() { return null; }
          @Override public javax.net.ssl.SSLParameters sslParameters() { return null; }
          @Override public java.util.Optional<java.net.Authenticator> authenticator() { return java.util.Optional.empty(); }
          @Override public Version version() { return Version.HTTP_1_1; }
          @Override public java.util.Optional<java.util.concurrent.Executor> executor() { return java.util.Optional.empty(); }
          @Override public <T> HttpResponse<T> send(HttpRequest req, HttpResponse.BodyHandler<T> handler) throws IOException {
            throw new IOException("upstream failure using Bearer " + key + " key=" + key);
          }
          @Override public <T> java.util.concurrent.CompletableFuture<HttpResponse<T>> sendAsync(HttpRequest req, HttpResponse.BodyHandler<T> handler) {
            return java.util.concurrent.CompletableFuture.failedFuture(new UnsupportedOperationException());
          }
          @Override public <T> java.util.concurrent.CompletableFuture<HttpResponse<T>> sendAsync(HttpRequest req, HttpResponse.BodyHandler<T> handler, HttpResponse.PushPromiseHandler<T> p) {
            return java.util.concurrent.CompletableFuture.failedFuture(new UnsupportedOperationException());
          }
        };
    try (SkinCancerAIClient client =
        SkinCancerAIClient.builder()
            .baseUrl("https://api.example.com")
            .apiKey(key)
            .httpClient(failingClient)
            .maxRetries(0)
            .build()) {
      ai.skincancer.exceptions.ApiConnectionException ex =
          assertThrows(ai.skincancer.exceptions.ApiConnectionException.class, client::health);
      assertFalse(ex.getMessage().contains(key));
      assertFalse(ex.toString().contains(key));
      assertTrue(ex.getMessage().contains("[REDACTED]"));
    }
  }
}
