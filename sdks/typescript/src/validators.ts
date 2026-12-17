/**
 * Lightweight zero-dependency runtime schema validators aligned with the FastAPI wire contract.
 * Unknown extra properties are ignored for forward compatibility, while missing or malformed
 * required fields throw a detailed {@link ResponseValidationFailure}.
 */

import type {
  ErrorResponse,
  HealthResponse,
  InputDimensions,
  ModelListResponse,
  ModelMetadata,
  ModelProvenance,
  PredictionResponse,
  PreprocessingDescription,
  ReadinessResponse,
} from "./types.js";

const ISO_TIMESTAMP_PATTERN =
  /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})$/;

export class ResponseValidationFailure extends Error {
  readonly fieldPath: string;

  constructor(fieldPath: string, detail: string) {
    super(`Invalid API response field '${fieldPath}': ${detail}`);
    this.name = "ResponseValidationFailure";
    this.fieldPath = fieldPath;
  }
}

export function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function assertObject(value: unknown, path: string): Record<string, unknown> {
  if (!isPlainObject(value)) {
    throw new ResponseValidationFailure(path, "expected a JSON object.");
  }
  return value;
}

function requireString(obj: Record<string, unknown>, key: string, parentPath: string): string {
  const path = `${parentPath}.${key}`;
  const val = obj[key];
  if (typeof val !== "string") {
    throw new ResponseValidationFailure(path, "expected a required string.");
  }
  return val;
}

function optionalNullableString(
  obj: Record<string, unknown>,
  key: string,
  parentPath: string,
): string | null | undefined {
  const path = `${parentPath}.${key}`;
  if (!(key in obj) || obj[key] === undefined) {
    return undefined;
  }
  const val = obj[key];
  if (val !== null && typeof val !== "string") {
    throw new ResponseValidationFailure(path, "expected string or null.");
  }
  return val;
}

function requireBoolean(obj: Record<string, unknown>, key: string, parentPath: string): boolean {
  const path = `${parentPath}.${key}`;
  const val = obj[key];
  if (typeof val !== "boolean") {
    throw new ResponseValidationFailure(path, "expected a required boolean.");
  }
  return val;
}

function requireFiniteNumber(
  obj: Record<string, unknown>,
  key: string,
  parentPath: string,
  bounds?: { min?: number; max?: number },
): number {
  const path = `${parentPath}.${key}`;
  const val = obj[key];
  if (typeof val !== "number" || !Number.isFinite(val)) {
    throw new ResponseValidationFailure(path, "expected a finite number.");
  }
  if (bounds?.min !== undefined && val < bounds.min) {
    throw new ResponseValidationFailure(path, `expected number >= ${bounds.min}.`);
  }
  if (bounds?.max !== undefined && val > bounds.max) {
    throw new ResponseValidationFailure(path, `expected number <= ${bounds.max}.`);
  }
  return val;
}

function requireInteger(
  obj: Record<string, unknown>,
  key: string,
  parentPath: string,
  bounds?: { min?: number; max?: number },
): number {
  const val = requireFiniteNumber(obj, key, parentPath, bounds);
  if (!Number.isInteger(val)) {
    throw new ResponseValidationFailure(`${parentPath}.${key}`, "expected an integer.");
  }
  return val;
}

function requireIsoTimestamp(obj: Record<string, unknown>, key: string, parentPath: string): string {
  const val = requireString(obj, key, parentPath);
  if (!ISO_TIMESTAMP_PATTERN.test(val) || Number.isNaN(Date.parse(val))) {
    throw new ResponseValidationFailure(`${parentPath}.${key}`, "expected a valid ISO-8601 timestamp.");
  }
  return val;
}

function requireStringArray(
  obj: Record<string, unknown>,
  key: string,
  parentPath: string,
): string[] {
  const path = `${parentPath}.${key}`;
  const val = obj[key];
  if (!Array.isArray(val) || !val.every((item) => typeof item === "string")) {
    throw new ResponseValidationFailure(path, "expected an array of strings.");
  }
  return val;
}

