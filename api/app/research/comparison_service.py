"""Protocol-strict model comparison and verified historical benchmark service."""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.app.core.config import RESEARCH_DISCLAIMER
from api.app.core.exceptions import AuthorizationError, ResourceNotFoundError, ValidationApiError
from api.app.db.models import EvaluationRun, User
from api.app.research.schemas import (
    BenchmarksResponse,
    ComparisonItemSchema,
    ComparisonRequestSchema,
    ComparisonResponseSchema,
    HistoricalBenchmarkEntry,
    IncompatiblePairSchema,
    ProtocolComparisonGroup,
)


VAL_BENCHMARK_CAVEAT = (
    "Historical validation-split benchmark only (`val` split used for selection); "
    "no independent held-out test set exists."
)
STOCHASTIC_VAL_CAVEAT = (
    "Validation-split metric computed with stochastic `val_gen` augmentations; "
    "do not compare against deterministic validation/test protocols."
)


VERIFIED_HISTORICAL_BENCHMARKS: List[HistoricalBenchmarkEntry] = [
    HistoricalBenchmarkEntry(
        benchmark_id="track1_mobilenetv3_baseline",
        track="Track 1 - CNN Baselines (TF/Keras)",
        dataset_id="d.zip",
        num_classes=2,
        split_protocol="80/20 (2637 train / 660 val)",
        input_preprocessing="224x224 TF/Keras stochastic val_gen",
        evaluation_split="val",
        stochastic_val_aug=True,
        model_architecture="MobileNetV3Large",
        checkpoint_identity="not_committed_in_git (6 models normal training/mobilenet)",
        checkpoint_available_locally=False,
        source_reference="docs/research/experimental-results.md#1-protocol-a1--tfkeras-cnn-training-strategies-dzip-2637-train--660-val",
        metrics={"accuracy": 0.8833, "weighted_f1": 0.88, "roc_auc": None},
        metric_caveat=STOCHASTIC_VAL_CAVEAT,
    ),
    HistoricalBenchmarkEntry(
        benchmark_id="track1_densenet201_baseline",
        track="Track 1 - CNN Baselines (TF/Keras)",
        dataset_id="d.zip",
        num_classes=2,
        split_protocol="80/20 (2637 train / 660 val)",
        input_preprocessing="224x224 TF/Keras stochastic val_gen",
        evaluation_split="val",
        stochastic_val_aug=True,
        model_architecture="DenseNet201",
        checkpoint_identity="not_committed_in_git (6 models normal training/desnet)",
        checkpoint_available_locally=False,
        source_reference="docs/research/experimental-results.md#1-protocol-a1--tfkeras-cnn-training-strategies-dzip-2637-train--660-val",
        metrics={"accuracy": 0.8939, "weighted_f1": 0.89, "roc_auc": None},
        metric_caveat=STOCHASTIC_VAL_CAVEAT,
    ),
    HistoricalBenchmarkEntry(
        benchmark_id="track2_mobilenetv3_sgd",
        track="Track 2 - Multi-Optimizer Matrix (TF/Keras)",
        dataset_id="d.zip",
        num_classes=2,
        split_protocol="80/20 (2637 train / 660 val)",
        input_preprocessing="224x224 TF/Keras stochastic val_gen",
        evaluation_split="val",
        stochastic_val_aug=True,
        model_architecture="MobileNetV3Large",
        checkpoint_identity="5 models with 4 optimizers/MobileNetV3Large-SGD/best_mobilenetv3large_model.keras",
        checkpoint_available_locally=True,
        source_reference="docs/research/experimental-results.md#2-protocol-a1--multi-optimizer-matrix-5-models-with-4-optimizers-dzip-660-val",
        metrics={"accuracy": 0.8848, "weighted_f1": None, "roc_auc": None},
        metric_caveat=STOCHASTIC_VAL_CAVEAT,
    ),
    HistoricalBenchmarkEntry(
        benchmark_id="track2_densenet201_nadam",
        track="Track 2 - Multi-Optimizer Matrix (TF/Keras)",
        dataset_id="d.zip",
        num_classes=2,
        split_protocol="80/20 (2637 train / 660 val)",
        input_preprocessing="224x224 TF/Keras stochastic val_gen",
        evaluation_split="val",
        stochastic_val_aug=True,
        model_architecture="DenseNet201",
        checkpoint_identity="not_committed_in_git (DenseNet201-Nadam)",
        checkpoint_available_locally=False,
        source_reference="docs/research/experimental-results.md#2-protocol-a1--multi-optimizer-matrix-5-models-with-4-optimizers-dzip-660-val",
        metrics={"accuracy": 0.8985, "weighted_f1": None, "roc_auc": None},
        metric_caveat=STOCHASTIC_VAL_CAVEAT,
    ),
    HistoricalBenchmarkEntry(
        benchmark_id="track3a_cbam_tokens_70_30",
        track="Track 3A - Attention Variants (70/30)",
        dataset_id="d.zip",
        num_classes=2,
        split_protocol="70/30 (2307 train / 990 val)",
        input_preprocessing="224x224 deterministic val",
        evaluation_split="val",
        stochastic_val_aug=False,
        model_architecture="ViT-B/16 + CBAMTokens",
        checkpoint_identity="not_committed_in_git (CBAM and other/CBAM 89.09%)",
        checkpoint_available_locally=False,
        source_reference="docs/research/experimental-results.md#3a-split-a2-7030-2307-train--990-val",
        metrics={"accuracy": 0.8909, "weighted_f1": 0.89, "roc_auc": 0.9579},
        metric_caveat=VAL_BENCHMARK_CAVEAT,
    ),
    HistoricalBenchmarkEntry(
        benchmark_id="track3b_derma_vit_80_20",
        track="Track 3B - Attention & Swin Variants (80/20)",
        dataset_id="d.zip",
        num_classes=2,
        split_protocol="80/20 (2637 train / 660 val)",
        input_preprocessing="224x224 resize_crop ImageNet deterministic val",
        evaluation_split="val",
        stochastic_val_aug=False,
        model_architecture="DermaViT224 (vit_base_patch16_224)",
        checkpoint_identity="not_committed_in_git (CBAM and other/Derma vit 91.97%)",
        checkpoint_available_locally=False,
        source_reference="docs/research/experimental-results.md#3b-split-a1-8020-2637-train--660-val",
        metrics={"accuracy": 0.9197, "weighted_f1": 0.92, "roc_auc": 0.9781},
        metric_caveat=VAL_BENCHMARK_CAVEAT,
    ),
    HistoricalBenchmarkEntry(
        benchmark_id="track3b_swin_amp_80_20",
        track="Track 3B - Attention & Swin Variants (80/20)",
        dataset_id="d.zip",
        num_classes=2,
        split_protocol="80/20 (2637 train / 660 val)",
        input_preprocessing="224x224 resize_crop ImageNet deterministic val",
        evaluation_split="val",
        stochastic_val_aug=False,
        model_architecture="swin_base_patch4_window7_224 + AMP + FocalLoss",
        checkpoint_identity="not_committed_in_git (CBAM and other/Swin + AMP 91.36%)",
        checkpoint_available_locally=False,
        source_reference="docs/research/experimental-results.md#3b-split-a1-8020-2637-train--660-val",
        metrics={"accuracy": 0.9136, "weighted_f1": 0.91, "roc_auc": 0.9757},
        metric_caveat=VAL_BENCHMARK_CAVEAT,
    ),
    HistoricalBenchmarkEntry(
        benchmark_id="track4a_mobilenetv3_vit8788",
        track="Track 4A - Binary Standard Corpus",
        dataset_id="d.zip",
        num_classes=2,
        split_protocol="80/20 (2637 train / 660 val)",
        input_preprocessing="224x224 resize_crop ImageNet deterministic val",
        evaluation_split="val",
        stochastic_val_aug=False,
        model_architecture="mobilenet_v3_large_256",
        checkpoint_identity="VIT/vit-87.88%/final_vit_pytorch.pt (sha256:5768d0cc...)",
        checkpoint_available_locally=True,
        source_reference="docs/research/experimental-results.md#4a-standard-binary-dataset-dzip",
        metrics={"accuracy": 0.8788, "weighted_f1": None, "roc_auc": 0.9542},
        metric_caveat=VAL_BENCHMARK_CAVEAT,
    ),
    HistoricalBenchmarkEntry(
        benchmark_id="track4a_vit_base_best",
        track="Track 4A - Binary Standard Corpus",
        dataset_id="d.zip",
        num_classes=2,
        split_protocol="80/20 (2637 train / 660 val)",
        input_preprocessing="224x224 resize_crop ImageNet deterministic val",
        evaluation_split="val",
        stochastic_val_aug=False,
        model_architecture="vit_base_patch16_224 (OneCycleLR + SWA + MixUp/CutMix)",
        checkpoint_identity="not_committed_in_git (VIT/vit-92.58%)",
        checkpoint_available_locally=False,
        source_reference="docs/research/experimental-results.md#4a-standard-binary-dataset-dzip",
        metrics={"accuracy": 0.9258, "weighted_f1": None, "roc_auc": 0.9770},
        metric_caveat=VAL_BENCHMARK_CAVEAT,
    ),
    HistoricalBenchmarkEntry(
        benchmark_id="track4b_vit_enhanced_best",
        track="Track 4B - Binary Enhanced Corpus",
        dataset_id="edited.zip",
        num_classes=2,
        split_protocol="80/20 (2637 train / 660 val)",
        input_preprocessing="224x224 pre-enhanced dataset (edited.zip)",
        evaluation_split="val",
        stochastic_val_aug=False,
        model_architecture="vit_base_patch16_224 (OneCycleLR + SWA + MixUp/CutMix)",
        checkpoint_identity="not_committed_in_git (VIT/vit-94.70% edited)",
        checkpoint_available_locally=False,
        source_reference="docs/research/experimental-results.md#4b-preprocessed--edited-binary-dataset-editedzip--vit-9770",
        metrics={"accuracy": 0.9621, "weighted_f1": None, "roc_auc": 0.9932},
        metric_caveat="Trained/evaluated on pre-enhanced `edited.zip`; cannot compare directly against raw `d.zip`.",
    ),
    HistoricalBenchmarkEntry(
        benchmark_id="track4b_vit_9770_plot_only",
        track="Track 4B - Unverified Plot-Only Artifact",
        dataset_id="unverified",
        num_classes=2,
        split_protocol="unknown (660 val samples on plot)",
        input_preprocessing="unknown",
        evaluation_split="val",
        stochastic_val_aug=False,
        model_architecture="unknown (26 epochs plot-only)",
        checkpoint_identity="not_committed_in_git (VIT/vit-97.70% PNG plots only, no .ipynb)",
        checkpoint_available_locally=False,
        source_reference="docs/research/experimental-results.md#4b-preprocessed--edited-binary-dataset-editedzip--vit-9770",
        metrics={"accuracy": 0.9770, "weighted_f1": None, "roc_auc": 0.9990},
        metric_caveat="Unverified plot-only record lacking notebook source and weights; strictly non-comparable.",
    ),
    HistoricalBenchmarkEntry(
        benchmark_id="track5_14class_vit_best",
        track="Track 5 - Scaled 14-Class Corpus",
        dataset_id="n.zip",
        num_classes=14,
        split_protocol="80/20 (29322 train / 7334 val)",
        input_preprocessing="224x224 resize_crop ImageNet deterministic val",
        evaluation_split="val",
        stochastic_val_aug=False,
        model_architecture="vit_base_patch16_224",
        checkpoint_identity="not_committed_in_git (37k dataset train models/91.11% 37k)",
        checkpoint_available_locally=False,
        source_reference="docs/research/experimental-results.md#5-protocol-b--14-class-scaled-experiments-37k-dataset-train-models-nzip-29322-train--7334-val",
        metrics={"accuracy": 0.9111, "macro_f1": 0.92, "weighted_f1": 0.91, "roc_auc": 0.9915},
        metric_caveat="14-class corpus benchmark on `val` split; strictly non-comparable with 2-class binary runs.",
    ),
]


