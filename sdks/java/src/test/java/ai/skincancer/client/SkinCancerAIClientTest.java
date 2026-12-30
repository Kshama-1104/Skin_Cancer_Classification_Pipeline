package ai.skincancer.client;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import ai.skincancer.exceptions.ApiConnectionException;
import ai.skincancer.exceptions.ApiTimeoutException;
import ai.skincancer.exceptions.AuthenticationException;
import ai.skincancer.exceptions.NotFoundException;
import ai.skincancer.exceptions.RateLimitException;
import ai.skincancer.exceptions.RequestInterruptedException;
import ai.skincancer.exceptions.ServerException;
import ai.skincancer.exceptions.ValidationException;
import ai.skincancer.models.HealthResponse;
import ai.skincancer.models.ModelListResponse;
import ai.skincancer.models.ModelMetadata;
import ai.skincancer.models.PredictionResponse;
import ai.skincancer.models.ReadinessResponse;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpHandler;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;

class SkinCancerAIClientTest {
  private final List<HttpServer> servers = new ArrayList<>();
  private final List<ExecutorService> serverExecutors = new ArrayList<>();

  @AfterEach
  void tearDown() {
    for (HttpServer server : servers) {
      server.stop(0);
    }
    servers.clear();
    for (ExecutorService exec : serverExecutors) {
      exec.shutdownNow();
    }
    serverExecutors.clear();
    // Clear interrupt status if any test asserted it.
    Thread.interrupted();
  }

  private static String dummyApiKey() {
    // Constructed dynamically to avoid static credential-scanner false positives.
    return "sk_" + "live_test00000000.syntheticmocktokenvalue123";
  }

  private String startServer(HttpHandler handler) throws IOException {
    HttpServer server =
        HttpServer.create(new InetSocketAddress(InetAddress.getLoopbackAddress(), 0), 0);
    ExecutorService executor = Executors.newCachedThreadPool();
    server.setExecutor(executor);
    server.createContext("/", handler);
    server.start();
    servers.add(server);
    serverExecutors.add(executor);
    return "http://127.0.0.1:" + server.getAddress().getPort();
  }

  private static void sendJson(HttpExchange exchange, int status, String json) throws IOException {
    sendJson(exchange, status, json, Map.of());
  }

  private static void sendJson(
      HttpExchange exchange, int status, String json, Map<String, String> extraHeaders
  ) throws IOException {
    byte[] bytes = json.getBytes(StandardCharsets.UTF_8);
    exchange.getResponseHeaders().set("Content-Type", "application/json");
    extraHeaders.forEach((k, v) -> exchange.getResponseHeaders().set(k, v));
    exchange.sendResponseHeaders(status, bytes.length);
    try (OutputStream out = exchange.getResponseBody()) {
      out.write(bytes);
    }
  }

  private static String healthJson() {
    return """
        {
          "status": "ok",
          "service": "Skin Cancer Classification AI Platform API",
          "version": "1.2.0",
          "environment": "staging",
          "timestamp": "2026-12-17T10:00:00Z"
        }
        """;
  }

  private static String readyJson(boolean ready) {
    return """
        {
          "ready": %s,
          "status": "%s",
          "database": "%s",
          "verified_models_count": %d,
          "available_model_ids": %s,
          "device": "cpu",
          "timestamp": "2026-12-17T10:00:00Z",
          "detail": %s
        }
        """
        .formatted(
            ready,
            ready ? "ready" : "not_ready",
            ready ? "connected" : "error",
            ready ? 1 : 0,
            ready ? "[\"mobilenet_v3_large_vit8788\"]" : "[]",
            ready ? "null" : "\"Database connection check failed.\"");
  }

