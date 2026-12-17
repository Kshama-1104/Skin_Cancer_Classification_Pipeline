package ai.skincancer.models;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;

/**
 * Artifact checksum and provenance metadata for a verified model.
 */
@JsonIgnoreProperties(ignoreUnknown = true)
public record ModelProvenance(
    @JsonProperty("source_reference") String sourceReference,
    @JsonProperty("backend") String backend,
    @JsonProperty("version") String version,
    @JsonProperty("sha256_checksum") String sha256Checksum,
    @JsonProperty("sha256_verified") boolean sha256Verified,
    @JsonProperty("label_mapping_verified") boolean labelMappingVerified,
    @JsonProperty("notes") String notes
) {
}