def get_benchmarks_catalog() -> BenchmarksResponse:
    return BenchmarksResponse(
        count=len(VERIFIED_HISTORICAL_BENCHMARKS),
        benchmarks=VERIFIED_HISTORICAL_BENCHMARKS,
        non_comparability_policy=(
            "Historical runs spanning different datasets (`d.zip` vs `edited.zip` vs `n.zip` vs `unverified`), "
            "class counts (2 vs 14), split protocols (80/20 vs 70/30), or stochastic `val_gen` usage "
            "are strictly partitioned and must never be ranked on a single leaderboard."
        ),
        disclaimer=RESEARCH_DISCLAIMER,
    )


def _protocol_signature(item: ComparisonItemSchema) -> Tuple[object, ...]:
    return (
        item.dataset_id,
        item.dataset_sha256 or "",
        item.num_classes,
        item.split_protocol,
        item.input_preprocessing,
        item.evaluation_split,
        item.stochastic_val_aug,
    )


def _diff_reasons(a: ComparisonItemSchema, b: ComparisonItemSchema) -> List[str]:
    reasons: List[str] = []
    if a.dataset_id != b.dataset_id:
        reasons.append(f"dataset_id differs ('{a.dataset_id}' vs '{b.dataset_id}')")
    elif (
        a.source_type == "evaluation_run"
        and b.source_type == "evaluation_run"
        and (a.dataset_sha256 or b.dataset_sha256)
        and a.dataset_sha256 != b.dataset_sha256
    ):
        reasons.append("dataset content hash differs despite identical dataset_id")
    elif (a.dataset_sha256 or None) != (b.dataset_sha256 or None):
        reasons.append(
            "cannot verify dataset content hash equality against unhashed historical benchmark"
        )
    if a.num_classes != b.num_classes:
        reasons.append(f"num_classes differs ({a.num_classes} vs {b.num_classes})")
    if a.split_protocol != b.split_protocol:
        reasons.append(f"split_protocol differs ('{a.split_protocol}' vs '{b.split_protocol}')")
    if a.input_preprocessing != b.input_preprocessing:
        reasons.append(f"input_preprocessing differs ('{a.input_preprocessing}' vs '{b.input_preprocessing}')")
    if a.evaluation_split != b.evaluation_split:
        reasons.append(f"evaluation_split differs ('{a.evaluation_split}' vs '{b.evaluation_split}')")
    if a.stochastic_val_aug != b.stochastic_val_aug:
        reasons.append(
            f"stochastic_val_aug differs ({a.stochastic_val_aug} vs {b.stochastic_val_aug})"
        )
    return reasons