function optionalNullableStringArray(
  obj: Record<string, unknown>,
  key: string,
  parentPath: string,
): string[] | null | undefined {
  const path = `${parentPath}.${key}`;
  if (!(key in obj) || obj[key] === undefined) {
    return undefined;
  }
  const val = obj[key];
  if (val === null) {
    return null;
  }
  if (!Array.isArray(val) || !val.every((item) => typeof item === "string")) {
    throw new ResponseValidationFailure(path, "expected array of strings or null.");
  }
  return val;
}

function requireNumberArray(
  obj: Record<string, unknown>,
  key: string,
  parentPath: string,
): number[] {
  const path = `${parentPath}.${key}`;
  const val = obj[key];
  if (
    !Array.isArray(val) ||
    !val.every((item) => typeof item === "number" && Number.isFinite(item))
  ) {
    throw new ResponseValidationFailure(path, "expected an array of finite numbers.");
  }
  return val;
}

function optionalNullableNumberRecord(
  obj: Record<string, unknown>,
  key: string,
  parentPath: string,
): Record<string, number> | null | undefined {
  const path = `${parentPath}.${key}`;
  if (!(key in obj) || obj[key] === undefined) {
    return undefined;
  }
  const val = obj[key];
  if (val === null) {
    return null;
  }
  if (!isPlainObject(val)) {
    throw new ResponseValidationFailure(path, "expected object map of numbers or null.");
  }
  for (const [entryKey, entryVal] of Object.entries(val)) {
    if (typeof entryVal !== "number" || !Number.isFinite(entryVal)) {
      throw new ResponseValidationFailure(`${path}.${entryKey}`, "expected a finite number.");
    }
  }
  return val as Record<string, number>;
}

export function validateHealthResponse(payload: unknown): HealthResponse {
  const obj = assertObject(payload, "HealthResponse");
  requireString(obj, "status", "HealthResponse");
  requireString(obj, "service", "HealthResponse");
  requireString(obj, "version", "HealthResponse");
  requireString(obj, "environment", "HealthResponse");
  requireIsoTimestamp(obj, "timestamp", "HealthResponse");
  return obj as unknown as HealthResponse;
}

export function validateReadinessResponse(payload: unknown): ReadinessResponse {
  const obj = assertObject(payload, "ReadinessResponse");
  requireBoolean(obj, "ready", "ReadinessResponse");
  requireString(obj, "status", "ReadinessResponse");
  requireString(obj, "database", "ReadinessResponse");
  requireInteger(obj, "verified_models_count", "ReadinessResponse", { min: 0 });
  requireStringArray(obj, "available_model_ids", "ReadinessResponse");
  requireString(obj, "device", "ReadinessResponse");
  requireIsoTimestamp(obj, "timestamp", "ReadinessResponse");
  optionalNullableString(obj, "detail", "ReadinessResponse");
  return obj as unknown as ReadinessResponse;
}

export function validateInputDimensions(
  payload: unknown,
  parentPath = "InputDimensions",
): InputDimensions {
  const obj = assertObject(payload, parentPath);
  requireInteger(obj, "width", parentPath, { min: 1 });
  requireInteger(obj, "height", parentPath, { min: 1 });
  requireInteger(obj, "channels", parentPath, { min: 1 });
  return obj as unknown as InputDimensions;
}

export function validatePreprocessingDescription(
  payload: unknown,
  parentPath = "PreprocessingDescription",
): PreprocessingDescription {
  const obj = assertObject(payload, parentPath);
  requireString(obj, "mode", parentPath);
  requireInteger(obj, "resize_size", parentPath, { min: 1 });
  requireInteger(obj, "image_size", parentPath, { min: 1 });
  requireString(obj, "normalize_mode", parentPath);
  requireNumberArray(obj, "mean", parentPath);
  requireNumberArray(obj, "std", parentPath);
  requireString(obj, "description", parentPath);
  return obj as unknown as PreprocessingDescription;
}

