"""Hybrid metaheuristic optimization service wrapping `skin_cancer_pipeline.optimization`."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
from typing import Callable, Dict, List

from api.app.core.config import Settings
from api.app.research.enhancement_service import ArtifactWriteSpec, JobCancelledSignal
from api.app.research.schemas import (
    OptimizationAlgorithmInfo,
    OptimizationAlgorithmsResponse,
    OptimizationRequestParameters,
)
from api.app.research.security import StagedImageFile
from skin_cancer_pipeline.optimization.algorithms import (
    AdaptiveHybridController,
    SUPPORTED_ALGORITHMS,
    run_optimizer,
)
from skin_cancer_pipeline.optimization.analysis import (
    render_convergence_svg,
    run_parameter_sensitivity,
)
from skin_cancer_pipeline.optimization.enhancement import PARAM_SPECS
from skin_cancer_pipeline.optimization.fitness import (
    FitnessWeights,
    ImageEnhancementObjective,
)


ALGORITHM_CATALOG: List[OptimizationAlgorithmInfo] = [
    OptimizationAlgorithmInfo(
        algorithm="pso",
        category="swarm_intelligence",
        description="Particle Swarm Optimization (w=0.7, c1=1.5, c2=1.5) over [0, 1]^11.",
        supports_stagnation_patience=False,
    ),
    OptimizationAlgorithmInfo(
        algorithm="gwo",
        category="swarm_intelligence",
        description="Grey Wolf Optimizer guided by alpha/beta/delta leaders over [0, 1]^11.",
        supports_stagnation_patience=False,
    ),
    OptimizationAlgorithmInfo(
        algorithm="woa",
        category="swarm_intelligence",
        description="Whale Optimization Algorithm with spiral bubble-net update (b=1.0).",
        supports_stagnation_patience=False,
    ),
    OptimizationAlgorithmInfo(
        algorithm="ga",
        category="evolutionary",
        description="Genetic Algorithm with single-point crossover and Gaussian mutation.",
        supports_stagnation_patience=False,
    ),
    OptimizationAlgorithmInfo(
        algorithm="hho",
        category="swarm_intelligence",
        description="Harris Hawks Optimization with energy-decay exploration/exploitation.",
        supports_stagnation_patience=False,
    ),
    OptimizationAlgorithmInfo(
        algorithm="hybrid_sequential",
        category="hybrid",
        description="Deterministic sequential PSO -> GWO -> WOA -> GA -> HHO operator schedule.",
        supports_stagnation_patience=False,
    ),
    OptimizationAlgorithmInfo(
        algorithm="hybrid_adaptive",
        category="hybrid",
        description="Adaptive Hybrid Controller switching between balanced_hybrid and exploration_boost on stagnation.",
        supports_stagnation_patience=True,
    ),
]


def get_algorithms_metadata(settings: Settings) -> OptimizationAlgorithmsResponse:
    weights = FitnessWeights()
    return OptimizationAlgorithmsResponse(
        algorithms=ALGORITHM_CATALOG,
        search_space_dimensions=len(PARAM_SPECS),
        fitness_weights={
            "entropy": weights.entropy,
            "contrast": weights.contrast,
            "edge": weights.edge,
        },
        limits={
            "max_pop_size": settings.research_max_pop_size,
            "max_iterations": settings.research_max_iterations,
            "max_images": settings.research_max_opt_images,
        },
        excluded_operations=["run_enhancement_ablation", "full_model_training"],
    )


class _CancellableObjectiveWrapper:
    """Wraps `ImageEnhancementObjective` with cooperative cancellation and progress tracking."""

    def __init__(
        self,
        *,
        objective: ImageEnhancementObjective,
        pop_size: int,
        max_iter: int,
        total_evals: int,
        check_cancelled: Callable[[], bool],
        on_progress: Callable[[float, str], None],
    ) -> None:
        self.objective = objective
        self.pop_size = pop_size
        self.max_iter = max_iter
        self.total_evals = max(1, total_evals)
        self.check_cancelled = check_cancelled
        self.on_progress = on_progress
        self.eval_counter = 0

    def evaluate(self, vec) -> float:
        if self.check_cancelled():
            raise JobCancelledSignal("Optimization job cancelled by user or timeout.")
        score = float(self.objective.evaluate(vec))
        self.eval_counter += 1
        if self.eval_counter <= self.total_evals and (
            self.eval_counter % max(1, self.pop_size) == 0 or self.eval_counter == self.total_evals
        ):
            pct = min(90.0, round((self.eval_counter / self.total_evals) * 90.0, 2))
            gen_idx = min(self.max_iter, self.eval_counter // max(1, self.pop_size))
            self.on_progress(pct, f"evaluating generation {gen_idx}/{self.max_iter}")
        return score

    def __call__(self, vec) -> float:
        return self.evaluate(vec)


def execute_optimization_job(
    *,
    staged_files: List[StagedImageFile],
    params: OptimizationRequestParameters,
    check_cancelled: Callable[[], bool],
    on_progress: Callable[[float, str], None],
) -> tuple[Dict[str, object], List[ArtifactWriteSpec]]:
    """Run bounded metaheuristic optimization directly via `skin_cancer_pipeline.optimization`."""
    if params.algorithm not in SUPPORTED_ALGORITHMS:
        raise ValueError(f"Unsupported algorithm: {params.algorithm!r}")

    image_paths = [s.disk_path for s in staged_files]
    objective = ImageEnhancementObjective(
        image_paths=image_paths,
        eval_max_side=params.eval_max_side,
        seed=params.seed,
    )
    total_evals = params.pop_size * (1 + params.max_iter)
    wrapped = _CancellableObjectiveWrapper(
        objective=objective,
        pop_size=params.pop_size,
        max_iter=params.max_iter,
        total_evals=total_evals,
        check_cancelled=check_cancelled,
        on_progress=on_progress,
    )

    if params.algorithm == "hybrid_adaptive":
        opt_result = AdaptiveHybridController(
            mode="adaptive",
            stagnation_patience=params.stagnation_patience,
        ).run(
            objective_fn=wrapped,
            pop_size=params.pop_size,
            max_iter=params.max_iter,
            seed=params.seed,
        )
    else:
        opt_result = run_optimizer(
            algorithm=params.algorithm,
            objective_fn=wrapped,
            pop_size=params.pop_size,
            max_iter=params.max_iter,
            seed=params.seed,
        )

    if check_cancelled():
        raise JobCancelledSignal("Optimization job cancelled.")

    result_dict = opt_result.to_dict()
    with tempfile.TemporaryDirectory(prefix="opt_art_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        conv_path = render_convergence_svg(
            [opt_result],
            tmp_path / "convergence_curve.svg",
            title=f"{opt_result.algorithm.upper()} Optimization Convergence",
        )
        conv_svg_bytes = conv_path.read_bytes()

        artifacts: List[ArtifactWriteSpec] = [
            ArtifactWriteSpec(
                artifact_type="optimization_result_json",
                filename="optimization_result.json",
                content_type="application/json",
                data=json.dumps(result_dict, indent=2).encode("utf-8"),
            ),
            ArtifactWriteSpec(
                artifact_type="convergence_svg",
                filename="convergence_curve.svg",
                content_type="image/svg+xml",
                data=conv_svg_bytes,
            ),
        ]

        sensitivity_summary = None
        if params.include_sensitivity:
            on_progress(94.0, "running 1D parameter sensitivity sweep")
            sens_payload = run_parameter_sensitivity(
                objective=wrapped,  # type: ignore[arg-type]
                base_vector=opt_result.best_vector,
                out_dir=tmp_path / "sensitivity",
            )
            sens_svg_bytes = Path(sens_payload["sensitivity_svg"]).read_bytes()
            ranked = sens_payload["ranked_parameters"]
            selected_entry = next(
                (entry for entry in ranked if entry["name"] == params.sensitivity_param),
                ranked[0] if ranked else None,
            )
            sensitivity_summary = {
                "baseline_fitness": sens_payload["baseline_fitness"],
                "grid_points": sens_payload["grid_points"],
                "focus_parameter": selected_entry,
                "ranked_parameters": ranked,
            }
            artifacts.append(
                ArtifactWriteSpec(
                    artifact_type="sensitivity_svg",
                    filename="parameter_sensitivity.svg",
                    content_type="image/svg+xml",
                    data=sens_svg_bytes,
                )
            )

    summary = {
        "algorithm": opt_result.algorithm,
        "pop_size": opt_result.pop_size,
        "max_iter": opt_result.max_iter,
        "seed": opt_result.seed,
        "image_count": len(image_paths),
        "initial_best_fitness": float(opt_result.initial_best_fitness),
        "best_fitness": float(opt_result.best_fitness),
        "best_params": result_dict["best_params"],
        "best_vector": result_dict["best_vector"],
        "convergence_history": result_dict["convergence_history"],
        "iteration_traces": result_dict["iteration_traces"],
        "eval_count": int(opt_result.eval_count),
        "runtime_seconds": float(opt_result.runtime_seconds),
        "sensitivity": sensitivity_summary,
    }
    return summary, artifacts
