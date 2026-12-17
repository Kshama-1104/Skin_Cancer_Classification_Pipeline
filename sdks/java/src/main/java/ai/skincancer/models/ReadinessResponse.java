package ai.skincancer.models;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.time.Instant;
import java.util.List;

/**
 * Readiness response returned by {@code GET /ready} on both HTTP 200 and structured HTTP 503.
 */
@JsonIgnoreProperties(ignoreUnknown = true)
public record ReadinessResponse(
    @JsonProperty("ready") boolean ready,
    @JsonProperty("status") String status,
    @JsonProperty("database") String database,
    @JsonProperty("verified_models_count") int verifiedModelsCount,
    @JsonProperty("available_model_ids") List<String> availableModelIds,
    @JsonProperty("device") String device,
    @JsonProperty("timestamp") Instant timestamp,
    @JsonProperty("detail") String detail
) {
  public ReadinessResponse {
    availableModelIds = availableModelIds == null ? List.of() : List.copyOf(availableModelIds);
  }
}
