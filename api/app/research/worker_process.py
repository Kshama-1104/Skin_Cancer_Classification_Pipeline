"""Isolated child OS worker process for executing bounded CPU/ML research jobs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import uuid

from typing import TYPE_CHECKING

from api.app.core.config import Settings
from api.app.research.enhancement_service import (
    ArtifactWriteSpec,
    JobCancelledSignal,
    execute_batch_enhancement_job,
)
from api.app.research.schemas import (
    EnhancementParametersInput,
    EvaluationProtocolInput,
    OptimizationRequestParameters,
)
from api.app.research.security import (
    extract_and_validate_image_zip,
    organize_labeled_evaluation_dataset,
)
from api.app.services.image_service import ImageValidationService

if TYPE_CHECKING:
    from api.app.services.model_registry import RegisteredModel


def _apply_os_limits(memory_limit_mb: int | None) -> None:
    """Apply advisory OS virtual/data memory limits on POSIX hosts when explicitly configured."""
    if memory_limit_mb is None or sys.platform == "win32":
        return
    try:
        import resource

        limit_bytes = int(memory_limit_mb) * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (limit_bytes, limit_bytes))
    except Exception:
        pass


def _emit_progress(pct: float, stage: str) -> None:
    msg = {"type": "progress", "pct": float(pct), "stage": str(stage)[:120]}
    print(json.dumps(msg), flush=True)


def _load_registered_model_for_subprocess(
    *,
    settings: Settings,
    eval_model_meta: dict,
) -> "RegisteredModel":
    """Load a verified model file or staged snapshot inside the isolated child process."""
    import torch

    from api.app.services.legacy_bridge import load_inference_utils
    from api.app.services.model_registry import ModelRegistry, RegisteredModel, VerifiedModelSpec

    kind = eval_model_meta.get("kind", "registry")
    if kind == "staged_torchscript":
        utils = load_inference_utils(settings.deploy_dir)
        model_path = Path(eval_model_meta["snapshot_path"])
        expected_sha = eval_model_meta["snapshot_sha256"]
        actual_sha = utils.compute_file_sha256(str(model_path))
        if actual_sha.lower() != expected_sha.lower():
            raise RuntimeError("Staged model snapshot SHA-256 verification failed.")
        device = torch.device("cpu")
        module = torch.jit.load(str(model_path), map_location=device)
        module.eval()
        pp_dict = eval_model_meta["preprocess_cfg"]
        pp_cfg = utils.PreprocessConfig(
            image_size=int(pp_dict["image_size"]),
            resize_size=int(pp_dict["resize_size"]),
            mode=str(pp_dict["mode"]),
            normalize_mode=str(pp_dict["normalize_mode"]),
            mean=tuple(float(x) for x in pp_dict["mean"]),
            std=tuple(float(x) for x in pp_dict["std"]),
        )
        spec = VerifiedModelSpec(
            model_id=str(eval_model_meta["model_id"]),
            display_name=str(eval_model_meta["display_name"]),
            architecture=str(eval_model_meta["architecture"]),
            task=str(eval_model_meta["task"]),
            backend=str(eval_model_meta["backend"]),
            version=str(eval_model_meta["version"]),
            num_classes=int(eval_model_meta["num_classes"]),
            labels=list(eval_model_meta["labels"]) if eval_model_meta.get("labels") else None,
            label_mapping_verified=bool(eval_model_meta["label_mapping_verified"]),
            preprocess_cfg=pp_cfg,
            preprocess_description=str(eval_model_meta["preprocess_description"]),
            source_reference=str(eval_model_meta["source_reference"]),
            expected_sha256=eval_model_meta.get("expected_sha256"),
            actual_sha256=str(eval_model_meta["actual_sha256"]),
            sha256_verified=bool(eval_model_meta["sha256_verified"]),
            notes=str(eval_model_meta.get("notes", "")),
        )
        return RegisteredModel(spec=spec, module=module, device=device)

    registry = ModelRegistry(settings)
    registry.load_and_verify_configured_models()
    return registry.get_verified(eval_model_meta.get("model_id"))


def _write_outputs(
    *,
    output_dir: Path,
    result_summary: dict,
    artifacts: list[ArtifactWriteSpec],
    eval_payload: dict | None,
) -> None:
    artifacts_dir = output_dir / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    artifact_manifest = []
    for spec in artifacts:
        safe_name = Path(spec.filename).name
        target = artifacts_dir / safe_name
        target.write_bytes(spec.data)
        artifact_manifest.append(
            {
                "artifact_type": spec.artifact_type,
                "filename": safe_name,
                "content_type": spec.content_type,
                "file_path": str(target),
            }
        )

    payload = {
        "result_summary": result_summary,
        "artifacts": artifact_manifest,
        "eval_payload": eval_payload,
    }
    (output_dir / "worker_output.json").write_text(json.dumps(payload), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Isolated research worker subprocess.")
    parser.add_argument("--spec", required=True, help="Path to private job specification JSON.")
    args = parser.parse_args(argv)

    spec_path = Path(args.spec)
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    _apply_os_limits(spec.get("memory_limit_mb"))

    job_id = uuid.UUID(spec["job_id"])
    job_type = spec["job_type"]
    params_dict = spec["parameters"]
    input_zip = Path(spec["input_zip"])
    extracted_dir = Path(spec["extracted_dir"])
    output_dir = Path(spec["output_dir"])
    cancel_file = Path(spec["cancel_file"])
    output_dir.mkdir(parents=True, exist_ok=True)

    settings = Settings(_env_file=None, **spec["settings_overrides"])
    image_service = ImageValidationService(settings)

    def _is_cancelled() -> bool:
        return cancel_file.exists()

    try:
        if not input_zip.is_file():
            raise FileNotFoundError("Staged input archive is missing.")
        raw_zip = input_zip.read_bytes()
        artifacts: list[ArtifactWriteSpec] = []
        result_summary: dict = {}
        eval_payload_dict: dict | None = None

        if job_type == "enhancement_batch":
            staged = extract_and_validate_image_zip(
                raw_zip_bytes=raw_zip,
                dest_dir=extracted_dir,
                image_service=image_service,
                settings=settings,
                max_files=settings.research_max_archive_files,
                preserve_subdirs=True,
                cancel_check=_is_cancelled,
            )
            enh_params = EnhancementParametersInput.model_validate(params_dict["parameters"])
            result_summary, artifacts = execute_batch_enhancement_job(
                staged_files=staged,
                params_schema=enh_params,
                preset_id=params_dict.get("preset_id"),
                seed=int(params_dict.get("seed", 42)),
                check_cancelled=_is_cancelled,
                on_progress=_emit_progress,
            )
        elif job_type == "optimization":
            from api.app.research.optimization_service import execute_optimization_job

            staged = extract_and_validate_image_zip(
                raw_zip_bytes=raw_zip,
                dest_dir=extracted_dir,
                image_service=image_service,
                settings=settings,
                max_files=settings.research_max_opt_images,
                preserve_subdirs=False,
                cancel_check=_is_cancelled,
            )
            opt_params = OptimizationRequestParameters.model_validate(params_dict)
            result_summary, artifacts = execute_optimization_job(
                staged_files=staged,
                params=opt_params,
                check_cancelled=_is_cancelled,
                on_progress=_emit_progress,
            )
        elif job_type == "evaluation":
            from api.app.research.evaluation_service import execute_evaluation_job

            registered = _load_registered_model_for_subprocess(
                settings=settings,
                eval_model_meta=spec["eval_model"],
            )
            staged = extract_and_validate_image_zip(
                raw_zip_bytes=raw_zip,
                dest_dir=extracted_dir,
                image_service=image_service,
                settings=settings,
                max_files=settings.research_max_eval_images,
                preserve_subdirs=True,
                cancel_check=_is_cancelled,
            )
            dataset = organize_labeled_evaluation_dataset(
                staged,
                expected_num_classes=registered.spec.num_classes,
                expected_labels=registered.spec.labels,
            )
            protocol = EvaluationProtocolInput.model_validate(params_dict["protocol"])
            eval_payload, artifacts = execute_evaluation_job(
                job_id=job_id,
                registered_model=registered,
                dataset=dataset,
                protocol=protocol,
                settings=settings,
                check_cancelled=_is_cancelled,
                on_progress=_emit_progress,
            )
            eval_payload_dict = eval_payload.model_dump(mode="json")
            result_summary = eval_payload_dict
        else:
            raise ValueError(f"Unsupported job_type: {job_type!r}")

        if _is_cancelled():
            raise JobCancelledSignal("Cancelled before worker output commit.")

        _write_outputs(
            output_dir=output_dir,
            result_summary=result_summary,
            artifacts=artifacts,
            eval_payload=eval_payload_dict,
        )
        return 0
    except (JobCancelledSignal, InterruptedError):
        return 3
    except Exception as exc:
        err_code = getattr(exc, "error_code", "job_execution_error")
        err_msg = getattr(exc, "message", None) or "Research job execution failed."
        (output_dir / "worker_error.json").write_text(
            json.dumps({"error_code": str(err_code)[:64], "error_message": str(err_msg)[:500]}),
            encoding="utf-8",
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