  private static String modelMetadataJson(boolean nullableFieldsNull) {
    return """
        {
          "model_id": "mobilenet_v3_large_vit8788",
          "display_name": "MobileNetV3-Large",
          "architecture": "mobilenet_v3_large_256",
          "task": "binary_classification",
          "num_classes": 2,
          "labels": %s,
          "supported_image_formats": ["PNG", "JPG", "JPEG", "WEBP"],
          "input_dimensions": {"width": 224, "height": 224, "channels": 3},
          "preprocessing": {
            "mode": "resize_crop",
            "resize_size": 256,
            "image_size": 224,
            "normalize_mode": "imagenet",
            "mean": [0.485, 0.456, 0.406],
            "std": [0.229, 0.224, 0.225],
            "description": "Resize 256 then crop 224."
          },
          "artifact_verification_status": "verified",
          "availability_status": "available",
          "is_default": true,
          "provenance": {
            "source_reference": "VIT/vit-87.88%%/final_vit_pytorch.pt",
            "backend": "pytorch_state_dict",
            "version": "1.0.0",
            "sha256_checksum": %s,
            "sha256_verified": true,
            "label_mapping_verified": %s,
            "notes": %s
          },
          "disclaimer": "Research use only."
        }
        """
        .formatted(
            nullableFieldsNull ? "null" : "[\"benign\", \"malignant\"]",
            nullableFieldsNull ? "null" : "\"abc123\"",
            !nullableFieldsNull,
            nullableFieldsNull ? "null" : "\"Verified model\"");
  }

  @Test
  void builderValidationEnvFallbackNormalizationAndRedactedToString() {
    String key = dummyApiKey();
    Map<String, String> env =
        Map.of(
            ClientConfig.ENV_BASE_URL, "https://api.example.com///",
            ClientConfig.ENV_API_KEY, "  " + key + "  ");

    try (SkinCancerAIClient client =
        SkinCancerAIClient.builder().envLookup(env::get).build()) {
      assertEquals("https://api.example.com", client.baseUrl());
      assertFalse(client.isClosed());
      assertFalse(client.toString().contains(key));
      assertTrue(client.toString().contains("[REDACTED]"));
    }

    assertThrows(
        ValidationException.class,
        () -> SkinCancerAIClient.builder().envLookup(k -> null).build());
    assertThrows(
        ValidationException.class,
        () -> SkinCancerAIClient.builder().baseUrl("ftp://api.example.com").build());
    assertThrows(
        ValidationException.class,
        () -> SkinCancerAIClient.builder().baseUrl("https://user:pass@api.example.com").build());
    assertThrows(
        ValidationException.class,
        () -> SkinCancerAIClient.builder().baseUrl("https://api.example.com?a=1").build());
    assertThrows(
        ValidationException.class,
        () -> SkinCancerAIClient.builder().baseUrl("https://api.example.com?").build());
    assertThrows(
        ValidationException.class,
        () -> SkinCancerAIClient.builder().baseUrl("https://api.example.com#frag").build());
    assertThrows(
        ValidationException.class,
        () -> SkinCancerAIClient.builder().baseUrl("https://api.example.com#").build());
    assertThrows(
        ValidationException.class,
        () ->
            SkinCancerAIClient.builder()
                .baseUrl("https://api.example.com")
                .requestTimeout(Duration.ZERO)
                .build());
    assertThrows(
        ValidationException.class,
        () ->
            SkinCancerAIClient.builder()
                .baseUrl("https://api.example.com")
                .maxRetries(-1)
                .build());
  }

