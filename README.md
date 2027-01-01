<div align="center">

<img src="./assets/banner.svg" alt="Skin Cancer Classification Pipeline Banner" width="100%"/>

# Skin Cancer Classification Pipeline

**Research-driven dermatological image analysis through deep learning, attention mechanisms, Vision Transformers, and hybrid metaheuristic image enhancement.**

[![GitHub Stars](https://img.shields.io/github/stars/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project?style=flat-square&logo=github&labelColor=black&color=ffcb47)](https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/stargazers)
[![GitHub Forks](https://img.shields.io/github/forks/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project?style=flat-square&logo=github&labelColor=black&color=369eff)](https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/network/members)
[![GitHub Contributors](https://img.shields.io/github/contributors/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project?style=flat-square&labelColor=black&color=c4f042)](https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/graphs/contributors)
[![Last Commit](https://img.shields.io/github/last-commit/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/main?style=flat-square&labelColor=black&color=60a5fa)](https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/commits/main)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white&labelColor=black)](docs/guides/installation.md)
[![Documentation](https://img.shields.io/badge/Docs-docs%2FREADME.md-369eff?style=flat-square&logo=readthedocs&logoColor=white&labelColor=black)](docs/README.md)
[![Validation CI](https://img.shields.io/github/actions/workflow/status/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/ci.yml?branch=main&style=flat-square&label=CI&labelColor=black)](.github/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-369eff?style=flat-square&labelColor=black)](LICENSE)

[Documentation Hub](docs/README.md) · [Experimental Results](docs/research/experimental-results.md) · [Reproducibility Guide](docs/guides/reproducibility.md) · [Inference Guide](docs/guides/inference.md) · [Publications](docs/research/publications.md)

</div>

---

> [!IMPORTANT]
> **Academic Research Disclaimer:** This repository is strictly for **academic research and educational purposes**. All reported accuracies are **validation-split metrics** on external datasets, and no component is certified for clinical diagnosis or patient care.

## Table of Contents

- [Project Overview](#project-overview)
- [Research Highlights](#research-highlights)
- [Key Technical Contributions](#key-technical-contributions)
- [Research Architecture](#research-architecture)
- [End-to-End Pipeline](#end-to-end-pipeline)
- [Research Methodology](#research-methodology)
- [Dataset Descriptions and Protocols](#dataset-descriptions-and-protocols)
- [CNN and Transfer-Learning Architectures](#cnn-and-transfer-learning-architectures)
- [Attention Mechanisms and CBAM](#attention-mechanisms-and-cbam)
- [Vision Transformers and Swin](#vision-transformers-and-swin)
- [Hybrid Metaheuristic Enhancement](#hybrid-metaheuristic-enhancement)
- [Experimental Results and Comparative Evaluation](#experimental-results-and-comparative-evaluation)
- [Installation and Environment Setup](#installation-and-environment-setup)
- [Dataset Configuration](#dataset-configuration)
- [Training Instructions](#training-instructions)
- [Evaluation Instructions](#evaluation-instructions)
- [Inference Instructions](#inference-instructions)
- [Repository Structure](#repository-structure)
- [Research Publications](#research-publications)
- [Patent Application](#patent-application)
- [Limitations and Reproducibility](#limitations-and-reproducibility)
- [Releases](#releases)
- [Contributing](#contributing)
- [Security](#security)
- [Acknowledgements](#acknowledgements)
- [License](#license)

---

## Project Overview

This repository consolidates **78 documented experiment files** (77 Jupyter notebooks plus `CNN-SGD.json`), hybrid metaheuristic image enhancement pipelines, TorchScript export tooling, and local Flask inference prototypes developed for automated skin lesion classification.

Experimentation addresses two distinct classification formulations:
1. **Binary Malignancy Classification (`benign` vs. `malignant`):** Evaluated on a `3,297`-image dataset (`80/20` split of `2,637` train / `660` validation in standard tracks; `70/30` split of `2,307` train / `990` validation in Token-CBAM tracks).
2. **14-Class Dermatological & Viral Classification:** Evaluated on a `36,656`-image dataset (`29,322` train / `7,334` validation) spanning neoplastic, benign, and viral skin conditions.

For full technical documentation, browse the **[Documentation Hub](docs/README.md)**.

---

## Research Highlights

- **78 Executed Experiment Files** spanning TensorFlow/Keras CNNs, 20 model-optimizer pairings, PyTorch attention hybrids, Swin Transformers, progressive Vision Transformers, and 14-class ViT scaling.
- **92.58% → 96.21% Binary Validation Accuracy (ViT-Base)** moving from raw `d.zip` (`92.58%`, Macro AUC `0.9770`) to preprocessed `edited.zip` (`96.21%`, Macro AUC `0.9932`), with plot-only milestone `VIT/vit-97.70%/` showing `645/660` (`97.73%`) on its saved confusion matrix and `0.999` per-class ROC-AUC.
- **91.11% Validation Accuracy (0.9915 Macro AUC)** on the imbalanced **14-class, 36,656-image** dataset using differential-LR `vit_base_patch16_224` and `WeightedRandomSampler`.
- **Sequential Hybrid Enhancement HPO (`PSO -> GWO -> WOA -> GA -> HHO`)** optimizing 11 image enhancement parameters (`fitness_full = 2.1329`) across all 36,656 images.
- **Peer-Reviewed Output:** Supported by a published Springer Nature book chapter ([DOI: 10.1007/978-3-032-27343-7_35](https://doi.org/10.1007/978-3-032-27343-7_35)), a second manuscript under review, and a published patent application.

---

## Key Technical Contributions

Standard architectures (ResNet, DenseNet, EfficientNet, Inception, MobileNet, ViT, Swin, CBAM) and metaheuristics (PSO, GWO, WOA, GA, HHO) come from established literature. The verified contributions of this codebase lie in their **integration, adaptation, empirical benchmarking, and optimization** (see [Research Contributions](docs/research/research-contributions.md)):

| Contribution Area | Verified Implementation | Reference |
| :--- | :--- | :--- |
| **Hybrid 5-Operator Enhancement HPO** | Sequential `PSO -> GWO -> WOA -> GA -> HHO` search over 11 CLAHE, color, blur, unsharp, and noise parameters using subset-then-full no-reference quality evaluation. | [hybrid-optimization.md](docs/architecture/hybrid-optimization.md) |
| **Token-Adapted CBAM for ViT** | Custom `CBAMTokens` (`ChannelAttentionToken` + `Conv1d` `SpatialAttentionToken`) wrapped around `vit_base_patch16_224` (`ViTWithTokenCBAM`), benchmarked alongside 2D `ResNet50 + CBAM`. | [model-architectures.md](docs/architecture/model-architectures.md) |
| **Controlled CNN & Optimizer Matrix** | Uniform evaluation across baseline training, two-stage fine-tuning (`MixUp`, `AdamW`), early stopping, and 20 `(architecture × optimizer)` combinations. | [experimental-results.md](docs/research/experimental-results.md) |
| **Progressive & Scaled ViT Pipelines** | Iterative regularization (`Adapter`, `patch8`, `OneCycleLR`, `CosineAnnealingLR`, `MixUp`/`CutMix`, `FocalLoss`, `SWA`/`EMA`) and differential-LR 14-class training. | [research-methodology.md](docs/research/research-methodology.md) |

---

## Research Architecture

```mermaid
flowchart TD
    Data["External Datasets<br/>(d.zip / edited.zip: 3,297 | n.zip: 36,656)"] --> Split["Dataset Stratification<br/>split_dataset.py"]
    Data --> HPO["Hybrid Metaheuristic HPO<br/>PSO -> GWO -> WOA -> GA -> HHO"]
    HPO -->|"11 optimal params"| Enh["Offline Batch Enhancement<br/>vit_aug.ipynb"]

    Split --> Tracks["5 Experimental Training Tracks"]
    Enh --> Tracks

    Tracks --> T1["Track 1: TF/Keras CNNs (16 runs)"]
    Tracks --> T2["Track 2: Optimizer Matrix (20 runs)"]
    Tracks --> T3["Track 3: CBAM & Swin Hybrids (13 runs)"]
    Tracks --> T4["Track 4: Binary ViT Progression (23 runs)"]
    Tracks --> T5["Track 5: 14-Class ViT (6 runs)"]

    T1 & T2 & T3 & T4 & T5 --> Val["Validation Evaluation & Plots<br/>(Acc, F1, Confusion Matrix, ROC-AUC)"]
    Val --> Ckpt["Saved Checkpoints (.keras / .pt)"]
    Ckpt --> Export["export_to_torchscript.py"]
    Export --> Web["Flask Inference UI<br/>(server.py, d1/d2/d5/df)"]
```

Detailed component boundaries live in [docs/architecture/system-architecture.md](docs/architecture/system-architecture.md).

---

## End-to-End Pipeline

1. **Data Preparation:** Organize class directories (`train/<class>`, `val/<class>`) via [split_dataset.py](skin%20cancer%20metaheriquest/d1/split_dataset.py) or extract Colab dataset archives.
2. **Image Enhancement Search & Application:** Optimize 11 enhancement parameters on a 3,000-image subset followed by 36,656-image verification ([Untitled0.ipynb](skin%20cancer%20metaheriquest/Untitled0.ipynb)), then transform the corpus ([vit_aug.ipynb](skin%20cancer%20metaheriquest/a2/vit_aug.ipynb)).
3. **Model Training:** Execute two-stage fine-tuning (head warmup → backbone unfreezing) or single-phase differential-LR training (`BACKBONE_LR=1e-5`, `HEAD_LR=2e-4`) with class-imbalance handling.
4. **Validation & Export:** Reload best validation checkpoints, export classification reports / confusion matrices / ROC plots, and trace PyTorch weights to TorchScript for local Flask serving.

Full workflow diagrams: [docs/architecture/pipeline-workflow.md](docs/architecture/pipeline-workflow.md).

---

## Research Methodology

All experiments evaluate models on a **validation split** (`660` or `990` samples for binary; `7,334` samples for 14-class) using `accuracy_score`, per-class `classification_report`, confusion matrices, and Binary or Macro One-vs-Rest ROC-AUC. Results across distinct splits (`80/20` vs. `70/30`), dataset variants (`d.zip` vs. `edited.zip`), and tasks (`2`-class vs. `14`-class) are strictly separated.

See [docs/research/research-methodology.md](docs/research/research-methodology.md).

---

## Dataset Descriptions and Protocols

| Protocol | Archive | Total | Train / Val Split | Classes | Notes |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **Protocol A1 (Binary)** | `d.zip`, `edited.zip` | 3,297 | 2,637 / 660 (80/20) | 2 | `benign` (360 val), `malignant` (300 val) |
| **Protocol A2 (Binary)** | `d.zip` | 3,297 | 2,307 / 990 (70/30) | 2 | Used in `CBAM 87.47%`–`89.09%` (`561` benign / `429` malignant val) |
| **Protocol B (14-Class)** | `n.zip` | 36,656 | 29,322 / 7,334 | 14 | `AK`, `BCC`, `BKL`, `Chickenpox`, `Cowpox`, `DF`, `HFMD`, `Healthy`, `MEL`, `Measles`, `Monkeypox`, `NV`, `SCC`, `VASL` |

Full class counts and imbalance statistics: [docs/research/dataset-protocols.md](docs/research/dataset-protocols.md).

---

## CNN and Transfer-Learning Architectures

Six TF/Keras architectures are benchmarked across [6 models normal training/](6%20models%20normal%20training), [5 model with finetune/](5%20model%20with%20finetune), [5 model with finetune early stopage/](5%20model%20with%20finetune%20early%20stopage), and [5 models with 4 optimizers/](5%20models%20with%204%20optimizers):
- **Custom Sequential CNN** (`128×128`), **DenseNet201** (`224×224`), **EfficientNetB0** (`224×224`), **InceptionV3** (`299×299`), **MobileNetV3Large** (`224×224`), and **ResNet152** (`224×224`).
- *Audit note:* `cnn-ft/cnn.ipynb` and `CNN-ft-e/cnn.ipynb` instantiate `EfficientNetB0` internally; `VIT/vit-87.88%/vit.ipynb` trains PyTorch `mobilenet_v3_large` (`final_vit_pytorch.pt`).

Architecture details: [docs/architecture/model-architectures.md](docs/architecture/model-architectures.md).

---

## Attention Mechanisms and CBAM

Implemented under [CBAM and other/](CBAM%20and%20other):
- **2D Spatial & Channel Attention (`ResNet50 + CBAM`):** Channel pooling (`AvgPool2d` + `MaxPool2d` + shared `1×1` Conv) and `7×7` spatial attention gates achieving up to **90.76%** validation accuracy (Macro AUC `0.9691`).
- **Token-Adapted CBAM (`CBAMTokens` on `ViT-B/16`):** `ChannelAttentionToken` MLP + `Conv1d` `SpatialAttentionToken` across patch tokens inside `ViTWithTokenCBAM` achieving up to **89.09%** on the 70/30 split (Macro AUC `0.9579`).

---

## Vision Transformers and Swin

- **Swin Transformer:** `swin_base_patch4_window7_224` reaches **90.45%** (`AdamW`) and **91.36%** with AMP + `FocalLoss` + imbalance-aware sampling ([Swin + AMP](CBAM%20and%20other/Swin%20+%20AMP%2091.36%25/Swin%20+%20AMP.ipynb)).
- **ViT-Base & ViT-Large (`timm`):** Iterative refinements in [VIT/](VIT) explore `vit_base_patch16_224`, `vit_base_patch8_224`, `vit_large_patch16_224`, residual bottleneck `Adapter` tuning, `OneCycleLR` / `CosineAnnealingLR` + warmup, `MixUp`/`CutMix`, `LabelSmoothing`, `FocalLoss`, `EMA`, and `SWA`.
- **Scaled 14-Class ViT:** Six `vit_base_patch16_224` runs in [37k dataset train models/](37k%20dataset%20train%20models) reach **91.11%** validation accuracy and **0.9915** Macro AUC (`meta_vit.ipynb`, 14 epochs).

---

## Hybrid Metaheuristic Enhancement

Implemented in [Untitled0.ipynb](skin%20cancer%20metaheriquest/Untitled0.ipynb) and applied in [vit_aug.ipynb](skin%20cancer%20metaheriquest/a2/vit_aug.ipynb):

- **Sequential Update Loop:** `PSO -> GWO -> WOA -> GA -> HHO` over 11 parameters (`clahe_prob`, `clahe_clip`, `clahe_tile`, `brightness`, `contrast`, `saturation`, `hue`, `blur_sigma`, `sharpen`, `noise_std`, `unsharp_prob`).
- **Objective Function:** Weighted relative gain across **unsupervised no-reference image quality metrics** (`0.45 * ShannonEntropy + 0.30 * ContrastStd + 0.25 * SobelEdge`).
- **Methodological Limitation:** The search optimizes image contrast/information statistics directly and is applied offline prior to training—it does **not** optimize classifier diagnostic accuracy inside the HPO loop.

Deep dive: [docs/architecture/hybrid-optimization.md](docs/architecture/hybrid-optimization.md).

---

## Experimental Results and Comparative Evaluation

> All numbers below are **validation-split metrics** (`660` val for Protocol A1; `990` val for Protocol A2; `7,334` val for Protocol B). Complete tables for all 78 experiments are in [docs/research/experimental-results.md](docs/research/experimental-results.md).

### Summary of Top Verified Configurations by Protocol

| Protocol & Dataset | Best Verified Configuration | Val Accuracy | ROC-AUC | Source |
| :--- | :--- | :---: | :---: | :--- |
| **A1 — TF/Keras Baseline (`d.zip`)** | `DenseNet201` (Adam → SGD) | 89.39% | — | [desnet_enh.ipynb](6%20models%20normal%20training/desnet/desnet_enh.ipynb) |
| **A1 — Optimizer Matrix (`d.zip`)** | `DenseNet201 + Nadam` | 89.85% | — | [DenseNet201-Nadam.ipynb](5%20models%20with%204%20optimizers/DenseNet201-Nadam/DenseNet201-Nadam.ipynb) |
| **A1 — Attention Hybrid (`d.zip`)** | `ResNet50 + CBAM` | 90.76% | 0.9691 | [resnet + CBAM.ipynb](CBAM%20and%20other/resnet%20+%20CBAM%2090.76%25/resnet%20+%20CBAM.ipynb) |
| **A2 — Token-CBAM (`d.zip`, 70/30)** | `ViT-B/16 + CBAMTokens` | 89.09% | 0.9579 | [inception.ipynb](CBAM%20and%20other/CBAM%2089.09%25/inception.ipynb) |
| **A1 — Swin Transformer (`d.zip`)** | `swin_base_patch4_window7_224` + AMP + FocalLoss | 91.36% | 0.9757 | [Swin + AMP.ipynb](CBAM%20and%20other/Swin%20+%20AMP%2091.36%25/Swin%20+%20AMP.ipynb) |
| **A1 — Binary ViT (`d.zip`)** | `ViT` + `OneCycleLR` + SWA + MixUp/CutMix | 92.58% | 0.9770 | [vit_enh.ipynb](VIT/vit-92.58%25/vit_enh.ipynb) |
| **A1 — Binary ViT (`edited.zip`)** | `ViT` + `OneCycleLR` + SWA + MixUp/CutMix | **96.21%** | **0.9932** | [vit_enh.ipynb](VIT/vit-94.70%25/vit_enh.ipynb) |
| **A1 — Binary Plot-Only (`vit-97.70%`)** | *(No `.ipynb`; verified from confusion matrix & ROC plots)* | **97.70%** *(plot: 97.73%)* | 0.999 *(class plot)* | [VIT/vit-97.70%/](VIT/vit-97.70%25) |
| **B — 14-Class ViT (`n.zip`, 36,656)** | `vit_base_patch16_224` (14 epochs, Diff-LR + Sampler) | **91.11%** | 0.9915 | [meta_vit.ipynb](37k%20dataset%20train%20models/91.11%25%2037k/meta_vit.ipynb) |

### Peak Plot Verification (`VIT/vit-97.70%/`)

<div align="center">
  <img src="./VIT/vit-97.70%25/inception_repl_confusion_matrix.png" alt="VIT 97.70% Confusion Matrix" width="46%"/>
  <img src="./VIT/vit-97.70%25/inception_repl_roc.png" alt="VIT 97.70% ROC Curve" width="46%"/>
</div>

*Saved plots in `VIT/vit-97.70%/` show `348` benign TP / `12` FP and `297` malignant TP / `3` FN (`645/660 = 97.73%`) with per-class AUC `0.999`. Because the corresponding training `.ipynb` is absent from that folder, this run is not treated as a code-verified universal baseline.*

---

## Installation and Environment Setup

```bash
git clone https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project.git
cd Skin-Cancer-Classification-Pipeline-AIML-Project
python -m venv .venv
```

Activate the environment (`.\.venv\Scripts\Activate.ps1` on Windows PowerShell or `source .venv/bin/activate` on Linux/macOS), then install dependencies:

```bash
# Local TorchScript inference & Flask server
pip install -r "skin cancer deploy web page/requirements.txt"

# Full research, validation, and inference environment
pip install -r requirements.txt
```

See [docs/guides/installation.md](docs/guides/installation.md) for variant requirements and TensorFlow version notes.

---

## Dataset Configuration

Raw datasets are stored externally (`used dataset/.gitkeep`); see [Dataset Manifest](docs/research/dataset-manifest.md) for verified counts and unavailable-archive disclosures. Expected layout is `train/<class>/`, `val/<class>/`, and `test/<class>/`. To create a reproducible 3-way split using [split_dataset.py](skin%20cancer%20metaheriquest/d1/split_dataset.py):

```bash
python "skin cancer metaheriquest/d1/split_dataset.py" --source-dir path/to/raw --output-dir path/to/out --train-ratio 0.7 --val-ratio 0.15 --test-ratio 0.15 --seed 42 --yes
```

See [docs/guides/dataset-setup.md](docs/guides/dataset-setup.md).

---

## Training Instructions

Open any notebook track via `jupyter notebook` (or Google Colab with GPU) and update `ZIP_PATH` / `TRAIN_DIR` / `VAL_DIR` at the top of Cell 0. Track entry points and runtime notes are documented in [docs/guides/training.md](docs/guides/training.md).

---

## Evaluation Instructions

Every notebook runs post-training validation evaluation (`accuracy_score`, `classification_report`, confusion matrix heatmap, and ROC curves). See [docs/guides/evaluation.md](docs/guides/evaluation.md) for output details and image enhancement quality verification (`SSIM`, `PSNR`, `preview_metrics.csv`).

---

## Inference Instructions

### Unified Python Package & CLI (`skin_cancer_pipeline`)

Install the unified Python package cleanly (`pip install -e .` alongside PyTorch/Flask dependencies) and run reproducible experimentation, verified inference, or hybrid enhancement optimization:

```powershell
# Experimentation engine (`split`, `train`, `evaluate`, `compare`)
python -m skin_cancer_pipeline.cli.experiment init-config --out exp.json --dataset-dir path/to/data --arch resnet18_cbam
python -m skin_cancer_pipeline.cli.experiment train --config exp.json

# Model management & verified REST/CLI inference (`models/registry.json`)
python -m skin_cancer_pipeline.cli.infer list-models --verify-sha256
python -m skin_cancer_pipeline.cli.infer predict --image "skin cancer checker/1.png"
python -m skin_cancer_pipeline.cli.infer serve --host 127.0.0.1 --port 8000

# Hybrid metaheuristic enhancement optimization (`benchmark`, `sensitivity`, `ablate`)
python -m skin_cancer_pipeline.cli.optimize benchmark --data-dir path/to/images --out-dir outputs/opt_bench

# Run automated unit and integration test suite
python -m unittest discover -s tests -v
```

Legacy deployment utilities (`export_to_torchscript.py`, `server.py`, and `d1/`–`df/`) remain preserved under `skin cancer deploy web page/` (covered in [docs/guides/inference.md](docs/guides/inference.md)).

---

## Repository Structure

```text
Skin-Cancer-Classification-Pipeline-AIML-Project/
├── .github/                           # CI workflow, PR template, and YAML issue templates
├── backend/                           # FastAPI AI Platform API (/api/v1), Alembic, Docker & Pytest suite
├── docs/                              # Architecture, research, guides, & developer docs
├── scripts/                           # Lightweight repository validation script
├── assets/                            # SVG visual assets
├── 37k dataset train models/          # 6 ViT-B/16 experiments (36,656 imgs, 14 classes)
├── 5 model with finetune/             # 5 TF/Keras fine-tuning notebooks
├── 5 model with finetune early stopage/ # 5 TF/Keras fine-tuning + EarlyStopping notebooks
├── 5 models with 4 optimizers/        # 20 optimizer-matrix notebooks + .keras checkpoint
├── 6 models normal training/          # 6 baseline TF/Keras CNN notebooks
├── CBAM and other/                    # ResNet50+CBAM, ViT+CBAMTokens, Swin+AMP, DermaViT224
├── VIT/                               # 22 ViT/MobileNet directories (87.42%–97.70%)
├── skin cancer checker/               # Legacy Keras CLI predictors & logs
├── skin cancer deploy web page/       # TorchScript exporter, Flask server, d1/d2/d5/df apps
├── skin cancer metaheriquest/         # Hybrid PSO+GWO+WOA+GA+HHO HPO & split_dataset.py
└── used dataset/                      # Dataset placeholder directory
```

Full inventory: [docs/development/project-structure.md](docs/development/project-structure.md).

---

## Research Publications

1. **Published Book Chapter (Springer Nature):**
   - **Title:** *Transformer-Enhanced CNN Framework for Automated Skin Cancer Classification*
   - **Authors:** Dhruv Tripathi, Milit Prakash Sahajwani, Kshama Mishra, Gagandeep Singh, Kartikeya Sharma, Piyush Bhushan Singh
   - **Venue:** *Emerging Technologies in Automation, Computation and Electronics* (*Lecture Notes in Electrical Engineering*, Vol. 1654), pp. 411–420
   - **DOI:** [https://doi.org/10.1007/978-3-032-27343-7_35](https://doi.org/10.1007/978-3-032-27343-7_35)
2. **Manuscript Under Review:**
   - **Title:** *Parallel Fitness-Driven Adaptive Controller in a Hybrid Metaheuristic Framework for Dermatological Image Enhancement in Skin Cancer Detection*
   - **Status:** *Under Review* (venue withheld pending peer review)

Full bibliographic details and code mappings: [docs/research/publications.md](docs/research/publications.md).

---

## Patent Application

A **published patent application** is associated with this skin cancer classification and dermatological image enhancement research. Publication of a patent application is **not** a patent grant. Official application title, number, and registry metadata are pending verification in [docs/research/patent-application.md](docs/research/patent-application.md).

---

## Limitations and Reproducibility

- Metrics are computed on **validation splits** without an isolated held-out test set.
- Raw datasets (`d.zip`, `edited.zip`, `n.zip`) are external, and `VIT/vit-97.70%/` lacks its training notebook.
- DullRazor hair removal is not implemented in the current notebooks.
- Full checklist & experiment reporting template: [docs/guides/reproducibility.md](docs/guides/reproducibility.md).

---

## Releases

> **Latest Published Release:** **[`v1.0.0 — Initial Research Release`](https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/releases/tag/v1.0.0)** (`2026-12-04`, commit `f14e1b56faa67d239a5ffc6d1bebf498030bab8d`), including verified TorchScript artifact `scripted_mobilenet_v3.pt` (`mobilenet_v3_large_256`) and SHA-256 manifest `checksums-v1.0.0.txt`.

- **GitHub Releases:** [github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/releases](https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/releases)
- **v1.0.0 Latest Release:** [`releases/tag/v1.0.0`](https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/releases/tag/v1.0.0)
- **All Semantic Tags:** [github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/tags](https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/tags)
- **Release History & Versioning Policy:** [docs/development/releases.md](docs/development/releases.md)
- **Historical Git Chronology Audit:** [HISTORICAL_RELEASE_ROADMAP.md](HISTORICAL_RELEASE_ROADMAP.md)
- **Changelog:** [CHANGELOG.md](CHANGELOG.md)

### Chronological Release History (`v0.1.0` – `v1.1.0-rc.1`)
Historical milestones and pre-releases (`v0.1.0`–`v0.9.0`, spanning original commits `2025-10-10`–`2026-12-04`) and post-`v1.0.0` engineering pre-releases (`v1.1.0-alpha.1`–`v1.1.0-rc.1`, `2026-12-05`) are all published with `make_latest=false`, preserving **`v1.0.0`** as the latest stable release:

- [**`v0.1.0 — Dataset Stratification & Visual Pipeline Foundation`**](https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/releases/tag/v0.1.0) *(Original commit: `2025-10-10`, `ffa67384` | Retrospective GitHub release: `2026-12-05`)* — Initial workspace setup, pipeline visuals, and stratified 2-way `split_dataset.py` baseline.
- [**`v0.2.0 — Hybrid Metaheuristic Optimization`**](https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/releases/tag/v0.2.0) *(Original commit: `2025-11-04`, `dd67be13` | Retrospective GitHub release: `2026-12-04`)* — Sequential `PSO -> GWO -> WOA -> GA -> HHO` enhancement HPO and `vit_aug.ipynb`.
- [**`v0.3.0-alpha.1`**](https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/releases/tag/v0.3.0-alpha.1) (`2025-11-17`, `90233823`) & [**`v0.3.0-beta.1`**](https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/releases/tag/v0.3.0-beta.1) (`2025-12-05`, `94f17fe9`) — Baseline TF/Keras CNN suite followed by two-stage fine-tuning (`MixUp`/`AdamW`) & `EarlyStopping`.
- [**`v0.3.0 — CNN Architectures and Benchmarking`**](https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/releases/tag/v0.3.0) *(Original commit: `2025-12-20`, `a7e0e827` | Retrospective GitHub release: `2026-12-04`)* — `20`-config optimizer benchmark matrix and `best_mobilenetv3large_model.keras`.
- [**`v0.4.0-alpha.1`**](https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/releases/tag/v0.4.0-alpha.1) (`2025-12-31`, `debbfcba`) & [**`v0.4.0-beta.1`**](https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/releases/tag/v0.4.0-beta.1) (`2026-01-02`, `82f6169b`) — PyTorch `CBAM` / `ResNet50+CBAM` attention and `Swin-Tiny` AMP + `FocalLoss`.
- [**`v0.4.0 — Attention Mechanisms and Swin Transformer`**](https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/releases/tag/v0.4.0) *(Original commit: `2026-01-04`, `0d701f31` | Retrospective GitHub release: `2026-12-04`)* — `ViT-B/16 + CBAMTokens`, `SkinViT224`, and `DermaViT224` domain ViT experiments.
- [**`v0.5.0 — Multi-Class Dermatological Classification`**](https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/releases/tag/v0.5.0) *(Original commit: `2026-01-15`, `6b95b446` | Retrospective GitHub release: `2026-12-04`)* — `14`-class, `36,656`-image `Meta-ViT` scaling (`n.zip`).
- [**`v0.6.0 — Vision Transformer Experiments`**](https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/releases/tag/v0.6.0) *(Original commit: `2026-02-10`, `7494be6c` | Retrospective GitHub release: `2026-12-04`)* — `22`-directory binary ViT optimization series (`VIT/`) and `final_vit_pytorch.pt` (`mobilenet_v3_large`).
- [**`v0.7.0 — Initial Inference Prototype`**](https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/releases/tag/v0.7.0) *(Original commit: `2026-02-25`, `7bb9c2d9` | Retrospective GitHub release: `2026-12-04`)* — Legacy CLI predictors, Flask `server.py` + `d1`/`d2`/`d5`/`df` prototypes, and initial `README.md` (pre-hardening).
- [**`v0.8.0 — Modular Architecture & Research Documentation Hub`**](https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/releases/tag/v0.8.0) *(Original commit: `2026-12-03`, `40c1079c` | Retrospective GitHub release: `2026-12-05`)* — Modular `docs/` hub, Mermaid system diagrams, and `scripts/validate_repo.py`.
- [**`v0.9.0 — Held-Out Evaluation Engine & Inference Security Hardening`**](https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/releases/tag/v0.9.0) *(Original commit: `2026-12-04`, `d46b0198` | Retrospective GitHub release: `2026-12-05`)* — Held-out `evaluate_checkpoint.py`, SHA-256 verification enforcement, `weights_only=True`, and `resize_crop` parity.
- [**`v1.0.0 — Initial Research Release`**](https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/releases/tag/v1.0.0) *(Commit & Published Date: `2026-12-04`, `f14e1b56` — **Latest**)* — Apache-2.0 licensing, CI + idempotent release automation, and verified `scripted_mobilenet_v3.pt` release assets.
- [**`v1.1.0-alpha.1`**](https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/releases/tag/v1.1.0-alpha.1) (`2026-12-05`, `c216c275`, *Pre-Release*) — Unified `skin_cancer_pipeline.experiment` engine, model factory, trainer, metrics, SVG plots, and `scc-experiment` CLI.
- [**`v1.1.0-alpha.2`**](https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/releases/tag/v1.1.0-alpha.2) (`2026-12-05`, `9f7d264f`, *Pre-Release*) — Verified `models/registry.json`, pre-load SHA-256 checks across loaders, Flask REST API, and `scc-infer` CLI.
- [**`v1.1.0-beta.1`**](https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/releases/tag/v1.1.0-beta.1) (`2026-12-05`, `a5dad6ac`, *Pre-Release*) — Pure-Python PSO/GWO/WOA/GA/HHO optimizers, adaptive controller, 11-param enhancement, sensitivity, ablation, and `scc-optimize` CLI.
- [**`v1.1.0-rc.1`**](https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/releases/tag/v1.1.0-rc.1) (`2026-12-05`, `9714162f`, *Pre-Release*) — Automated `11`-test `unittest` suite across all subsystems and updated platform documentation.

### Semantic Versioning
Published GitHub Releases follow Semantic Versioning (`vMAJOR.MINOR.PATCH`, plus `-alpha.N` / `-beta.N` / `-rc.N` pre-releases where appropriate):
- **`v1.0.0`:** First official stable public research release (`2026-12-04`).
- **`v1.X.0` (`MINOR`):** New verified research tracks, attention/enhancement methodologies, dataset protocols, or non-breaking tooling.
- **`v1.X.Y` (`PATCH`):** Bug fixes, reproducibility errata, dependency patches, and documentation fixes.
- **`v2.0.0` (`MAJOR`):** Breaking architectural, API, label-schema, or checkpoint format changes.

### Obtaining a Release or Current Development State
Download verified `v1.0.0` release assets and source archives from the [`v1.0.0` release page](https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project/releases/tag/v1.0.0) or clone the published release tag:

```bash
# Clone the official published v1.0.0 release
git clone --branch v1.0.0 --depth 1 https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project.git

# Current development snapshot on main
git clone https://github.com/Kshama-1104/Skin-Cancer-Classification-Pipeline-AIML-Project.git
```

---

## Official SDKs & Deployed Platform API (`v1.2.6` / SDKs `1.0.0` GA)

All three client SDKs target the deployed FastAPI inference platform (`api/app/`, **API version `1.2.6`**) and are publicly published at **`1.0.0` GA** under the Apache License 2.0.

| Language | Package / Coordinates | Install Command | Registry | Docs |
| :--- | :--- | :--- | :--- | :--- |
| **Python** (`>=3.10`) | `skin-cancer-ai==1.0.0` | `pip install skin-cancer-ai` | [PyPI](https://pypi.org/project/skin-cancer-ai/) | [sdks/python/README.md](sdks/python/README.md) |
| **TypeScript / JS** (Node `>=20`, browsers) | `skin-cancer-ai@1.0.0` | `npm install skin-cancer-ai` | [npm](https://www.npmjs.com/package/skin-cancer-ai) | [sdks/typescript/README.md](sdks/typescript/README.md) |
| **Java** (`>=17`) | `io.github.kshama-1104:skin-cancer-ai:1.0.0` | Maven `<dependency>` | [Maven Central](https://repo.maven.apache.org/maven2/io/github/kshama-1104/skin-cancer-ai/1.0.0/) | [sdks/java/README.md](sdks/java/README.md) |

- **Prediction endpoint:** `POST /api/v1/predict` (`multipart/form-data`: required `image` [PNG, JPG, JPEG, or WEBP], optional `model_id`).
- **Authentication:** `Authorization: Bearer <api_key>` with required **`predict:write`** scope (never sent on public `GET` routes `/health`, `/ready`, `/api/v1/models`, `/api/v1/models/{model_id}`).
- **Deployed model:** **`MobileNetV3Large`** (`model_id`: `mobilenet_v3_large_vit8788`; labels: `0 = benign`, `1 = malignant`). Despite `vit` in the identifier/checkpoint path, this model is **not** a Vision Transformer. All outputs are **research/software predictions only**, not clinical diagnoses.
- **Staging vs. Production:** Staging currently runs on AWS ECS Fargate (`ap-southeast-2`, allowlisted `HTTP:80`); no public production URL is published yet. Production launch requires HTTPS/ACM TLS, Multi-AZ RDS, and multi-task API scaling.
- **Verified Staging Integration (Not Production Certification):** Using an identical non-identifiable repository fixture (`skin cancer checker/1.png`), live authenticated `POST /api/v1/predict` passed across the **Direct AWS staging API (`HTTP 200`)**, **Python SDK `1.0.0` (PyPI)**, **TypeScript SDK `1.0.0` (npm)**, and **Java SDK `1.0.0` (Maven Central)** with matching `model_id` and prediction outputs. The temporary `predict:write` API key was revoked (`HTTP 401` verified after revocation), the temporary QA account was deactivated and locked (not deleted), and the ALB security group was restored exactly.

### Container Image Distribution (GHCR vs. AWS ECR)

- **GHCR (Distribution Channel):** `.github/workflows/publish-ghcr.yml` builds and publishes immutable `linux/amd64` API images (with OCI labels, SBOM, and provenance attestations) to `ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api` using `GITHUB_TOKEN` (`contents: read`, `packages: write`).
- **Tagging Convention:** Triggered only by manual `workflow_dispatch` (input `api_tag`, format `api-vMAJOR.MINOR.PATCH`, e.g., `api-v1.2.6`) or explicit `api-v*` Git tags — unrelated SDK release tags never trigger container publishing. Existing version tags are never overwritten.
- **AWS ECR (Deployment Registry):** AWS ECR remains the separate registry used by AWS ECS Fargate staging (`ap-southeast-2`); the GHCR workflow does **not** modify or replace AWS ECR deployment configuration.

```bash
# Pull an immutable published API image
docker pull ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api:1.2.6

# Run locally (non-root appuser, port 8000, built-in /health check)
docker run --rm -p 8000:8000 ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api:1.2.6

# Inspect image digest, SBOM, and build provenance attestations
docker buildx imagetools inspect ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api:1.2.6
```

### Pull by immutable digest

Version tags (such as `:1.2.6`) are convenient for ordinary usage, while digest-pinned references identify one specific immutable image — improving reproducibility and protecting consumers against unexpected tag movement. The example below targets the verified `api-v1.2.6` release image:

```bash
docker pull --platform linux/amd64 \
  ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api@sha256:9f0873997ee84cb0730c59b0691be670b8c9a838bdda41eac1a428f4f7f57e36
```

Run the same immutable reference locally:

```bash
docker run --rm \
  -p 8000:8000 \
  ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api@sha256:9f0873997ee84cb0730c59b0691be670b8c9a838bdda41eac1a428f4f7f57e36
```

The API health endpoint is accessible locally at `http://localhost:8000/health`. This local container runs standalone in development mode without production database connectivity and is strictly for academic research and educational use only — not a clinical diagnostic service.

### Verify image signatures, provenance & SBOM (`api-v1.2.7+`)

Released starting with **`api-v1.2.7`** (`sha256:7557e2e31722cbe424935966ed2850189160c92e0b6809fc0511967604389b45`; existing `api-v1.2.6` remains an untouched unsigned historical image), published GHCR images are signed with keyless **Cosign (GitHub Actions OIDC)** and carry **GitHub artifact attestations** for both **SLSA v1 provenance** (`actions/attest-build-provenance`) and **SPDX-2.3 SBOM** (`actions/attest`):

```bash
IMG="ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api@sha256:7557e2e31722cbe424935966ed2850189160c92e0b6809fc0511967604389b45"

# 1. Verify keyless Cosign image signature (exact release-tag workflow identity & OIDC issuer)
cosign verify "$IMG" \
  --certificate-identity-regexp '^https://github\.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/\.github/workflows/publish-ghcr\.yml@refs/tags/api-v[0-9]+\.[0-9]+\.[0-9]+$' \
  --certificate-oidc-issuer 'https://token.actions.githubusercontent.com'

# 2. Verify GitHub OIDC-signed SLSA v1 provenance attestation
gh attestation verify "oci://$IMG" \
  --repo Kshama-1104/Skin_Cancer_Classification_Pipeline \
  --predicate-type https://slsa.dev/provenance/v1

# 3. Verify GitHub OIDC-signed SPDX-2.3 SBOM attestation
gh attestation verify "oci://$IMG" \
  --repo Kshama-1104/Skin_Cancer_Classification_Pipeline \
  --predicate-type https://spdx.dev/Document
```

- **GHCR Documentation:** [GHCR_INSTALLATION.md](GHCR_INSTALLATION.md) · [GHCR_DEPLOYMENT.md](GHCR_DEPLOYMENT.md) · [GHCR_RELEASE_MATRIX.md](GHCR_RELEASE_MATRIX.md) · [GHCR_FINAL_AUDIT_REPORT.md](GHCR_FINAL_AUDIT_REPORT.md)
- **Cosign signature** verifies that the exact image digest was signed by this repository's `publish-ghcr.yml` workflow via Sigstore/GitHub OIDC **from a valid `api-vMAJOR.MINOR.PATCH` release tag** (arbitrary branch builds are rejected).
- **GitHub attestations** verify both SLSA v1 build provenance and the SPDX-2.3 SBOM stored in GitHub's Attestations API and pushed as OCI referrers.

---

## Contributing

Contributions, bug reports, reproducibility audits, and new experiment proposals are welcome. Please review [CONTRIBUTING.md](CONTRIBUTING.md) and our [Code of Conduct](CODE_OF_CONDUCT.md).

---

## Security

Please review [SECURITY.md](SECURITY.md) for PyTorch checkpoint deserialization guidance, Flask debug warnings, private vulnerability reporting, and the clinical research disclaimer.

---

## Acknowledgements

- **PyTorch**, **`timm`**, **TensorFlow / Keras**, **OpenCV**, **scikit-image**, **scikit-learn**, and **Flask** open-source ecosystems.
- Dermatological imaging benchmarks and co-authors of the Springer Nature LNEE Vol. 1654 study.

---

## License

Licensed under the **[Apache License, Version 2.0](LICENSE)** (`Copyright 2026 Kshama Mishra`), which provides an express copyright and patent license for original source code, documentation, and compatible repository artifacts. See [NOTICE](NOTICE) for Apache-2.0 Section 4(d) attribution notices and third-party dependency license summaries. External third-party datasets remain subject to their respective upstream terms and privacy restrictions.
