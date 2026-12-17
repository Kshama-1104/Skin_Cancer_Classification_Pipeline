package ai.skincancer.models;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.time.Instant;

/**
 * Liveness response returned by {@code GET /health}.
 */
@JsonIgnoreProperties(ignoreUnknown = true)
public record HealthResponse(
    @JsonProperty("status") String status,
    @JsonProperty("service") String service,
    @JsonProperty("version") String version,
    @JsonProperty("environment") String environment,
    @JsonProperty("timestamp") Instant timestamp
) {
}
