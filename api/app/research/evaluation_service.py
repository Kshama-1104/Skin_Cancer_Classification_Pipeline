"""Dataset evaluation service wrapping registered PyTorch models and scikit-learn metrics."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import time
from typing import Callable, Dict, List, Optional, Tuple
import uuid

import numpy as np
from PIL import Image
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    precision_recall_fscore_support,
    roc_auc_score,
    roc_curve,
)
from sklearn.preprocessing import label_binarize
import torch
import torch.nn as nn

from api.app.core.config import RESEARCH_DISCLAIMER, Settings
from api.app.core.exceptions import ValidationApiError
from api.app.research.enhancement_service import ArtifactWriteSpec, JobCancelledSignal
from api.app.research.schemas import (
    EvaluationMetricsPayload,
    EvaluationProtocolInput,
    ROCCurveSchema,
)
from api.app.research.security import StagedLabeledDataset
from api.app.services.legacy_bridge import load_inference_utils
from api.app.services.model_registry import RegisteredModel
from skin_cancer_pipeline.experiment.visualization import render_confusion_matrix_svg


def _resolve_binary_positive_index(
    classes: List[str],
    positive_class: Optional[str],
    negative_class: Optional[str],
) -> Optional[Tuple[int, int]]:
    """Determine (negative_idx, positive_idx) when `len(classes) == 2`."""
    if len(classes) != 2:
        return None
    lower_map = {c.lower(): idx for idx, c in enumerate(classes)}
    if positive_class is not None:
        pos_key = positive_class.strip().lower()
        if pos_key not in lower_map:
            raise ValidationApiError(
                f"Configured positive_class '{positive_class}' not found in dataset classes {classes}."
            )
        pos_idx = lower_map[pos_key]
        neg_idx = 1 - pos_idx
        if negative_class is not None and negative_class.strip().lower() != classes[neg_idx].lower():
            raise ValidationApiError(
                f"Configured negative_class '{negative_class}' does not match remaining class '{classes[neg_idx]}'."
            )
        return neg_idx, pos_idx

    if "malignant" in lower_map and "benign" in lower_map:
        return lower_map["benign"], lower_map["malignant"]
    return 0, 1


def _downsample_roc_points(
    fpr: np.ndarray,
    tpr: np.ndarray,
    thresholds: np.ndarray,
    max_points: int = 200,
) -> Tuple[List[float], List[float], List[float]]:
    if len(fpr) > max_points:
        indices = np.linspace(0, len(fpr) - 1, max_points, dtype=int)
        fpr = fpr[indices]
        tpr = tpr[indices]
        thresholds = thresholds[indices]
    cleaned_thresh = [
        round(float(t), 6) if np.isfinite(t) else (1.0 if t > 0 else 0.0)
        for t in thresholds
    ]
    return (
        [round(float(x), 6) for x in fpr],
        [round(float(x), 6) for x in tpr],
        cleaned_thresh,
    )


def execute_evaluation_job(
    *,
    job_id: uuid.UUID,
    registered_model: RegisteredModel,
    dataset: StagedLabeledDataset,
    protocol: EvaluationProtocolInput,
    settings: Settings,
    check_cancelled: Callable[[], bool],
    on_progress: Callable[[float, str], None],
) -> tuple[EvaluationMetricsPayload, List[ArtifactWriteSpec]]:
    """Evaluate a verified server-side checkpoint on a staged `<class>/<image>` dataset."""
    spec = registered_model.spec
    utils = load_inference_utils(settings.deploy_dir)
    classes = dataset.classes
    total = len(dataset.samples)
    binary_indices = _resolve_binary_positive_index(
        classes,
        protocol.positive_class,
        protocol.negative_class,
    )

    y_true: List[int] = []
    y_pred: List[int] = []
    y_prob: List[List[float]] = []
    criterion = nn.CrossEntropyLoss()
    total_loss = 0.0

    t0 = time.perf_counter()
    registered_model.module.eval()
    with torch.no_grad():
        for idx, (img_path, label_idx) in enumerate(dataset.samples, start=1):
            if check_cancelled():
                raise JobCancelledSignal("Model evaluation cancelled.")

            with Image.open(img_path) as img:
                tensor = utils.preprocess_pil_image(img, spec.preprocess_cfg).to(registered_model.device)
            logits = registered_model.module(tensor)
            if not isinstance(logits, torch.Tensor):
                raise ValidationApiError("Model returned invalid non-tensor logits during evaluation.")
            if logits.ndim == 1:
                logits = logits.unsqueeze(0)
            if not bool(torch.isfinite(logits).all()):
                raise ValidationApiError("Model produced non-finite (NaN or infinite) output logits during evaluation.")
            if logits.size(-1) != len(classes):
                raise ValidationApiError("Model output logit dimension does not match dataset class count.")
            target_t = torch.tensor([label_idx], dtype=torch.long, device=logits.device)
            total_loss += float(criterion(logits, target_t).item())

            probs = torch.softmax(logits, dim=1)[0].cpu().numpy()
            y_true.append(label_idx)
            y_pred.append(int(np.argmax(probs)))
            y_prob.append(probs.tolist())

            if idx % 5 == 0 or idx == total:
                on_progress(round((idx / max(total, 1)) * 90.0, 2), f"evaluated {idx}/{total} images")

    elapsed_sec = round(time.perf_counter() - t0, 6)
    y_true_arr = np.asarray(y_true, dtype=np.int64)
    y_pred_arr = np.asarray(y_pred, dtype=np.int64)
    y_prob_arr = np.asarray(y_prob, dtype=np.float64)

    acc = float(accuracy_score(y_true_arr, y_pred_arr))
    macro_p, macro_r, macro_f1, _ = precision_recall_fscore_support(
        y_true_arr, y_pred_arr, average="macro", zero_division=0
    )
    weight_p, weight_r, weight_f1, _ = precision_recall_fscore_support(
        y_true_arr, y_pred_arr, average="weighted", zero_division=0
    )
    cm_arr = confusion_matrix(y_true_arr, y_pred_arr, labels=list(range(len(classes))))
    report_dict = classification_report(
        y_true_arr,
        y_pred_arr,
        labels=list(range(len(classes))),
        target_names=classes,
        output_dict=True,
        zero_division=0,
    )

    roc_auc: Optional[float] = None
    sensitivity: Optional[float] = None
    specificity: Optional[float] = None
    roc_curve_data: Optional[ROCCurveSchema] = None

    unique_labels = set(y_true)
    if len(unique_labels) == len(classes) and len(classes) >= 2:
        if len(classes) == 2 and binary_indices is not None:
            neg_idx, pos_idx = binary_indices
            y_bin_pos = (y_true_arr == pos_idx).astype(np.int64)
            pos_scores = y_prob_arr[:, pos_idx]
            roc_auc = round(float(roc_auc_score(y_bin_pos, pos_scores)), 6)
            fpr, tpr, thresholds = roc_curve(y_bin_pos, pos_scores)
            fpr_list, tpr_list, thresh_list = _downsample_roc_points(fpr, tpr, thresholds)
            roc_curve_data = ROCCurveSchema(
                positive_class=classes[pos_idx],
                negative_class=classes[neg_idx],
                fpr=fpr_list,
                tpr=tpr_list,
                thresholds=thresh_list,
            )

            tp = int(cm_arr[pos_idx, pos_idx])
            fn = int(cm_arr[pos_idx, neg_idx])
            tn = int(cm_arr[neg_idx, neg_idx])
            fp = int(cm_arr[neg_idx, pos_idx])
            sensitivity = round(tp / (tp + fn), 6) if (tp + fn) > 0 else None
            specificity = round(tn / (tn + fp), 6) if (tn + fp) > 0 else None
        else:
            y_bin = label_binarize(y_true_arr, classes=list(range(len(classes))))
            roc_auc = round(
                float(roc_auc_score(y_bin, y_prob_arr, average="macro", multi_class="ovr")), 6
            )

    eval_run_id = uuid.uuid4()
    caveat = (
        "Computed cleanly without test-time augmentation over a user-supplied dataset. "
        "Validate independent test split provenance before treating these metrics as held-out test accuracy."
    )
    if protocol.evaluation_split != "test":
        caveat = (
            f"Evaluated on `{protocol.evaluation_split}` split without TTA; "
            "this is not an independent held-out test set claim."
        )

    payload = EvaluationMetricsPayload(
        evaluation_run_id=eval_run_id,
        model_id=spec.model_id,
        model_architecture=spec.architecture,
        checkpoint_sha256=spec.actual_sha256,
        dataset_sha256=dataset.dataset_sha256,
        protocol=protocol,
        num_samples=total,
        classes=classes,
        class_support=dataset.class_counts,
        average_loss=round(total_loss / max(total, 1), 6),
        accuracy=round(acc, 6),
        macro_precision=round(float(macro_p), 6),
        macro_recall=round(float(macro_r), 6),
        macro_f1=round(float(macro_f1), 6),
        weighted_precision=round(float(weight_p), 6),
        weighted_recall=round(float(weight_r), 6),
        weighted_f1=round(float(weight_f1), 6),
        roc_auc=roc_auc,
        sensitivity=sensitivity,
        specificity=specificity,
        roc_curve=roc_curve_data,
        confusion_matrix=cm_arr.tolist(),
        classification_report=report_dict,
        inference_seconds=elapsed_sec,
        metric_caveat=caveat,
        disclaimer=RESEARCH_DISCLAIMER,
    )

    with tempfile.TemporaryDirectory(prefix="eval_art_") as tmp_dir:
        cm_path = render_confusion_matrix_svg(
            cm_arr.tolist(),
            classes,
            Path(tmp_dir) / "confusion_matrix.svg",
            title=f"{spec.model_id} Confusion Matrix",
        )
        cm_svg_bytes = cm_path.read_bytes()
    report_bytes = json.dumps(payload.model_dump(mode="json"), indent=2).encode("utf-8")
    artifacts = [
        ArtifactWriteSpec(
            artifact_type="evaluation_report_json",
            filename="evaluation_report.json",
            content_type="application/json",
            data=report_bytes,
        ),
        ArtifactWriteSpec(
            artifact_type="confusion_matrix_svg",
            filename="confusion_matrix.svg",
            content_type="image/svg+xml",
            data=cm_svg_bytes,
        ),
    ]
    return payload, artifacts
