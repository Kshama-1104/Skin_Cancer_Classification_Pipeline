"""CLI entrypoint for dataset splitting, training, evaluation, and run comparison."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Optional, Sequence

import torch

from skin_cancer_pipeline.exceptions import CheckpointError, ConfigurationError
from skin_cancer_pipeline.experiment.config import ExperimentConfig
from skin_cancer_pipeline.experiment.data import scan_class_folder, stratified_split_directory
from skin_cancer_pipeline.experiment.evaluation import evaluate_model
from skin_cancer_pipeline.experiment.models import SUPPORTED_ARCHITECTURES, build_model
from skin_cancer_pipeline.experiment.trainer import resolve_device, run_experiment
from skin_cancer_pipeline.experiment.visualization import compare_experiment_runs
from skin_cancer_pipeline.inference.preprocess import (
    PreprocessConfig,
    extract_state_dict,
    safe_load_checkpoint,
    verify_file_sha256,
)
from skin_cancer_pipeline.logging_utils import configure_logging


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="scc-experiment",
        description="Unified skin cancer experimentation CLI (split, train, evaluate, compare).",
    )
    parser.add_argument("--log-level", default="INFO")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init-config", help="Write a default ExperimentConfig JSON/YAML template.")
    p_init.add_argument("--out", required=True, help="Output .json or .yaml path")
    p_init.add_argument("--dataset-dir", default="used dataset", help="Dataset root directory")
    p_init.add_argument("--arch", default="resnet18_cbam", choices=SUPPORTED_ARCHITECTURES)
    p_init.add_argument("--epochs", type=int, default=5)

    p_split = sub.add_parser("split", help="Create reproducible stratified train/val(/test) splits.")
    p_split.add_argument("--source-dir", required=True)
    p_split.add_argument("--output-dir", required=True)
    p_split.add_argument("--train-ratio", type=float, default=0.70)
    p_split.add_argument("--val-ratio", type=float, default=0.15)
    p_split.add_argument("--test-ratio", type=float, default=0.15)
    p_split.add_argument("--seed", type=int, default=42)

    p_train = sub.add_parser("train", help="Run a training and evaluation experiment from config or flags.")
    p_train.add_argument("--config", default=None, help="Optional JSON/YAML ExperimentConfig path")
    p_train.add_argument("--dataset-dir", default=None)
    p_train.add_argument("--output-dir", default=None)
    p_train.add_argument("--name", default=None)
    p_train.add_argument("--arch", default=None, choices=SUPPORTED_ARCHITECTURES)
    p_train.add_argument("--optimizer", default=None)
    p_train.add_argument("--scheduler", default=None)
    p_train.add_argument("--epochs", type=int, default=None)
    p_train.add_argument("--batch-size", type=int, default=None)
    p_train.add_argument("--lr", type=float, default=None)
    p_train.add_argument("--seed", type=int, default=None)
    p_train.add_argument("--enhancement-params", default=None, help="Optional HPO enhancement params JSON")
    p_train.add_argument("--resume-from", default=None)
    p_train.add_argument("--resume-sha256", default=None)

    p_eval = sub.add_parser("evaluate", help="Evaluate a saved checkpoint or TorchScript archive.")
    p_eval.add_argument("--model", required=True)
    p_eval.add_argument("--data-dir", required=True)
    p_eval.add_argument("--arch", default="mobilenet_v3_large_256")
    p_eval.add_argument("--image-size", type=int, default=224)
    p_eval.add_argument("--resize-size", type=int, default=256)
    p_eval.add_argument("--mode", default="resize_crop", choices=["resize_crop", "direct_resize"])
    p_eval.add_argument("--device", default="auto", help="Execution device (auto, cpu, cuda)")
    p_eval.add_argument("--batch-size", type=int, default=16, help="Evaluation batch size (default: 16)")
    p_eval.add_argument("--sha256", default=None)
    p_eval.add_argument("--out-json", default=None)

    p_cmp = sub.add_parser("compare", help="Aggregate experiment runs and render comparison SVG.")
    p_cmp.add_argument("--experiments-root", required=True)
    p_cmp.add_argument("--out-dir", default=None)

    return parser


def _load_evaluation_model(
    model_path: str | Path,
    *,
    arch: str,
    num_classes: int,
    image_size: int,
    device: torch.device,
    expected_sha256: Optional[str] = None,
) -> torch.nn.Module:
    """Verify optional SHA-256 and load a TorchScript archive or state_dict checkpoint."""
    path = Path(model_path)
    if not path.is_file():
        raise CheckpointError(f"Model file not found: {path}")
    if expected_sha256:
        verify_file_sha256(path, expected_sha256)

    try:
        raw_model: torch.nn.Module = torch.jit.load(str(path), map_location=device)
    except Exception:
        raw = safe_load_checkpoint(path, device=device, expected_sha256=expected_sha256)
        state = extract_state_dict(raw)
        raw_model = build_model(
            architecture=arch,
            num_classes=num_classes,
            pretrained=False,
            image_size=image_size,
        )
        raw_model.load_state_dict(state, strict=True)

    return raw_model.to(device).eval()


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    configure_logging(args.log_level)

    if args.command == "init-config":
        cfg = ExperimentConfig()
        cfg.dataset.root_dir = args.dataset_dir
        cfg.model.architecture = args.arch
        cfg.epochs = args.epochs
        saved = cfg.save(args.out)
        print(f"Wrote ExperimentConfig to {saved}")
        return 0

    if args.command == "split":
        summary = stratified_split_directory(
            source_dir=args.source_dir,
            output_dir=args.output_dir,
            train_ratio=args.train_ratio,
            val_ratio=args.val_ratio,
            test_ratio=args.test_ratio,
            seed=args.seed,
        )
        print(json.dumps(
            {
                "classes": summary.classes,
                "split_counts": summary.split_counts,
                "total_images": summary.total_images,
            },
            indent=2,
        ))
        return 0

    if args.command == "train":
        cfg = ExperimentConfig.load(args.config) if args.config else ExperimentConfig()
        if args.dataset_dir:
            cfg.dataset.root_dir = args.dataset_dir
        if args.output_dir:
            cfg.output_dir = args.output_dir
        if args.name:
            cfg.experiment_name = args.name
        if args.arch:
            cfg.model.architecture = args.arch
        if args.optimizer:
            cfg.optimizer.name = args.optimizer
        if args.scheduler:
            cfg.scheduler.name = args.scheduler
        if args.epochs is not None:
            cfg.epochs = args.epochs
        if args.batch_size is not None:
            cfg.dataset.batch_size = args.batch_size
        if args.lr is not None:
            cfg.optimizer.lr = args.lr
        if args.seed is not None:
            cfg.seed = args.seed
        if args.enhancement_params:
            cfg.augmentation.enhancement_params_path = args.enhancement_params

        result = run_experiment(
            cfg,
            resume_from=args.resume_from,
            resume_sha256=args.resume_sha256,
        )
        print(json.dumps(
            {
                "run_dir": str(result.run_dir),
                "best_checkpoint_path": str(result.best_checkpoint_path),
                "best_checkpoint_sha256": result.best_checkpoint_sha256,
                "best_epoch": result.best_epoch,
                "val_accuracy": result.val_report["accuracy"],
                "val_macro_f1": result.val_report["macro_f1"],
                "test_accuracy": result.test_report["accuracy"] if result.test_report else None,
            },
            indent=2,
        ))
        return 0

    if args.command == "evaluate":
        from torch.utils.data import DataLoader
        from skin_cancer_pipeline.experiment.data import SkinLesionDataset

        if args.batch_size <= 0:
            raise ConfigurationError(f"batch_size must be positive, got {args.batch_size}")
        device = resolve_device(args.device)

        classes, samples = scan_class_folder(Path(args.data_dir), verify_images=True)
        pp_cfg = PreprocessConfig(
            image_size=args.image_size,
            resize_size=args.resize_size,
            mode=args.mode,
        )
        dataset = SkinLesionDataset(samples, preprocess_cfg=pp_cfg)
        loader = DataLoader(dataset, batch_size=args.batch_size, shuffle=False)

        raw_model = _load_evaluation_model(
            args.model,
            arch=args.arch,
            num_classes=len(classes),
            image_size=args.image_size,
            device=device,
            expected_sha256=args.sha256,
        )

        report = evaluate_model(raw_model, loader, classes=classes, device=device, split_name="eval")
        if args.out_json:
            report.save_json(args.out_json)
        print(json.dumps(report.to_dict(), indent=2))
        return 0

    if args.command == "compare":
        summary = compare_experiment_runs(args.experiments_root, out_dir=args.out_dir)
        print(json.dumps(summary, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
