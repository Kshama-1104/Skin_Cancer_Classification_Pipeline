import { afterEach, describe, expect, it, vi } from "vitest";

import {
  APIConnectionError,
  APITimeoutError,
  AuthenticationError,
  ENV_API_KEY,
  ENV_BASE_URL,
  NotFoundError,
  RateLimitError,
  RequestAbortedError,
  ServerError,
  SkinCancerAIClient,
  ValidationError,
  redactSecrets,
  type FetchLike,
  type ReadinessResponse,
} from "../src/index.js";

function dummyApiKey(): string {
  // Constructed dynamically to avoid static credential-scanner false positives.
  return "sk_" + "live_test00000000.syntheticmocktokenvalue123";
}

function healthPayload() {
  return {
    status: "ok",
    service: "Skin Cancer Classification AI Platform API",
    version: "1.2.0",
    environment: "staging",
    timestamp: "2026-12-17T10:00:00Z",
  };
}

function readyPayload(ready = true): ReadinessResponse {
  return {
    ready,
    status: ready ? "ready" : "not_ready",
    database: ready ? "connected" : "error",
    verified_models_count: ready ? 1 : 0,
    available_model_ids: ready ? ["mobilenet_v3_large_vit8788"] : [],
    device: "cpu",
    timestamp: "2026-12-17T10:00:00Z",
    detail: ready ? null : "Database connection check failed.",
  };
}

function modelMetadataPayload() {
  return {
    model_id: "mobilenet_v3_large_vit8788",
    display_name: "MobileNetV3-Large (Binary Skin Lesion Classifier)",
    architecture: "mobilenet_v3_large_256",
    task: "binary_classification",
    num_classes: 2,
    labels: ["benign", "malignant"],
    supported_image_formats: ["PNG", "JPG", "JPEG", "WEBP"],
    input_dimensions: { width: 224, height: 224, channels: 3 },
    preprocessing: {
      mode: "resize_crop",
      resize_size: 256,
      image_size: 224,
      normalize_mode: "imagenet",
      mean: [0.485, 0.456, 0.406],
      std: [0.229, 0.224, 0.225],
      description: "RGB conversion, shorter-edge resize 256, center crop 224x224.",
    },
    artifact_verification_status: "verified",
    availability_status: "available",
    is_default: true,
    provenance: {
      source_reference: "VIT/vit-87.88%/final_vit_pytorch.pt",
      backend: "pytorch_state_dict",
      version: "1.0.0",
      sha256_checksum: "a".repeat(64),
      sha256_verified: true,
      label_mapping_verified: true,
      notes: "Synthetic test fixture",
    },
    disclaimer: "Strictly for academic research and educational use only.",
  };
}

function predictionPayload() {
  return {
    request_id: "req-pred-001",
    model_id: "mobilenet_v3_large_vit8788",
    architecture: "mobilenet_v3_large_256",
    predicted_index: 1,
    predicted_label: "malignant",
    label_mapping_verified: true,
    confidence: 0.9125,
    probabilities: { benign: 0.0875, malignant: 0.9125 },
    inference_time_ms: 14.2,
    timestamp: "2026-12-17T10:00:01Z",
    disclaimer: "Strictly for academic research and educational use only.",
  };
}

function jsonResponse(
  body: unknown,
  status = 200,
  headers: Record<string, string> = {},
): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "content-type": "application/json",
      ...headers,
    },
  });
}