  @Test
  void isolatesBearerAuthorizationStrictlyToPredictEndpoint() throws Exception {
    String key = dummyApiKey();
    List<String> observedAuthHeaders = new CopyOnWriteArrayList<>();

    String baseUrl =
        startServer(
            exchange -> {
              observedAuthHeaders.add(
                  exchange.getRequestMethod()
                      + " "
                      + exchange.getRequestURI().getPath()
                      + " -> "
                      + exchange.getRequestHeaders().getFirst("Authorization"));
              String path = exchange.getRequestURI().getPath();
              if ("/health".equals(path)) {
                sendJson(exchange, 200, healthJson());
              } else if ("/ready".equals(path)) {
                sendJson(exchange, 200, readyJson(true));
              } else if ("/api/v1/models".equals(path)) {
                sendJson(
                    exchange,
                    200,
                    "{\"default_model_id\":\"mobilenet_v3_large_vit8788\",\"count\":1,\"models\":["
                        + modelMetadataJson(false)
                        + "]}");
              } else if (path.startsWith("/api/v1/models/")) {
                sendJson(exchange, 200, modelMetadataJson(false));
              } else {
                sendJson(
                    exchange,
                    200,
                    """
                    {
                      "request_id": "req-1",
                      "model_id": "mobilenet_v3_large_vit8788",
                      "architecture": "mobilenet_v3_large_256",
                      "predicted_index": 1,
                      "predicted_label": "malignant",
                      "label_mapping_verified": true,
                      "confidence": 0.92,
                      "probabilities": {"benign": 0.08, "malignant": 0.92},
                      "inference_time_ms": 11.4,
                      "timestamp": "2026-12-17T10:00:01Z",
                      "disclaimer": "Research use only."
                    }
                    """);
              }
            });

    try (SkinCancerAIClient client =
        SkinCancerAIClient.builder().baseUrl(baseUrl).apiKey(key).build()) {
      client.health();
      client.ready();
      client.listModels();
      client.getModel("mobilenet_v3_large_vit8788");
      client.predict(new byte[] {1, 2, 3, 4}, "sample.png");
    }

    assertEquals(5, observedAuthHeaders.size());
    assertEquals("GET /health -> null", observedAuthHeaders.get(0));
    assertEquals("GET /ready -> null", observedAuthHeaders.get(1));
    assertEquals("GET /api/v1/models -> null", observedAuthHeaders.get(2));
    assertEquals(
        "GET /api/v1/models/mobilenet_v3_large_vit8788 -> null", observedAuthHeaders.get(3));
    assertEquals("POST /api/v1/predict -> Bearer " + key, observedAuthHeaders.get(4));

    try (SkinCancerAIClient unauthClient =
        SkinCancerAIClient.builder().baseUrl(baseUrl).build()) {
      AuthenticationException ex =
          assertThrows(
              AuthenticationException.class,
              () -> unauthClient.predict(new byte[] {1, 2, 3}, "sample.png"));
      assertEquals("authentication_failed", ex.getErrorCode());
    }
  }

  @Test
  void deserializesAllEndpointsIncludingNullableFieldsAndStructuredReady503() throws Exception {
    AtomicInteger readyAttempts = new AtomicInteger();

    String baseUrl =
        startServer(
            exchange -> {
              String path = exchange.getRequestURI().getPath();
              switch (path) {
                case "/health" -> sendJson(exchange, 200, healthJson());
                case "/ready" -> {
                  int call = readyAttempts.incrementAndGet();
                  if (call == 1) {
                    sendJson(exchange, 200, readyJson(true));
                  } else if (call == 2) {
                    sendJson(exchange, 503, readyJson(false));
                  } else {
                    sendJson(
                        exchange,
                        503,
                        "{\"error_code\":\"service_unavailable\",\"message\":\"Proxy down\"}");
                  }
                }
                case "/api/v1/models" ->
                    sendJson(
                        exchange,
                        200,
                        "{\"default_model_id\":null,\"count\":1,\"models\":["
                            + modelMetadataJson(true)
                            + "]}");
                case "/api/v1/models/mobilenet_v3_large_vit8788" ->
                    sendJson(exchange, 200, modelMetadataJson(false));
                case "/api/v1/predict" ->
                    sendJson(
                        exchange,
                        200,
                        """
                        {
                          "request_id": "req-nulls",
                          "model_id": "mobilenet_v3_large_vit8788",
                          "architecture": "mobilenet_v3_large_256",
                          "predicted_index": 0,
                          "predicted_label": null,
                          "label_mapping_verified": false,
                          "confidence": 0.77,
                          "probabilities": null,
                          "inference_time_ms": 8.9,
                          "timestamp": "2026-12-17T10:00:02Z",
                          "disclaimer": "Research use only.",
                          "future_server_field": "ignored"
                        }
                        """);
                default -> sendJson(exchange, 404, "{\"error_code\":\"not_found\",\"message\":\"Unknown\"}");
              }
            });

    try (SkinCancerAIClient client =
        SkinCancerAIClient.builder()
            .baseUrl(baseUrl)
            .apiKey(dummyApiKey())
            .maxRetries(0)
            .build()) {
      HealthResponse health = client.health();
      assertEquals("ok", health.status());
      assertEquals("1.2.0", health.version());

      ReadinessResponse readyOk = client.ready();
      assertTrue(readyOk.ready());
      assertNull(readyOk.detail());
      assertEquals(List.of("mobilenet_v3_large_vit8788"), readyOk.availableModelIds());

      ReadinessResponse readyDown = client.ready();
      assertFalse(readyDown.ready());
      assertEquals("not_ready", readyDown.status());
      assertEquals("error", readyDown.database());
      assertEquals("Database connection check failed.", readyDown.detail());

      assertThrows(ServerException.class, client::ready);

      ModelListResponse catalog = client.listModels();
      assertNull(catalog.defaultModelId());
      assertEquals(1, catalog.count());
      assertNull(catalog.models().get(0).labels());
      assertNull(catalog.models().get(0).provenance().sha256Checksum());
      assertNull(catalog.models().get(0).provenance().notes());

      ModelMetadata meta = client.getModel("mobilenet_v3_large_vit8788");
      assertEquals(List.of("benign", "malignant"), meta.labels());
      assertEquals(224, meta.inputDimensions().width());
      assertEquals(256, meta.preprocessing().resizeSize());

      assertThrows(ValidationException.class, () -> client.getModel(" "));
      assertThrows(ValidationException.class, () -> client.getModel("bad/id"));
      assertThrows(ValidationException.class, () -> client.getModel("bad?id=1"));

      PredictionResponse pred = client.predict(new byte[] {9, 8, 7}, "lesion.png");
      assertNull(pred.predictedLabel());
      assertNull(pred.probabilities());
      assertFalse(pred.labelMappingVerified());
    }
  }