def compare_runs_and_benchmarks(
    db: Session,
    *,
    request_id: str,
    current_user: User,
    payload: ComparisonRequestSchema,
) -> ComparisonResponseSchema:
    """Compare selected evaluation runs and/or historical benchmarks without conflating protocols."""
    if not payload.evaluation_run_ids and not payload.historical_benchmark_ids:
        raise ValidationApiError(
            "Provide at least one `evaluation_run_ids` or `historical_benchmark_ids` entry to compare."
        )

    items: List[ComparisonItemSchema] = []
    bench_map = {b.benchmark_id: b for b in VERIFIED_HISTORICAL_BENCHMARKS}

    for run_id in dict.fromkeys(payload.evaluation_run_ids):
        run = db.scalar(select(EvaluationRun).where(EvaluationRun.id == run_id))
        if run is None:
            raise ResourceNotFoundError(f"Evaluation run '{run_id}' was not found.")
        if run.user_id != current_user.id and current_user.role != "admin":
            raise AuthorizationError("You do not have permission to access this evaluation run.")
        items.append(
            ComparisonItemSchema(
                item_id=str(run.id),
                source_type="evaluation_run",
                model_id=run.model_id,
                model_architecture=run.model_architecture,
                checkpoint_identity=f"sha256:{run.checkpoint_sha256[:16]}...",
                dataset_id=run.dataset_id,
                dataset_sha256=run.dataset_sha256 or None,
                num_classes=run.num_classes,
                split_protocol=run.split_protocol,
                input_preprocessing=run.preprocessing,
                evaluation_split=run.evaluation_split,
                stochastic_val_aug=run.stochastic_val_aug,
                accuracy=run.accuracy,
                macro_f1=run.macro_f1,
                roc_auc=run.roc_auc,
                sensitivity=run.sensitivity,
                specificity=run.specificity,
                metric_caveat=str(
                    run.metrics_payload.get("metric_caveat", "User-evaluated dataset run.")
                ),
            )
        )

    for bench_id in dict.fromkeys(payload.historical_benchmark_ids):
        bench = bench_map.get(bench_id)
        if bench is None:
            raise ResourceNotFoundError(f"Unknown historical benchmark '{bench_id}'.")
        items.append(
            ComparisonItemSchema(
                item_id=bench.benchmark_id,
                source_type="historical_benchmark",
                model_id=bench.benchmark_id,
                model_architecture=bench.model_architecture,
                checkpoint_identity=bench.checkpoint_identity,
                dataset_id=bench.dataset_id,
                dataset_sha256=None,
                num_classes=bench.num_classes,
                split_protocol=bench.split_protocol,
                input_preprocessing=bench.input_preprocessing,
                evaluation_split=bench.evaluation_split,
                stochastic_val_aug=bench.stochastic_val_aug,
                accuracy=bench.metrics.get("accuracy"),
                macro_f1=bench.metrics.get("macro_f1"),
                roc_auc=bench.metrics.get("roc_auc"),
                sensitivity=bench.metrics.get("sensitivity"),
                specificity=bench.metrics.get("specificity"),
                metric_caveat=bench.metric_caveat,
            )
        )

    incompatible_pairs: List[IncompatiblePairSchema] = []
    all_reasons: List[str] = []
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            reasons = _diff_reasons(items[i], items[j])
            if reasons:
                incompatible_pairs.append(
                    IncompatiblePairSchema(
                        reference_item_id=items[i].item_id,
                        other_item_id=items[j].item_id,
                        reasons=reasons,
                    )
                )
                for r in reasons:
                    if r not in all_reasons:
                        all_reasons.append(r)

    grouped: Dict[Tuple[object, ...], List[ComparisonItemSchema]] = {}
    for item in items:
        grouped.setdefault(_protocol_signature(item), []).append(item)

    comparable_groups: List[ProtocolComparisonGroup] = []
    for sig, group_items in grouped.items():
        ranked = sorted(
            group_items,
            key=lambda x: (x.accuracy if x.accuracy is not None else -1.0),
            reverse=True,
        )
        hash_tag = str(sig[1])[:12] if sig[1] else "unhashed"
        key_str = f"{sig[0]}#{hash_tag}|{sig[2]}cls|{sig[3]}|{sig[4]}|{sig[5]}|stoch_val={sig[6]}"
        comparable_groups.append(
            ProtocolComparisonGroup(
                protocol_key=key_str,
                dataset_id=str(sig[0]),
                dataset_sha256=str(sig[1]) if sig[1] else None,
                num_classes=int(sig[2]),
                split_protocol=str(sig[3]),
                input_preprocessing=str(sig[4]),
                evaluation_split=str(sig[5]),
                stochastic_val_aug=bool(sig[6]),
                ranked_runs=ranked,
            )
        )

    return ComparisonResponseSchema(
        request_id=request_id,
        total_items=len(items),
        overall_comparable=(len(incompatible_pairs) == 0 and len(comparable_groups) == 1),
        incompatibility_reasons=all_reasons,
        incompatible_pairs=incompatible_pairs,
        comparable_groups=comparable_groups,
        disclaimer=RESEARCH_DISCLAIMER,
    )
