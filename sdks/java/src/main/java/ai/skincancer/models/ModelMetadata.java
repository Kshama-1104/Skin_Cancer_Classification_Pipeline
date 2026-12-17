package ai.skincancer.models;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.util.List;

/**
 * Public metadata describing a verified, runnable skin lesion classification model.
 */
@JsonIgnoreProperties(ignoreUnknown = true)
public record ModelMetadata(
    @JsonProperty("model_id") String modelId,
    @JsonProperty("display_name") String displayName,
    @JsonProperty("architecture") String architecture,
    @JsonProperty("task") String task,
    @JsonProperty("num_classes") int numClasses,
    @JsonProperty("labels") List<String> labels,
    @JsonProperty("supported_image_formats") List<String> supportedImageFormats,
    @JsonProperty("input_dimensions") InputDimensions inputDimensions,
    @JsonProperty("preprocessing") PreprocessingDescription preprocessing,
    @JsonProperty("artifact_verification_status") String artifactVerificationStatus,
    @JsonProperty("availability_status") String availabilityStatus,
    @JsonProperty("is_default") boolean isDefault,
    @JsonProperty("provenance") ModelProvenance provenance,
    @JsonProperty("disclaimer") String disclaimer
) {
  public ModelMetadata {
    labels = labels == null ? null : List.copyOf(labels);
    supportedImageFormats =
        supportedImageFormats == null ? List.of() : List.copyOf(supportedImageFormats);
  }
}
