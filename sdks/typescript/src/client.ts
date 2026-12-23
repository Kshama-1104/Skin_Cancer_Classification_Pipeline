/**
 * Cross-runtime (browser + Node >= 20) asynchronous client for the
 * Skin Cancer Classification AI Platform API.
 */

import {
  APIConnectionError,
  APITimeoutError,
  AuthenticationError,
  NotFoundError,
  RateLimitError,
  RequestAbortedError,
  ServerError,
  SkinCancerAIError,
  ValidationError,
  redactSecrets,
} from "./errors.js";
import type {
  ClientOptions,
  FetchLike,
  HealthResponse,
  ImageBytesInput,
  ModelListResponse,
  ModelMetadata,
  NamedImageInput,
  PredictImageInput,
  PredictOptions,
  PredictionResponse,
  ReadinessResponse,
  RequestOptions,
  SleepLike,
} from "./types.js";
import {
  ResponseValidationFailure,
  isPlainObject,
  tryValidateErrorResponse,
  validateHealthResponse,
  validateModelListResponse,
  validateModelMetadata,
  validatePredictionResponse,
  validateReadinessResponse,
} from "./validators.js";
import { SDK_VERSION } from "./version.js";

export const ENV_BASE_URL = "SKIN_CANCER_API_BASE_URL";
export const ENV_API_KEY = "SKIN_CANCER_API_KEY";

const DEFAULT_TIMEOUT_MS = 30_000;
const DEFAULT_MAX_RETRIES = 2;
const DEFAULT_RETRY_BACKOFF_MS = 250;
const DEFAULT_MAX_RETRY_DELAY_MS = 10_000;
const RETRYABLE_STATUS_CODES = new Set([429, 502, 503, 504]);

const CONTENT_TYPES_BY_SUFFIX: Record<string, string> = {
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".webp": "image/webp",
};

interface NodeLikeProcess {
  env?: Record<string, string | undefined>;
}

function readEnvVar(name: string): string | undefined {
  const maybeProcess = (globalThis as { process?: NodeLikeProcess }).process;
  return maybeProcess?.env?.[name];
}

function normalizeBaseURL(rawUrl: string): string {
  const cleaned = rawUrl.trim().replace(/\/+$/, "");
  let parsed: URL;
  try {
    parsed = new URL(cleaned);
  } catch {
    throw new ValidationError(
      "baseURL must be a valid HTTP or HTTPS URL (for example, 'https://api.example.com').",
    );
  }
  if ((parsed.protocol !== "http:" && parsed.protocol !== "https:") || !parsed.host) {
    throw new ValidationError(
      "baseURL must be a valid HTTP or HTTPS URL (for example, 'https://api.example.com').",
    );
  }
  if (parsed.username || parsed.password) {
    throw new ValidationError("baseURL must not contain embedded URL credentials.");
  }
  if (parsed.search || parsed.hash || cleaned.includes("?") || cleaned.includes("#")) {
    throw new ValidationError("baseURL must not contain query parameters or fragments.");
  }
  return cleaned;
}

function parseRetryAfter(headers: Headers): number | null {
  const raw = headers.get("retry-after");
  if (!raw) {
    return null;
  }
  const token = raw.trim();
  if (!token) {
    return null;
  }
  const numeric = Number(token);
  if (Number.isFinite(numeric)) {
    return Math.max(0, Math.trunc(numeric));
  }
  return null;
}

function guessContentType(filename: string): string {
  const dotIdx = filename.lastIndexOf(".");
  if (dotIdx >= 0) {
    const ext = filename.slice(dotIdx).toLowerCase();
    const matched = CONTENT_TYPES_BY_SUFFIX[ext];
    if (matched) {
      return matched;
    }
  }
  return "application/octet-stream";
}

function isNamedImageInput(input: PredictImageInput): input is NamedImageInput {
  return (
    typeof input === "object" &&
    input !== null &&
    "data" in input &&
    !(input instanceof Blob) &&
    !(input instanceof Uint8Array) &&
    !(input instanceof ArrayBuffer)
  );
}

function toBlobPart(bytes: Uint8Array | ArrayBuffer): Uint8Array<ArrayBuffer> {
  if (bytes instanceof ArrayBuffer) {
    return new Uint8Array(bytes.slice(0));
  }
  const copy = new Uint8Array(bytes.byteLength);
  copy.set(bytes);
  return copy;
}

