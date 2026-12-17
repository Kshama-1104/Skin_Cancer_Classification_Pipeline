/**
 * Public TypeScript interfaces aligned verbatim with the FastAPI platform contract.
 * Wire response property names remain in snake_case to match server JSON payloads.
 */

export interface HealthResponse {
  status: string;
  service: string;
  version: string;
  environment: string;
  timestamp: string;
}

export interface ReadinessResponse {
  ready: boolean;
  status: string;
  database: string;
  verified_models_count: number;
  available_model_ids: string[];
  device: string;
  timestamp: string;
  detail?: string | null;
}

export interface InputDimensions {
  width: number;
  height: number;
  channels: number;
}

export interface PreprocessingDescription {
  mode: string;
  resize_size: number;
  image_size: number;
  normalize_mode: string;
  mean: number[];
  std: number[];
  description: string;
}

export interface ModelProvenance {
  source_reference: string;
  backend: string;
  version: string;
  sha256_checksum?: string | null;
  sha256_verified: boolean;
  label_mapping_verified: boolean;
  notes?: string | null;
}

export interface ModelMetadata {
  model_id: string;
  display_name: string;
  architecture: string;
  task: string;
  num_classes: number;
  labels?: string[] | null;
  supported_image_formats: string[];
  input_dimensions: InputDimensions;
  preprocessing: PreprocessingDescription;
  artifact_verification_status: string;
  availability_status: string;
  is_default: boolean;
  provenance: ModelProvenance;
  disclaimer: string;
}

export interface ModelListResponse {
  default_model_id?: string | null;
  count: number;
  models: ModelMetadata[];
}

export interface PredictionResponse {
  request_id: string;
  model_id: string;
  architecture: string;
  predicted_index: number;
  predicted_label?: string | null;
  label_mapping_verified: boolean;
  confidence: number;
  probabilities?: Record<string, number> | null;
  inference_time_ms: number;
  timestamp: string;
  disclaimer: string;
}

export interface ErrorResponse {
  error_code: string;
  message: string;
  request_id?: string | null;
  detail?: string | null;
}

export type ImageBytesInput = Blob | Uint8Array | ArrayBuffer;

export interface NamedImageInput {
  data: ImageBytesInput;
  filename?: string | undefined;
  contentType?: string | undefined;
}

export type PredictImageInput = ImageBytesInput | NamedImageInput;

export type FetchLike = (
  input: string | URL | Request,
  init?: RequestInit,
) => Promise<Response>;

export type SleepLike = (ms: number, signal?: AbortSignal) => Promise<void>;

/** Configuration options for {@link SkinCancerAIClient}. */
export interface ClientOptions {
  /** Root HTTP/HTTPS API URL. Falls back to `SKIN_CANCER_API_BASE_URL` in Node.js. */
  baseURL?: string | undefined;
  /** Bearer API key used exclusively on `POST /api/v1/predict`. Falls back to `SKIN_CANCER_API_KEY` in Node.js. */
  apiKey?: string | undefined;
  /**
   * End-to-end per-attempt timeout in milliseconds enforced via `AbortController`
   * (covers connection setup, response headers, and body reading). Defaults to `30_000`.
   * Standard Fetch does not expose a separate TCP connect timeout; Node.js callers requiring
   * custom socket-level timeouts can pass a custom `fetch` wrapper (for example using `undici`).
   */
  timeoutMs?: number | undefined;
  /** Maximum retries on transient failures for idempotent `GET` requests only (default `2`). */
  maxRetries?: number | undefined;
  /** Base exponential backoff delay in milliseconds when `Retry-After` is absent (default `250`). */
  retryBackoffMs?: number | undefined;
  /** Upper bound in milliseconds on `Retry-After` or backoff sleeps (default `10_000`). */
  maxRetryDelayMs?: number | undefined;
  /** Optional `fetch` implementation for testing or Node runtime transport customization. */
  fetch?: FetchLike | undefined;
  /** Optional sleep function for retry backoff testing. */
  sleep?: SleepLike | undefined;
}

/** Per-request options shared by all client methods. */
export interface RequestOptions {
  /** Caller-controlled abort signal. Caller aborts throw `RequestAbortedError` and are never retried. */
  signal?: AbortSignal | undefined;
  /** Overrides `ClientOptions.timeoutMs` for this call (end-to-end attempt timeout via `AbortController`). */
  timeoutMs?: number | undefined;
}

export interface PredictOptions extends RequestOptions {
  modelId?: string | undefined;
  filename?: string | undefined;
  contentType?: string | undefined;
}
