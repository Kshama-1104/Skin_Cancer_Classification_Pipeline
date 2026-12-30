package ai.skincancer.internal;

import ai.skincancer.models.ErrorResponse;
import ai.skincancer.models.HealthResponse;
import ai.skincancer.models.InputDimensions;
import ai.skincancer.models.ModelListResponse;
import ai.skincancer.models.ModelMetadata;
import ai.skincancer.models.ModelProvenance;
import ai.skincancer.models.PredictionResponse;
import ai.skincancer.models.PreprocessingDescription;
import ai.skincancer.models.ReadinessResponse;
import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.datatype.jsr310.JavaTimeModule;
import java.io.IOException;
import java.time.OffsetDateTime;
import java.time.format.DateTimeParseException;
import java.util.Iterator;
import java.util.Map;

/**
 * Shared thread-safe Jackson {@link ObjectMapper} and strict runtime contract validator.
 */
public final class JsonCodec {
  private static final ObjectMapper MAPPER =
      new ObjectMapper()
          .registerModule(new JavaTimeModule())
          .configure(DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES, false)
          .configure(DeserializationFeature.FAIL_ON_NULL_FOR_PRIMITIVES, true);

  private JsonCodec() {}

  public static ObjectMapper mapper() {
    return MAPPER;
  }

  public static JsonNode tryParseObject(String rawJson) {
    if (rawJson == null || rawJson.isBlank()) {
      return null;
    }
    try {
      JsonNode node = MAPPER.readTree(rawJson);
      return node != null && node.isObject() ? node : null;
    } catch (IOException ignored) {
      return null;
    }
  }

  /**
   * Parse, validate against required schema fields and bounds, and deserialize JSON payload.
   * Unknown extra properties are ignored for forward compatibility.
   */
  public static <T> T decodeValidated(String rawJson, Class<T> targetClass)
      throws IOException, SchemaValidationException {
    JsonNode root = MAPPER.readTree(rawJson);
    if (root == null || !root.isObject()) {
      throw new SchemaValidationException(targetClass.getSimpleName(), "expected a JSON object.");
    }
    validateRoot(root, targetClass);
    return MAPPER.treeToValue(root, targetClass);
  }

  /**
   * Safely parse an {@link ErrorResponse} envelope if both required fields are present and well-typed.
   */
  public static ErrorResponse tryParseValidatedErrorResponse(JsonNode node) {
    if (node == null || !node.isObject()) {
      return null;
    }
    try {
      validateErrorResponse(node, "ErrorResponse");
      return MAPPER.treeToValue(node, ErrorResponse.class);
    } catch (IOException | SchemaValidationException | IllegalArgumentException ignored) {
      return null;
    }
  }

  private static void validateRoot(JsonNode root, Class<?> targetClass)
      throws SchemaValidationException {
    if (targetClass == HealthResponse.class) {
      validateHealthResponse(root, "HealthResponse");
    } else if (targetClass == ReadinessResponse.class) {
      validateReadinessResponse(root, "ReadinessResponse");
    } else if (targetClass == ModelListResponse.class) {
      validateModelListResponse(root, "ModelListResponse");
    } else if (targetClass == ModelMetadata.class) {
      validateModelMetadata(root, "ModelMetadata");
    } else if (targetClass == PredictionResponse.class) {
      validatePredictionResponse(root, "PredictionResponse");
    } else if (targetClass == ErrorResponse.class) {
      validateErrorResponse(root, "ErrorResponse");
    }
  }

  private static void validateHealthResponse(JsonNode obj, String path)
      throws SchemaValidationException {
    requireObject(obj, path);
    requireString(obj, "status", path);
    requireString(obj, "service", path);
    requireString(obj, "version", path);
    requireString(obj, "environment", path);
    requireIsoTimestamp(obj, "timestamp", path);
  }

  private static void validateReadinessResponse(JsonNode obj, String path)
      throws SchemaValidationException {
    requireObject(obj, path);
    requireBoolean(obj, "ready", path);
    requireString(obj, "status", path);
    requireString(obj, "database", path);
    requireInt(obj, "verified_models_count", path, 0);
    requireStringArray(obj, "available_model_ids", path);
    requireString(obj, "device", path);
    requireIsoTimestamp(obj, "timestamp", path);
    optionalNullableString(obj, "detail", path);
  }

  private static void validateInputDimensions(JsonNode obj, String path)
      throws SchemaValidationException {
    requireObject(obj, path);
    requireInt(obj, "width", path, 1);
    requireInt(obj, "height", path, 1);
    requireInt(obj, "channels", path, 1);
  }

  private static void validatePreprocessingDescription(JsonNode obj, String path)
      throws SchemaValidationException {
    requireObject(obj, path);
    requireString(obj, "mode", path);
    requireInt(obj, "resize_size", path, 1);
    requireInt(obj, "image_size", path, 1);
    requireString(obj, "normalize_mode", path);
    requireNumberArray(obj, "mean", path);
    requireNumberArray(obj, "std", path);
    requireString(obj, "description", path);
  }

