package ai.skincancer.models;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.util.List;

/**
 * Response returned by {@code GET /api/v1/models}.
 */
@JsonIgnoreProperties(ignoreUnknown = true)
public record ModelListResponse(
    @JsonProperty("default_model_id") String defaultModelId,
    @JsonProperty("count") int count,
    @JsonProperty("models") List<ModelMetadata> models
) {
  public ModelListResponse {
    models = models == null ? List.of() : List.copyOf(models);
  }
}
