"""Model registry endpoints exposing only verified, runnable models."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from api.app.core.config import RESEARCH_DISCLAIMER
from api.app.dependencies.model_dependencies import get_model_registry
from api.app.schemas.errors import ErrorResponse
from api.app.schemas.model import (
    InputDimensionsSchema,
    ModelListResponse,
    ModelMetadataResponse,
    ModelProvenanceSchema,
    PreprocessingDescriptionSchema,
)
from api.app.services.model_registry import (
    SUPPORTED_IMAGE_FORMATS,
    ModelRegistry,
    RegisteredModel,
)


router = APIRouter(prefix="/models", tags=["Models"])


def _to_model_metadata(registered: RegisteredModel) -> ModelMetadataResponse:
    spec = registered.spec
    pp = spec.preprocess_cfg
    return ModelMetadataResponse(
        model_id=spec.model_id,
        display_name=spec.display_name,
        architecture=spec.architecture,
        task=spec.task,
        num_classes=spec.num_classes,
        labels=list(spec.labels) if (spec.label_mapping_verified and spec.labels) else None,
        supported_image_formats=list(SUPPORTED_IMAGE_FORMATS),
        input_dimensions=InputDimensionsSchema(
            width=pp.image_size,
            height=pp.image_size,
            channels=3,
        ),
        preprocessing=PreprocessingDescriptionSchema(
            mode=pp.mode,
            resize_size=pp.resize_size,
            image_size=pp.image_size,
            normalize_mode=pp.normalize_mode,
            mean=[float(x) for x in pp.mean],
            std=[float(x) for x in pp.std],
            description=spec.preprocess_description,
        ),
        artifact_verification_status="verified",
        availability_status="available",
        is_default=registered.is_default,
        provenance=ModelProvenanceSchema(
            source_reference=spec.source_reference,
            backend=spec.backend,
            version=spec.version,
            sha256_checksum=spec.actual_sha256,
            sha256_verified=spec.sha256_verified,
            label_mapping_verified=spec.label_mapping_verified,
            notes=spec.notes,
        ),
        disclaimer=RESEARCH_DISCLAIMER,
    )


@router.get("", response_model=ModelListResponse, summary="List verified available models")
def list_models(registry: ModelRegistry = Depends(get_model_registry)) -> ModelListResponse:
    """Return only models with verified artifacts and supported inference configurations."""
    verified = registry.list_verified()
    items = [_to_model_metadata(m) for m in verified]
    return ModelListResponse(
        default_model_id=registry.default_model_id,
        count=len(items),
        models=items,
    )


@router.get(
    "/{model_id}",
    response_model=ModelMetadataResponse,
    responses={404: {"model": ErrorResponse, "description": "Unknown or unverified model."}},
    summary="Get metadata for a verified model",
)
def get_model(model_id: str, registry: ModelRegistry = Depends(get_model_registry)) -> ModelMetadataResponse:
    """Return detailed metadata for one verified model, or 404 if unknown."""
    registered = registry.get_verified(model_id)
    return _to_model_metadata(registered)
