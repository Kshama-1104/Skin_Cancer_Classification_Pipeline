"""Unit tests for Phase 3 image enhancement parity, HPO presets, and metaheuristic optimizers."""

from __future__ import annotations

import base64
import io
from pathlib import Path

import numpy as np
from PIL import Image
import pytest

from api.app.research.enhancement_service import (
    enhance_single_image,
    load_verified_hpo_presets,
    resolve_enhancement_parameters,
    to_domain_enhancement_params,
)
from api.app.research.optimization_service import (
    execute_optimization_job,
    get_algorithms_metadata,
)
from api.app.research.schemas import (
    EnhancementParametersInput,
    OptimizationRequestParameters,
)
from api.app.research.security import StagedImageFile
from api.tests.conftest import build_unit_settings
from skin_cancer_pipeline.optimization.algorithms import SUPPORTED_ALGORITHMS
from skin_cancer_pipeline.optimization.enhancement import enhance_image_array


def _make_textured_rgb_image(size: tuple[int, int] = (48, 48), seed: int = 7) -> Image.Image:
    rng = np.random.default_rng(seed)
    arr = rng.integers(20, 235, size=(size[1], size[0], 3), dtype=np.uint8)
    return Image.fromarray(arr, mode="RGB")


def test_enhancement_parameter_bounds_and_invalid_values() -> None:
    valid = EnhancementParametersInput(
        clahe_prob=0.8,
        clahe_clip=4.5,
        clahe_tile_size=16,
        brightness=1.2,
        contrast=0.9,
        saturation=1.4,
        hue=-0.1,
        blur_sigma=0.5,
        sharpen=1.2,
        noise_std=0.02,
        unsharp_prob=0.6,
    )
    assert valid.clahe_tile_size == 16

    for bad_kwargs in (
        {"clahe_prob": 1.2},
        {"clahe_clip": 0.5},
        {"clahe_tile_size": 12},
        {"brightness": 2.0},
        {"contrast": 0.2},
        {"saturation": 2.5},
        {"hue": 0.35},
        {"blur_sigma": 4.0},
        {"sharpen": -0.1},
        {"noise_std": 0.1},
        {"unsharp_prob": -0.5},
    ):
        with pytest.raises(Exception):
            EnhancementParametersInput(**bad_kwargs)


def test_enhancement_direct_implementation_parity_and_determinism() -> None:
    img = _make_textured_rgb_image((40, 40), seed=19)
    rgb_in = np.asarray(img, dtype=np.uint8)

    params_schema = EnhancementParametersInput(
        clahe_prob=0.9,
        clahe_clip=3.5,
        clahe_tile_size=16,
        brightness=1.15,
        contrast=1.1,
        saturation=1.25,
        hue=0.05,
        blur_sigma=0.4,
        sharpen=1.1,
        noise_std=0.02,
        unsharp_prob=0.7,
    )
    domain_params = to_domain_enhancement_params(params_schema)

    expected = enhance_image_array(rgb_in, domain_params, seed=123)
    res_a = enhance_single_image(
        image=img,
        params_schema=params_schema,
        preset_id=None,
        seed=123,
        request_id="req-parity-1",
    )
    res_b = enhance_single_image(
        image=img,
        params_schema=params_schema,
        preset_id=None,
        seed=123,
        request_id="req-parity-2",
    )
    res_diff_seed = enhance_single_image(
        image=img,
        params_schema=params_schema,
        preset_id=None,
        seed=999,
        request_id="req-parity-3",
    )

    decoded_a = np.asarray(
        Image.open(io.BytesIO(base64.b64decode(res_a.enhanced_image_base64))).convert("RGB"),
        dtype=np.uint8,
    )
    decoded_b = np.asarray(
        Image.open(io.BytesIO(base64.b64decode(res_b.enhanced_image_base64))).convert("RGB"),
        dtype=np.uint8,
    )
    decoded_diff = np.asarray(
        Image.open(io.BytesIO(base64.b64decode(res_diff_seed.enhanced_image_base64))).convert("RGB"),
        dtype=np.uint8,
    )

    assert decoded_a.shape == rgb_in.shape
    assert np.array_equal(decoded_a, expected)
    assert np.array_equal(decoded_a, decoded_b)
    assert not np.array_equal(decoded_a, decoded_diff)


def test_verified_hpo_presets_loaded_from_repo() -> None:
    settings = build_unit_settings()
    presets = load_verified_hpo_presets(settings)
    ids = {p.preset_id for p in presets}
    assert {"hybrid_hpo_11d_full", "hpo_9d_sample200", "identity_baseline"}.issubset(ids)

    resolved, used_id = resolve_enhancement_parameters(
        settings=settings,
        preset_id="hybrid_hpo_11d_full",
        params_input=None,
    )
    assert used_id == "hybrid_hpo_11d_full"
    assert resolved.clahe_tile_size == 32
    assert pytest.approx(resolved.clahe_clip, rel=1e-6) == 8.0


@pytest.mark.parametrize("algorithm", SUPPORTED_ALGORITHMS)
def test_every_supported_optimizer_runs_and_reproduces_with_seed(tmp_path: Path, algorithm: str) -> None:
    staged: list[StagedImageFile] = []
    for idx in range(2):
        img = _make_textured_rgb_image((32, 32), seed=idx + 10)
        p = tmp_path / f"sample_{idx}.png"
        img.save(p, format="PNG")
        staged.append(
            StagedImageFile(
                disk_path=p,
                relative_path=p.name,
                width=32,
                height=32,
                detected_format="PNG",
            )
        )

    params = OptimizationRequestParameters(
        algorithm=algorithm,  # type: ignore[arg-type]
        pop_size=4,
        max_iter=2,
        seed=42,
        stagnation_patience=1,
        eval_max_side=32,
        include_sensitivity=(algorithm == "hybrid_adaptive"),
        sensitivity_param="clahe_clip",
    )
    progress_updates: list[float] = []
    summary1, artifacts1 = execute_optimization_job(
        staged_files=staged,
        params=params,
        check_cancelled=lambda: False,
        on_progress=lambda pct, _: progress_updates.append(pct),
    )
    summary2, _ = execute_optimization_job(
        staged_files=staged,
        params=params,
        check_cancelled=lambda: False,
        on_progress=lambda _p, _s: None,
    )

    assert summary1["algorithm"] == algorithm
    assert len(summary1["convergence_history"]) == 3  # init + 2 iterations
    assert len(summary1["best_vector"]) == 11
    assert all(0.0 <= float(v) <= 1.0 for v in summary1["best_vector"])
    assert summary1["best_fitness"] == pytest.approx(summary2["best_fitness"], abs=1e-12)
    assert summary1["best_vector"] == summary2["best_vector"]
    assert progress_updates and progress_updates[-1] <= 95.0

    art_types = {a.artifact_type for a in artifacts1}
    assert {"optimization_result_json", "convergence_svg"}.issubset(art_types)
    if algorithm == "hybrid_adaptive":
        assert "sensitivity_svg" in art_types


def test_algorithms_metadata_excludes_training_and_ablation() -> None:
    settings = build_unit_settings()
    meta = get_algorithms_metadata(settings)
    assert len(meta.algorithms) == len(SUPPORTED_ALGORITHMS)
    assert meta.search_space_dimensions == 11
    assert "run_enhancement_ablation" in meta.excluded_operations