function isAbortError(err: unknown): boolean {
  return (
    err instanceof RequestAbortedError ||
    (typeof err === "object" &&
      err !== null &&
      "name" in err &&
      (err as { name?: unknown }).name === "AbortError")
  );
}

function defaultSleep(ms: number, signal?: AbortSignal): Promise<void> {
  if (ms <= 0) {
    if (signal?.aborted) {
      return Promise.reject(
        new RequestAbortedError("Request was aborted by caller.", {
          errorCode: "request_aborted",
        }),
      );
    }
    return Promise.resolve();
  }

  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(
        new RequestAbortedError("Request was aborted by caller.", {
          errorCode: "request_aborted",
        }),
      );
      return;
    }

    const onAbort = () => {
      clearTimeout(timer);
      signal?.removeEventListener("abort", onAbort);
      reject(
        new RequestAbortedError("Request was aborted by caller.", {
          errorCode: "request_aborted",
        }),
      );
    };

    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);

    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

function isStructuredReadinessPayload(payload: unknown): boolean {
  return (
    isPlainObject(payload) &&
    typeof payload["ready"] === "boolean" &&
    typeof payload["database"] === "string"
  );
}

function encodePathSegment(segment: string): string {
  return encodeURIComponent(segment).replace(
    /[!'()*]/g,
    (ch) => "%" + ch.charCodeAt(0).toString(16).toUpperCase(),
  );
}

function validateModelId(modelId: unknown): string {
  if (typeof modelId !== "string") {
    throw new ValidationError("modelId must be a non-empty string.");
  }
  const cleaned = modelId.trim();
  if (!cleaned) {
    throw new ValidationError("modelId must be a non-empty string.");
  }
  if (cleaned === "." || cleaned === "..") {
    throw new ValidationError("modelId must not be '.' or '..'.");
  }
  if (/[\u0000-\u001F\u007F]/.test(cleaned)) {
    throw new ValidationError("modelId must not contain ASCII control characters.");
  }
  if (
    cleaned.includes("/") ||
    cleaned.includes("\\") ||
    cleaned.includes("?") ||
    cleaned.includes("#")
  ) {
    throw new ValidationError("modelId must not contain path separators or query characters.");
  }
  return cleaned;
}

function defaultUserAgent(): string {
  return `skin-cancer-ai-typescript/${SDK_VERSION}`;
}

/**
 * Zero-dependency asynchronous client for the Skin Cancer Classification AI Platform API.
 *
 * @remarks
 * Uses standard Web Platform `fetch` and `AbortController`. `timeoutMs` (default `30_000 ms`)
 * enforces an end-to-end per-attempt deadline covering connection setup, response headers, and
 * body reading; it is not a separate TCP connect timeout. Node.js callers requiring custom
 * socket/connection tuning can inject a custom `options.fetch` implementation.
 */
export class SkinCancerAIClient {
  readonly baseURL: string;

  private readonly apiKey: string | null;
  private readonly timeoutMs: number;
  private readonly maxRetries: number;
  private readonly retryBackoffMs: number;
  private readonly maxRetryDelayMs: number;
  private readonly fetchFn: FetchLike;
  private readonly sleepFn: SleepLike;

  /**
   * Create a configured client instance.
   *
   * @throws {@link ValidationError} When `baseURL` or numeric timeout/retry bounds are invalid.
   */
  constructor(options: ClientOptions = {}) {
    const rawBaseURL = options.baseURL ?? readEnvVar(ENV_BASE_URL) ?? "";
    if (!rawBaseURL.trim()) {
      throw new ValidationError(
        `API base URL is required; pass baseURL or set ${ENV_BASE_URL}.`,
      );
    }
    this.baseURL = normalizeBaseURL(rawBaseURL);

    const rawKey = options.apiKey ?? readEnvVar(ENV_API_KEY);
    this.apiKey = rawKey && rawKey.trim() ? rawKey.trim() : null;

    const timeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT_MS;
    if (!Number.isFinite(timeoutMs) || timeoutMs <= 0) {
      throw new ValidationError("timeoutMs must be a positive finite number.");
    }
    this.timeoutMs = timeoutMs;

    const maxRetries = options.maxRetries ?? DEFAULT_MAX_RETRIES;
    if (!Number.isInteger(maxRetries) || maxRetries < 0) {
      throw new ValidationError("maxRetries must be an integer >= 0.");
    }
    this.maxRetries = maxRetries;

    const retryBackoffMs = options.retryBackoffMs ?? DEFAULT_RETRY_BACKOFF_MS;
    if (!Number.isFinite(retryBackoffMs) || retryBackoffMs < 0) {
      throw new ValidationError("retryBackoffMs must be a finite number >= 0.");
    }
    this.retryBackoffMs = retryBackoffMs;

    const maxRetryDelayMs = options.maxRetryDelayMs ?? DEFAULT_MAX_RETRY_DELAY_MS;
    if (!Number.isFinite(maxRetryDelayMs) || maxRetryDelayMs < 0) {
      throw new ValidationError("maxRetryDelayMs must be a finite number >= 0.");
    }
    this.maxRetryDelayMs = maxRetryDelayMs;

    const resolvedFetch = options.fetch ?? globalThis.fetch?.bind(globalThis);
    if (typeof resolvedFetch !== "function") {
      throw new ValidationError(
        "No fetch implementation available; provide options.fetch or run on Node >= 20.",
      );
    }
    this.fetchFn = resolvedFetch;
    this.sleepFn = options.sleep ?? defaultSleep;
  }

  toJSON(): { baseURL: string; apiKey: "[REDACTED]" | null; maxRetries: number } {
    return {
      baseURL: this.baseURL,
      apiKey: this.apiKey ? "[REDACTED]" : null,
      maxRetries: this.maxRetries,
    };
  }

  private resolveTimeoutMs(options?: RequestOptions): number {
    const requested = options?.timeoutMs ?? this.timeoutMs;
    if (!Number.isFinite(requested) || requested <= 0) {
      throw new ValidationError("timeoutMs must be a positive finite number.");
    }
    return requested;
  }

  private computeRetryDelayMs(attempt: number, retryAfterSeconds: number | null): number {
    const rawMs =
      retryAfterSeconds !== null
        ? retryAfterSeconds * 1000
        : this.retryBackoffMs * 2 ** attempt;
    return Math.min(this.maxRetryDelayMs, Math.max(0, rawMs));
  }

  private parseJsonSafely(rawText: string): unknown {
    if (!rawText) {
      return null;
    }
    try {
      return JSON.parse(rawText) as unknown;
    } catch {
      return null;
    }
  }

  private throwForErrorResponse(status: number, headers: Headers, parsedBody: unknown): never {
    let requestId = headers.get("x-request-id");
    const retryAfter = parseRetryAfter(headers);
    let errorCode: string | null = null;
    let detail: string | null = null;
    let message = `API request failed with HTTP ${status}.`;

    const errorEnvelope = tryValidateErrorResponse(parsedBody);
    if (errorEnvelope !== null) {
      errorCode = errorEnvelope.error_code;
      message = errorEnvelope.message;
      detail = errorEnvelope.detail ?? null;
      requestId = errorEnvelope.request_id ?? requestId;
    } else if (isPlainObject(parsedBody)) {
      const candidate = parsedBody["message"] ?? parsedBody["detail"];
      if (typeof candidate === "string" && candidate.trim()) {
        message = candidate.trim();
      }
    }

    const errOptions = {
      statusCode: status,
      errorCode,
      requestId,
      detail,
      retryAfter,
      secrets: [this.apiKey],
    };

    if (status === 401 || status === 403) {
      throw new AuthenticationError(message, errOptions);
    }
    if (status === 404) {
      throw new NotFoundError(message, errOptions);
    }
    if (status === 429) {
      throw new RateLimitError(message, errOptions);
    }
    if (status === 400 || status === 413 || status === 415 || status === 422) {
      throw new ValidationError(message, errOptions);
    }
    if (status >= 500) {
      throw new ServerError(message, errOptions);
    }
    throw new SkinCancerAIError(message, errOptions);
  }

  private async executeAttempt(
    method: "GET" | "POST",
    path: string,
    init: { headers?: Record<string, string>; body?: FormData },
    timeoutMs: number,
    callerSignal?: AbortSignal,
  ): Promise<{ response: Response; rawText: string }> {
    if (callerSignal?.aborted) {
      throw new RequestAbortedError("Request was aborted by caller.", {
        errorCode: "request_aborted",
        secrets: [this.apiKey],
      });
    }

    const attemptController = new AbortController();
    let timedOut = false;
    let callerAborted = false;

    const onCallerAbort = () => {
      callerAborted = true;
      attemptController.abort();
    };

    const timer = setTimeout(() => {
      timedOut = true;
      attemptController.abort();
    }, timeoutMs);

    callerSignal?.addEventListener("abort", onCallerAbort, { once: true });

    try {
      const requestInit: RequestInit = {
        method,
        signal: attemptController.signal,
      };
      if (init.headers !== undefined) {
        requestInit.headers = init.headers;
      }
      if (init.body !== undefined) {
        requestInit.body = init.body;
      }

      const response = await this.fetchFn(`${this.baseURL}${path}`, requestInit);
      const rawText = await response.text();
      return { response, rawText };
    } catch (err) {
      if (callerAborted || callerSignal?.aborted) {
        throw new RequestAbortedError("Request was aborted by caller.", {
          errorCode: "request_aborted",
          secrets: [this.apiKey],
          cause: err,
        });
      }
      if (timedOut || isAbortError(err)) {
        throw new APITimeoutError(
          `Request ${method} ${path} timed out after ${timeoutMs}ms.`,
          {
            secrets: [this.apiKey],
            cause: err,
          },
        );
      }
      const errDetail = err instanceof Error ? err.message : String(err);
      throw new APIConnectionError(
        redactSecrets(`Connection error calling ${method} ${path}: ${errDetail}`, [this.apiKey]),
        {
          secrets: [this.apiKey],
          cause: err,
        },
      );
    } finally {
      clearTimeout(timer);
      callerSignal?.removeEventListener("abort", onCallerAbort);
    }
  }

  private parseAndValidateResponse<T>(
    rawText: string,
    response: Response,
    validator: (payload: unknown) => T,
  ): T {
    const parsed = this.parseJsonSafely(rawText);
    if (!isPlainObject(parsed)) {
      throw new ServerError(
        `API returned invalid JSON payload (HTTP ${response.status}).`,
        {
          statusCode: response.status,
          requestId: response.headers.get("x-request-id"),
          secrets: [this.apiKey],
        },
      );
    }
    try {
      return validator(parsed);
    } catch (err) {
      if (err instanceof ResponseValidationFailure) {
        throw new ServerError(
          `API response validation failed: ${err.message}`,
          {
            statusCode: response.status,
            requestId: response.headers.get("x-request-id"),
            secrets: [this.apiKey],
            cause: err,
          },
        );
      }
      throw err;
    }
  }

  private async requestGetJson<T>(
    path: string,
    validator: (payload: unknown) => T,
    options?: RequestOptions,
    allowStructuredReady503 = false,
  ): Promise<T> {
    const timeoutMs = this.resolveTimeoutMs(options);
    const maxAttempts = this.maxRetries + 1;

    for (let attempt = 0; attempt < maxAttempts; attempt++) {
      const isLast = attempt >= maxAttempts - 1;
      try {
        const { response, rawText } = await this.executeAttempt(
          "GET",
          path,
          {
            headers: {
              Accept: "application/json",
              "User-Agent": defaultUserAgent(),
            },
          },
          timeoutMs,
          options?.signal,
        );

        const parsed = this.parseJsonSafely(rawText);

        if (
          allowStructuredReady503 &&
          response.status === 503 &&
          isStructuredReadinessPayload(parsed)
        ) {
          return this.parseAndValidateResponse(rawText, response, validator);
        }

        if (RETRYABLE_STATUS_CODES.has(response.status) && !isLast) {
          const retryAfter = parseRetryAfter(response.headers);
          const delayMs = this.computeRetryDelayMs(attempt, retryAfter);
          await this.sleepFn(delayMs, options?.signal);
          continue;
        }

        if (response.status >= 400) {
          this.throwForErrorResponse(response.status, response.headers, parsed);
        }

        return this.parseAndValidateResponse(rawText, response, validator);
      } catch (err) {
        if (err instanceof RequestAbortedError) {
          throw err;
        }
        const transientNetworkError =
          err instanceof APITimeoutError || err instanceof APIConnectionError;
        if (transientNetworkError && !isLast) {
          const delayMs = this.computeRetryDelayMs(attempt, null);
          await this.sleepFn(delayMs, options?.signal);
          continue;
        }
        throw err;
      }
    }

    throw new APIConnectionError(`Exhausted retries calling GET ${path}.`, {
      secrets: [this.apiKey],
    });
  }

  /** Check API process liveness via `GET /health`. */
  async health(options?: RequestOptions): Promise<HealthResponse> {
    return this.requestGetJson("/health", validateHealthResponse, options);
  }

  /**
   * Check database and verified model readiness via `GET /ready`.
   * Returns `ReadinessResponse` cleanly on both HTTP `200` and structured HTTP `503`.
   */
  async ready(options?: RequestOptions): Promise<ReadinessResponse> {
    return this.requestGetJson("/ready", validateReadinessResponse, options, true);
  }

  /** List verified runnable models via `GET /api/v1/models`. */
  async listModels(options?: RequestOptions): Promise<ModelListResponse> {
    return this.requestGetJson("/api/v1/models", validateModelListResponse, options);
  }

  /** Retrieve metadata for a verified model via `GET /api/v1/models/{model_id}`. */
  async getModel(modelId: string, options?: RequestOptions): Promise<ModelMetadata> {
    const cleaned = validateModelId(modelId);
    return this.requestGetJson(
      `/api/v1/models/${encodePathSegment(cleaned)}`,
      validateModelMetadata,
      options,
    );
  }

  private buildUploadPart(
    image: PredictImageInput,
    options?: PredictOptions,
  ): { blob: Blob; filename: string } {
    let rawData: ImageBytesInput;
    let defaultName = "lesion.png";
    let inputContentType: string | undefined;

    if (isNamedImageInput(image)) {
      rawData = image.data;
      if (image.filename) {
        defaultName = image.filename;
      }
      inputContentType = image.contentType;
    } else {
      rawData = image;
    }

    const FileCtor = (globalThis as { File?: typeof File }).File;
    if (typeof FileCtor === "function" && rawData instanceof FileCtor && rawData.name) {
      defaultName = rawData.name;
    }

    const filename = options?.filename?.trim() || defaultName;
    const explicitType = options?.contentType?.trim() || inputContentType?.trim();

    if (rawData instanceof Blob) {
      if (rawData.size === 0) {
        throw new ValidationError("Image payload must not be empty.");
      }
      const resolvedType = explicitType || rawData.type || guessContentType(filename);
      const blob =
        rawData.type === resolvedType ? rawData : new Blob([rawData], { type: resolvedType });
      return { blob, filename };
    }

    if (rawData instanceof Uint8Array || rawData instanceof ArrayBuffer) {
      if (rawData.byteLength === 0) {
        throw new ValidationError("Image bytes payload must not be empty.");
      }
      const resolvedType = explicitType || guessContentType(filename);
      return {
        blob: new Blob([toBlobPart(rawData)], { type: resolvedType }),
        filename,
      };
    }

    throw new ValidationError(
      "image must be a Blob, File, Uint8Array, ArrayBuffer, or NamedImageInput object.",
    );
  }

  /**
   * Run skin lesion classification inference via `POST /api/v1/predict`.
   *
   * Authenticated with `Authorization: Bearer <apiKey>` (`predict:write` scope)
   * and NEVER automatically retried.
   */
  async predict(
    image: PredictImageInput,
    options?: PredictOptions,
  ): Promise<PredictionResponse> {
    if (!this.apiKey) {
      throw new AuthenticationError(
        `An API key is required for predictions; pass apiKey or set ${ENV_API_KEY}.`,
        { errorCode: "authentication_failed" },
      );
    }

    let cleanedModelId: string | null = null;
    if (options?.modelId !== undefined) {
      cleanedModelId = validateModelId(options.modelId);
    }

    const timeoutMs = this.resolveTimeoutMs(options);
    const { blob, filename } = this.buildUploadPart(image, options);

    const form = new FormData();
    form.append("image", blob, filename);
    if (cleanedModelId !== null) {
      form.append("model_id", cleanedModelId);
    }

    const { response, rawText } = await this.executeAttempt(
      "POST",
      "/api/v1/predict",
      {
        headers: {
          Accept: "application/json",
          Authorization: `Bearer ${this.apiKey}`,
          "User-Agent": defaultUserAgent(),
        },
        body: form,
      },
      timeoutMs,
      options?.signal,
    );

    if (response.status >= 400) {
      const parsed = this.parseJsonSafely(rawText);
      this.throwForErrorResponse(response.status, response.headers, parsed);
    }

    return this.parseAndValidateResponse(rawText, response, validatePredictionResponse);
  }
}