  @Test
  void retriesGetWithClampedRetryAfterAndThrowsOnExhaustion() throws Exception {
    AtomicInteger attempts = new AtomicInteger();
    List<Duration> recordedSleeps = new ArrayList<>();

    String baseUrl =
        startServer(
            exchange -> {
              int n = attempts.incrementAndGet();
              if (n == 1) {
                sendJson(
                    exchange,
                    429,
                    "{\"error_code\":\"rate_limit_exceeded\",\"message\":\"Too fast\"}",
                    Map.of("Retry-After", "45"));
              } else if (n == 2) {
                sendJson(
                    exchange,
                    503,
                    "{\"error_code\":\"model_unavailable\",\"message\":\"Restarting\"}");
              } else {
                sendJson(exchange, 200, healthJson());
              }
            });

    try (SkinCancerAIClient client =
        SkinCancerAIClient.builder()
            .baseUrl(baseUrl)
            .maxRetries(2)
            .retryBackoff(Duration.ofMillis(100))
            .maxRetryDelay(Duration.ofSeconds(5))
            .sleeper(recordedSleeps::add)
            .build()) {
      HealthResponse health = client.health();
      assertEquals("ok", health.status());
      assertEquals(3, attempts.get());
      assertEquals(List.of(Duration.ofSeconds(5), Duration.ofMillis(200)), recordedSleeps);
    }

    AtomicInteger alwaysFailCount = new AtomicInteger();
    String failingUrl =
        startServer(
            exchange -> {
              alwaysFailCount.incrementAndGet();
              sendJson(
                  exchange,
                  429,
                  "{\"error_code\":\"rate_limit_exceeded\",\"message\":\"Blocked\"}",
                  Map.of("Retry-After", "2"));
            });

    try (SkinCancerAIClient limitClient =
        SkinCancerAIClient.builder()
            .baseUrl(failingUrl)
            .maxRetries(2)
            .sleeper(d -> {})
            .build()) {
      RateLimitException ex = assertThrows(RateLimitException.class, limitClient::listModels);
      assertEquals(429, ex.getStatusCode());
      assertEquals(2, ex.getRetryAfterSeconds());
      assertEquals(3, alwaysFailCount.get());
    }
  }