describe("SkinCancerAIClient", () => {
  const originalEnvBase = process.env[ENV_BASE_URL];
  const originalEnvKey = process.env[ENV_API_KEY];

  afterEach(() => {
    if (originalEnvBase === undefined) {
      delete process.env[ENV_BASE_URL];
    } else {
      process.env[ENV_BASE_URL] = originalEnvBase;
    }
    if (originalEnvKey === undefined) {
      delete process.env[ENV_API_KEY];
    } else {
      process.env[ENV_API_KEY] = originalEnvKey;
    }
    vi.restoreAllMocks();
  });

  it("initializes from explicit options or env vars and rejects invalid URLs", () => {
    const key = dummyApiKey();
    const mockFetch: FetchLike = async () => jsonResponse(healthPayload());

    const explicit = new SkinCancerAIClient({
      baseURL: "https://api.example.com///",
      apiKey: key,
      fetch: mockFetch,
    });
    expect(explicit.baseURL).toBe("https://api.example.com");
    expect(explicit.toJSON()).toEqual({
      baseURL: "https://api.example.com",
      apiKey: "[REDACTED]",
      maxRetries: 2,
    });

    process.env[ENV_BASE_URL] = "http://localhost:8000/";
    process.env[ENV_API_KEY] = key;
    const fromEnv = new SkinCancerAIClient({ fetch: mockFetch });
    expect(fromEnv.baseURL).toBe("http://localhost:8000");

    delete process.env[ENV_BASE_URL];
    expect(() => new SkinCancerAIClient({ fetch: mockFetch })).toThrow(ValidationError);

    expect(
      () => new SkinCancerAIClient({ baseURL: "ftp://api.example.com", fetch: mockFetch }),
    ).toThrow(ValidationError);
    expect(
      () => new SkinCancerAIClient({ baseURL: "https://user:pass@api.example.com", fetch: mockFetch }),
    ).toThrow(ValidationError);
    expect(
      () => new SkinCancerAIClient({ baseURL: "https://api.example.com?foo=bar", fetch: mockFetch }),
    ).toThrow(ValidationError);
    expect(
      () => new SkinCancerAIClient({ baseURL: "https://api.example.com#frag", fetch: mockFetch }),
    ).toThrow(ValidationError);
    expect(
      () => new SkinCancerAIClient({ baseURL: "https://api.example.com?", fetch: mockFetch }),
    ).toThrow(ValidationError);
    expect(
      () => new SkinCancerAIClient({ baseURL: "https://api.example.com#", fetch: mockFetch }),
    ).toThrow(ValidationError);
    expect(
      () => new SkinCancerAIClient({ baseURL: "https://api.example.com", maxRetries: -1, fetch: mockFetch }),
    ).toThrow(ValidationError);
    expect(
      () => new SkinCancerAIClient({ baseURL: "https://api.example.com", timeoutMs: 0, fetch: mockFetch }),
    ).toThrow(ValidationError);
  });

  it("safely handles missing global process in browser-like environments", async () => {
    const originalProcess = globalThis.process;
    Object.defineProperty(globalThis, "process", {
      value: undefined,
      configurable: true,
      writable: true,
    });

    try {
      const client = new SkinCancerAIClient({
        baseURL: "https://api.example.com",
        fetch: async () => jsonResponse(healthPayload()),
      });
      const res = await client.health();
      expect(res.status).toBe("ok");
      expect(() => new SkinCancerAIClient({ fetch: async () => jsonResponse({}) })).toThrow(
        ValidationError,
      );
    } finally {
      Object.defineProperty(globalThis, "process", {
        value: originalProcess,
        configurable: true,
        writable: true,
      });
    }
  });

  it("attaches Authorization Bearer header only on predict and requires apiKey for predict", async () => {
    const key = dummyApiKey();
    const seenHeaders: Array<{ url: string; auth: string | null }> = [];

    const mockFetch: FetchLike = async (input, init) => {
      const headers = new Headers(init?.headers);
      const url = typeof input === "string" ? input : input.toString();
      seenHeaders.push({ url, auth: headers.get("authorization") });

      if (url.endsWith("/health")) return jsonResponse(healthPayload());
      if (url.endsWith("/ready")) return jsonResponse(readyPayload(true));
      if (url.endsWith("/api/v1/models")) {
        return jsonResponse({
          default_model_id: "mobilenet_v3_large_vit8788",
          count: 1,
          models: [modelMetadataPayload()],
        });
      }
      if (url.includes("/api/v1/models/")) return jsonResponse(modelMetadataPayload());
      return jsonResponse(predictionPayload());
    };

    const client = new SkinCancerAIClient({
      baseURL: "https://api.example.com",
      apiKey: key,
      fetch: mockFetch,
    });

    await client.health();
    await client.ready();
    await client.listModels();
    await client.getModel("mobilenet_v3_large_vit8788");
    await client.predict(new Uint8Array([1, 2, 3, 4]));

    expect(seenHeaders.slice(0, 4).every((entry) => entry.auth === null)).toBe(true);
    expect(seenHeaders[4]?.auth).toBe(`Bearer ${key}`);

    const noKeyClient = new SkinCancerAIClient({
      baseURL: "https://api.example.com",
      fetch: mockFetch,
    });
    await expect(noKeyClient.predict(new Uint8Array([1, 2, 3]))).rejects.toThrow(
      AuthenticationError,
    );
  });

  it("parses health, ready (including 503 structured payload), listModels, and getModel", async () => {
    let readyCalls = 0;
    const mockFetch: FetchLike = async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/health")) {
        return jsonResponse(healthPayload());
      }
      if (url.endsWith("/ready")) {
        readyCalls += 1;
        return jsonResponse(readyPayload(readyCalls === 1), readyCalls === 1 ? 200 : 503);
      }
      if (url.endsWith("/api/v1/models")) {
        return jsonResponse({
          default_model_id: "mobilenet_v3_large_vit8788",
          count: 1,
          models: [modelMetadataPayload()],
        });
      }
      if (url.endsWith("/api/v1/models/mobilenet_v3_large_vit8788")) {
        return jsonResponse(modelMetadataPayload());
      }
      return jsonResponse({ error_code: "not_found", message: "Unexpected path" }, 404);
    };

    const client = new SkinCancerAIClient({
      baseURL: "https://api.example.com",
      fetch: mockFetch,
    });

    const health = await client.health();
    expect(health.service).toContain("Skin Cancer");
    expect(health.version).toBe("1.2.0");

    const readyOk = await client.ready();
    expect(readyOk.ready).toBe(true);

    const readyNotReady = await client.ready();
    expect(readyNotReady.ready).toBe(false);
    expect(readyNotReady.status).toBe("not_ready");
    expect(readyNotReady.database).toBe("error");
    expect(readyCalls).toBe(2);

    const models = await client.listModels();
    expect(models.count).toBe(1);
    expect(models.default_model_id).toBe("mobilenet_v3_large_vit8788");
    expect(models.models[0]?.provenance.sha256_verified).toBe(true);

    const model = await client.getModel("mobilenet_v3_large_vit8788");
    expect(model.input_dimensions).toEqual({ width: 224, height: 224, channels: 3 });

    await expect(client.getModel("  ")).rejects.toThrow(ValidationError);
    await expect(client.getModel("bad/id")).rejects.toThrow(ValidationError);
    await expect(client.getModel("bad?id=1")).rejects.toThrow(ValidationError);
  });

  it("uploads Blob, File, Uint8Array, ArrayBuffer, and NamedImageInput via multipart FormData without setting Content-Type", async () => {
    const key = dummyApiKey();
    const capturedUploads: Array<{
      filename: string | null;
      size: number;
      type: string;
      modelId: FormDataEntryValue | null;
      manualContentType: string | null;
    }> = [];

    const mockFetch: FetchLike = async (_input, init) => {
      const headers = new Headers(init?.headers);
      const form = init?.body as FormData;
      const imagePart = form.get("image") as File;
      capturedUploads.push({
        filename: imagePart?.name ?? null,
        size: imagePart?.size ?? 0,
        type: imagePart?.type ?? "",
        modelId: form.get("model_id"),
        manualContentType: headers.get("content-type"),
      });
      return jsonResponse(predictionPayload());
    };

    const client = new SkinCancerAIClient({
      baseURL: "https://api.example.com",
      apiKey: key,
      fetch: mockFetch,
    });

    const pngBytes = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
    await client.predict(new Blob([pngBytes], { type: "image/png" }), {
      filename: "sample.png",
      modelId: "  mobilenet_v3_large_vit8788  ",
    });

    const fileInput = new File([pngBytes], "derm.webp", { type: "image/webp" });
    await client.predict(fileInput);

    await client.predict(pngBytes, { filename: "raw.jpg" });
    await client.predict(pngBytes.buffer.slice(0), { filename: "buf.png" });
    await client.predict({
      data: pngBytes,
      filename: "named.jpeg",
      contentType: "image/jpeg",
    });

    expect(capturedUploads).toHaveLength(5);
    expect(capturedUploads[0]).toEqual({
      filename: "sample.png",
      size: 8,
      type: "image/png",
      modelId: "mobilenet_v3_large_vit8788",
      manualContentType: null,
    });
    expect(capturedUploads[1]?.filename).toBe("derm.webp");
    expect(capturedUploads[1]?.type).toBe("image/webp");
    expect(capturedUploads[1]?.modelId).toBeNull();
    expect(capturedUploads[2]?.filename).toBe("raw.jpg");
    expect(capturedUploads[2]?.type).toBe("image/jpeg");
    expect(capturedUploads[3]?.filename).toBe("buf.png");
    expect(capturedUploads[3]?.type).toBe("image/png");
    expect(capturedUploads[4]?.filename).toBe("named.jpeg");
    expect(capturedUploads[4]?.type).toBe("image/jpeg");

    await expect(client.predict(new Uint8Array(0))).rejects.toThrow(ValidationError);
    await expect(client.predict(new ArrayBuffer(0))).rejects.toThrow(ValidationError);
    await expect(client.predict(new Blob([]))).rejects.toThrow(ValidationError);
    await expect(client.predict(pngBytes, { modelId: "   " })).rejects.toThrow(ValidationError);
  });

  it.each([
    [400, "invalid_image", ValidationError],
    [401, "authentication_failed", AuthenticationError],
    [403, "forbidden", AuthenticationError],
    [404, "unknown_model", NotFoundError],
    [413, "upload_too_large", ValidationError],
    [415, "unsupported_format", ValidationError],
    [422, "image_dimensions_exceeded", ValidationError],
    [429, "rate_limit_exceeded", RateLimitError],
    [500, "inference_failure", ServerError],
    [503, "model_unavailable", ServerError],
  ] as const)(
    "maps HTTP %i (%s) to %p while preserving error metadata",
    async (status, errorCode, ExpectedError) => {
      const client = new SkinCancerAIClient({
        baseURL: "https://api.example.com",
        apiKey: dummyApiKey(),
        maxRetries: 0,
        fetch: async () =>
          jsonResponse(
            {
              error_code: errorCode,
              message: `Error ${errorCode}`,
              request_id: "req-err-1",
              detail: "Safe detail",
            },
            status,
            {
              "x-request-id": "req-err-1",
              ...(status === 429 ? { "retry-after": "12" } : {}),
            },
          ),
      });

      let caught: unknown;
      try {
        await client.predict(new Uint8Array([1, 2, 3]));
      } catch (err) {
        caught = err;
      }

      expect(caught).toBeInstanceOf(ExpectedError);
      const typedErr = caught as InstanceType<typeof ExpectedError>;
      expect(typedErr.statusCode).toBe(status);
      expect(typedErr.errorCode).toBe(errorCode);
      expect(typedErr.requestId).toBe("req-err-1");
      expect(typedErr.detail).toBe("Safe detail");
      if (status === 429) {
        expect(typedErr.retryAfter).toBe(12);
      }
    },
  );

  it("retries GET on 429/5xx/transport/timeout respecting Retry-After and maxRetryDelayMs", async () => {
    const delays: number[] = [];
    let attempt = 0;

    const client = new SkinCancerAIClient({
      baseURL: "https://api.example.com",
      maxRetries: 2,
      retryBackoffMs: 100,
      maxRetryDelayMs: 5000,
      sleep: async (ms) => {
        delays.push(ms);
      },
      fetch: async () => {
        attempt += 1;
        if (attempt === 1) {
          return jsonResponse(
            { error_code: "rate_limit_exceeded", message: "Slow down" },
            429,
            { "retry-after": "30" },
          );
        }
        if (attempt === 2) {
          throw new TypeError("socket hang up");
        }
        return jsonResponse(healthPayload());
      },
    });

    const res = await client.health();
    expect(res.status).toBe("ok");
    expect(attempt).toBe(3);
    // First retry clamped from 30s (30_000ms) down to maxRetryDelayMs (5_000ms), second uses backoff (100 * 2^1 = 200ms)
    expect(delays).toEqual([5000, 200]);

    // Exhausted retries throw APIConnectionError
    let failCount = 0;
    const failingClient = new SkinCancerAIClient({
      baseURL: "https://api.example.com",
      maxRetries: 2,
      retryBackoffMs: 10,
      sleep: async () => {},
      fetch: async () => {
        failCount += 1;
        throw new TypeError("network unreachable");
      },
    });

    await expect(failingClient.listModels()).rejects.toThrow(APIConnectionError);
    expect(failCount).toBe(3);
  });

  it("never automatically retries POST /api/v1/predict on 429, 5xx, timeout, or transport failure", async () => {
    const key = dummyApiKey();

    for (const scenario of ["429", "503", "timeout", "network"] as const) {
      let calls = 0;
      const client = new SkinCancerAIClient({
        baseURL: "https://api.example.com",
        apiKey: key,
        maxRetries: 3,
        timeoutMs: 25,
        sleep: async () => {},
        fetch: async (_input, init) => {
          calls += 1;
          if (scenario === "429") {
            return jsonResponse(
              { error_code: "rate_limit_exceeded", message: "Too many predictions" },
              429,
              { "retry-after": "1" },
            );
          }
          if (scenario === "503") {
            return jsonResponse(
              { error_code: "model_unavailable", message: "Model busy" },
              503,
            );
          }
          if (scenario === "timeout") {
            return new Promise<Response>((_resolve, reject) => {
              init?.signal?.addEventListener("abort", () => {
                const err = new Error("aborted");
                err.name = "AbortError";
                reject(err);
              });
            });
          }
          throw new TypeError("connection reset");
        },
      });

      const promise = client.predict(new Uint8Array([1, 2, 3]));
      if (scenario === "429") await expect(promise).rejects.toThrow(RateLimitError);
      if (scenario === "503") await expect(promise).rejects.toThrow(ServerError);
      if (scenario === "timeout") await expect(promise).rejects.toThrow(APITimeoutError);
      if (scenario === "network") await expect(promise).rejects.toThrow(APIConnectionError);

      expect(calls).toBe(1);
    }
  });

  it("aborts immediately without retries on caller AbortSignal and raises ServerError on malformed JSON", async () => {
    let calls = 0;
    const controller = new AbortController();

    const abortClient = new SkinCancerAIClient({
      baseURL: "https://api.example.com",
      maxRetries: 3,
      fetch: async (_input, init) => {
        calls += 1;
        return new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () => {
            const err = new Error("caller aborted");
            err.name = "AbortError";
            reject(err);
          });
          controller.abort();
        });
      },
    });

    await expect(abortClient.health({ signal: controller.signal })).rejects.toThrow(
      RequestAbortedError,
    );
    expect(calls).toBe(1);

    const badJsonClient = new SkinCancerAIClient({
      baseURL: "https://api.example.com",
      maxRetries: 0,
      fetch: async () => new Response("<html>not-json</html>", { status: 200 }),
    });
    await expect(badJsonClient.health()).rejects.toThrow(ServerError);
  });

  it("redacts Bearer tokens, sk_* keys, and explicit secrets from errors and serialization", async () => {
    const key = dummyApiKey();
    const cleaned = redactSecrets(`Failed with Bearer ${key} and raw ${key}`, [key]);
    expect(cleaned).not.toContain(key);
    expect(cleaned).toContain("[REDACTED]");

    const client = new SkinCancerAIClient({
      baseURL: "https://api.example.com",
      apiKey: key,
      maxRetries: 0,
      fetch: async () =>
        jsonResponse(
          {
            error_code: "authentication_failed",
            message: `Invalid token Bearer ${key}`,
            detail: `Rejected key ${key}`,
          },
          401,
        ),
    });

    let capturedError: AuthenticationError | undefined;
    try {
      await client.predict(new Uint8Array([1, 2, 3]));
    } catch (err) {
      capturedError = err as AuthenticationError;
    }

    expect(capturedError).toBeInstanceOf(AuthenticationError);
    expect(capturedError?.message).not.toContain(key);
    expect(capturedError?.detail).not.toContain(key);
    expect(JSON.stringify(capturedError?.toJSON())).not.toContain(key);
    expect(JSON.stringify(client.toJSON())).not.toContain(key);
  });

  it.each([
    ["mobilenet_v3_large_vit8788", "mobilenet_v3_large_vit8788"],
    ["  mobilenet_v3_large_vit8788  ", "mobilenet_v3_large_vit8788"],
    ["my model", "my%20model"],
    ["modèle", "mod%C3%A8le"],
    ["a%20b", "a%2520b"],
    ["m:1+2@v1", "m%3A1%2B2%40v1"],
  ])("encodes getModel path segment %s -> %s", async (rawId, expectedSegment) => {
    const seenUrls: string[] = [];
    const client = new SkinCancerAIClient({
      baseURL: "https://api.example.com",
      fetch: async (input) => {
        seenUrls.push(typeof input === "string" ? input : input.toString());
        return jsonResponse(modelMetadataPayload());
      },
    });

    await client.getModel(rawId);
    expect(seenUrls).toEqual([`https://api.example.com/api/v1/models/${expectedSegment}`]);
  });

  it.each(["", "   ", ".", "..", "a/b", "a\\b", "a?b", "a#b", "bad\nmodel", "bad\u0000model"])(
    "rejects invalid modelId %j before network dispatch on getModel and predict",
    async (badId) => {
      let calls = 0;
      const client = new SkinCancerAIClient({
        baseURL: "https://api.example.com",
        apiKey: dummyApiKey(),
        fetch: async () => {
          calls += 1;
          return jsonResponse(modelMetadataPayload());
        },
      });

      await expect(client.getModel(badId)).rejects.toThrow(ValidationError);
      await expect(client.predict(new Uint8Array([1, 2, 3]), { modelId: badId })).rejects.toThrow(
        ValidationError,
      );
      expect(calls).toBe(0);
    },
  );

  it("validates runtime response schemas, nullable fields, numeric bounds, timestamps, and extra keys", async () => {
    const callWith = async <T>(
      payload: unknown,
      fn: (client: SkinCancerAIClient) => Promise<T>,
    ): Promise<T> => {
      const client = new SkinCancerAIClient({
        baseURL: "https://api.example.com",
        apiKey: dummyApiKey(),
        maxRetries: 0,
        fetch: async () => jsonResponse(payload),
      });
      return fn(client);
    };

    const invalidCases: Array<{
      payload: unknown;
      invoke: (c: SkinCancerAIClient) => Promise<unknown>;
      expectedPath: string;
    }> = [
      // Missing required string, number, boolean, nested object
      {
        payload: (() => {
          const { status: _, ...rest } = healthPayload();
          return rest;
        })(),
        invoke: (c) => c.health(),
        expectedPath: "HealthResponse.status",
      },
      {
        payload: (() => {
          const base = readyPayload(true) as unknown as Record<string, unknown>;
          const { verified_models_count: _, ...rest } = base;
          return rest;
        })(),
        invoke: (c) => c.ready(),
        expectedPath: "ReadinessResponse.verified_models_count",
      },
      {
        payload: (() => {
          const base = readyPayload(true) as unknown as Record<string, unknown>;
          const { ready: _, ...rest } = base;
          return rest;
        })(),
        invoke: (c) => c.ready(),
        expectedPath: "ReadinessResponse.ready",
      },
      {
        payload: (() => {
          const base = modelMetadataPayload() as unknown as Record<string, unknown>;
          const { input_dimensions: _, ...rest } = base;
          return rest;
        })(),
        invoke: (c) => c.getModel("mobilenet_v3_large_vit8788"),
        expectedPath: "ModelMetadata.input_dimensions",
      },
      // Wrong types & explicit null for required fields
      {
        payload: { default_model_id: null, count: "1", models: [] },
        invoke: (c) => c.listModels(),
        expectedPath: "ModelListResponse.count",
      },
      {
        payload: { ...readyPayload(true), ready: "true" },
        invoke: (c) => c.ready(),
        expectedPath: "ReadinessResponse.ready",
      },
      {
        payload: { ...predictionPayload(), confidence: null },
        invoke: (c) => c.predict(new Uint8Array([1, 2, 3])),
        expectedPath: "PredictionResponse.confidence",
      },
      {
        payload: { ...healthPayload(), service: 123 },
        invoke: (c) => c.health(),
        expectedPath: "HealthResponse.service",
      },
      // Invalid timestamps
      {
        payload: { ...healthPayload(), timestamp: "not-a-timestamp" },
        invoke: (c) => c.health(),
        expectedPath: "HealthResponse.timestamp",
      },
      {
        payload: { ...healthPayload(), timestamp: "12345" },
        invoke: (c) => c.health(),
        expectedPath: "HealthResponse.timestamp",
      },
      // Out-of-bounds numbers
      {
        payload: { default_model_id: null, count: -1, models: [] },
        invoke: (c) => c.listModels(),
        expectedPath: "ModelListResponse.count",
      },
      {
        payload: {
          ...modelMetadataPayload(),
          input_dimensions: { width: 0, height: 224, channels: 3 },
        },
        invoke: (c) => c.getModel("mobilenet_v3_large_vit8788"),
        expectedPath: "ModelMetadata.input_dimensions.width",
      },
      {
        payload: { ...predictionPayload(), predicted_index: -1 },
        invoke: (c) => c.predict(new Uint8Array([1, 2, 3])),
        expectedPath: "PredictionResponse.predicted_index",
      },
      {
        payload: { ...predictionPayload(), confidence: 1.05 },
        invoke: (c) => c.predict(new Uint8Array([1, 2, 3])),
        expectedPath: "PredictionResponse.confidence",
      },
      {
        payload: { ...predictionPayload(), confidence: -0.01 },
        invoke: (c) => c.predict(new Uint8Array([1, 2, 3])),
        expectedPath: "PredictionResponse.confidence",
      },
      {
        payload: { ...predictionPayload(), inference_time_ms: -2 },
        invoke: (c) => c.predict(new Uint8Array([1, 2, 3])),
        expectedPath: "PredictionResponse.inference_time_ms",
      },
    ];

    for (const testCase of invalidCases) {
      let caught: unknown;
      try {
        await callWith(testCase.payload, testCase.invoke);
      } catch (err) {
        caught = err;
      }
      expect(caught).toBeInstanceOf(ServerError);
      expect((caught as ServerError).message).toContain(testCase.expectedPath);
    }

    // Valid nullable fields omitted & explicit null, plus unknown extra fields ignored
    const omittedPredict = await callWith(
      {
        request_id: "req-min",
        model_id: "m1",
        architecture: "arch",
        predicted_index: 0,
        label_mapping_verified: false,
        confidence: 0.42,
        inference_time_ms: 4.1,
        timestamp: "2026-12-17T10:00:00Z",
        disclaimer: "Research only",
        future_field: { ignored: true },
      },
      (c) => c.predict(new Uint8Array([1, 2, 3])),
    );
    expect(omittedPredict.predicted_label).toBeUndefined();

    const nullPredict = await callWith(
      {
        ...predictionPayload(),
        predicted_label: null,
        probabilities: null,
        extra_v2: "allowed",
      },
      (c) => c.predict(new Uint8Array([1, 2, 3])),
    );
    expect(nullPredict.predicted_label).toBeNull();
    expect(nullPredict.probabilities).toBeNull();
  });
});
