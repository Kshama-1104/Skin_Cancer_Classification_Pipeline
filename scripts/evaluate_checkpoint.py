"""Reproducible held-out test set evaluator for PyTorch checkpoints & TorchScript models.

Evaluates a frozen test/<class>/ directory cleanly without training-time or
validation-time augmentations, matching notebook ImageNet resize/crop settings.
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import random
import sys
from typing import Dict, List, Tuple

import numpy as np
from PIL import Image
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, roc_auc_score
from sklearn.preprocessing import label_binarize
import torch

DEPLOY_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "skin cancer deploy web page"))
if DEPLOY_DIR not in sys.path:
    sys.path.insert(0, DEPLOY_DIR)

from inference_utils import (  # noqa: E402
    PreprocessConfig,
    load_timm_classifier,
    preprocess_pil_image,
    safe_load_checkpoint,
    verify_file_sha256,
)


VALID_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}


def collect_samples(test_dir: Path) -> Tuple[List[str], List[Tuple[Path, int]]]:
    class_names = sorted(d.name for d in test_dir.iterdir() if d.is_dir())
    if not class_names:
        raise FileNotFoundError(f"No <class>/ subdirectories found in {test_dir}")
    samples: List[Tuple[Path, int]] = []
    for idx, cls_name in enumerate(class_names):
        cls_dir = test_dir / cls_name
        files = sorted(p for p in cls_dir.iterdir() if p.is_file() and p.suffix.lower() in VALID_EXTS)
        for path in files:
            samples.append((path, idx))
    if not samples:
        raise FileNotFoundError(f"No valid images found in {test_dir}")
    return class_names, samples


def load_eval_model(
    model_path: str,
    num_classes: int,
    arch: str,
    sha256: str | None,
) -> torch.nn.Module:
    if not os.path.exists(model_path):
        raise FileNotFoundError(f"Model file not found: {model_path}")
    if sha256:
        verify_file_sha256(model_path, sha256)

    try:
        scripted = torch.jit.load(model_path, map_location="cpu")
        scripted.eval()
        return scripted
    except Exception:
        pass

    if arch == "mobilenet_v3_large_256":
        import torchvision.models as models
        from inference_utils import extract_state_dict

        raw = safe_load_checkpoint(model_path, device="cpu", expected_sha256=sha256)
        state = extract_state_dict(raw)
        backbone = models.mobilenet_v3_large(weights=None)
        in_features = backbone.classifier[0].in_features
        backbone.classifier = torch.nn.Sequential(
            torch.nn.Linear(in_features, 256),
            torch.nn.Hardswish(),
            torch.nn.Dropout(p=0.2),
            torch.nn.Linear(256, num_classes),
        )
        backbone.load_state_dict(state, strict=True)
        backbone.eval()
        return backbone

    model, _ = load_timm_classifier(
        model_path=model_path,
        num_classes=num_classes,
        device=torch.device("cpu"),
        model_name=arch,
        expected_sha256=sha256,
    )
    return model


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate a TorchScript or state_dict model on a held-out test folder.")
    parser.add_argument("--model", required=True, help="Path to TorchScript .pt or state_dict .pt checkpoint")
    parser.add_argument("--test-dir", required=True, help="Path to held-out test/<class>/ directory")
    parser.add_argument("--arch", default="vit_base_patch16_224", help="Architecture for state_dict checkpoints")
    parser.add_argument("--image-size", type=int, default=224, help="Model crop size (default: 224)")
    parser.add_argument("--resize-size", type=int, default=256, help="Resize shorter edge before center crop (default: 256)")
    parser.add_argument("--preprocess-mode", choices=["resize_crop", "direct_resize"], default="resize_crop")
    parser.add_argument("--sha256", default=None, help="Optional expected SHA-256 digest of --model")
    parser.add_argument("--seed", type=int, default=42, help="Deterministic random seed (default: 42)")
    parser.add_argument("--out-json", default=None, help="Optional path to save evaluation report JSON")
    args = parser.parse_args()

    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)

    test_root = Path(args.test_dir)
    if not test_root.is_dir():
        print(f"Error: test directory not found: {test_root}", file=sys.stderr)
        return 1

    class_names, samples = collect_samples(test_root)
    model = load_eval_model(args.model, len(class_names), args.arch, args.sha256)
    cfg = PreprocessConfig(
        image_size=args.image_size,
        resize_size=args.resize_size,
        mode=args.preprocess_mode,
        normalize_mode="imagenet",
    )

    y_true: List[int] = []
    y_pred: List[int] = []
    y_prob: List[List[float]] = []

    with torch.no_grad():
        for img_path, label_idx in samples:
            with Image.open(img_path) as img:
                tensor = preprocess_pil_image(img, cfg)
            logits = model(tensor)
            probs = torch.softmax(logits, dim=1)[0].cpu().numpy()
            y_true.append(label_idx)
            y_pred.append(int(np.argmax(probs)))
            y_prob.append(probs.tolist())

    y_true_arr = np.asarray(y_true)
    y_pred_arr = np.asarray(y_pred)
    y_prob_arr = np.asarray(y_prob)

    acc = float(accuracy_score(y_true_arr, y_pred_arr))
    report_dict = classification_report(
        y_true_arr,
        y_pred_arr,
        labels=list(range(len(class_names))),
        target_names=class_names,
        output_dict=True,
        zero_division=0,
    )
    cm = confusion_matrix(y_true_arr, y_pred_arr, labels=list(range(len(class_names)))).tolist()

    roc_auc: float | None = None
    if len(set(y_true)) == len(class_names) and len(class_names) >= 2:
        if len(class_names) == 2:
            roc_auc = float(roc_auc_score(y_true_arr, y_prob_arr[:, 1]))
        else:
            y_bin = label_binarize(y_true_arr, classes=list(range(len(class_names))))
            roc_auc = float(roc_auc_score(y_bin, y_prob_arr, average="macro", multi_class="ovr"))

    summary: Dict[str, object] = {
        "model": args.model,
        "arch": args.arch,
        "test_dir": str(test_root),
        "seed": args.seed,
        "num_samples": len(samples),
        "classes": class_names,
        "class_support": {class_names[k]: v for k, v in sorted(Counter(y_true).items())},
        "preprocess": {
            "mode": cfg.mode,
            "resize_size": cfg.resize_size,
            "image_size": cfg.image_size,
            "normalize_mode": cfg.normalize_mode,
        },
        "test_accuracy": acc,
        "roc_auc": roc_auc,
        "confusion_matrix": cm,
        "classification_report": report_dict,
    }

    print(f"Evaluated {len(samples)} held-out test samples across {len(class_names)} classes.")
    print(f"Test Accuracy: {acc * 100:.2f}%")
    if roc_auc is not None:
        print(f"ROC-AUC: {roc_auc:.4f}")
    print(classification_report(y_true_arr, y_pred_arr, target_names=class_names, zero_division=0))

    if args.out_json:
        out_path = Path(args.out_json)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print(f"Saved JSON report to: {out_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