  @Test
  void neverRetriesPredictionPostOn4295xxTimeoutOrConnectionFailure() throws Exception {
    AtomicInteger calls = new AtomicInteger();
    AtomicInteger mode = new AtomicInteger();

    String baseUrl =
        startServer(
            exchange -> {
              calls.incrementAndGet();
              switch (mode.get()) {
                case 0 ->
                    sendJson(
                        exchange,
                        429,
                        "{\"error_code\":\"rate_limit_exceeded\",\"message\":\"Limited\"}",
                        Map.of("Retry-After", "1"));
                case 1 ->
                    sendJson(
                        exchange,
                        503,
                        "{\"error_code\":\"model_unavailable\",\"message\":\"Busy\"}");
                case 2 -> {
                  try {
                    Thread.sleep(700);
                  } catch (InterruptedException ignored) {
                    Thread.currentThread().interrupt();
                  }
                  sendJson(exchange, 200, "{}");
                }
                default -> exchange.close();
              }
            });

    try (SkinCancerAIClient client =
        SkinCancerAIClient.builder()
            .baseUrl(baseUrl)
            .apiKey(dummyApiKey())
            .requestTimeout(Duration.ofSeconds(5))
            .maxRetries(3)
            .sleeper(d -> {})
            .build()) {
      mode.set(0);
      calls.set(0);
      assertThrows(
          RateLimitException.class,
          () -> client.predict(new byte[] {1, 2, 3}, "sample.png"));
      assertEquals(1, calls.get());

      mode.set(1);
      calls.set(0);
      assertThrows(
          ServerException.class,
          () -> client.predict(new byte[] {1, 2, 3}, "sample.png"));
      assertEquals(1, calls.get());
    }

    try (SkinCancerAIClient timeoutClient =
        SkinCancerAIClient.builder()
            .baseUrl(baseUrl)
            .apiKey(dummyApiKey())
            .requestTimeout(Duration.ofMillis(200))
            .maxRetries(3)
            .sleeper(d -> {})
            .build()) {
      mode.set(2);
      calls.set(0);
      assertThrows(
          ApiTimeoutException.class,
          () -> timeoutClient.predict(new byte[] {1, 2, 3}, "sample.png"));
      assertEquals(1, calls.get());
    }

    int closedPort;
    try (ServerSocket socket = new ServerSocket(0, 1, InetAddress.getLoopbackAddress())) {
      closedPort = socket.getLocalPort();
    }
    try (SkinCancerAIClient connFailClient =
        SkinCancerAIClient.builder()
            .baseUrl("http://127.0.0.1:" + closedPort)
            .apiKey(dummyApiKey())
            .requestTimeout(Duration.ofSeconds(2))
            .maxRetries(3)
            .build()) {
      assertThrows(
          ApiConnectionException.class,
          () -> connFailClient.predict(new byte[] {1, 2, 3}, "sample.png"));
    }
  }

  @Test
  void handlesGetTimeoutsWithRetriesAndPreservesInterruptFlagOnCancellation() throws Exception {
    AtomicInteger timeoutCalls = new AtomicInteger();
    String slowUrl =
        startServer(
            exchange -> {
              int n = timeoutCalls.incrementAndGet();
              if (n == 1) {
                try {
                  Thread.sleep(700);
                } catch (InterruptedException ignored) {
                  Thread.currentThread().interrupt();
                }
              }
              sendJson(exchange, 200, healthJson());
            });

    try (SkinCancerAIClient retryTimeoutClient =
        SkinCancerAIClient.builder()
            .baseUrl(slowUrl)
            .requestTimeout(Duration.ofMillis(200))
            .maxRetries(1)
            .sleeper(d -> {})
            .build()) {
      HealthResponse res = retryTimeoutClient.health();
      assertEquals("ok", res.status());
      assertEquals(2, timeoutCalls.get());
    }

    String okUrl = startServer(exchange -> sendJson(exchange, 503, "{\"message\":\"Retry\"}"));
    try (SkinCancerAIClient interruptClient =
        SkinCancerAIClient.builder()
            .baseUrl(okUrl)
            .maxRetries(2)
            .retryBackoff(Duration.ofMillis(50))
            .sleeper(
                d -> {
                  throw new InterruptedException("cancelled");
                })
            .build()) {
      assertThrows(RequestInterruptedException.class, interruptClient::health);
      assertTrue(Thread.currentThread().isInterrupted());
    }
  }

  @Test
  void enforcesClientLifecycleAfterClose() throws Exception {
    String baseUrl = startServer(exchange -> sendJson(exchange, 200, healthJson()));
    SkinCancerAIClient client = SkinCancerAIClient.builder().baseUrl(baseUrl).build();
    assertNotNull(client.health());

    client.close();
    assertTrue(client.isClosed());
    assertThrows(IllegalStateException.class, client::health);
    assertThrows(
        IllegalStateException.class,
        () -> client.predict(new byte[] {1, 2, 3}, "sample.png"));
  }

