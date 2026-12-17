package ai.skincancer.models;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.time.Instant;
import java.util.Map;

/**
 * Structured inference result returned by {@code POST /api/v1/predict}.
 */
@JsonIgnoreProperties(ignoreUnknown = true)
public record PredictionResponse(
    @JsonProperty("request_id") String requestId,
    @JsonProperty("model_id") String modelId,
    @JsonProperty("architecture") String architecture,
    @JsonProperty("predicted_index") int predictedIndex,
    @JsonProperty("predicted_label") String predictedLabel,
    @JsonProperty("label_mapping_verified") boolean labelMappingVerified,
    @JsonProperty("confidence") double confidence,
    @JsonProperty("probabilities") Map<String, Double> probabilities,
    @JsonProperty("inference_time_ms") double inferenceTimeMs,
    @JsonProperty("timestamp") Instant timestamp,
    @JsonProperty("disclaimer") String disclaimer
) {
  public PredictionResponse {
    probabilities = probabilities == null ? null : Map.copyOf(probabilities);
  }
}