export function validateModelProvenance(
  payload: unknown,
  parentPath = "ModelProvenance",
): ModelProvenance {
  const obj = assertObject(payload, parentPath);
  requireString(obj, "source_reference", parentPath);
  requireString(obj, "backend", parentPath);
  requireString(obj, "version", parentPath);
  optionalNullableString(obj, "sha256_checksum", parentPath);
  requireBoolean(obj, "sha256_verified", parentPath);
  requireBoolean(obj, "label_mapping_verified", parentPath);
  optionalNullableString(obj, "notes", parentPath);
  return obj as unknown as ModelProvenance;
}

export function validateModelMetadata(
  payload: unknown,
  parentPath = "ModelMetadata",
): ModelMetadata {
  const obj = assertObject(payload, parentPath);
  requireString(obj, "model_id", parentPath);
  requireString(obj, "display_name", parentPath);
  requireString(obj, "architecture", parentPath);
  requireString(obj, "task", parentPath);
  requireInteger(obj, "num_classes", parentPath, { min: 1 });
  optionalNullableStringArray(obj, "labels", parentPath);
  requireStringArray(obj, "supported_image_formats", parentPath);
  validateInputDimensions(obj["input_dimensions"], `${parentPath}.input_dimensions`);
  validatePreprocessingDescription(obj["preprocessing"], `${parentPath}.preprocessing`);
  requireString(obj, "artifact_verification_status", parentPath);
  requireString(obj, "availability_status", parentPath);
  requireBoolean(obj, "is_default", parentPath);
  validateModelProvenance(obj["provenance"], `${parentPath}.provenance`);
  requireString(obj, "disclaimer", parentPath);
  return obj as unknown as ModelMetadata;
}

export function validateModelListResponse(payload: unknown): ModelListResponse {
  const obj = assertObject(payload, "ModelListResponse");
  optionalNullableString(obj, "default_model_id", "ModelListResponse");
  requireInteger(obj, "count", "ModelListResponse", { min: 0 });
  const rawModels = obj["models"];
  if (!Array.isArray(rawModels)) {
    throw new ResponseValidationFailure("ModelListResponse.models", "expected an array.");
  }
  for (let i = 0; i < rawModels.length; i++) {
    validateModelMetadata(rawModels[i], `ModelListResponse.models[${i}]`);
  }
  return obj as unknown as ModelListResponse;
}

export function validatePredictionResponse(payload: unknown): PredictionResponse {
  const obj = assertObject(payload, "PredictionResponse");
  requireString(obj, "request_id", "PredictionResponse");
  requireString(obj, "model_id", "PredictionResponse");
  requireString(obj, "architecture", "PredictionResponse");
  requireInteger(obj, "predicted_index", "PredictionResponse", { min: 0 });
  optionalNullableString(obj, "predicted_label", "PredictionResponse");
  requireBoolean(obj, "label_mapping_verified", "PredictionResponse");
  requireFiniteNumber(obj, "confidence", "PredictionResponse", { min: 0.0, max: 1.0 });
  optionalNullableNumberRecord(obj, "probabilities", "PredictionResponse");
  requireFiniteNumber(obj, "inference_time_ms", "PredictionResponse", { min: 0.0 });
  requireIsoTimestamp(obj, "timestamp", "PredictionResponse");
  requireString(obj, "disclaimer", "PredictionResponse");
  return obj as unknown as PredictionResponse;
}

export function tryValidateErrorResponse(payload: unknown): ErrorResponse | null {
  if (!isPlainObject(payload)) {
    return null;
  }
  try {
    requireString(payload, "error_code", "ErrorResponse");
    requireString(payload, "message", "ErrorResponse");
    optionalNullableString(payload, "request_id", "ErrorResponse");
    optionalNullableString(payload, "detail", "ErrorResponse");
    return payload as unknown as ErrorResponse;
  } catch {
    return null;
  }
}
