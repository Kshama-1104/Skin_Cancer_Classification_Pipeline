# Phase 3 Research Codebase Audit

- **Repository:** `Kshama-1104/Skin_Cancer_Classification_Pipeline`
- **Baseline Audited:** Phase 2 commit `364d359` (`feature/phase-2-authentication`) -> Phase 3 branch `feature/phase-3-research-api`

---

## 1. Audited Research Capabilities & Findings

1. **Image Enhancement ([enhancement.py](../../skin_cancer_pipeline/optimization/enhancement.py)):**
   - Deterministic 11-parameter HSV/RGB enhancement (`clahe_prob`, `clahe_clip`, `clahe_tile`, `brightness`, `contrast`, `saturation`, `hue`, `blur_sigma`, `sharpen`, `noise_std`, `unsharp_prob`) with seeded Gaussian noise (`np.random.default_rng(seed)`).
   - Uses pure-NumPy HSV V-channel bilinear tile CLAHE + Pillow + `scipy.ndimage.gaussian_filter` (CPU-only, zero OpenCV or notebook state).
   - Colab notebooks ([Untitled0.ipynb](../../skin%20cancer%20metaheriquest/Untitled0.ipynb), [vit_aug.ipynb](../../skin%20cancer%20metaheriquest/a2/vit_aug.ipynb)) use OpenCV LAB-CLAHE (`cv2.createCLAHE`) and Google Drive paths; pixel outputs are closely aligned structurally rather than bit-identical to LAB-CLAHE OpenCV.
2. **Hybrid Metaheuristic Optimization ([algorithms.py](../../skin_cancer_pipeline/optimization/algorithms.py), [fitness.py](../../skin_cancer_pipeline/optimization/fitness.py), [analysis.py](../../skin_cancer_pipeline/optimization/analysis.py)):**
   - Verified optimizers: `pso`, `gwo`, `woa`, `ga`, `hho`, `hybrid_sequential`, `hybrid_adaptive` (`AdaptiveHybridController` with `stagnation_patience`).
   - Searches `[0, 1]^11` over `ImageEnhancementObjective` (`0.45 * entropy + 0.30 * contrast + 0.25 * edge` relative gain over `eval_max_side=128` thumbnails).
   - `run_enhancement_ablation` launches full PyTorch `run_experiment` training and was explicitly excluded from Phase 3 API exposure.
3. **Model Evaluation ([evaluation.py](../../skin_cancer_pipeline/experiment/evaluation.py), [scripts/evaluate_checkpoint.py](../../scripts/evaluate_checkpoint.py)):**
   - Datasets (`d.zip`, `edited.zip`, `n.zip`) are external (`used dataset/` contains only `.gitkeep`). Only `VIT/vit-87.88%/final_vit_pytorch.pt` and `5 models with 4 optimizers/MobileNetV3Large-SGD/best_mobilenetv3large_model.keras` are committed locally.
   - API evaluation is therefore restricted to **verified registered server-side PyTorch models** evaluated against **user-uploaded sandboxed `<class>/<image>` datasets**.
4. **Model Comparison ([visualization.py](../../skin_cancer_pipeline/experiment/visualization.py), [experimental-results.md](../research/experimental-results.md), [research-methodology.md](../research/research-methodology.md)):**
   - Historical Track 1–5 runs span incompatible splits (`80/20` vs `70/30`), datasets (`d.zip` vs `edited.zip` vs `n.zip`), class counts (`2` vs `14`), and stochastic `val_gen` usage. All metrics must remain protocol-partitioned and labeled as validation/research benchmarks.

---

## 2. Package Coupling & Dependency Resolution

- **Blocker 1 Resolved:** `skin_cancer_pipeline/experiment/config.py` imported `skin_cancer_pipeline.inference.preprocess`, triggering `skin_cancer_pipeline/inference/__init__.py` -> `create_app` -> `import flask`. Resolved via PEP 562 lazy `__getattr__` in [skin_cancer_pipeline/inference/__init__.py](../../skin_cancer_pipeline/inference/__init__.py), allowing `experiment` and `PreprocessConfig` imports inside FastAPI while preserving legacy Flask `from skin_cancer_pipeline.inference import create_app`.
- **Blocker 2 Resolved:** Added `scipy`, `scikit-learn`, and `PyYAML` to [api/requirements.txt](../../api/requirements.txt) and bundled `skin_cancer_pipeline/` + HPO preset artifacts into [api/Dockerfile](../../api/Dockerfile).
