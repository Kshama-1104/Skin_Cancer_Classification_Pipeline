/**
 * Minimal runnable example for the Skin Cancer Classification AI TypeScript SDK.
 *
 * Configure via environment variables before running (never hardcode real keys):
 *   export SKIN_CANCER_API_BASE_URL="https://api.example.com"
 *   export SKIN_CANCER_API_KEY="<YOUR_API_KEY>"   # Optional for public endpoints; required for predict()
 *
 * Usage (from sdks/typescript with tsx or compiled ESM build):
 *   node --import tsx examples/basicUsage.ts <image_path> [model_id]
 */

import {
  AuthenticationError,
  ENV_API_KEY,
  ENV_BASE_URL,
  NotFoundError,
  RateLimitError,
  SkinCancerAIClient,
  SkinCancerAIError,
  ValidationError,
} from "../src/index.js";
import { imageFromFile } from "../src/node.js";

async function main(): Promise<number> {
  const imagePath = process.argv[2];
  const requestedModelId = process.argv[3];

  if (!imagePath) {
    console.error("Usage: node --import tsx examples/basicUsage.ts <image_path> [model_id]");
    return 2;
  }

  if (!process.env[ENV_BASE_URL]?.trim()) {
    console.error(`Set ${ENV_BASE_URL} before running this example.`);
    return 2;
  }

  const client = new SkinCancerAIClient();

  // 1. Public health, readiness & model discovery (requires no API key)
  const health = await client.health();
  console.log(`API Health: ${health.status} (${health.environment}, v${health.version})`);

  const readiness = await client.ready();
  console.log(
    `API Ready: ${readiness.ready} (db=${readiness.database}, models=${readiness.available_model_ids.join(",")})`,
  );

  const catalog = await client.listModels();
  console.log(`Verified Models (${catalog.count}): default=${catalog.default_model_id ?? "none"}`);

  const targetModel = requestedModelId ?? catalog.default_model_id;
  if (targetModel) {
    const model = await client.getModel(targetModel);
    console.log(`Selected Model: ${model.model_id} arch=${model.architecture}`);
  }

  // 2. Authenticated prediction (gracefully skipped when SKIN_CANCER_API_KEY is absent)
  if (!process.env[ENV_API_KEY]?.trim()) {
    console.log(`${ENV_API_KEY} is not set; skipping authenticated predict() call.`);
    return 0;
  }

  try {
    const image = await imageFromFile(imagePath);
    const prediction = await client.predict(
      image,
      requestedModelId ? { modelId: requestedModelId } : undefined,
    );
    console.log({
      request_id: prediction.request_id,
      model_id: prediction.model_id,
      predicted_label: prediction.predicted_label,
      confidence: prediction.confidence,
      inference_time_ms: prediction.inference_time_ms,
    });
    return 0;
  } catch (err) {
    if (err instanceof AuthenticationError) {
      console.error("Authentication/scope error:", err.errorCode, err.message);
    } else if (err instanceof RateLimitError) {
      console.error(`Rate limited; retry after ${err.retryAfter}s:`, err.message);
    } else if (err instanceof ValidationError || err instanceof NotFoundError) {
      console.error("Request/input validation error:", err.errorCode ?? "validation", err.message);
    } else if (err instanceof SkinCancerAIError) {
      console.error("API error:", err.statusCode, err.message);
    } else {
      throw err;
    }
    return 1;
  }
}

main()
  .then((code) => {
    process.exitCode = code;
  })
  .catch((err) => {
    console.error("Unexpected failure:", err instanceof Error ? err.message : String(err));
    process.exitCode = 1;
  });
