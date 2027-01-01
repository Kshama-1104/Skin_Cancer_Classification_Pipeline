# Changelog

All notable changes to this project are documented here.

> **Release Status:** **`v1.0.0 — Initial Research Release`** is the latest official stable release (`2026-12-04`, [`releases/tag/v1.0.0`](https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/releases/tag/v1.0.0)). Retrospective historical milestones (`v0.1.0`–`v0.9.0`, `2025-10-10`–`2026-12-04`) and post-`v1.0.0` engineering pre-releases (`v1.1.0-alpha.1`–`v1.1.0-rc.1`, `2026-12-05`) are documented in [docs/development/releases.md](docs/development/releases.md) and [HISTORICAL_RELEASE_ROADMAP.md](HISTORICAL_RELEASE_ROADMAP.md) with `make_latest=false`. Published releases follow [Semantic Versioning](docs/development/releases.md#3-semantic-versioning-strategy).

---

## [Unreleased]

### Added & Verified (API `1.2.6` / SDKs `1.0.0` GA)
- **Python SDK `1.0.0` (PyPI):** Published [`skin-cancer-ai==1.0.0`](https://pypi.org/project/skin-cancer-ai/) via GitHub Actions OIDC Trusted Publishing; clean consumer install verified.
- **TypeScript SDK `1.0.0` (npm):** Published [`skin-cancer-ai@1.0.0`](https://www.npmjs.com/package/skin-cancer-ai) via `npm stage publish` with GitHub Actions Sigstore provenance; clean consumer install verified.
- **Java SDK `1.0.0` (Maven Central):** Published [`io.github.kshama-1104:skin-cancer-ai:1.0.0`](https://repo.maven.apache.org/maven2/io/github/kshama-1104/skin-cancer-ai/1.0.0/) with GPG RSA-4096 signatures; clean empty-repo Java 17 resolution verified.
- **Staging Live Integration (`POST /api/v1/predict`):** Verified genuine authenticated inference against AWS staging (`api/app/` `1.2.6`, `MobileNetV3Large` `mobilenet_v3_large_vit8788`, `0=benign`, `1=malignant`) across Direct API (`HTTP 200`), Python `1.0.0`, TypeScript `1.0.0`, and Java `1.0.0` with matching outputs. Temporary `predict:write` key was revoked (`HTTP 401` confirmed) and temporary QA account was deactivated and locked (not deleted). *(Staging validation only — not production certification.)*

### Fixed
- Verify `evaluate_checkpoint.py --sha256` before loading TorchScript models as well as state-dict checkpoints.

---

## [v1.1.0-rc.1] - 2026-12-05 *(Pre-Release)*

### Added
- Added automated `unittest` unit and integration suite under `tests/` (`test_experiment_engine.py`, `test_inference_platform.py`, `test_optimization_system.py`).

### Documentation
- Updated `README.md`, `CHANGELOG.md`, and `docs/development/releases.md` with `skin_cancer_pipeline` CLI guides (`scc-experiment`, `scc-infer`, `scc-optimize`) and full granular SemVer release history (`v0.1.0` through `v1.1.0-rc.1`).

---

## [v1.1.0-beta.1] - 2026-12-05 *(Pre-Release)*

### Added
- **Integrated Metaheuristic Optimization System (`skin_cancer_pipeline/optimization/`, `scc-optimize` CLI):** Standalone PSO, GWO, WOA, GA, and HHO optimizers, sequential & adaptive stagnation-aware hybrid controllers, 11-parameter deterministic image enhancement, no-reference quality objective `(entropy, contrast, edge)`, multi-algorithm benchmarking, 1D parameter sensitivity sweeps, convergence SVGs, and raw-vs-enhanced classification ablation integration.

---

## [v1.1.0-alpha.2] - 2026-12-05 *(Pre-Release)*

### Added & Security
- **Model Management & Inference Platform (`skin_cancer_pipeline/inference/`, `models/registry.json`, `scc-infer` CLI):** Centralized model registry explicitly distinguishing verified PyTorch/TorchScript artifacts from unavailable TensorFlow `.keras` runtimes, shared train/eval/serve preprocessing parity, mandatory pre-load SHA-256 verification (including legacy `server.py` TorchScript verification), strict `weights_only=True` deserialization, CLI prediction, and Flask REST API (`/health`, `/ready`, `/models`, `/predict`).

---

## [v1.1.0-alpha.1] - 2026-12-05 *(Pre-Release)*

### Added
- **Unified Research Experimentation Engine (`skin_cancer_pipeline/`, `pyproject.toml`, `scc-experiment` CLI):** Core typed exceptions/logging foundation, centralized dataset validation & stratified splitting, training-only augmentations, configurable YAML/JSON experiment management, CNN/ResNet-CBAM/ViT-CBAMTokens/Swin builders, `FocalLoss` & differential LR support, optimizers (`adamw`/`adamax`/`nadam`/`sgd`/`adam`) and schedulers (`cosine`/`onecycle`/`step`), early stopping, safe checkpoint save/restore, precision/recall/F1/accuracy/ROC-AUC/confusion-matrix reporting, and SVG visualization & cross-run comparison.

### Previous Retrospective Release Engineering (`2026-12-04`)
- Replaced temporary non-SemVer historical tags with annotated semantic version tags (`v0.1.0` through `v0.9.0`) and published retrospective GitHub Releases (`make_latest=false`), keeping `v1.0.0` as the latest stable release.
- Updated [.github/workflows/release.yml](.github/workflows/release.yml) to skip `scripts/validate_repo.py` with an explicit notice and run fallback `compileall` syntax validation on pre-validator historical tags.

---

## [v1.0.0] - 2026-12-04

### Added
- Committed root [LICENSE](LICENSE) (`Apache License 2.0`, `Copyright 2026 Kshama Mishra`) and [NOTICE](NOTICE) (Apache-2.0 Section 4(d) attribution and third-party dependency notices).
- Added [docs/research/dataset-manifest.md](docs/research/dataset-manifest.md) cataloguing external private archives (`d.zip`, `edited.zip`, `n.zip`) vs. SHA-256-verified repository artifacts, and [scripts/evaluate_checkpoint.py](scripts/evaluate_checkpoint.py) for reproducible held-out `test/` evaluations.
- Added [skin cancer deploy web page/inference_utils.py](skin%20cancer%20deploy%20web%20page/inference_utils.py) centralizing strict `weights_only=True` checkpoint loading, SHA-256 verification, and model-aligned ImageNet preprocessing (`PREPROCESS_MODE=resize_crop`, `RESIZE_SIZE=256`, `CenterCrop(224)`).
- Added unified root [requirements.txt](requirements.txt) for research, repository validation, and inference dependencies.
- Created structured modular documentation hub under [docs/](docs/README.md) (`22` focused guides covering system architecture, pipeline workflow, model architectures, hybrid HPO, methodology, dataset protocols, experimental results, publications, patent status, installation, training, evaluation, inference, reproducibility, coding standards, testing, releases, and troubleshooting).
- Added [scripts/validate_repo.py](scripts/validate_repo.py) and [.github/workflows/ci.yml](.github/workflows/ci.yml) for automated Markdown link/anchor, Mermaid diagram, YAML syntax, and Python compilation (`py_compile`) checks.
- Configured GitHub release automation and contributor templates: [.github/release.yml](.github/release.yml), [.github/RELEASE_TEMPLATE.md](.github/RELEASE_TEMPLATE.md), [.github/workflows/release.yml](.github/workflows/release.yml), [.github/ISSUE_TEMPLATE/config.yml](.github/ISSUE_TEMPLATE/config.yml), [.github/ISSUE_TEMPLATE/experiment_proposal.yml](.github/ISSUE_TEMPLATE/experiment_proposal.yml), and [.github/ISSUE_TEMPLATE/reproducibility_issue.yml](.github/ISSUE_TEMPLATE/reproducibility_issue.yml).
- Implemented local inference and deployment utilities in [skin cancer deploy web page/](skin%20cancer%20deploy%20web%20page): shared safe loader & preprocessing helpers ([inference_utils.py](skin%20cancer%20deploy%20web%20page/inference_utils.py)), TorchScript model exporter ([export_to_torchscript.py](skin%20cancer%20deploy%20web%20page/export_to_torchscript.py)), core Flask REST server ([server.py](skin%20cancer%20deploy%20web%20page/server.py)), HTML/JS interface ([static/index.html](skin%20cancer%20deploy%20web%20page/static/index.html)), and four `timm` `vit_base_patch16_224` Flask variants (`d1/`, `d2/`, `d5/`, `df/`).
- Implemented legacy TensorFlow/Keras CLI prediction scripts and diagnostic logs under [skin cancer checker/](skin%20cancer%20checker).
- Implemented stratified dataset splitter ([split_dataset.py](skin%20cancer%20metaheriquest/d1/split_dataset.py)) preserving class ratios with `random.seed(42)`.
- Committed two model checkpoints: [best_mobilenetv3large_model.keras](5%20models%20with%204%20optimizers/MobileNetV3Large-SGD/best_mobilenetv3large_model.keras) (`21.1 MB`) and [final_vit_pytorch.pt](VIT/vit-87.88%25/final_vit_pytorch.pt) (`12.5 MB`, `mobilenet_v3_large` `state_dict`).

### Changed
- Added `pandas>=2.0.0` and `jupyter>=1.0.0` to root [requirements.txt](requirements.txt) and harmonized bounds (`numpy>=1.24.0,<2.0` / `<1.28.0`) across `skin cancer deploy web page/{,d1,d2,d5,df}/requirements.txt`.
- Added `--source-dir`, `--output-dir`, `--train-ratio`, `--val-ratio`, `--test-ratio`, `--seed`, and `--yes` CLI arguments to [split_dataset.py](skin%20cancer%20metaheriquest/d1/split_dataset.py) for reproducible 2-way or 3-way splits.
- Updated [assets/banner.svg](assets/banner.svg) stats bar (`96.21% Val Acc (ViT)`, `78 Experiment Runs`, `Binary & 14-Class`) to match code-verified baselines.
- Rebuilt [README.md](README.md) with verified validation-split summaries across all 78 experiment files, dataset protocol separation (`Protocol A1`, `Protocol A2`, `Protocol B`), authentic `VIT/vit-97.70%/` confusion matrix and ROC plots, release governance links, and Apache-2.0 license notice.
- Expanded [CONTRIBUTING.md](CONTRIBUTING.md) with language policy, research-integrity safeguards, notebook/checkpoint standards, direct-to-`main` workflow rules, and four contribution summary templates.
- Expanded [.github/PULL_REQUEST_TEMPLATE.md](.github/PULL_REQUEST_TEMPLATE.md) with protocol tracking, validation outputs, research-integrity checks, and security review prompts.

### Fixed
- Aligned default inference preprocessing in `server.py` and `d1`–`df/app.py` to `PREPROCESS_MODE=resize_crop` (`Resize(256) + CenterCrop(224) + ImageNet Normalize`) matching PyTorch training/validation pipelines; enforced strict `torch.load(..., weights_only=True)` without falling back to unrestricted pickle loading; removed hardcoded `DRIVE_FILE_ID` in `df/app.py` and mandated `MODEL_SHA256` verification before loading remote downloads; disabled simulated/random fallback predictions in `skin cancer checker/{simple,ultimate,advanced}_predictor.py`; removed ungrounded `VIT/vit-91.36%/import matplotlib.py`; and updated unlinked `assets/*.svg` charts to verified counts.
- Hardened Flask inference apps (`server.py`, `d1/app.py`, `d2/app.py`, `d2/app1.py`, `d5/app.py`, `df/app.py`): defaulted `HOST=127.0.0.1` and `debug=False` (env-configurable), added `MAX_CONTENT_LENGTH = 16 MB` and `Image.MAX_IMAGE_PIXELS = 25_000_000`, and validated uploaded extensions.
- Added `--preset mobilenet_v3_large_256` and safe `weights_only=True` fallback in [export_to_torchscript.py](skin%20cancer%20deploy%20web%20page/export_to_torchscript.py) to match [VIT/vit-87.88%/final_vit_pytorch.pt](VIT/vit-87.88%25/final_vit_pytorch.pt).
- Corrected relative path depth in [docs/architecture/system-architecture.md](docs/architecture/system-architecture.md) and GitHub-style heading anchor slugification in [scripts/validate_repo.py](scripts/validate_repo.py).

### Research
- Benchmarked six TF/Keras backbones (`Custom CNN`, `DenseNet201`, `EfficientNetB0`, `InceptionV3`, `MobileNetV3Large`, `ResNet152`) across baseline training, two-stage fine-tuning (`MixUp`, `AdamW`), `EarlyStopping`, and a 20-configuration optimizer matrix (`Adamax`, `AdamW`, `Nadam`, `SGD`) on the 3,297-image binary dataset (`d.zip`, 2,637 train / 660 val), reaching `89.85%` validation accuracy with `DenseNet201 + Nadam`.
- Evaluated attention and hierarchical transformer architectures in [CBAM and other/](CBAM%20and%20other): `ResNet50 + CBAM` (`90.76%` val acc on 80/20), `ViT-B/16 + CBAMTokens` (`89.09%` val acc on 70/30), `swin_base_patch4_window7_224` + AMP + `FocalLoss` (`91.36%`), and `DermaViT224` (`91.97%`).
- Executed progressive Vision Transformer iterations in [VIT/](VIT) reaching `92.58%` (`d.zip`) and `96.21%` (`edited.zip`) validation accuracy, with plot-only artifacts in [VIT/vit-97.70%/](VIT/vit-97.70%25) showing `645/660` (`97.73%`) and `0.999` per-class ROC-AUC.
- Formulated a sequential hybrid metaheuristic optimization pipeline (`PSO -> GWO -> WOA -> GA -> HHO`) in [skin cancer metaheriquest/](skin%20cancer%20metaheriquest) across 11 enhancement parameters (`fitness_full = 2.1329` over 36,656 images) and applied offline enhancement via [vit_aug.ipynb](skin%20cancer%20metaheriquest/a2/vit_aug.ipynb).
- Scaled differential-LR `vit_base_patch16_224` with `WeightedRandomSampler` across the 14-class, 36,656-image dataset (`n.zip`, 29,322 train / 7,334 val) in [37k dataset train models/](37k%20dataset%20train%20models), achieving `91.11%` validation accuracy and `0.9915` Macro AUC ([meta_vit.ipynb](37k%20dataset%20train%20models/91.11%25%2037k/meta_vit.ipynb)).

### Documentation
- Established [docs/development/releases.md](docs/development/releases.md) defining Semantic Versioning rules, the adjusted `v1.0.0`–`v2.0.0` release roadmap, release asset verification rules, and first-release readiness criteria.
- Documented Springer Nature LNEE Vol. 1654 publication (`DOI: 10.1007/978-3-032-27343-7_35`), the under-review adaptive hybrid metaheuristic manuscript, and the pending patent application verification table in [docs/research/](docs/research/publications.md).

### Security
- Hardened [SECURITY.md](SECURITY.md) with academic-only / non-clinical disclaimer, private vulnerability reporting guidelines, warnings on unguarded `torch.load` deserialization, Flask `debug=True`/`0.0.0.0` exposure in deployment variants, upload size (`MAX_CONTENT_LENGTH`) and filename safety, and external weight provenance verification for `df/app.py`.

---

## Published Release Entry Format

When formal releases begin at `v1.0.0`, new entries above `[Unreleased]` follow this exact structure:

```markdown
## [v1.0.0] - YYYY-MM-DD

### Added
- Actual new capabilities.

### Changed
- Actual modifications.

### Research
- Verified research and experimental contributions.

### Documentation
- Relevant documentation improvements.

### Validation
- Tests and validation commands actually executed.
```
