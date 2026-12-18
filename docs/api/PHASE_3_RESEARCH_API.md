# Phase 3 Research API Guide

> **Academic Research Disclaimer:** All outputs, quality fitness metrics, validation benchmarks, and checkpoint evaluations are strictly for academic research and educational use and must not be used for clinical diagnosis.

---

## 1. Image Enhancement (`enhancement.py`)

- **`POST /api/v1/research/enhancement`** (`research:execute`): Runs deterministic `skin_cancer_pipeline.optimization.enhancement.enhance_image_array` on a single uploaded image (HSV `V`-channel pure-NumPy CLAHE + RGB jitter + Gaussian blur + unsharp blend + seeded noise). Returns `EnhancementSingleResponse` with lossless base64 PNG output and no-reference quality metrics before/after.
  - Supports either `preset_id` (`hybrid_hpo_11d_full`, `hpo_9d_sample200`, `identity_baseline`), `params_json`, or individual form fields within documented bounds:
    - `clahe_prob`: `0.0..1.0`, `clahe_clip`: `1.0..8.0`, `clahe_tile_size`: `8 | 16 | 32`
    - `brightness` / `contrast` / `saturation`: `0.5..1.7`, `hue`: `-0.2..0.2`
    - `blur_sigma`: `0.0..3.0`, `sharpen`: `0.0..2.0`, `noise_std`: `0.0..0.05`, `unsharp_prob`: `0.0..1.0`
- **`GET /api/v1/research/enhancement/presets`** (`research:read`): Lists verified repository HPO presets.
- **`POST /api/v1/research/enhancement/batch`** (`research:execute`): Accepts a ZIP archive and queues a persistent `enhancement_batch` job producing `enhanced_images.zip` and `enhancement_manifest.json`.

---

## 2. Hybrid Metaheuristic Optimization

- **`GET /api/v1/research/optimization/algorithms`** (`research:read`): Lists `pso`, `gwo`, `woa`, `ga`, `hho`, `hybrid_sequential`, `hybrid_adaptive`, fitness weights (`entropy=0.45`, `contrast=0.30`, `edge=0.25`), bounds (`research_max_pop_size`, `research_max_iterations`, `research_max_opt_images`), and explicitly excluded training operations (`run_enhancement_ablation`).
- **`POST /api/v1/research/optimization`** (`research:execute`): Runs `run_optimizer` asynchronously over an uploaded ZIP image sample, preserving `[0, 1]^11` bounds and seed reproducibility, and generating `optimization_result.json`, `convergence_curve.svg`, and optional `sensitivity_<param>.svg`.

---

## 3. Model Evaluation & Protocol-Strict Comparison

- **`POST /api/v1/research/evaluate`** (`research:execute`): Evaluates a verified server-side `model_id` asynchronously against a user-uploaded ZIP dataset organized as `<class_name>/<image>`.
  - Computes `accuracy`, `macro_precision/recall/f1`, `weighted_precision/recall/f1`, `average_loss`, `confusion_matrix`, `classification_report`, `inference_seconds`, plus `roc_auc`, binary `sensitivity`/`specificity`, and ROC curve `(fpr, tpr, thresholds)` points when all classes are represented.
  - Emits explicit `metric_caveat` warnings whenever `evaluation_split` is not an independent held-out test set.
- **`GET /api/v1/research/benchmarks`** (`research:read`): Exposes verified historical benchmark entries (Tracks 1–5) tagged by `dataset_id`, `num_classes`, `split_protocol`, `input_preprocessing`, `evaluation_split`, `stochastic_val_aug`, and `checkpoint_available_locally`.
- **`POST /api/v1/research/compare`** (`research:write`): Compares owned `evaluation_run_ids` and/or `historical_benchmark_ids`. Refuses to blend incompatible protocols on a single leaderboard—returns `overall_comparable`, `incompatibility_reasons`, `incompatible_pairs`, and protocol-homogeneous `comparable_groups`.

---

## 4. Research Jobs, Artifacts & Usage Accounting

- **`GET /api/v1/research/jobs/{job_id}`** (`research:read`): Persistent job status, progress, and artifact metadata.
- **`GET /api/v1/research/jobs/{job_id}/results`** (`research:read`): Completed `result_summary` and artifact list (`409` while non-completed).
- **`POST /api/v1/research/jobs/{job_id}/cancel`** (`research:write`): Cancels a `queued` or `running` job (`409` on completed/failed terminal jobs).
- **`GET /api/v1/research/jobs/{job_id}/artifacts/{artifact_id}`** (`research:read`): Downloads private artifacts after verifying job and user ownership.
- **Usage Tracking Rules:** Sync enhancement, job submissions (`enhancement/batch`, `optimization`, `evaluate`), and `compare` record idempotent `UsageRecord` rows keyed by `(request_id, endpoint)` with `operation_type`, `model_id`, `job_id`, and `usage_units`. Job status polling and artifact downloads do **not** generate execution usage records.