  private static void validateModelProvenance(JsonNode obj, String path)
      throws SchemaValidationException {
    requireObject(obj, path);
    requireString(obj, "source_reference", path);
    requireString(obj, "backend", path);
    requireString(obj, "version", path);
    optionalNullableString(obj, "sha256_checksum", path);
    requireBoolean(obj, "sha256_verified", path);
    requireBoolean(obj, "label_mapping_verified", path);
    optionalNullableString(obj, "notes", path);
  }

  private static void validateModelMetadata(JsonNode obj, String path)
      throws SchemaValidationException {
    requireObject(obj, path);
    requireString(obj, "model_id", path);
    requireString(obj, "display_name", path);
    requireString(obj, "architecture", path);
    requireString(obj, "task", path);
    requireInt(obj, "num_classes", path, 1);
    optionalNullableStringArray(obj, "labels", path);
    requireStringArray(obj, "supported_image_formats", path);
    validateInputDimensions(requireFieldNode(obj, "input_dimensions", path), path + ".input_dimensions");
    validatePreprocessingDescription(
        requireFieldNode(obj, "preprocessing", path), path + ".preprocessing");
    requireString(obj, "artifact_verification_status", path);
    requireString(obj, "availability_status", path);
    requireBoolean(obj, "is_default", path);
    validateModelProvenance(requireFieldNode(obj, "provenance", path), path + ".provenance");
    requireString(obj, "disclaimer", path);
  }

  private static void validateModelListResponse(JsonNode obj, String path)
      throws SchemaValidationException {
    requireObject(obj, path);
    optionalNullableString(obj, "default_model_id", path);
    requireInt(obj, "count", path, 0);
    JsonNode modelsNode = requireFieldNode(obj, "models", path);
    if (!modelsNode.isArray()) {
      throw new SchemaValidationException(path + ".models", "expected an array.");
    }
    for (int i = 0; i < modelsNode.size(); i++) {
      validateModelMetadata(modelsNode.get(i), path + ".models[" + i + "]");
    }
  }

  private static void validatePredictionResponse(JsonNode obj, String path)
      throws SchemaValidationException {
    requireObject(obj, path);
    requireString(obj, "request_id", path);
    requireString(obj, "model_id", path);
    requireString(obj, "architecture", path);
    requireInt(obj, "predicted_index", path, 0);
    optionalNullableString(obj, "predicted_label", path);
    requireBoolean(obj, "label_mapping_verified", path);
    requireFiniteDouble(obj, "confidence", path, 0.0, 1.0);
    optionalNullableNumberMap(obj, "probabilities", path);
    requireFiniteDouble(obj, "inference_time_ms", path, 0.0, Double.MAX_VALUE);
    requireIsoTimestamp(obj, "timestamp", path);
    requireString(obj, "disclaimer", path);
  }

  private static void validateErrorResponse(JsonNode obj, String path)
      throws SchemaValidationException {
    requireObject(obj, path);
    requireString(obj, "error_code", path);
    requireString(obj, "message", path);
    optionalNullableString(obj, "request_id", path);
    optionalNullableString(obj, "detail", path);
  }

  private static JsonNode requireFieldNode(JsonNode obj, String key, String parentPath)
      throws SchemaValidationException {
    String fieldPath = parentPath + "." + key;
    if (!obj.has(key)) {
      throw new SchemaValidationException(fieldPath, "missing required field.");
    }
    JsonNode val = obj.get(key);
    if (val == null || val.isNull()) {
      throw new SchemaValidationException(fieldPath, "required field must not be null.");
    }
    return val;
  }

  private static void requireObject(JsonNode node, String path) throws SchemaValidationException {
    if (node == null || !node.isObject()) {
      throw new SchemaValidationException(path, "expected a JSON object.");
    }
  }

  private static void requireString(JsonNode obj, String key, String parentPath)
      throws SchemaValidationException {
    JsonNode val = requireFieldNode(obj, key, parentPath);
    if (!val.isTextual()) {
      throw new SchemaValidationException(parentPath + "." + key, "expected a string.");
    }
  }

  private static void optionalNullableString(JsonNode obj, String key, String parentPath)
      throws SchemaValidationException {
    if (!obj.has(key)) {
      return;
    }
    JsonNode val = obj.get(key);
    if (val != null && !val.isNull() && !val.isTextual()) {
      throw new SchemaValidationException(parentPath + "." + key, "expected string or null.");
    }
  }

  private static void requireBoolean(JsonNode obj, String key, String parentPath)
      throws SchemaValidationException {
    JsonNode val = requireFieldNode(obj, key, parentPath);
    if (!val.isBoolean()) {
      throw new SchemaValidationException(parentPath + "." + key, "expected a boolean.");
    }
  }

