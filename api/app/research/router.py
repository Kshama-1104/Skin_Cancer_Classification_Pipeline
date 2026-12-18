"""Versioned FastAPI router for Phase 3 Research API services."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Dict, Optional
import uuid

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile, status
from fastapi.concurrency import iterate_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session

from api.app.auth.rate_limit import extract_client_ip, get_rate_limiter
from api.app.core.config import RESEARCH_DISCLAIMER, Settings
from api.app.core.exceptions import ApiBaseError, ConflictError, ValidationApiError
from api.app.core.logging import get_logger
from api.app.db.session import get_db
from api.app.dependencies.model_dependencies import (
    get_app_settings,
    get_image_service,
    get_model_registry,
)
from api.app.research.comparison_service import (
    compare_runs_and_benchmarks,
    get_benchmarks_catalog,
)
from api.app.research.dependencies import (
    ResearchPrincipal,
    get_research_job_manager,
    require_research_principal,
)
from api.app.research.enhancement_service import (
    enhance_single_image,
    get_presets_response,
    resolve_enhancement_parameters,
)
from api.app.research.job_manager import ResearchJobManager
from api.app.research.optimization_service import get_algorithms_metadata
from api.app.research.schemas import (
    BenchmarksResponse,
    ComparisonRequestSchema,
    ComparisonResponseSchema,
    EnhancementParametersInput,
    EnhancementPresetsResponse,
    EnhancementSingleResponse,
    EvaluationProtocolInput,
    JobCancelResponse,
    JobResultsResponse,
    JobStatusResponse,
    JobSubmissionResponse,
    OptimizationAlgorithmsResponse,
    OptimizationRequestParameters,
    ResearchArtifactSchema,
)
from api.app.research.security import (
    preflight_validate_image_zip,
    sanitize_identifier,
)
from api.app.schemas.errors import ErrorResponse
from api.app.services.image_service import ImageValidationService
from api.app.services.model_registry import ModelRegistry
from api.app.usage.service import UsageService


LOGGER = get_logger("research_router")
router = APIRouter(prefix="/research", tags=["Research"])


def _enforce_compute_rate_limit(
    request: Request,
    *,
    principal: ResearchPrincipal,
    settings: Settings,
) -> None:
    if not settings.research_rate_limit_enabled:
        return
    limiter = getattr(request.app.state, "research_rate_limiter", None) or get_rate_limiter(request)
    if limiter is None:
        return
    client_host = extract_client_ip(request, settings=settings)
    limiter.check(
        bucket="research_compute",
        client_key=f"{principal.user.id}:{client_host}",
        limit=settings.research_rate_limit_requests,
        window_seconds=settings.research_rate_limit_window_seconds,
    )


def _parse_enhancement_params(
    *,
    settings: Settings,
    preset_id: Optional[str],
    params_json: Optional[str],
    overrides: Dict[str, Any],
) -> tuple[EnhancementParametersInput, Optional[str]]:
    clean_preset = preset_id.strip() if preset_id and preset_id.strip() else None
    non_null_overrides = {k: v for k, v in overrides.items() if v is not None}

    params_input: Optional[EnhancementParametersInput] = None
    if params_json and params_json.strip():
        if non_null_overrides:
            raise ValidationApiError("Provide either `params_json` or individual parameter form fields, not both.")
        try:
            raw_obj = json.loads(params_json)
            params_input = EnhancementParametersInput.model_validate(raw_obj)
        except (json.JSONDecodeError, ValidationError) as exc:
            raise ValidationApiError("Invalid enhancement parameters payload.") from exc
    elif non_null_overrides:
        try:
            params_input = EnhancementParametersInput.model_validate(non_null_overrides)
        except ValidationError as exc:
            raise ValidationApiError("One or more enhancement parameters are outside allowed bounds.") from exc

    return resolve_enhancement_parameters(
        settings=settings,
        preset_id=clean_preset,
        params_input=params_input,
    )


def _record_research_usage(
    request: Request,
    *,
    principal: ResearchPrincipal,
    operation_type: str,
    model_id: Optional[str],
    job_id: Optional[uuid.UUID],
    response_status: int,
    duration_ms: Optional[float],
    usage_units: int,
) -> None:
    session_factory = getattr(request.app.state, "session_factory", None)
    if session_factory is None:
        return
    UsageService.record_request(
        session_factory,
        request_id=getattr(request.state, "request_id", "unknown"),
        user_id=principal.user.id,
        api_key_id=principal.api_key.id if principal.api_key else None,
        endpoint=request.url.path,
        operation_type=operation_type,
        model_id=model_id,
        job_id=job_id,
        http_method=request.method,
        response_status=response_status,
        inference_time_ms=duration_ms,
        usage_units=usage_units,
    )


@router.get(
    "/enhancement/presets",
    response_model=EnhancementPresetsResponse,
    summary="List verified repository HPO image enhancement presets",
)
def list_enhancement_presets(
    principal: ResearchPrincipal = Depends(require_research_principal("research:read")),
    settings: Settings = Depends(get_app_settings),
) -> EnhancementPresetsResponse:
    del principal
    return get_presets_response(settings)


@router.post(
    "/enhancement",
    response_model=EnhancementSingleResponse,
    responses={
        400: {"model": ErrorResponse},
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        413: {"model": ErrorResponse},
        415: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
    summary="Run deterministic 11-parameter HSV/RGB image enhancement on one image",
)
async def enhance_image_endpoint(
    request: Request,
    image: UploadFile = File(..., description="Input dermatological image (PNG, JPG, JPEG, WEBP)."),
    preset_id: Optional[str] = Form(default=None),
    params_json: Optional[str] = Form(default=None),
    seed: int = Form(default=42, ge=0, le=2_147_483_647),
    clahe_prob: Optional[float] = Form(default=None),
    clahe_clip: Optional[float] = Form(default=None),
    clahe_tile_size: Optional[int] = Form(default=None),
    brightness: Optional[float] = Form(default=None),
    contrast: Optional[float] = Form(default=None),
    saturation: Optional[float] = Form(default=None),
    hue: Optional[float] = Form(default=None),
    blur_sigma: Optional[float] = Form(default=None),
    sharpen: Optional[float] = Form(default=None),
    noise_std: Optional[float] = Form(default=None),
    unsharp_prob: Optional[float] = Form(default=None),
    principal: ResearchPrincipal = Depends(require_research_principal("research:execute")),
    settings: Settings = Depends(get_app_settings),
    image_service: ImageValidationService = Depends(get_image_service),
) -> EnhancementSingleResponse:
    request_id = getattr(request.state, "request_id", "unknown")
    response_status = 200
    elapsed_ms: Optional[float] = None
    used_model_id: Optional[str] = None
    try:
        _enforce_compute_rate_limit(request, principal=principal, settings=settings)
        params_schema, resolved_preset = _parse_enhancement_params(
            settings=settings,
            preset_id=preset_id,
            params_json=params_json,
            overrides={
                "clahe_prob": clahe_prob,
                "clahe_clip": clahe_clip,
                "clahe_tile_size": clahe_tile_size,
                "brightness": brightness,
                "contrast": contrast,
                "saturation": saturation,
                "hue": hue,
                "blur_sigma": blur_sigma,
                "sharpen": sharpen,
                "noise_std": noise_std,
                "unsharp_prob": unsharp_prob,
            },
        )
        used_model_id = resolved_preset or "enhancement_11d"
        raw_bytes = await image.read(settings.max_upload_bytes + 1)
        validated = image_service.validate_and_decode(filename=image.filename, raw_bytes=raw_bytes)
        result = await asyncio.to_thread(
            enhance_single_image,
            image=validated.image,
            params_schema=params_schema,
            preset_id=resolved_preset,
            seed=seed,
            request_id=request_id,
        )
        elapsed_ms = result.execution_time_ms
        return result
    except ApiBaseError as exc:
        response_status = exc.status_code
        raise
    except Exception:
        response_status = 500
        raise
    finally:
        _record_research_usage(
            request,
            principal=principal,
            operation_type="enhancement_single",
            model_id=used_model_id,
            job_id=None,
            response_status=response_status,
            duration_ms=elapsed_ms,
            usage_units=1,
        )


@router.post(
    "/enhancement/batch",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobSubmissionResponse,
    summary="Submit an asynchronous batch ZIP enhancement job",
)
async def submit_batch_enhancement(
    request: Request,
    archive: UploadFile = File(..., description="ZIP archive of PNG/JPG/JPEG/WEBP images."),
    preset_id: Optional[str] = Form(default=None),
    params_json: Optional[str] = Form(default=None),
    seed: int = Form(default=42, ge=0, le=2_147_483_647),
    principal: ResearchPrincipal = Depends(require_research_principal("research:execute")),
    settings: Settings = Depends(get_app_settings),
    image_service: ImageValidationService = Depends(get_image_service),
    job_manager: ResearchJobManager = Depends(get_research_job_manager),
) -> JobSubmissionResponse:
    request_id = getattr(request.state, "request_id", "unknown")
    t0 = time.perf_counter()
    response_status = status.HTTP_202_ACCEPTED
    job_id: Optional[uuid.UUID] = None
    resolved_preset: Optional[str] = None
    image_count = 1
    try:
        _enforce_compute_rate_limit(request, principal=principal, settings=settings)
        params_schema, resolved_preset = _parse_enhancement_params(
            settings=settings,
            preset_id=preset_id,
            params_json=params_json,
            overrides={},
        )
        raw_zip = await archive.read(settings.research_max_archive_bytes + 1)
        summary = await asyncio.to_thread(
            preflight_validate_image_zip,
            raw_zip_bytes=raw_zip,
            image_service=image_service,
            settings=settings,
            max_files=settings.research_max_archive_files,
        )
        image_count = summary.file_count

        job = await asyncio.to_thread(
            job_manager.submit_job,
            user=principal.user,
            api_key_id=principal.api_key.id if principal.api_key else None,
            request_id=request_id,
            job_type="enhancement_batch",
            parameters={
                "preset_id": resolved_preset,
                "seed": seed,
                "parameters": params_schema.model_dump(),
                "image_count": image_count,
            },
            staged_input_bytes=raw_zip,
        )
        job_id = job.id
        return JobSubmissionResponse(
            job_id=job.id,
            job_type=job.job_type,
            status=job.status,
            request_id=request_id,
            created_at=job.created_at,
            status_url=f"{settings.api_v1_prefix}/research/jobs/{job.id}",
            results_url=f"{settings.api_v1_prefix}/research/jobs/{job.id}/results",
        )
    except ApiBaseError as exc:
        response_status = exc.status_code
        raise
    except Exception:
        response_status = 500
        raise
    finally:
        _record_research_usage(
            request,
            principal=principal,
            operation_type="enhancement_batch_submit",
            model_id=resolved_preset or "enhancement_11d",
            job_id=job_id,
            response_status=response_status,
            duration_ms=round((time.perf_counter() - t0) * 1000.0, 3),
            usage_units=image_count if job_id is not None else 1,
        )


@router.get(
    "/optimization/algorithms",
    response_model=OptimizationAlgorithmsResponse,
    summary="List supported metaheuristic optimization algorithms and bounds",
)
def list_optimization_algorithms(
    principal: ResearchPrincipal = Depends(require_research_principal("research:read")),
    settings: Settings = Depends(get_app_settings),
) -> OptimizationAlgorithmsResponse:
    del principal
    return get_algorithms_metadata(settings)


@router.post(
    "/optimization",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobSubmissionResponse,
    summary="Submit a bounded asynchronous hybrid metaheuristic optimization job",
)
async def submit_optimization_job(
    request: Request,
    archive: UploadFile = File(..., description="ZIP archive of sample images for no-reference fitness optimization."),
    algorithm: str = Form(default="hybrid_adaptive"),
    pop_size: int = Form(default=6),
    max_iter: int = Form(default=5),
    seed: int = Form(default=42),
    stagnation_patience: int = Form(default=2),
    eval_max_side: int = Form(default=128),
    include_sensitivity: bool = Form(default=False),
    sensitivity_param: str = Form(default="clahe_clip"),
    principal: ResearchPrincipal = Depends(require_research_principal("research:execute")),
    settings: Settings = Depends(get_app_settings),
    image_service: ImageValidationService = Depends(get_image_service),
    job_manager: ResearchJobManager = Depends(get_research_job_manager),
) -> JobSubmissionResponse:
    request_id = getattr(request.state, "request_id", "unknown")
    t0 = time.perf_counter()
    response_status = status.HTTP_202_ACCEPTED
    job_id: Optional[uuid.UUID] = None
    algo_name = algorithm.strip().lower()
    units = 1
    try:
        _enforce_compute_rate_limit(request, principal=principal, settings=settings)
        try:
            opt_params = OptimizationRequestParameters(
                algorithm=algo_name,  # type: ignore[arg-type]
                pop_size=pop_size,
                max_iter=max_iter,
                seed=seed,
                stagnation_patience=stagnation_patience,
                eval_max_side=eval_max_side,
                include_sensitivity=include_sensitivity,
                sensitivity_param=sensitivity_param,  # type: ignore[arg-type]
            )
        except ValidationError as exc:
            raise ValidationApiError("Invalid optimization parameters.") from exc

        if opt_params.pop_size > settings.research_max_pop_size:
            raise ValidationApiError(
                f"pop_size ({opt_params.pop_size}) exceeds maximum allowed ({settings.research_max_pop_size})."
            )
        if opt_params.max_iter > settings.research_max_iterations:
            raise ValidationApiError(
                f"max_iter ({opt_params.max_iter}) exceeds maximum allowed ({settings.research_max_iterations})."
            )

        raw_zip = await archive.read(settings.research_max_archive_bytes + 1)
        summary = await asyncio.to_thread(
            preflight_validate_image_zip,
            raw_zip_bytes=raw_zip,
            image_service=image_service,
            settings=settings,
            max_files=settings.research_max_opt_images,
        )
        units = max(1, opt_params.pop_size * opt_params.max_iter * summary.file_count)

        job = await asyncio.to_thread(
            job_manager.submit_job,
            user=principal.user,
            api_key_id=principal.api_key.id if principal.api_key else None,
            request_id=request_id,
            job_type="optimization",
            parameters=opt_params.model_dump(),
            staged_input_bytes=raw_zip,
        )
        job_id = job.id
        return JobSubmissionResponse(
            job_id=job.id,
            job_type=job.job_type,
            status=job.status,
            request_id=request_id,
            created_at=job.created_at,
            status_url=f"{settings.api_v1_prefix}/research/jobs/{job.id}",
            results_url=f"{settings.api_v1_prefix}/research/jobs/{job.id}/results",
        )
    except ApiBaseError as exc:
        response_status = exc.status_code
        raise
    except Exception:
        response_status = 500
        raise
    finally:
        _record_research_usage(
            request,
            principal=principal,
            operation_type="optimization_submit",
            model_id=algo_name,
            job_id=job_id,
            response_status=response_status,
            duration_ms=round((time.perf_counter() - t0) * 1000.0, 3),
            usage_units=units if job_id is not None else 1,
        )


@router.post(
    "/evaluate",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobSubmissionResponse,
    summary="Submit an asynchronous dataset evaluation job for a verified registered model",
)
async def submit_evaluation_job(
    request: Request,
    archive: UploadFile = File(..., description="ZIP archive organized as `<class_name>/<image>` folders."),
    model_id: Optional[str] = Form(default=None),
    dataset_id: str = Form(...),
    evaluation_split: str = Form(default="user_eval"),
    split_protocol: str = Form(default="user_uploaded_eval"),
    preprocessing: Optional[str] = Form(default=None),
    stochastic_val_aug: bool = Form(default=False),
    positive_class: Optional[str] = Form(default=None),
    negative_class: Optional[str] = Form(default=None),
    notes: str = Form(default=""),
    principal: ResearchPrincipal = Depends(require_research_principal("research:execute")),
    settings: Settings = Depends(get_app_settings),
    image_service: ImageValidationService = Depends(get_image_service),
    model_registry: ModelRegistry = Depends(get_model_registry),
    job_manager: ResearchJobManager = Depends(get_research_job_manager),
) -> JobSubmissionResponse:
    request_id = getattr(request.state, "request_id", "unknown")
    t0 = time.perf_counter()
    response_status = status.HTTP_202_ACCEPTED
    job_id: Optional[uuid.UUID] = None
    target_model_id = model_id.strip() if model_id and model_id.strip() else None
    sample_count = 1
    try:
        _enforce_compute_rate_limit(request, principal=principal, settings=settings)
        registered = model_registry.get_verified(target_model_id)
        target_model_id = registered.spec.model_id

        try:
            protocol = EvaluationProtocolInput(
                dataset_id=sanitize_identifier(dataset_id),
                evaluation_split=evaluation_split.strip(),  # type: ignore[arg-type]
                split_protocol=split_protocol.strip(),
                preprocessing=(preprocessing.strip() if preprocessing and preprocessing.strip() else registered.spec.preprocess_description[:160]),
                stochastic_val_aug=stochastic_val_aug,
                positive_class=positive_class.strip() if positive_class and positive_class.strip() else None,
                negative_class=negative_class.strip() if negative_class and negative_class.strip() else None,
                notes=notes.strip(),
            )
        except ValidationError as exc:
            raise ValidationApiError("Invalid evaluation protocol metadata.") from exc

        raw_zip = await archive.read(settings.research_max_archive_bytes + 1)
        summary = await asyncio.to_thread(
            preflight_validate_image_zip,
            raw_zip_bytes=raw_zip,
            image_service=image_service,
            settings=settings,
            max_files=settings.research_max_eval_images,
            expected_num_classes=registered.spec.num_classes,
            expected_labels=registered.spec.labels,
        )
        classes = summary.dataset_classes or []
        if protocol.positive_class is not None:
            lower_cls = {c.lower() for c in classes}
            if protocol.positive_class.lower() not in lower_cls:
                raise ValidationApiError(
                    f"Configured positive_class '{protocol.positive_class}' not present in dataset classes {classes}."
                )
        if protocol.negative_class is not None:
            lower_cls = {c.lower() for c in classes}
            if protocol.negative_class.lower() not in lower_cls:
                raise ValidationApiError(
                    f"Configured negative_class '{protocol.negative_class}' not present in dataset classes {classes}."
                )
        sample_count = summary.file_count

        job = await asyncio.to_thread(
            job_manager.submit_job,
            user=principal.user,
            api_key_id=principal.api_key.id if principal.api_key else None,
            request_id=request_id,
            job_type="evaluation",
            parameters={
                "model_id": registered.spec.model_id,
                "protocol": protocol.model_dump(),
                "sample_count": sample_count,
            },
            staged_input_bytes=raw_zip,
        )
        job_id = job.id
        return JobSubmissionResponse(
            job_id=job.id,
            job_type=job.job_type,
            status=job.status,
            request_id=request_id,
            created_at=job.created_at,
            status_url=f"{settings.api_v1_prefix}/research/jobs/{job.id}",
            results_url=f"{settings.api_v1_prefix}/research/jobs/{job.id}/results",
        )
    except ApiBaseError as exc:
        response_status = exc.status_code
        raise
    except Exception:
        response_status = 500
        raise
    finally:
        _record_research_usage(
            request,
            principal=principal,
            operation_type="evaluation_submit",
            model_id=target_model_id,
            job_id=job_id,
            response_status=response_status,
            duration_ms=round((time.perf_counter() - t0) * 1000.0, 3),
            usage_units=sample_count if job_id is not None else 1,
        )


@router.get(
    "/benchmarks",
    response_model=BenchmarksResponse,
    summary="List verified historical research track benchmarks with full protocol metadata",
)
def list_historical_benchmarks(
    principal: ResearchPrincipal = Depends(require_research_principal("research:read")),
) -> BenchmarksResponse:
    del principal
    return get_benchmarks_catalog()


@router.post(
    "/compare",
    response_model=ComparisonResponseSchema,
    summary="Compare evaluation runs and historical benchmarks with strict protocol compatibility checks",
)
def compare_models_endpoint(
    request: Request,
    payload: ComparisonRequestSchema,
    principal: ResearchPrincipal = Depends(require_research_principal("research:write")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> ComparisonResponseSchema:
    request_id = getattr(request.state, "request_id", "unknown")
    t0 = time.perf_counter()
    response_status = 200
    try:
        _enforce_compute_rate_limit(request, principal=principal, settings=settings)
        return compare_runs_and_benchmarks(
            db,
            request_id=request_id,
            current_user=principal.user,
            payload=payload,
        )
    except ApiBaseError as exc:
        response_status = exc.status_code
        raise
    except Exception:
        response_status = 500
        raise
    finally:
        _record_research_usage(
            request,
            principal=principal,
            operation_type="model_comparison",
            model_id=None,
            job_id=None,
            response_status=response_status,
            duration_ms=round((time.perf_counter() - t0) * 1000.0, 3),
            usage_units=1,
        )


@router.get(
    "/jobs/{job_id}",
    response_model=JobStatusResponse,
    summary="Get persistent status and progress for an owned research job",
)
def get_job_status(
    job_id: uuid.UUID,
    principal: ResearchPrincipal = Depends(require_research_principal("research:read")),
    db: Session = Depends(get_db),
    job_manager: ResearchJobManager = Depends(get_research_job_manager),
) -> JobStatusResponse:
    job = job_manager.get_job_for_user(db, job_id=job_id, user=principal.user)
    return JobStatusResponse.model_validate(job)


@router.get(
    "/jobs/{job_id}/results",
    response_model=JobResultsResponse,
    summary="Retrieve structured results and artifact links for a completed research job",
)
def get_job_results(
    job_id: uuid.UUID,
    principal: ResearchPrincipal = Depends(require_research_principal("research:read")),
    db: Session = Depends(get_db),
    job_manager: ResearchJobManager = Depends(get_research_job_manager),
) -> JobResultsResponse:
    job = job_manager.get_job_for_user(db, job_id=job_id, user=principal.user)
    if job.status != "completed" or job.result_summary is None:
        raise ConflictError(f"Results are not available while job status is '{job.status}'.")
    return JobResultsResponse(
        job_id=job.id,
        job_type=job.job_type,
        status=job.status,
        result_summary=job.result_summary,
        artifacts=[ResearchArtifactSchema.model_validate(a) for a in job.artifacts],
        execution_duration_ms=job.execution_duration_ms,
        completed_at=job.completed_at,
        disclaimer=RESEARCH_DISCLAIMER,
    )


@router.post(
    "/jobs/{job_id}/cancel",
    response_model=JobCancelResponse,
    summary="Request cancellation of a queued or running research job",
)
def cancel_research_job(
    request: Request,
    job_id: uuid.UUID,
    principal: ResearchPrincipal = Depends(require_research_principal("research:write")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    job_manager: ResearchJobManager = Depends(get_research_job_manager),
) -> JobCancelResponse:
    _enforce_compute_rate_limit(request, principal=principal, settings=settings)
    job = job_manager.request_cancel(db, job_id=job_id, user=principal.user)
    return JobCancelResponse(
        job_id=job.id,
        status=job.status,
        cancel_requested=job.cancel_requested,
        message=(
            "Job cancelled." if job.status == "cancelled" else "Cancellation signal recorded for running job."
        ),
    )


@router.get(
    "/jobs/{job_id}/artifacts/{artifact_id}",
    summary="Download a private research job artifact with strict ownership verification",
)
async def download_job_artifact(
    job_id: uuid.UUID,
    artifact_id: uuid.UUID,
    principal: ResearchPrincipal = Depends(require_research_principal("research:read")),
    db: Session = Depends(get_db),
    job_manager: ResearchJobManager = Depends(get_research_job_manager),
) -> StreamingResponse:
    artifact, storage_backend = await asyncio.to_thread(
        job_manager.get_artifact_for_user,
        db,
        job_id=job_id,
        artifact_id=artifact_id,
        user=principal.user,
    )
    chunk_iter = storage_backend.stream_chunks(
        artifact.storage_rel_path,
        expected_sha256=artifact.sha256_checksum,
        expected_user_id=principal.user.id,
        expected_job_id=job_id,
    )
    headers = {
        "Content-Disposition": f'attachment; filename="{artifact.filename}"',
        "Content-Length": str(artifact.size_bytes),
        "X-Content-SHA256": artifact.sha256_checksum,
    }
    return StreamingResponse(
        iterate_in_threadpool(chunk_iter),
        media_type=artifact.content_type,
        headers=headers,
    )
