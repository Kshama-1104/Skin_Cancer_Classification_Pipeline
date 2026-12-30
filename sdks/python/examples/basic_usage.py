"""Example script for the Skin Cancer Classification AI Python SDK (1.0.0, API 1.2.6).

Configure via environment variables before running (never hardcode real API keys):
    export SKIN_CANCER_API_BASE_URL="https://api.example.com"
    export SKIN_CANCER_API_KEY="<YOUR_API_KEY>"
    python examples/basic_usage.py path/to/lesion.png
"""

from __future__ import annotations

import os
from pathlib import Path
import sys

from skin_cancer_ai import (
    AuthenticationError,
    NotFoundError,
    RateLimitError,
    SkinCancerAIClient,
    SkinCancerAIError,
    ValidationError,
)


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("Usage: python examples/basic_usage.py <image_path> [model_id]")
        return 2

    image_path = Path(argv[1])
    requested_model_id = argv[2] if len(argv) > 2 else None

    if not os.environ.get("SKIN_CANCER_API_BASE_URL"):
        print("Set SKIN_CANCER_API_BASE_URL before running this example.")
        return 2

    with SkinCancerAIClient() as client:
        health = client.health()
        print(f"API Health: {health.status} ({health.environment}, v{health.version})")

        readiness = client.ready()
        print(f"API Ready: {readiness.ready} (db={readiness.database}, models={readiness.available_model_ids})")

        models = client.list_models()
        print(f"Verified Models ({models.count}): default={models.default_model_id}")

        target_model = requested_model_id or models.default_model_id
        if target_model:
            meta = client.get_model(target_model)
            print(f"Selected Model: {meta.model_id} arch={meta.architecture} labels={meta.labels}")

        if not os.environ.get("SKIN_CANCER_API_KEY"):
            print("SKIN_CANCER_API_KEY is not set; skipping authenticated predict() call.")
            return 0

        try:
            prediction = client.predict(image_path, model_id=requested_model_id)
        except AuthenticationError as exc:
            print(f"Authentication failed: {exc}")
            return 1
        except RateLimitError as exc:
            print(f"Rate limit exceeded (retry_after={exc.retry_after}s): {exc}")
            return 1
        except (ValidationError, NotFoundError) as exc:
            print(f"Request error: {exc}")
            return 1
        except SkinCancerAIError as exc:
            print(f"API failure: {exc}")
            return 1

        print(
            f"Prediction: label={prediction.predicted_label} "
            f"(index={prediction.predicted_index}, confidence={prediction.confidence:.4f}, "
            f"request_id={prediction.request_id})"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
