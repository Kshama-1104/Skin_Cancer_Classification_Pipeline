package ai.skincancer.models;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.util.List;

/**
 * Deterministic preprocessing configuration applied by a verified model.
 */
@JsonIgnoreProperties(ignoreUnknown = true)
public record PreprocessingDescription(
    @JsonProperty("mode") String mode,
    @JsonProperty("resize_size") int resizeSize,
    @JsonProperty("image_size") int imageSize,
    @JsonProperty("normalize_mode") String normalizeMode,
    @JsonProperty("mean") List<Double> mean,
    @JsonProperty("std") List<Double> std,
    @JsonProperty("description") String description
) {
  public PreprocessingDescription {
    mean = mean == null ? List.of() : List.copyOf(mean);
    std = std == null ? List.of() : List.copyOf(std);
  }
}
