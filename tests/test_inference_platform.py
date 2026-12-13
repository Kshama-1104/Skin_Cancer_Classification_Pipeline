"""Unit and integration tests for ModelRegistry, SHA-256 verification, CLI, and Flask REST API."""

from __future__ import annotations

import base64
import importlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image
import torch

from flask import request

from skin_cancer_pipeline.cli.infer import main as infer_cli
from skin_cancer_pipeline.exceptions import (
    CheckpointError,
    ModelNotReadyError,
    SecurityVerificationError,
)
from skin_cancer_pipeline.experiment.models import build_model
from skin_cancer_pipeline.inference import (
    InferenceService,
    ModelRegistry,
    ModelSpec,
    PreprocessConfig,
    compute_file_sha256,
    create_app,
    load_verified_model,
    preprocess_pil_image,
)


REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_PNG = REPO_ROOT / "skin cancer checker" / "1.png"


class InferencePlatformTests(unittest.TestCase):
    def test_preprocessing_parity_with_torchvision(self) -> None:
        from torchvision import transforms

        img = Image.new("RGB", (180, 120), color=(140, 80, 110))
        cfg = PreprocessConfig(image_size=224, resize_size=256, mode="resize_crop", normalize_mode="imagenet")
        ours = preprocess_pil_image(img, cfg)
        tv = transforms.Compose(
            [
                transforms.Resize(256, interpolation=transforms.InterpolationMode.BILINEAR),
                transforms.CenterCrop(224),
                transforms.ToTensor(),
                transforms.Normalize(mean=(0.485, 0.456, 0.406), std=(0.229, 0.224, 0.225)),
            ]
        )(img).unsqueeze(0)
        max_diff = float((ours - tv).abs().max().item())
        self.assertLess(max_diff, 1e-5)

    def test_real_repository_checkpoint_load_and_predict(self) -> None:
        reg = ModelRegistry.load(REPO_ROOT / "models" / "registry.json", repo_root=REPO_ROOT)
        service = InferenceService(reg, verify_sha256=True)

        readiness = service.check_readiness("mobilenet_v3_large_vit8788")
        self.assertTrue(readiness["ready"])
        self.assertTrue(readiness["sha256_verified"])

        res = service.predict_path(SAMPLE_PNG, model_id="mobilenet_v3_large_vit8788")
        self.assertEqual(res.architecture, "mobilenet_v3_large_256")
        self.assertIn(res.predicted_label, ("benign", "malignant"))
        self.assertAlmostEqual(sum(res.probabilities.values()), 1.0, places=4)
        self.assertGreater(res.latency_ms, 0.0)

    def test_security_and_unavailable_model_fail_closed(self) -> None:
        reg = ModelRegistry.load(REPO_ROOT / "models" / "registry.json", repo_root=REPO_ROOT)
        service = InferenceService(reg, verify_sha256=True)

        # Scripted binary not placed under models/scripted_mobilenet_v3.pt must report unavailable
        with self.assertRaises(ModelNotReadyError):
            service.load_model("scripted_mobilenet_v3_v1")

        # Keras checkpoint fails closed cleanly when TensorFlow is absent
        with self.assertRaises(ModelNotReadyError):
            service.load_model("keras_mobilenetv3_sgd")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            model = build_model("custom_cnn", num_classes=2, pretrained=False)
            ckpt = tmp_path / "custom.pt"
            torch.save(model.state_dict(), ckpt)
            good_sha = compute_file_sha256(ckpt)

            # Wrong SHA-256 rejected explicitly
            bad_spec = ModelSpec(
                model_id="bad_sha",
                display_name="Bad SHA",
                version="0.0.1",
                architecture="custom_cnn",
                backend="pytorch_state_dict",
                num_classes=2,
                labels=["benign", "malignant"],
                checkpoint_path=str(ckpt),
                expected_sha256="0" * 64,
                preprocess=PreprocessConfig(image_size=64, resize_size=74),
            )
            with self.assertRaises(SecurityVerificationError):
                load_verified_model(bad_spec, repo_root=tmp_path, verify_sha256=True)

            # Architecture mismatch rejected explicitly
            mismatch_spec = ModelSpec(
                model_id="wrong_arch",
                display_name="Wrong Arch",
                version="0.0.1",
                architecture="resnet18_cbam",
                backend="pytorch_state_dict",
                num_classes=2,
                labels=["benign", "malignant"],
                checkpoint_path=str(ckpt),
                expected_sha256=good_sha,
            )
            with self.assertRaises(CheckpointError):
                load_verified_model(mismatch_spec, repo_root=tmp_path, verify_sha256=True)

            # TorchScript archive loads and enforces SHA-256
            traced_path = tmp_path / "custom_ts.pt"
            traced = torch.jit.trace(model.eval(), torch.randn(1, 3, 64, 64))
            traced.save(str(traced_path))
            ts_sha = compute_file_sha256(traced_path)
            ts_spec = ModelSpec(
                model_id="ts_ok",
                display_name="TS OK",
                version="1.0.0",
                architecture="custom_cnn",
                backend="torchscript",
                num_classes=2,
                labels=["benign", "malignant"],
                checkpoint_path=str(traced_path),
                expected_sha256=ts_sha,
                preprocess=PreprocessConfig(image_size=64, resize_size=74),
            )
            bundle = load_verified_model(ts_spec, repo_root=tmp_path, verify_sha256=True)
            self.assertEqual(bundle.verified_sha256, ts_sha)

    def test_flask_api_endpoints_and_cli(self) -> None:
        reg = ModelRegistry.load(REPO_ROOT / "models" / "registry.json", repo_root=REPO_ROOT)
        app = create_app(registry=reg, verify_sha256=True)
        client = app.test_client()

        health = client.get("/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.get_json()["default_model_id"], "mobilenet_v3_large_vit8788")

        ready_ok = client.get("/ready")
        self.assertEqual(ready_ok.status_code, 200)
        self.assertTrue(ready_ok.get_json()["ready"])

        ready_keras = client.get("/ready?model_id=keras_mobilenetv3_sgd")
        self.assertEqual(ready_keras.status_code, 503)
        self.assertFalse(ready_keras.get_json()["ready"])

        models_resp = client.get("/models?verify_sha256=true")
        self.assertEqual(models_resp.status_code, 200)
        self.assertEqual(len(models_resp.get_json()["models"]), 3)

        # Multipart /predict
        with open(SAMPLE_PNG, "rb") as f:
            resp_mp = client.post(
                "/predict",
                data={"image": (f, "1.png")},
                content_type="multipart/form-data",
            )
        self.assertEqual(resp_mp.status_code, 200)
        mp_json = resp_mp.get_json()

        # JSON base64 /predict must return identical class & confidence
        b64_img = base64.b64encode(SAMPLE_PNG.read_bytes()).decode("ascii")
        null_model = client.post("/predict", json={"image_base64": b64_img, "model_id": None})
        self.assertEqual(null_model.status_code, 200)
        resp_json = client.post("/predict", json={"image_base64": b64_img})
        self.assertEqual(resp_json.status_code, 200)
        self.assertEqual(resp_json.get_json()["predicted_index"], mp_json["predicted_index"])
        self.assertAlmostEqual(resp_json.get_json()["confidence"], mp_json["confidence"], places=5)

        precedence_model = client.post(
            "/predict?model_id=mobilenet_v3_large_vit8788",
            json={
                "model_id": "keras_mobilenetv3_sgd",
                "image_base64": b64_img,
            },
        )
        self.assertEqual(precedence_model.status_code, 200)

        # Reject invalid uploads and fail closed on unavailable model_id
        bad_ext = client.post(
            "/predict",
            data={"image": (open(SAMPLE_PNG, "rb"), "not_image.txt")},
            content_type="multipart/form-data",
        )
        self.assertEqual(bad_ext.status_code, 400)

        unavailable_pred = client.post(
            "/predict",
            json={"model_id": "keras_mobilenetv3_sgd", "image_base64": b64_img},
        )
        self.assertEqual(unavailable_pred.status_code, 503)

        # CLI checks
        self.assertEqual(
            infer_cli(["--registry", str(REPO_ROOT / "models" / "registry.json"), "list-models", "--verify-sha256"]),
            0,
        )
        self.assertEqual(
            infer_cli(["--registry", str(REPO_ROOT / "models" / "registry.json"), "predict", "--image", str(SAMPLE_PNG)]),
            0,
        )


    def test_flask_api_returns_json_for_client_errors(self) -> None:
        reg = ModelRegistry.load(
            REPO_ROOT / "models" / "registry.json",
            repo_root=REPO_ROOT,
        )
        app = create_app(registry=reg, max_content_length=128)
        client = app.test_client()

        @app.get("/requires-json")
        def requires_json():
            request.get_json()
            return "ok"

        response = client.get(
            "/requires-json",
            data="plain text",
            content_type="text/plain",
        )

        self.assertEqual(response.status_code, 415)
        self.assertEqual(response.content_type, "application/json")
        self.assertIn("Content-Type", response.get_json()["error"])

        # Malformed JSON
        malformed = client.post(
            "/predict",
            data="{invalid-json",
            content_type="application/json",
        )
        self.assertEqual(malformed.status_code, 400)
        self.assertEqual(malformed.content_type, "application/json")
        self.assertIn("Malformed JSON", malformed.get_json()["error"])

        # JSON values must be objects
        for payload in ([], 123):
            response = client.post("/predict", json=payload)
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.content_type, "application/json")
        null_response = client.post(
            "/predict",
            data="null",
            content_type="application/json",
        )
        self.assertEqual(null_response.status_code, 400)
        self.assertEqual(
            null_response.get_json()["error"],
            "JSON payload must be an object"
        )

        empty_json = client.post(
            "/predict",
            data="",
            content_type="application/json",
        )
        self.assertEqual(empty_json.status_code, 400)
        self.assertEqual(empty_json.content_type, "application/json")
        self.assertIn("Malformed JSON", empty_json.get_json()["error"])

        # Unknown route
        not_found = client.get("/unknown")
        self.assertEqual(not_found.status_code, 404)
        self.assertEqual(not_found.content_type, "application/json")

        for invalid_model_id in ("", "   ", 123, [], {}):
            with self.subTest(model_id=invalid_model_id):
                response = client.post(
                    "/predict",
                    json={"model_id": invalid_model_id},
                )
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.content_type, "application/json")
                self.assertIn("model_id", response.get_json()["error"])

        # Unsupported method
        method_not_allowed = client.put("/health")
        self.assertEqual(method_not_allowed.status_code, 405)
        self.assertEqual(method_not_allowed.content_type, "application/json")
        self.assertIn("GET", method_not_allowed.headers["Allow"])

        # Request exceeding MAX_CONTENT_LENGTH
        too_large = client.post(
            "/predict",
            data={"image": (bytes(256), "large.png")},
            content_type="multipart/form-data",
        )
        self.assertEqual(too_large.status_code, 413)
        self.assertEqual(too_large.content_type, "application/json")


    def test_legacy_server_enforces_sha256_on_torchscript(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            model = build_model("custom_cnn", num_classes=2, pretrained=False).eval()
            ts_path = tmp_path / "ts.pt"
            torch.jit.trace(model, torch.randn(1, 3, 224, 224)).save(str(ts_path))

            deploy_dir = str(REPO_ROOT / "skin cancer deploy web page")
            if deploy_dir not in sys.path:
                sys.path.insert(0, deploy_dir)

            old_path = os.environ.get("MODEL_PATH")
            old_sha = os.environ.get("MODEL_SHA256")
            try:
                os.environ["MODEL_PATH"] = str(ts_path)
                os.environ["MODEL_SHA256"] = compute_file_sha256(ts_path)
                if "server" in sys.modules:
                    importlib.reload(sys.modules["server"])
                else:
                    import server  # noqa: F401
                # Tampered digest must raise ValueError
                os.environ["MODEL_SHA256"] = "f" * 64
                with self.assertRaises(ValueError):
                    sys.modules["server"].load_model(str(ts_path))
            finally:
                if old_path is None:
                    os.environ.pop("MODEL_PATH", None)
                else:
                    os.environ["MODEL_PATH"] = old_path
                if old_sha is None:
                    os.environ.pop("MODEL_SHA256", None)
                else:
                    os.environ["MODEL_SHA256"] = old_sha


if __name__ == "__main__":
    unittest.main()
