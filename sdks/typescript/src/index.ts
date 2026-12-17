/**
 * Official pre-release TypeScript/JavaScript SDK for the Skin Cancer Classification AI Platform API.
 */

export { ENV_API_KEY, ENV_BASE_URL, SkinCancerAIClient } from "./client.js";
export {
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
export type { SkinCancerAIErrorOptions } from "./errors.js";
export type {
  ClientOptions,
  ErrorResponse,
  FetchLike,
  HealthResponse,
  ImageBytesInput,
  InputDimensions,
  ModelListResponse,
  ModelMetadata,
  ModelProvenance,
  NamedImageInput,
  PredictImageInput,
  PredictOptions,
  PredictionResponse,
  PreprocessingDescription,
  ReadinessResponse,
  RequestOptions,
  SleepLike,
} from "./types.js";
export { SDK_VERSION } from "./version.js";