  @Test
  void getModelValidatesAndEncodesSingleRfc3986PathSegment() throws Exception {
    List<String> rawPaths = new CopyOnWriteArrayList<>();
    String baseUrl =
        startServer(
            exchange -> {
              rawPaths.add(exchange.getRequestURI().getRawPath());
              sendJson(exchange, 200, modelMetadataJson(false));
            });

    try (SkinCancerAIClient client =
        SkinCancerAIClient.builder().baseUrl(baseUrl).maxRetries(0).build()) {
      client.getModel("mobilenet_v3_large_vit8788");
      client.getModel("  mobilenet_v3_large_vit8788  ");
      client.getModel("my model");
      client.getModel("mod\u00e8le");
      client.getModel("a%20b");
      client.getModel("m:1+2@v1");

      assertEquals(
          List.of(
              "/api/v1/models/mobilenet_v3_large_vit8788",
              "/api/v1/models/mobilenet_v3_large_vit8788",
              "/api/v1/models/my%20model",
              "/api/v1/models/mod%C3%A8le",
              "/api/v1/models/a%2520b",
              "/api/v1/models/m%3A1%2B2%40v1"),
          rawPaths);

      List<String> invalidIds =
          List.of("", "   ", ".", "..", "a/b", "a\\b", "a?b", "a#b", "bad\nmodel");
      int callsBefore = rawPaths.size();
      assertThrows(ValidationException.class, () -> client.getModel(null));
      for (String bad : invalidIds) {
        assertThrows(ValidationException.class, () -> client.getModel(bad));
      }
      assertEquals(callsBefore, rawPaths.size());
    }
  }

