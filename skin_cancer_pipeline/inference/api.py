"""Hardened Flask REST API backed by ModelRegistry and InferenceService."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Optional

from flask import Flask, jsonify, request

from skin_cancer_pipeline.exceptions import CheckpointError, ModelNotReadyError
from skin_cancer_pipeline.inference.predictor import (
    InferenceService,
    decode_image_bytes,
    validate_image_filename,
)
from skin_cancer_pipeline.inference.registry import ModelRegistry

from werkzeug.exceptions import BadRequest, HTTPException

def create_app(
    registry: Optional[ModelRegistry] = None,
    registry_path: str | Path = "models/registry.json",
    verify_sha256: bool = True,
    max_content_length: int = 16 * 1024 * 1024,
) -> Flask:
    """Construct a Flask inference service with health, readiness, and prediction endpoints."""
    reg = registry if registry is not None else ModelRegistry.load(registry_path)
    service = InferenceService(registry=reg, verify_sha256=verify_sha256)

    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = max_content_length
    app.extensions["inference_service"] = service

    @app.errorhandler(HTTPException)
    def handle_http_error(error):
        response = error.get_response()
        response.set_data(jsonify({"error": error.description}).get_data())
        response.content_type = "application/json"
        return response

    @app.get("/health")
    def health():
        return jsonify(
            {
                "status": "ok",
                "service": "skin-cancer-inference-api",
                "default_model_id": reg.default_model_id,
                "registered_models": len(reg.list_models()),
            }
        )

    @app.get("/ready")
    def ready():
        model_id = request.args.get("model_id") or reg.default_model_id
        try:
            readiness = service.check_readiness(model_id=model_id)
        except ModelNotReadyError as exc:
            return jsonify({"ready": False, "error": str(exc)}), 503
        code = 200 if readiness.get("ready") else 503
        return jsonify(readiness), code

    @app.get("/models")
    def list_models():
        verify = request.args.get("verify_sha256", "false").lower() == "true"
        entries = [reg.check_availability(spec.model_id, verify_hash=verify) for spec in reg.list_models()]
        return jsonify({"default_model_id": reg.default_model_id, "models": entries})

    @app.post("/predict")
    def predict():
        requested_model = request.args.get("model_id") or request.form.get("model_id")
        if requested_model is not None and not requested_model.strip():
            return jsonify({"error": "model_id must be a non-empty string or null"}), 400
        raw_bytes: Optional[bytes] = None

        if "image" in request.files:
            file = request.files["image"]
            if not file or not file.filename:
                return jsonify({"error": "No image file selected"}), 400
            try:
                validate_image_filename(file.filename)
            except ValueError as exc:
                return jsonify({"error": str(exc)}), 400
            raw_bytes = file.read()
        elif request.is_json:
            try:
                payload = request.get_json()
            except BadRequest:
                return jsonify({"error": "Malformed JSON request body"}), 400

            if not isinstance(payload, dict):
                return jsonify({"error": "JSON payload must be an object"}), 400

            model_id = payload.get("model_id")
            if model_id is not None and (not isinstance(model_id, str) or not model_id.strip()):
                return jsonify({"error": "model_id must be a non-empty string or null"}), 400
            requested_model = requested_model or model_id
            b64_data = payload.get("image_base64")
            if not b64_data or not isinstance(b64_data, str):
                return jsonify({"error": "JSON payload must contain non-empty 'image_base64'"}), 400
            if "," in b64_data and b64_data.startswith("data:"):
                b64_data = b64_data.split(",", 1)[1]
            try:
                raw_bytes = base64.b64decode(b64_data, validate=True)
            except Exception as exc:
                return jsonify({"error": f"Invalid base64 image payload: {exc}"}), 400
        else:
            return jsonify({"error": "Provide multipart 'image' file or JSON 'image_base64'"}), 400

        try:
            image = decode_image_bytes(raw_bytes)
        except Exception as exc:  # noqa: BLE001
            return jsonify({"error": f"Invalid image content: {exc}"}), 400

        try:
            result = service.predict_pil(image, model_id=requested_model)
            return jsonify(result.to_dict()), 200
        except (ModelNotReadyError, CheckpointError) as exc:
            return jsonify({"error": str(exc)}), 503
        except Exception as exc:  # noqa: BLE001
            return jsonify({"error": f"Inference failure: {exc}"}), 500

    return app
