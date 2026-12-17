package ai.skincancer.models;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;

/**
 * Standardized error envelope returned by the FastAPI platform on handled failures.
 */
@JsonIgnoreProperties(ignoreUnknown = true)
public record ErrorResponse(
    @JsonProperty("error_code") String errorCode,
    @JsonProperty("message") String message,
    @JsonProperty("request_id") String requestId,
    @JsonProperty("detail") String detail
) {
}