  @Test
  void validatesRuntimeResponsesRejectingMissingOrMalformedFieldsAndPreservingNullables()
      throws Exception {
    List<String> invalidPayloads =
        List.of(
            "{\"service\":\"api\",\"version\":\"1.2.0\",\"environment\":\"staging\",\"timestamp\":\"2026-12-17T10:00:00Z\"}",
            "{\"status\":null,\"service\":\"api\",\"version\":\"1.2.0\",\"environment\":\"staging\",\"timestamp\":\"2026-12-17T10:00:00Z\"}",
            "{\"status\":123,\"service\":\"api\",\"version\":\"1.2.0\",\"environment\":\"staging\",\"timestamp\":\"2026-12-17T10:00:00Z\"}",
            "{\"status\":\"ok\",\"service\":\"api\",\"version\":\"1.2.0\",\"environment\":\"staging\",\"timestamp\":\"not-iso\"}",
            "{\"status\":\"ok\",\"service\":\"api\",\"version\":\"1.2.0\",\"environment\":\"staging\",\"timestamp\":\"2026-12-17T10:00:00\"}",
            "not-json");

    AtomicInteger idx = new AtomicInteger();
    String healthBaseUrl =
        startServer(exchange -> sendJson(exchange, 200, invalidPayloads.get(idx.getAndIncrement())));

    try (SkinCancerAIClient client =
        SkinCancerAIClient.builder().baseUrl(healthBaseUrl).maxRetries(0).build()) {
      for (int i = 0; i < invalidPayloads.size(); i++) {
        assertThrows(ServerException.class, client::health);
      }
    }

    String offsetTsUrl =
        startServer(
            exchange ->
                sendJson(
                    exchange,
                    200,
                    exchange.getRequestURI().getPath().equals("/health")
                        ? "{\"status\":\"ok\",\"service\":\"api\",\"version\":\"1.2.0\",\"environment\":\"staging\",\"timestamp\":\"2026-12-17T10:00:00+00:00\"}"
                        : readyJson(true).replace("2026-12-17T10:00:00Z", "2026-12-17T15:30:00+05:30")));
    try (SkinCancerAIClient offsetClient =
        SkinCancerAIClient.builder().baseUrl(offsetTsUrl).maxRetries(0).build()) {
      assertEquals(
          java.time.Instant.parse("2026-12-17T10:00:00Z"), offsetClient.health().timestamp());
      assertEquals(
          java.time.Instant.parse("2026-12-17T10:00:00Z"), offsetClient.ready().timestamp());
    }

    List<String> invalidReadyOrModel =
        List.of(
            "{\"ready\":\"true\",\"status\":\"ready\",\"database\":\"connected\",\"verified_models_count\":1,\"available_model_ids\":[],\"device\":\"cpu\",\"timestamp\":\"2026-12-17T10:00:00Z\"}",
            "{\"ready\":true,\"status\":\"ready\",\"database\":\"connected\",\"verified_models_count\":-1,\"available_model_ids\":[],\"device\":\"cpu\",\"timestamp\":\"2026-12-17T10:00:00Z\"}",
            "{\"status\":\"ready\",\"database\":\"connected\",\"verified_models_count\":1,\"available_model_ids\":[],\"device\":\"cpu\",\"timestamp\":\"2026-12-17T10:00:00Z\"}",
            "{\"default_model_id\":null,\"count\":\"1\",\"models\":[]}",
            "{\"default_model_id\":null,\"count\":-2,\"models\":[]}");

    AtomicInteger readyIdx = new AtomicInteger();
    String readyBaseUrl =
        startServer(
            exchange -> sendJson(exchange, 200, invalidReadyOrModel.get(readyIdx.getAndIncrement())));

    try (SkinCancerAIClient client =
        SkinCancerAIClient.builder().baseUrl(readyBaseUrl).maxRetries(0).build()) {
      for (int i = 0; i < 3; i++) {
        assertThrows(ServerException.class, client::ready);
      }
      for (int i = 0; i < 2; i++) {
        assertThrows(ServerException.class, client::listModels);
      }
    }

    List<String> invalidPredictions =
        List.of(
            // Missing required confidence (primitive double)
            "{\"request_id\":\"r\",\"model_id\":\"m\",\"architecture\":\"a\",\"predicted_index\":0,\"label_mapping_verified\":true,\"inference_time_ms\":1.0,\"timestamp\":\"2026-12-17T10:00:00Z\",\"disclaimer\":\"d\"}",
            // Explicit null for primitive confidence
            "{\"request_id\":\"r\",\"model_id\":\"m\",\"architecture\":\"a\",\"predicted_index\":0,\"label_mapping_verified\":true,\"confidence\":null,\"inference_time_ms\":1.0,\"timestamp\":\"2026-12-17T10:00:00Z\",\"disclaimer\":\"d\"}",
            // Negative predicted_index
            "{\"request_id\":\"r\",\"model_id\":\"m\",\"architecture\":\"a\",\"predicted_index\":-1,\"label_mapping_verified\":true,\"confidence\":0.5,\"inference_time_ms\":1.0,\"timestamp\":\"2026-12-17T10:00:00Z\",\"disclaimer\":\"d\"}",
            // Confidence > 1.0
            "{\"request_id\":\"r\",\"model_id\":\"m\",\"architecture\":\"a\",\"predicted_index\":0,\"label_mapping_verified\":true,\"confidence\":1.5,\"inference_time_ms\":1.0,\"timestamp\":\"2026-12-17T10:00:00Z\",\"disclaimer\":\"d\"}",
            // Confidence < 0.0
            "{\"request_id\":\"r\",\"model_id\":\"m\",\"architecture\":\"a\",\"predicted_index\":0,\"label_mapping_verified\":true,\"confidence\":-0.2,\"inference_time_ms\":1.0,\"timestamp\":\"2026-12-17T10:00:00Z\",\"disclaimer\":\"d\"}",
            // Negative inference_time_ms
            "{\"request_id\":\"r\",\"model_id\":\"m\",\"architecture\":\"a\",\"predicted_index\":0,\"label_mapping_verified\":true,\"confidence\":0.5,\"inference_time_ms\":-0.1,\"timestamp\":\"2026-12-17T10:00:00Z\",\"disclaimer\":\"d\"}");

    AtomicInteger predIdx = new AtomicInteger();
    String predBaseUrl =
        startServer(
            exchange -> {
              int current = predIdx.getAndIncrement();
              if (current < invalidPredictions.size()) {
                sendJson(exchange, 200, invalidPredictions.get(current));
              } else {
                // Omitted optional nullable fields + unknown extra property
                sendJson(
                    exchange,
                    200,
                    "{\"request_id\":\"r-min\",\"model_id\":\"m\",\"architecture\":\"a\",\"predicted_index\":0,\"label_mapping_verified\":false,\"confidence\":0.5,\"inference_time_ms\":1.0,\"timestamp\":\"2026-12-17T10:00:00Z\",\"disclaimer\":\"d\",\"extra_v2\":true}");
              }
            });

    try (SkinCancerAIClient client =
        SkinCancerAIClient.builder().baseUrl(predBaseUrl).apiKey(dummyApiKey()).build()) {
      for (int i = 0; i < invalidPredictions.size(); i++) {
        assertThrows(
            ServerException.class,
            () -> client.predict(new byte[] {1, 2, 3}, "sample.png"));
      }
      PredictionResponse validOmitted = client.predict(new byte[] {1, 2, 3}, "sample.png");
      assertEquals("r-min", validOmitted.requestId());
      assertNull(validOmitted.predictedLabel());
      assertNull(validOmitted.probabilities());
    }

    String modelInvalidBase =
        startServer(
            exchange -> {
              String bad =
                  modelMetadataJson(false)
                      .replace("\"width\": 224", "\"width\": 0");
              sendJson(exchange, 200, bad);
            });
    try (SkinCancerAIClient modelClient =
        SkinCancerAIClient.builder().baseUrl(modelInvalidBase).maxRetries(0).build()) {
      assertThrows(ServerException.class, () -> modelClient.getModel("mobilenet_v3_large_vit8788"));
    }

    String modelMissingNestedBase =
        startServer(
            exchange -> {
              String bad =
                  modelMetadataJson(false)
                      .replace("\"input_dimensions\": {\"width\": 224, \"height\": 224, \"channels\": 3},", "");
              sendJson(exchange, 200, bad);
            });
    try (SkinCancerAIClient modelClient2 =
        SkinCancerAIClient.builder().baseUrl(modelMissingNestedBase).maxRetries(0).build()) {
      assertThrows(ServerException.class, () -> modelClient2.getModel("mobilenet_v3_large_vit8788"));
    }
  }

