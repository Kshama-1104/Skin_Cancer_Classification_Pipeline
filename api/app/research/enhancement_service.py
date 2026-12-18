"""Deterministic image enhancement service wrapping `skin_cancer_pipeline.optimization.enhancement`."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import io
import json
from pathlib import Path
import time
from typing import Callable, Dict, List, Optional
import zipfile

import numpy as np
from PIL import Image

from api.app.core.config import RESEARCH_DISCLAIMER, Settings
from api.app.core.exceptions import ResourceNotFoundError, ValidationApiError
from api.app.research.schemas import (
    EnhancementParametersInput,
    EnhancementPresetSchema,
    EnhancementPresetsResponse,
    EnhancementSingleResponse,
    ImageQualityMetricsSchema,
)
from api.app.research.security import StagedImageFile, compute_bytes_sha256
from skin_cancer_pipeline.optimization.enhancement import (
    EnhancementParams,
    enhance_image_array,
)
from skin_cancer_pipeline.optimization.fitness import compute_image_quality_metrics


@dataclass(frozen=True)
class ArtifactWriteSpec:
    """In-memory artifact descriptor to be persisted by ResearchJobManager."""

    artifact_type: str
    filename: str
    content_type: str
    data: bytes


def _fallback_presets() -> List[EnhancementPresetSchema]:
    return [
        EnhancementPresetSchema(
            preset_id="hybrid_hpo_11d_full",
            name="Hybrid HPO (PSO->GWO->WOA->GA->HHO) 11D Full-Dataset Best",
            source_artifact="skin cancer metaheriquest/Enhancement_HPO_sample_then_full-20251028T033052Z-1-001.zip",
            parameter_dimensions=11,
            parameters=EnhancementParametersInput(
                clahe_prob=1.0,
                clahe_clip=8.0,
                clahe_tile_size=32,
                brightness=1.2759188517019069,
                contrast=0.9493431339288161,
                saturation=1.6998323538384155,
                hue=0.16715379261674557,
                blur_sigma=0.3270978297105927,
                sharpen=2.0,
                noise_std=0.03727316957180657,
                unsharp_prob=1.0,
            ),
            reported_fitness_subset=2.1100515198045153,
            reported_fitness_full=2.132937591983258,
            notes=(
                "No-reference image quality HPO winner discovered across 3,000 sampled images and "
                "re-evaluated across 36,656 images (fitness = weighted relative entropy/contrast/edge gain)."
            ),
        ),
        EnhancementPresetSchema(
            preset_id="hpo_9d_sample200",
            name="Early 9D Image Enhancement HPO Best (200-Image Sample)",
            source_artifact="skin cancer metaheriquest/hpo_best_image_enhancement.json",
            parameter_dimensions=9,
            parameters=EnhancementParametersInput(
                clahe_prob=0.9579318300512895,
                clahe_clip=4.0,
                clahe_tile_size=16,
                brightness=1.0620518966070245,
                contrast=1.4,
                saturation=0.8155417941572705,
                hue=-0.021321571068713675,
                blur_sigma=0.003146181978292155,
                sharpen=1.0,
                noise_std=0.0,
                unsharp_prob=0.0,
            ),
            reported_fitness_subset=1.7029202118865945,
            reported_fitness_full=None,
            notes="9-parameter early HPO run (`noise_std` and `unsharp_prob` default to 0.0).",
        ),
        EnhancementPresetSchema(
            preset_id="identity_baseline",
            name="Identity Baseline (No Distortion)",
            source_artifact="skin_cancer_pipeline/optimization/enhancement.py",
            parameter_dimensions=11,
            parameters=EnhancementParametersInput(),
            reported_fitness_subset=0.0,
            reported_fitness_full=None,
            notes="Neutral parameter vector preserving original pixel intensities.",
        ),
    ]


def _normalize_tile_size(raw_tile: object) -> int:
    if isinstance(raw_tile, (list, tuple)) and raw_tile:
        val = int(raw_tile[0])
        if val in (8, 16, 32):
            return val
    return 8


def load_verified_hpo_presets(settings: Settings) -> List[EnhancementPresetSchema]:
    """Load verified HPO presets directly from repository artifacts with deterministic fallback."""
    presets = {p.preset_id: p for p in _fallback_presets()}
    meta_dir = settings.repo_root / "skin cancer metaheriquest"

    zip_path = meta_dir / "Enhancement_HPO_sample_then_full-20251028T033052Z-1-001.zip"
    if zip_path.is_file():
        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                for name in zf.namelist():
                    if name.endswith("best_from_full.json"):
                        payload = json.loads(zf.read(name).decode("utf-8"))
                        raw_p = payload["params"]
                        presets["hybrid_hpo_11d_full"] = EnhancementPresetSchema(
                            preset_id="hybrid_hpo_11d_full",
                            name="Hybrid HPO (PSO->GWO->WOA->GA->HHO) 11D Full-Dataset Best",
                            source_artifact="skin cancer metaheriquest/Enhancement_HPO_sample_then_full-20251028T033052Z-1-001.zip",
                            parameter_dimensions=11,
                            parameters=EnhancementParametersInput(
                                clahe_prob=float(raw_p["clahe_prob"]),
                                clahe_clip=float(raw_p["clahe_clip"]),
                                clahe_tile_size=_normalize_tile_size(raw_p.get("clahe_tile")),
                                brightness=float(raw_p["brightness"]),
                                contrast=float(raw_p["contrast"]),
                                saturation=float(raw_p["saturation"]),
                                hue=float(raw_p["hue"]),
                                blur_sigma=float(raw_p["blur_sigma"]),
                                sharpen=float(raw_p["sharpen"]),
                                noise_std=float(raw_p.get("noise_std", 0.0)),
                                unsharp_prob=float(raw_p.get("unsharp_prob", 0.0)),
                            ),
                            reported_fitness_subset=float(payload.get("fitness_subset", 0.0)),
                            reported_fitness_full=float(payload.get("fitness_full", 0.0)),
                            notes=presets["hybrid_hpo_11d_full"].notes,
                        )
                        break
        except Exception:
            pass

    json_path = meta_dir / "hpo_best_image_enhancement.json"
    if json_path.is_file():
        try:
            payload = json.loads(json_path.read_text(encoding="utf-8"))
            raw_p = payload["best_params"]
            presets["hpo_9d_sample200"] = EnhancementPresetSchema(
                preset_id="hpo_9d_sample200",
                name="Early 9D Image Enhancement HPO Best (200-Image Sample)",
                source_artifact="skin cancer metaheriquest/hpo_best_image_enhancement.json",
                parameter_dimensions=9,
                parameters=EnhancementParametersInput(
                    clahe_prob=float(raw_p["clahe_prob"]),
                    clahe_clip=float(raw_p["clahe_clip"]),
                    clahe_tile_size=_normalize_tile_size(raw_p.get("clahe_tile")),
                    brightness=float(raw_p["brightness"]),
                    contrast=float(raw_p["contrast"]),
                    saturation=float(raw_p["saturation"]),
                    hue=float(raw_p["hue"]),
                    blur_sigma=float(raw_p["blur_sigma"]),
                    sharpen=float(raw_p["sharpen"]),
                    noise_std=float(raw_p.get("noise_std", 0.0)),
                    unsharp_prob=float(raw_p.get("unsharp_prob", 0.0)),
                ),
                reported_fitness_subset=float(payload.get("best_fitness", 0.0)),
                reported_fitness_full=None,
                notes=presets["hpo_9d_sample200"].notes,
            )
        except Exception:
            pass

    return list(presets.values())


def resolve_enhancement_parameters(
    *,
    settings: Settings,
    preset_id: Optional[str],
    params_input: Optional[EnhancementParametersInput],
) -> tuple[EnhancementParametersInput, Optional[str]]:
    """Resolve explicit 11 parameters or a verified repository HPO preset."""
    if params_input is not None and preset_id:
        raise ValidationApiError("Provide either `preset_id` or explicit enhancement parameters, not both.")
    if preset_id:
        presets = {p.preset_id: p for p in load_verified_hpo_presets(settings)}
        if preset_id not in presets:
            raise ResourceNotFoundError(f"Unknown enhancement preset '{preset_id}'.")
        return presets[preset_id].parameters, preset_id
    return (params_input or EnhancementParametersInput()), None


def to_domain_enhancement_params(params: EnhancementParametersInput) -> EnhancementParams:
    """Convert validated schema parameters into domain `EnhancementParams`."""
    tile = int(params.clahe_tile_size)
    return EnhancementParams(
        clahe_prob=float(params.clahe_prob),
        clahe_clip=float(params.clahe_clip),
        clahe_tile=(tile, tile),
        brightness=float(params.brightness),
        contrast=float(params.contrast),
        saturation=float(params.saturation),
        hue=float(params.hue),
        blur_sigma=float(params.blur_sigma),
        sharpen=float(params.sharpen),
        noise_std=float(params.noise_std),
        unsharp_prob=float(params.unsharp_prob),
    )


def get_presets_response(settings: Settings) -> EnhancementPresetsResponse:
    return EnhancementPresetsResponse(
        presets=load_verified_hpo_presets(settings),
        disclaimer=RESEARCH_DISCLAIMER,
    )


def enhance_single_image(
    *,
    image: Image.Image,
    params_schema: EnhancementParametersInput,
    preset_id: Optional[str],
    seed: int,
    request_id: str,
) -> EnhancementSingleResponse:
    """Apply `enhance_image_array` deterministically and return metrics + lossless PNG base64."""
    t0 = time.perf_counter()
    rgb_in = np.asarray(image.convert("RGB"), dtype=np.uint8)
    domain_params = to_domain_enhancement_params(params_schema)

    in_entropy, in_contrast, in_edge = compute_image_quality_metrics(rgb_in)
    rgb_out = enhance_image_array(rgb_in, domain_params, seed=seed)
    out_entropy, out_contrast, out_edge = compute_image_quality_metrics(rgb_out)

    out_pil = Image.fromarray(rgb_out, mode="RGB")
    buf = io.BytesIO()
    out_pil.save(buf, format="PNG")
    encoded_png = base64.b64encode(buf.getvalue()).decode("ascii")

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    return EnhancementSingleResponse(
        request_id=request_id,
        preset_id=preset_id,
        seed=seed,
        implementation="skin_cancer_pipeline.optimization.enhancement.enhance_image_array (HSV V-channel CLAHE + RGB pipeline)",
        image_width=int(rgb_out.shape[1]),
        image_height=int(rgb_out.shape[0]),
        parameters_applied=params_schema,
        input_metrics=ImageQualityMetricsSchema(
            entropy=round(float(in_entropy), 6),
            contrast=round(float(in_contrast), 6),
            edge_strength=round(float(in_edge), 6),
        ),
        output_metrics=ImageQualityMetricsSchema(
            entropy=round(float(out_entropy), 6),
            contrast=round(float(out_contrast), 6),
            edge_strength=round(float(out_edge), 6),
        ),
        enhanced_image_base64=encoded_png,
        execution_time_ms=elapsed_ms,
        disclaimer=RESEARCH_DISCLAIMER,
    )


class JobCancelledSignal(Exception):
    """Internal exception raised when cooperative cancellation is detected."""


def execute_batch_enhancement_job(
    *,
    staged_files: List[StagedImageFile],
    params_schema: EnhancementParametersInput,
    preset_id: Optional[str],
    seed: int,
    check_cancelled: Callable[[], bool],
    on_progress: Callable[[float, str], None],
) -> tuple[Dict[str, object], List[ArtifactWriteSpec]]:
    """Deterministically enhance all staged images into a PNG ZIP archive and metrics summary."""
    domain_params = to_domain_enhancement_params(params_schema)
    total = len(staged_files)
    zip_buf = io.BytesIO()
    per_image_metrics: List[Dict[str, object]] = []

    with zipfile.ZipFile(zip_buf, mode="w", compression=zipfile.ZIP_DEFLATED) as out_zip:
        for idx, staged in enumerate(staged_files, start=1):
            if check_cancelled():
                raise JobCancelledSignal("Batch enhancement cancelled.")

            with Image.open(staged.disk_path) as img:
                rgb_in = np.asarray(img.convert("RGB"), dtype=np.uint8)

            in_m = compute_image_quality_metrics(rgb_in)
            rgb_out = enhance_image_array(rgb_in, domain_params, seed=seed + idx - 1)
            out_m = compute_image_quality_metrics(rgb_out)

            png_buf = io.BytesIO()
            Image.fromarray(rgb_out, mode="RGB").save(png_buf, format="PNG")
            out_rel = str(Path(staged.relative_path).with_suffix(".png")).replace("\\", "/")
            out_zip.writestr(out_rel, png_buf.getvalue())

            per_image_metrics.append(
                {
                    "relative_path": out_rel,
                    "width": int(rgb_out.shape[1]),
                    "height": int(rgb_out.shape[0]),
                    "input_metrics": {
                        "entropy": round(float(in_m[0]), 6),
                        "contrast": round(float(in_m[1]), 6),
                        "edge_strength": round(float(in_m[2]), 6),
                    },
                    "output_metrics": {
                        "entropy": round(float(out_m[0]), 6),
                        "contrast": round(float(out_m[1]), 6),
                        "edge_strength": round(float(out_m[2]), 6),
                    },
                }
            )
            on_progress(round((idx / max(total, 1)) * 95.0, 2), f"enhanced {idx}/{total} images")

    zip_bytes = zip_buf.getvalue()
    manifest_bytes = json.dumps(
        {
            "preset_id": preset_id,
            "seed": seed,
            "image_count": total,
            "parameters": params_schema.model_dump(),
            "images": per_image_metrics,
        },
        indent=2,
    ).encode("utf-8")

    summary = {
        "preset_id": preset_id,
        "seed": seed,
        "image_count": total,
        "parameters_applied": params_schema.model_dump(),
        "archive_size_bytes": len(zip_bytes),
        "archive_sha256": compute_bytes_sha256(zip_bytes),
        "mean_output_entropy": round(float(np.mean([m["output_metrics"]["entropy"] for m in per_image_metrics])), 6),
        "mean_output_contrast": round(float(np.mean([m["output_metrics"]["contrast"] for m in per_image_metrics])), 6),
        "mean_output_edge_strength": round(
            float(np.mean([m["output_metrics"]["edge_strength"] for m in per_image_metrics])), 6
        ),
    }
    artifacts = [
        ArtifactWriteSpec(
            artifact_type="enhanced_images_zip",
            filename="enhanced_images.zip",
            content_type="application/zip",
            data=zip_bytes,
        ),
        ArtifactWriteSpec(
            artifact_type="enhancement_manifest_json",
            filename="enhancement_manifest.json",
            content_type="application/json",
            data=manifest_bytes,
        ),
    ]
    return summary, artifacts