  private static void requireInt(JsonNode obj, String key, String parentPath, int minInclusive)
      throws SchemaValidationException {
    JsonNode val = requireFieldNode(obj, key, parentPath);
    if (!val.isIntegralNumber() || !val.canConvertToInt()) {
      throw new SchemaValidationException(parentPath + "." + key, "expected an integer.");
    }
    if (val.asInt() < minInclusive) {
      throw new SchemaValidationException(
          parentPath + "." + key, "expected integer >= " + minInclusive + ".");
    }
  }

  private static void requireFiniteDouble(
      JsonNode obj, String key, String parentPath, double minInclusive, double maxInclusive
  ) throws SchemaValidationException {
    JsonNode val = requireFieldNode(obj, key, parentPath);
    if (!val.isNumber()) {
      throw new SchemaValidationException(parentPath + "." + key, "expected a number.");
    }
    double num = val.asDouble();
    if (!Double.isFinite(num) || num < minInclusive || num > maxInclusive) {
      throw new SchemaValidationException(
          parentPath + "." + key,
          "expected finite number in range [" + minInclusive + ", " + maxInclusive + "].");
    }
  }

  private static void requireIsoTimestamp(JsonNode obj, String key, String parentPath)
      throws SchemaValidationException {
    JsonNode val = requireFieldNode(obj, key, parentPath);
    if (!val.isTextual()) {
      throw new SchemaValidationException(parentPath + "." + key, "expected ISO-8601 timestamp string.");
    }
    try {
      OffsetDateTime.parse(val.asText()).toInstant();
    } catch (DateTimeParseException exc) {
      throw new SchemaValidationException(
          parentPath + "." + key, "invalid ISO-8601 timestamp.");
    }
  }

  private static void requireStringArray(JsonNode obj, String key, String parentPath)
      throws SchemaValidationException {
    JsonNode val = requireFieldNode(obj, key, parentPath);
    if (!val.isArray()) {
      throw new SchemaValidationException(parentPath + "." + key, "expected an array of strings.");
    }
    for (int i = 0; i < val.size(); i++) {
      if (!val.get(i).isTextual()) {
        throw new SchemaValidationException(
            parentPath + "." + key + "[" + i + "]", "expected a string.");
      }
    }
  }

  private static void optionalNullableStringArray(JsonNode obj, String key, String parentPath)
      throws SchemaValidationException {
    if (!obj.has(key)) {
      return;
    }
    JsonNode val = obj.get(key);
    if (val == null || val.isNull()) {
      return;
    }
    if (!val.isArray()) {
      throw new SchemaValidationException(
          parentPath + "." + key, "expected array of strings or null.");
    }
    for (int i = 0; i < val.size(); i++) {
      if (!val.get(i).isTextual()) {
        throw new SchemaValidationException(
            parentPath + "." + key + "[" + i + "]", "expected a string.");
      }
    }
  }

  private static void requireNumberArray(JsonNode obj, String key, String parentPath)
      throws SchemaValidationException {
    JsonNode val = requireFieldNode(obj, key, parentPath);
    if (!val.isArray()) {
      throw new SchemaValidationException(parentPath + "." + key, "expected an array of numbers.");
    }
    for (int i = 0; i < val.size(); i++) {
      JsonNode item = val.get(i);
      if (!item.isNumber() || !Double.isFinite(item.asDouble())) {
        throw new SchemaValidationException(
            parentPath + "." + key + "[" + i + "]", "expected a finite number.");
      }
    }
  }

  private static void optionalNullableNumberMap(JsonNode obj, String key, String parentPath)
      throws SchemaValidationException {
    if (!obj.has(key)) {
      return;
    }
    JsonNode val = obj.get(key);
    if (val == null || val.isNull()) {
      return;
    }
    if (!val.isObject()) {
      throw new SchemaValidationException(
          parentPath + "." + key, "expected object map of numbers or null.");
    }
    Iterator<Map.Entry<String, JsonNode>> fields = val.fields();
    while (fields.hasNext()) {
      Map.Entry<String, JsonNode> entry = fields.next();
      JsonNode entryVal = entry.getValue();
      if (!entryVal.isNumber() || !Double.isFinite(entryVal.asDouble())) {
        throw new SchemaValidationException(
            parentPath + "." + key + "." + entry.getKey(), "expected a finite number.");
      }
    }
  }

  /**
   * Internal schema validation failure translated to {@link ai.skincancer.exceptions.ServerException}.
   */
  public static final class SchemaValidationException extends Exception {
    private static final long serialVersionUID = 1L;

    public SchemaValidationException(String fieldPath, String detail) {
      super("Invalid API response field '" + fieldPath + "': " + detail);
    }
  }
}
