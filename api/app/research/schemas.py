"""Validated Pydantic v2 schemas for Phase 3 Research API endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
import uuid

from pydantic import BaseModel, ConfigDict, Field


# ---------------------------------------------------------------------------
# Image Enhancement Schemas
# ---------------------------------------------------------------------------


class EnhancementParametersInput(BaseModel):
    """Exact 11 enhancement parameters matching `skin_cancer_pipeline/optimization/enhancement.py`."""

    model_config = ConfigDict(extra="forbid")

    clahe_prob: float = Field(default=0.0, ge=0.0, le=1.0)
    clahe_clip: float = Field(default=2.0, ge=1.0, le=8.0)
    clahe_tile_size: Literal[8, 16, 32] = Field(default=8)
    brightness: float = Field(default=1.0, ge=0.5, le=1.7)
    contrast: float = Field(default=1.0, ge=0.5, le=1.7)
    saturation: float = Field(default=1.0, ge=0.5, le=1.7)
    hue: float = Field(default=0.0, ge=-0.2, le=0.2)
    blur_sigma: float = Field(default=0.0, ge=0.0, le=3.0)
    sharpen: float = Field(default=0.0, ge=0.0, le=2.0)
    noise_std: float = Field(default=0.0, ge=0.0, le=0.05)
    unsharp_prob: float = Field(default=0.0, ge=0.0, le=1.0)


class ImageQualityMetricsSchema(BaseModel):
    """No-reference grayscale quality metrics from `compute_image_quality_metrics`."""

    entropy: float
    contrast: float
    edge_strength: float


class EnhancementPresetSchema(BaseModel):
    """Verified HPO preset stored in the repository."""

    preset_id: str
    name: str
    source_artifact: str
    parameter_dimensions: int
    parameters: EnhancementParametersInput
    reported_fitness_subset: Optional[float] = None
    reported_fitness_full: Optional[float] = None
    notes: str


class EnhancementPresetsResponse(BaseModel):
    presets: List[EnhancementPresetSchema]
    disclaimer: str


class EnhancementSingleResponse(BaseModel):
    """Response for deterministic single-image HSV/RGB enhancement."""

    request_id: str
    preset_id: Optional[str] = None
    seed: int
    implementation: str
    image_width: int
    image_height: int
    output_format: Literal["PNG"] = "PNG"
    content_type: str = "image/png"
    parameters_applied: EnhancementParametersInput
    input_metrics: ImageQualityMetricsSchema
    output_metrics: ImageQualityMetricsSchema
    enhanced_image_base64: str
    execution_time_ms: float
    disclaimer: str


# ---------------------------------------------------------------------------
# Optimization Schemas
# ---------------------------------------------------------------------------


OptimizationAlgorithmName = Literal[
    "pso",
    "gwo",
    "woa",
    "ga",
    "hho",
    "hybrid_sequential",
    "hybrid_adaptive",
]


class OptimizationAlgorithmInfo(BaseModel):
    algorithm: str
    category: str
    description: str
    supports_stagnation_patience: bool


class OptimizationAlgorithmsResponse(BaseModel):
    algorithms: List[OptimizationAlgorithmInfo]
    search_space_dimensions: int
    fitness_weights: Dict[str, float]
    limits: Dict[str, int]
    excluded_operations: List[str]


class OptimizationRequestParameters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    algorithm: OptimizationAlgorithmName = "hybrid_adaptive"
    pop_size: int = Field(default=6, ge=4, le=100)
    max_iter: int = Field(default=5, ge=1, le=100)
    seed: int = Field(default=42, ge=0, le=2_147_483_647)
    stagnation_patience: int = Field(default=2, ge=1, le=20)
    eval_max_side: int = Field(default=128, ge=32, le=512)
    include_sensitivity: bool = False
    sensitivity_param: Literal[
        "clahe_prob",
        "clahe_clip",
        "clahe_tile",
        "brightness",
        "contrast",
        "saturation",
        "hue",
        "blur_sigma",
        "sharpen",
        "noise_std",
        "unsharp_prob",
    ] = "clahe_clip"


# ---------------------------------------------------------------------------
# Evaluation Schemas
# ---------------------------------------------------------------------------


class EvaluationProtocolInput(BaseModel):
    """Required scientific protocol metadata describing an evaluation dataset."""

    model_config = ConfigDict(extra="forbid")

    dataset_id: str = Field(..., min_length=1, max_length=120)
    evaluation_split: Literal["val", "test", "user_eval"] = "user_eval"
    split_protocol: str = Field(default="user_uploaded_eval", min_length=1, max_length=80)
    preprocessing: str = Field(default="resize_crop_256_to_224_imagenet", min_length=1, max_length=160)
    stochastic_val_aug: bool = False
    positive_class: Optional[str] = Field(default=None, max_length=64)
    negative_class: Optional[str] = Field(default=None, max_length=64)
    notes: str = Field(default="", max_length=300)


class ROCCurveSchema(BaseModel):
    positive_class: str
    negative_class: str
    fpr: List[float]
    tpr: List[float]
    thresholds: List[float]


class EvaluationMetricsPayload(BaseModel):
    evaluation_run_id: uuid.UUID
    model_id: str
    model_architecture: str
    checkpoint_sha256: str
    dataset_sha256: str
    protocol: EvaluationProtocolInput
    num_samples: int
    classes: List[str]
    class_support: Dict[str, int]
    average_loss: Optional[float] = None
    accuracy: float
    macro_precision: float
    macro_recall: float
    macro_f1: float
    weighted_precision: float
    weighted_recall: float
    weighted_f1: float
    roc_auc: Optional[float] = None
    sensitivity: Optional[float] = None
    specificity: Optional[float] = None
    roc_curve: Optional[ROCCurveSchema] = None
    confusion_matrix: List[List[int]]
    classification_report: Dict[str, Any]
    inference_seconds: float
    metric_caveat: str
    disclaimer: str


# ---------------------------------------------------------------------------
# Comparison & Benchmarks Schemas
# ---------------------------------------------------------------------------


class HistoricalBenchmarkEntry(BaseModel):
    benchmark_id: str
    track: str
    dataset_id: str
    num_classes: int
    split_protocol: str
    input_preprocessing: str
    evaluation_split: str
    stochastic_val_aug: bool
    model_architecture: str
    checkpoint_identity: str
    checkpoint_available_locally: bool
    source_reference: str
    metrics: Dict[str, Optional[float]]
    metric_caveat: str


class BenchmarksResponse(BaseModel):
    count: int
    benchmarks: List[HistoricalBenchmarkEntry]
    non_comparability_policy: str
    disclaimer: str


class ComparisonRequestSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evaluation_run_ids: List[uuid.UUID] = Field(default_factory=list, max_length=25)
    historical_benchmark_ids: List[str] = Field(default_factory=list, max_length=25)


class ComparisonItemSchema(BaseModel):
    item_id: str
    source_type: Literal["evaluation_run", "historical_benchmark"]
    model_id: str
    model_architecture: str
    checkpoint_identity: str
    dataset_id: str
    dataset_sha256: Optional[str] = None
    num_classes: int
    split_protocol: str
    input_preprocessing: str
    evaluation_split: str
    stochastic_val_aug: bool
    accuracy: Optional[float] = None
    macro_f1: Optional[float] = None
    roc_auc: Optional[float] = None
    sensitivity: Optional[float] = None
    specificity: Optional[float] = None
    metric_caveat: str


class IncompatiblePairSchema(BaseModel):
    reference_item_id: str
    other_item_id: str
    reasons: List[str]


class ProtocolComparisonGroup(BaseModel):
    protocol_key: str
    dataset_id: str
    dataset_sha256: Optional[str] = None
    num_classes: int
    split_protocol: str
    input_preprocessing: str
    evaluation_split: str
    stochastic_val_aug: bool
    ranked_runs: List[ComparisonItemSchema]


class ComparisonResponseSchema(BaseModel):
    request_id: str
    total_items: int
    overall_comparable: bool
    incompatibility_reasons: List[str]
    incompatible_pairs: List[IncompatiblePairSchema]
    comparable_groups: List[ProtocolComparisonGroup]
    disclaimer: str


# ---------------------------------------------------------------------------
# Jobs & Artifacts Schemas
# ---------------------------------------------------------------------------


class ResearchArtifactSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    job_id: uuid.UUID
    artifact_type: str
    filename: str
    content_type: str
    size_bytes: int
    sha256_checksum: str
    created_at: datetime
    expires_at: Optional[datetime] = None


class JobSubmissionResponse(BaseModel):
    job_id: uuid.UUID
    job_type: str
    status: str
    request_id: str
    created_at: datetime
    status_url: str
    results_url: str


class JobStatusResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    job_type: str
    status: str
    progress_percent: float
    current_stage: Optional[str] = None
    cancel_requested: bool
    worker_id: Optional[str] = None
    worker_pid: Optional[int] = None
    attempt_count: int
    max_attempts: int = 2
    parameters: Dict[str, Any]
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    execution_duration_ms: Optional[float] = None
    created_at: datetime
    started_at: Optional[datetime] = None
    heartbeat_at: Optional[datetime] = None
    lease_expires_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    artifacts: List[ResearchArtifactSchema] = Field(default_factory=list)


class JobResultsResponse(BaseModel):
    job_id: uuid.UUID
    job_type: str
    status: str
    result_summary: Dict[str, Any]
    artifacts: List[ResearchArtifactSchema]
    execution_duration_ms: Optional[float] = None
    completed_at: Optional[datetime] = None
    disclaimer: str


class JobCancelResponse(BaseModel):
    job_id: uuid.UUID
    status: str
    cancel_requested: bool
    message: str
