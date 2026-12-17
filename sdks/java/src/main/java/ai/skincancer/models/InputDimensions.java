package ai.skincancer.models;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;

/**
 * Expected spatial and channel dimensions after server-side preprocessing.
 */
@JsonIgnoreProperties(ignoreUnknown = true)
public record InputDimensions(
    @JsonProperty("width") int width,
    @JsonProperty("height") int height,
    @JsonProperty("channels") int channels
) {
}