  @Test
  void usesHttp11WithoutH2cUpgradeForPlaintextHttpAndKeepsHttp2ForHttps() throws Exception {
    assertEquals(
        java.net.http.HttpClient.Version.HTTP_1_1,
        SkinCancerAIClient.preferredHttpVersion("http://api.example.com"));
    assertEquals(
        java.net.http.HttpClient.Version.HTTP_1_1,
        SkinCancerAIClient.preferredHttpVersion("HTTP://api.example.com"));
    assertEquals(
        java.net.http.HttpClient.Version.HTTP_2,
        SkinCancerAIClient.preferredHttpVersion("https://api.example.com"));

    List<String> upgradeHeaders = new CopyOnWriteArrayList<>();
    List<String> protocols = new CopyOnWriteArrayList<>();
    String baseUrl =
        startServer(
            exchange -> {
              protocols.add(exchange.getProtocol());
              upgradeHeaders.add(
                  exchange.getRequestMethod()
                      + " upgrade="
                      + exchange.getRequestHeaders().getFirst("Upgrade")
                      + " h2settings="
                      + exchange.getRequestHeaders().getFirst("HTTP2-Settings"));
              if ("/health".equals(exchange.getRequestURI().getPath())) {
                sendJson(exchange, 200, healthJson());
              } else {
                exchange.getRequestBody().readAllBytes();
                sendJson(
                    exchange,
                    200,
                    """
                    {
                      "request_id": "req-h11",
                      "model_id": "mobilenet_v3_large_vit8788",
                      "architecture": "mobilenet_v3_large_256",
                      "predicted_index": 0,
                      "predicted_label": "benign",
                      "label_mapping_verified": true,
                      "confidence": 0.90,
                      "probabilities": {"benign": 0.90, "malignant": 0.10},
                      "inference_time_ms": 5.0,
                      "timestamp": "2026-12-28T01:30:00Z",
                      "disclaimer": "Research use only."
                    }
                    """);
              }
            });

    try (SkinCancerAIClient client =
        SkinCancerAIClient.builder()
            .baseUrl(baseUrl)
            .apiKey(dummyApiKey())
            .maxRetries(0)
            .build()) {
      assertEquals("ok", client.health().status());
      assertEquals("benign", client.predict(new byte[] {1, 2, 3, 4}, "sample.png").predictedLabel());
    }

    assertEquals(List.of("HTTP/1.1", "HTTP/1.1"), protocols);
    assertEquals(
        List.of(
            "GET upgrade=null h2settings=null",
            "POST upgrade=null h2settings=null"),
        upgradeHeaders);
  }
}
