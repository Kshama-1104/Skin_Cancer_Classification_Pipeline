import ai.skincancer.client.ClientConfig;
import ai.skincancer.client.SkinCancerAIClient;
import ai.skincancer.exceptions.AuthenticationException;
import ai.skincancer.exceptions.NotFoundException;
import ai.skincancer.exceptions.RateLimitException;
import ai.skincancer.exceptions.SkinCancerAIException;
import ai.skincancer.exceptions.ValidationException;
import ai.skincancer.models.HealthResponse;
import ai.skincancer.models.ModelListResponse;
import ai.skincancer.models.ModelMetadata;
import ai.skincancer.models.PredictionResponse;
import ai.skincancer.models.ReadinessResponse;
import java.nio.file.Path;

/**
 * Minimal runnable example for the Skin Cancer Classification AI Java SDK.
 *
 * <p>Configure environment variables before running (never hardcode real API keys):
 * <pre>{@code
 * export SKIN_CANCER_API_BASE_URL="https://api.example.com"
 * export SKIN_CANCER_API_KEY="<YOUR_API_KEY>"   # Optional for public calls; required for predict()
 * java -cp "target/skin-cancer-ai-0.1.0.jar:<jackson-jars>" examples/BasicUsage.java <image_path> [model_id]
 * }</pre>
 */
public final class BasicUsage {
  private BasicUsage() {}

  public static void main(String[] args) {
    System.exit(run(args));
  }

  static int run(String[] args) {
    if (args.length < 1 || args[0] == null || args[0].isBlank()) {
      System.err.println("Usage: BasicUsage <image_path> [model_id]");
      return 2;
    }

    String baseUrl = System.getenv(ClientConfig.ENV_BASE_URL);
    if (baseUrl == null || baseUrl.isBlank()) {
      System.err.println("Set " + ClientConfig.ENV_BASE_URL + " before running this example.");
      return 2;
    }

    Path imagePath = Path.of(args[0]);
    String requestedModelId = args.length > 1 && args[1] != null && !args[1].isBlank() ? args[1] : null;

    try (SkinCancerAIClient client = SkinCancerAIClient.builder().build()) {
      // 1. Public health, readiness & model discovery (requires no API key)
      HealthResponse health = client.health();
      System.out.println("API Health: " + health.status() + " (" + health.environment() + ", v" + health.version() + ")");

      ReadinessResponse readiness = client.ready();
      System.out.println(
          "API Ready: " + readiness.ready() + " (db=" + readiness.database() + ", models=" + readiness.availableModelIds() + ")");

      ModelListResponse catalog = client.listModels();
      System.out.println("Verified Models (" + catalog.count() + "): default=" + catalog.defaultModelId());

      String targetModelId = requestedModelId != null ? requestedModelId : catalog.defaultModelId();
      if (targetModelId != null) {
        ModelMetadata model = client.getModel(targetModelId);
        System.out.println("Selected Model: " + model.modelId() + " arch=" + model.architecture());
      }

      // 2. Authenticated prediction (skipped gracefully if SKIN_CANCER_API_KEY is unset)
      String apiKey = System.getenv(ClientConfig.ENV_API_KEY);
      if (apiKey == null || apiKey.isBlank()) {
        System.out.println(ClientConfig.ENV_API_KEY + " is not set; skipping authenticated predict() call.");
        return 0;
      }

      PredictionResponse prediction =
          requestedModelId != null
              ? client.predict(imagePath, requestedModelId)
              : client.predict(imagePath);
      System.out.printf(
          "Prediction: request_id=%s model=%s label=%s confidence=%.4f time_ms=%.2f%n",
          prediction.requestId(),
          prediction.modelId(),
          prediction.predictedLabel(),
          prediction.confidence(),
          prediction.inferenceTimeMs());
      return 0;
    } catch (AuthenticationException ex) {
      System.err.println("Authentication failure: " + ex.getErrorCode() + " - " + ex.getMessage());
      return 1;
    } catch (RateLimitException ex) {
      System.err.println("Rate limited (retryAfter=" + ex.getRetryAfterSeconds() + "s): " + ex.getMessage());
      return 1;
    } catch (ValidationException | NotFoundException ex) {
      System.err.println("Request/input validation error: " + ex.getErrorCode() + " - " + ex.getMessage());
      return 1;
    } catch (SkinCancerAIException ex) {
      System.err.println("API error (" + ex.getStatusCode() + "): " + ex.getMessage());
      return 1;
    }
  }
}
