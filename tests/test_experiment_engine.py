"""Unit and integration tests for the unified experimentation engine."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
import torch

from skin_cancer_pipeline.cli.experiment import build_parser, main as experiment_cli
from skin_cancer_pipeline.exceptions import (
    ConfigurationError,
    DatasetValidationError,
    SecurityVerificationError,
)
from skin_cancer_pipeline.experiment import (
    EarlyStoppingConfig,
    ExperimentConfig,
    FocalLoss,
    compare_experiment_runs,
    evaluate_model,
    prepare_dataloaders,
    run_experiment,
    stratified_split_directory,
)
from skin_cancer_pipeline.experiment.models import build_model, build_param_groups
from skin_cancer_pipeline.inference.preprocess import PreprocessConfig


def _write_synthetic_dataset(root: Path, per_class: dict[str, int], size: int = 64) -> None:
    rng = np.random.default_rng(123)
    for idx, (cls_name, count) in enumerate(per_class.items()):
        cls_dir = root / cls_name
        cls_dir.mkdir(parents=True, exist_ok=True)
        for i in range(count):
            base = np.full((size, size, 3), fill_value=60 + idx * 75, dtype=np.int16)
            noise = rng.integers(-25, 25, size=(size, size, 3))
            arr = np.clip(base + noise, 0, 255).astype(np.uint8)
            Image.fromarray(arr, mode="RGB").save(cls_dir / f"sample_{i:02d}.png")


class ExperimentEngineTests(unittest.TestCase):
    def test_config_roundtrip_and_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cfg = ExperimentConfig()
            cfg.dataset.root_dir = str(tmp_path)
            json_path = cfg.save(tmp_path / "exp.json")
            yaml_path = cfg.save(tmp_path / "exp.yaml")

            loaded_json = ExperimentConfig.load(json_path)
            loaded_yaml = ExperimentConfig.load(yaml_path)
            self.assertEqual(loaded_json.model.architecture, cfg.model.architecture)
            self.assertEqual(loaded_yaml.optimizer.name, cfg.optimizer.name)

            bad = ExperimentConfig()
            bad.dataset.train_ratio = 0.9
            bad.dataset.val_ratio = 0.5
            bad.dataset.test_ratio = 0.0
            with self.assertRaises(ConfigurationError):
                bad.validate()

    def test_dataset_validation_and_stratified_split(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw_dir = root / "raw"
            split_dir = root / "split"
            _write_synthetic_dataset(raw_dir, {"benign": 10, "malignant": 8, "melanoma": 6})

            summary = stratified_split_directory(
                source_dir=raw_dir,
                output_dir=split_dir,
                train_ratio=0.6,
                val_ratio=0.2,
                test_ratio=0.2,
                seed=42,
            )
            self.assertEqual(summary.classes, ["benign", "malignant", "melanoma"])
            self.assertEqual(summary.total_images, 24)
            # Zero file leakage between splits (compare `<class>/<filename>`)
            sets = {
                sp: {f"{p.parent.name}/{p.name}" for p in (split_dir / sp).rglob("*.png")}
                for sp in ("train", "val", "test")
            }
            self.assertTrue(sets["train"].isdisjoint(sets["val"]))
            self.assertTrue(sets["train"].isdisjoint(sets["test"]))
            self.assertTrue(sets["val"].isdisjoint(sets["test"]))

            # Corrupt image rejected cleanly
            bad_dir = root / "bad_ds"
            _write_synthetic_dataset(bad_dir, {"a": 3, "b": 3})
            (bad_dir / "a" / "corrupt.png").write_bytes(b"not-a-valid-png")
            with self.assertRaises(DatasetValidationError):
                stratified_split_directory(bad_dir, root / "bad_out")

    def test_supported_model_families_forward_and_focal_loss(self) -> None:
        x_224 = torch.randn(2, 3, 224, 224)
        for arch in (
            "custom_cnn",
            "mobilenet_v3_large_256",
            "resnet18_cbam",
            "vit_tiny_patch16_224",
            "vit_tiny_cbam_tokens",
            "swin_tiny_patch4_window7_224",
        ):
            model = build_model(arch, num_classes=3, pretrained=False, image_size=224)
            model.eval()
            with torch.no_grad():
                out = model(x_224)
            self.assertEqual(tuple(out.shape), (2, 3), f"Unexpected shape for {arch}")

        # Differential LR group separation & FocalLoss check
        cbam_model = build_model("resnet18_cbam", num_classes=2, pretrained=False)
        groups = build_param_groups(cbam_model, head_lr=1e-3, backbone_lr=1e-4)
        self.assertEqual(len(groups), 2)
        focal = FocalLoss(gamma=2.0)
        loss = focal(torch.randn(4, 3, requires_grad=True), torch.tensor([0, 1, 2, 1]))
        self.assertGreater(float(loss.item()), 0.0)

    def test_end_to_end_training_resume_evaluation_and_comparison(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ds_dir = root / "binary_ds"
            out_dir = root / "runs"
            _write_synthetic_dataset(ds_dir, {"benign": 10, "malignant": 10}, size=64)

            cfg = ExperimentConfig(
                experiment_name="custom_cnn_test",
                output_dir=str(out_dir),
                seed=7,
                epochs=2,
            )
            cfg.dataset.root_dir = str(ds_dir)
            cfg.dataset.batch_size = 4
            cfg.preprocess = PreprocessConfig(image_size=64, resize_size=74, mode="resize_crop")
            cfg.model.architecture = "custom_cnn"
            cfg.optimizer.name = "adamw"
            cfg.optimizer.lr = 1e-3
            cfg.scheduler.name = "cosine"
            cfg.early_stopping = EarlyStoppingConfig(enabled=True, monitor="val_loss", patience=2)

            res1 = run_experiment(cfg)
            self.assertTrue(res1.best_checkpoint_path.is_file())
            self.assertTrue(res1.curves_svg_path.is_file())
            self.assertTrue(res1.confusion_matrix_svg_path.is_file())
            self.assertIsNotNone(res1.test_report)
            self.assertIn("macro_f1", res1.test_report)
            self.assertEqual(len(res1.test_report["confusion_matrix"]), 2)

            # Second run resuming safely from checkpoint & comparing
            cfg2 = ExperimentConfig.from_dict(cfg.to_dict())
            cfg2.experiment_name = "custom_cnn_resumed"
            cfg2.epochs = 1
            cfg2.optimizer.name = "nadam"
            cfg2.scheduler.name = "step"
            res2 = run_experiment(
                cfg2,
                resume_from=res1.best_checkpoint_path,
                resume_sha256=res1.best_checkpoint_sha256,
            )
            self.assertTrue(res2.metadata_path.is_file())

            cmp_summary = compare_experiment_runs(out_dir)
            self.assertEqual(cmp_summary["num_runs"], 2)
            self.assertTrue(Path(cmp_summary["comparison_svg"]).is_file())

            # CLI smoke checks: init-config + compare
            cli_cfg = root / "cli_cfg.json"
            self.assertEqual(experiment_cli(["init-config", "--out", str(cli_cfg), "--dataset-dir", str(ds_dir)]), 0)
            self.assertTrue(cli_cfg.is_file())
            self.assertEqual(experiment_cli(["compare", "--experiments-root", str(out_dir)]), 0)

    def test_evaluate_cli_enforces_torchscript_sha256_before_loading(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ds_dir = root / "eval_ds"
            _write_synthetic_dataset(ds_dir, {"benign": 3, "malignant": 3}, size=64)

            model = build_model("custom_cnn", num_classes=2, pretrained=False, image_size=64)
            model.eval()
            scripted_path = root / "scripted.pt"
            torch.jit.script(model).save(str(scripted_path))
            actual_sha = hashlib.sha256(scripted_path.read_bytes()).hexdigest()

            bad_report = root / "bad_report.json"
            with patch("skin_cancer_pipeline.cli.experiment.torch.jit.load", wraps=torch.jit.load) as mock_jit:
                with self.assertRaises(SecurityVerificationError):
                    experiment_cli([
                        "evaluate",
                        "--model", str(scripted_path),
                        "--data-dir", str(ds_dir),
                        "--image-size", "64",
                        "--resize-size", "74",
                        "--sha256", "0" * 64,
                        "--out-json", str(bad_report),
                    ])
                mock_jit.assert_not_called()
            self.assertFalse(bad_report.exists())

            good_report = root / "good_report.json"
            rc = experiment_cli([
                "evaluate",
                "--model", str(scripted_path),
                "--data-dir", str(ds_dir),
                "--image-size", "64",
                "--resize-size", "74",
                "--sha256", actual_sha,
                "--out-json", str(good_report),
            ])
            self.assertEqual(rc, 0)
            self.assertTrue(good_report.is_file())
            payload = json.loads(good_report.read_text(encoding="utf-8"))
            self.assertEqual(payload["num_samples"], 6)
            self.assertEqual(payload["classes"], ["benign", "malignant"])

    def test_evaluate_cli_supports_device_and_batch_size(self) -> None:
        parser = build_parser()
        default_args = parser.parse_args(["evaluate", "--model", "m.pt", "--data-dir", "d"])
        self.assertEqual(default_args.device, "auto")
        self.assertEqual(default_args.batch_size, 16)

        custom_args = parser.parse_args([
            "evaluate", "--model", "m.pt", "--data-dir", "d",
            "--device", "cuda:0", "--batch-size", "4",
        ])
        self.assertEqual(custom_args.device, "cuda:0")
        self.assertEqual(custom_args.batch_size, 4)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ds_dir = root / "eval_ds"
            _write_synthetic_dataset(ds_dir, {"benign": 3, "malignant": 3}, size=64)

            model = build_model("custom_cnn", num_classes=2, pretrained=False, image_size=64)
            state_path = root / "state_dict.pt"
            torch.save(model.state_dict(), state_path)
            state_sha = hashlib.sha256(state_path.read_bytes()).hexdigest()

            scripted_path = root / "scripted.pt"
            model.eval()
            torch.jit.script(model).save(str(scripted_path))

            with self.assertRaises(ConfigurationError):
                experiment_cli([
                    "evaluate",
                    "--model", str(state_path),
                    "--data-dir", str(ds_dir),
                    "--batch-size", "0",
                ])

            with self.assertRaises(SecurityVerificationError):
                experiment_cli([
                    "evaluate",
                    "--model", str(state_path),
                    "--data-dir", str(ds_dir),
                    "--arch", "custom_cnn",
                    "--image-size", "64",
                    "--resize-size", "74",
                    "--sha256", "f" * 64,
                ])

            for label, ckpt, digest in (
                ("torchscript", scripted_path, None),
                ("state_dict", state_path, state_sha),
            ):
                with self.subTest(backend=label):
                    out_json = root / f"{label}_eval.json"
                    argv = [
                        "evaluate",
                        "--model", str(ckpt),
                        "--data-dir", str(ds_dir),
                        "--arch", "custom_cnn",
                        "--image-size", "64",
                        "--resize-size", "74",
                        "--device", "cpu",
                        "--batch-size", "2",
                        "--out-json", str(out_json),
                    ]
                    if digest is not None:
                        argv.extend(["--sha256", digest])

                    with patch(
                        "skin_cancer_pipeline.cli.experiment.evaluate_model",
                        wraps=evaluate_model,
                    ) as mock_eval:
                        rc = experiment_cli(argv)
                    self.assertEqual(rc, 0)
                    self.assertTrue(out_json.is_file())
                    called_model, called_loader = mock_eval.call_args.args[:2]
                    self.assertFalse(called_model.training)
                    self.assertEqual(called_loader.batch_size, 2)
                    self.assertEqual(mock_eval.call_args.kwargs["device"], torch.device("cpu"))


if __name__ == "__main__":
    unittest.main()
