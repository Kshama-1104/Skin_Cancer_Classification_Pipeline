"""Checksum verification precedes loading either evaluation model format."""

from __future__ import annotations

import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
import torch

from scripts.evaluate_checkpoint import load_eval_model


class EvaluateCheckpointTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "synthetic.pt"
        torch.jit.script(torch.nn.Sequential(
            torch.nn.AdaptiveAvgPool2d(1), torch.nn.Flatten(), torch.nn.Linear(3, 2)
        )).save(str(self.path))
        self.sha256 = hashlib.sha256(self.path.read_bytes()).hexdigest()

    def test_matching_checksum_loads_torchscript(self) -> None:
        model = load_eval_model(str(self.path), 2, "unused", self.sha256)
        self.assertFalse(model.training)
        self.assertEqual(tuple(model(torch.zeros(1, 3, 8, 8)).shape), (1, 2))

    def test_mismatch_rejected_before_deserialization(self) -> None:
        with patch("scripts.evaluate_checkpoint.torch.jit.load", wraps=torch.jit.load) as load:
            with self.assertRaisesRegex(ValueError, "SHA-256 verification failed"):
                load_eval_model(str(self.path), 2, "unused", "0" * 64)
            load.assert_not_called()

    def test_missing_file_rejected_before_deserialization(self) -> None:
        with patch("scripts.evaluate_checkpoint.torch.jit.load") as load:
            with self.assertRaises(FileNotFoundError):
                load_eval_model(str(self.path.with_name("missing.pt")), 2, "unused", None)
            load.assert_not_called()

    def test_checksum_remains_optional(self) -> None:
        model = load_eval_model(str(self.path), 2, "unused", None)
        self.assertEqual(tuple(model(torch.zeros(1, 3, 8, 8)).shape), (1, 2))

    def test_cli_checks_torchscript_checksum(self) -> None:
        root = Path(self.temp.name)
        for label in ("a", "b"):
            folder = root / "samples" / label
            folder.mkdir(parents=True)
            Image.new("RGB", (16, 16), color=(10, 20, 30)).save(folder / "synthetic.png")
        script = Path(__file__).resolve().parents[1] / "scripts" / "evaluate_checkpoint.py"
        for digest, succeeds in (("0" * 64, False), (self.sha256, True)):
            with self.subTest(matches=succeeds):
                report = root / f"report-{succeeds}.json"
                result = subprocess.run([
                    sys.executable, str(script), "--model", str(self.path),
                    "--test-dir", str(root / "samples"), "--sha256", digest,
                    "--image-size", "16", "--resize-size", "16", "--out-json", str(report),
                ], capture_output=True, text=True, timeout=60)
                if succeeds:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertTrue(report.exists())
                else:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("SHA-256 verification failed", result.stderr)
                    self.assertFalse(report.exists())

    def test_state_dict_fallback_keeps_checksum(self) -> None:
        torch.save({"weight": torch.ones(2, 3)}, self.path)
        digest = hashlib.sha256(self.path.read_bytes()).hexdigest()
        model = torch.nn.Linear(3, 2)
        with patch("scripts.evaluate_checkpoint.load_timm_classifier", return_value=(model, {})) as load:
            self.assertIs(load_eval_model(str(self.path), 2, "synthetic", digest), model)
            self.assertEqual(load.call_args.kwargs["expected_sha256"], digest)


if __name__ == "__main__":
    unittest.main()
