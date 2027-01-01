# Release Strategy, Chronological Timeline & Governance

This document defines Semantic Versioning rules, the chronological release history (`v0.1.0` through `v1.1.0-rc.1`), retrospective publication disclosures, and asset verification policies for **Skin Cancer Classification Pipeline**.

> **Latest Published GitHub Release:** **[`v1.0.0 — Initial Research Release`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/releases/tag/v1.0.0)** (`2026-12-04`, commit `f14e1b56faa67d239a5ffc6d1bebf498030bab8d`). Historical research milestones (`v0.1.0`–`v0.9.0`, spanning original commits from `2025-10-10` to `2026-12-04`) and post-`v1.0.0` platform engineering pre-releases (`v1.1.0-alpha.1`–`v1.1.0-rc.1`) were published with `make_latest=false` so `v1.0.0` remains the latest stable GitHub Release.
>
> **Active Staging Release Branch:** `release/1.2.5-staging` (cut from `main` @ `dfbae96db07b7026e88d9c7f0db2953b0b5a9606`) — see [Section 7](#7-staging-platform-release-125-branch-release125-staging) below. Not yet tagged as a GitHub Release.
>
> **Academic Research & Non-Clinical Disclaimer:** Strictly for academic research and educational use only. Not a certified medical device and must not be used for clinical diagnosis, medical screening, or patient care. Confidence values represent model softmax probabilities on research weights, not clinical diagnostic certainty or medical risk.

---

## 1. Original Commit Dates vs. Retrospective Release Publication

- Historical releases `v0.1.0` through `v0.9.0` point directly to their verified historical commits in Git history without modifying original commit timestamps.
- Because GitHub Releases displays the timestamp on which a release entry is created (`2026-12-04` or `2026-12-05`), each historical release explicitly states both its **original Git commit date** and its **retrospective GitHub Release publication date**, and preserves `v1.0.0` as the latest stable release (`make_latest=false`).
- Only `v1.0.0` includes downloadable verified TorchScript binary assets (`scripted_mobilenet_v3.pt` + SHA-256 manifest); `v1.1.0-alpha.1`–`v1.1.0-rc.1` are marked `--prerelease` (`make_latest=false`) ahead of an eventual `v1.1.0` stable cut.

---

## 2. Chronological Release History (`v0.1.0` – `v1.1.0-rc.1`)

All commit hashes, original commit timestamps, and scope descriptions below are verified directly from Git commit history (`9c217017` through `9714162f`).

| Version | GitHub Release | Target Commit SHA (Full) | Original Commit Date | GitHub Release Publication Date | Key Work Introduced | Designation |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`v0.1.0`** | [`v0.1.0 — Dataset Stratification & Visual Pipeline Foundation`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/releases/tag/v0.1.0) | [`ffa67384a3241cab88cbb8685e03af4113be085c`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/commit/ffa67384a3241cab88cbb8685e03af4113be085c) | `2025-10-10 11:45:00 +0530` | `2026-12-05` *(Retrospective)* | Initial workspace scaffolding (`9c217017`), pipeline diagrams, and stratified 2-way `split_dataset.py` baseline. | Historical Milestone (`make_latest=false`) |
| **`v0.2.0`** | [`v0.2.0 — Hybrid Metaheuristic Optimization`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/releases/tag/v0.2.0) | [`dd67be13242922168e6b33a87c0f3dcc5cf300af`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/commit/dd67be13242922168e6b33a87c0f3dcc5cf300af) | `2025-11-04 16:30:00 +0530` | `2026-12-04` *(Retrospective)* | Sequential `PSO -> GWO -> WOA -> GA -> HHO` enhancement HPO, saved JSON/ZIP archives, and `a2/vit_aug.ipynb`. | Historical Milestone (`make_latest=false`) |
| **`v0.3.0-alpha.1`** | [`v0.3.0-alpha.1 — Six Baseline TensorFlow/Keras CNN Architectures`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/releases/tag/v0.3.0-alpha.1) | [`90233823dcdae2698b31a132e3d507b6dc3cb3dc`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/commit/90233823dcdae2698b31a132e3d507b6dc3cb3dc) | `2025-11-17 12:10:00 +0530` | `2026-12-05` *(Retrospective)* | Six baseline TensorFlow/Keras CNN training notebooks under `6 models normal training/`. | Historical Pre-Release (`make_latest=false`) |
| **`v0.3.0-beta.1`** | [`v0.3.0-beta.1 — CNN Two-Stage Fine-Tuning & EarlyStopping Regularization`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/releases/tag/v0.3.0-beta.1) | [`94f17fe9796d71324f68459fbe6acd7dda70f04a`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/commit/94f17fe9796d71324f68459fbe6acd7dda70f04a) | `2025-12-05 16:30:00 +0530` | `2026-12-05` *(Retrospective)* | Two-stage fine-tuning (`MixUp`, `AdamW`), `EarlyStopping`, and `ReduceLROnPlateau` schedules. | Historical Pre-Release (`make_latest=false`) |
| **`v0.3.0`** | [`v0.3.0 — CNN Architectures and Benchmarking`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/releases/tag/v0.3.0) | [`a7e0e827d438b9f9cba7d1e60aa2c5ea85aec838`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/commit/a7e0e827d438b9f9cba7d1e60aa2c5ea85aec838) | `2025-12-20 15:10:00 +0530` | `2026-12-04` *(Retrospective)* | `20`-config `(architecture x optimizer)` benchmark matrix and `best_mobilenetv3large_model.keras` (`21.1 MB`). | Historical Milestone (`make_latest=false`) |
| **`v0.4.0-alpha.1`** | [`v0.4.0-alpha.1 — CBAM & ResNet50+CBAM Spatial/Channel Attention`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/releases/tag/v0.4.0-alpha.1) | [`debbfcbae77b3e76d3f8ace962ac8e178d1983ef`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/commit/debbfcbae77b3e76d3f8ace962ac8e178d1983ef) | `2025-12-31 16:00:00 +0530` | `2026-12-05` *(Retrospective)* | PyTorch `ChannelAttention`, `SpatialAttention`, `CBAM`, and `ResNet50+CBAM` attention scripts. | Historical Pre-Release (`make_latest=false`) |
| **`v0.4.0-beta.1`** | [`v0.4.0-beta.1 — Swin Transformer with AMP & FocalLoss`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/releases/tag/v0.4.0-beta.1) | [`82f6169b93a5c4a777dfa855f59e301672dc78fa`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/commit/82f6169b93a5c4a777dfa855f59e301672dc78fa) | `2026-01-02 12:00:00 +0530` | `2026-12-05` *(Retrospective)* | `swin_base_patch4_window7_224` with AMP, `FocalLoss`, gradient clipping, and 5-seed protocol. | Historical Pre-Release (`make_latest=false`) |
| **`v0.4.0`** | [`v0.4.0 — Attention Mechanisms and Swin Transformer`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/releases/tag/v0.4.0) | [`0d701f31df380476c3fc54344458efd540d0685f`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/commit/0d701f31df380476c3fc54344458efd540d0685f) | `2026-01-04 16:30:00 +0530` | `2026-12-04` *(Retrospective)* | `ViT-B/16 + CBAMTokens`, `SkinViT224`, and `DermaViT224` attention consolidation in `CBAM and other/`. | Historical Milestone (`make_latest=false`) |
| **`v0.5.0`** | [`v0.5.0 — Multi-Class Dermatological Classification`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/releases/tag/v0.5.0) | [`6b95b446a3524e8a10341fb2d71557d16ef99d35`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/commit/6b95b446a3524e8a10341fb2d71557d16ef99d35) | `2026-01-15 16:30:00 +0530` | `2026-12-04` *(Retrospective)* | `6` differential-LR `vit_base_patch16_224` notebooks scaling across `14` lesion classes (`36,656` external images). | Historical Milestone (`make_latest=false`) |
| **`v0.6.0`** | [`v0.6.0 — Vision Transformer Experiments`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/releases/tag/v0.6.0) | [`7494be6c30009e6de8290d3a837f894e5501e980`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/commit/7494be6c30009e6de8290d3a837f894e5501e980) | `2026-02-10 17:15:00 +0530` | `2026-12-04` *(Retrospective)* | `22` iterative directories under `VIT/`, `final_vit_pytorch.pt` (`mobilenet_v3_large`), and plot-only `vit-97.70%/`. | Historical Milestone (`make_latest=false`) |
| **`v0.7.0`** | [`v0.7.0 — Initial Inference Prototype`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/releases/tag/v0.7.0) | [`7bb9c2d96a1a72b0d73008cc744e85524a693184`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/commit/7bb9c2d96a1a72b0d73008cc744e85524a693184) | `2026-02-25 16:00:00 +0530` | `2026-12-04` *(Retrospective)* | Legacy Keras CLI checkers (`skin cancer checker/`), TorchScript converter, Flask `server.py`, and `d1`/`d2`/`d5`/`df` prototypes. | Historical Milestone (`make_latest=false`) |
| **`v0.8.0`** | [`v0.8.0 — Modular Architecture & Research Documentation Hub`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/releases/tag/v0.8.0) | [`40c1079c0a52050334798749eb43933d2ee8c725`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/commit/40c1079c0a52050334798749eb43933d2ee8c725) | `2026-12-03 12:14:31 +0530` | `2026-12-05` *(Retrospective)* | Modular documentation hub (`docs/architecture/`, `docs/experiments/`, `docs/development/`), Mermaid diagrams, and validator. | Historical Milestone (`make_latest=false`) |
| **`v0.9.0`** | [`v0.9.0 — Held-Out Evaluation Engine & Inference Security Hardening`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/releases/tag/v0.9.0) | [`d46b0198c67d24aff9426c31db361aec1b987058`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/commit/d46b0198c67d24aff9426c31db361aec1b987058) | `2026-12-04 11:04:12 +0530` | `2026-12-05` *(Retrospective)* | Added `scripts/evaluate_checkpoint.py`, SHA-256 download enforcement, `weights_only=True`, and `resize_crop` parity. | Historical Milestone (`make_latest=false`) |
| **`v1.0.0`** | [`v1.0.0 — Initial Research Release`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/releases/tag/v1.0.0) | [`f14e1b56faa67d239a5ffc6d1bebf498030bab8d`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/commit/f14e1b56faa67d239a5ffc6d1bebf498030bab8d) | `2026-12-04 11:34:39 +0530` | `2026-12-04` | Apache-2.0 `LICENSE` & `NOTICE`, CI + idempotent release automation, and verified `scripted_mobilenet_v3.pt` asset. | **Latest Stable Release** |
| **`v1.1.0-alpha.1`** | [`v1.1.0-alpha.1 — Unified Research Experimentation Engine`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/releases/tag/v1.1.0-alpha.1) | [`c216c275030cd26acb78cd0bf6c62d130d450e66`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/commit/c216c275030cd26acb78cd0bf6c62d130d450e66) | `2026-12-05 03:19:22 +0530` | `2026-12-05` | Unified `skin_cancer_pipeline.experiment` engine: data loader, stratified split, model factory, trainer, metrics, SVG plots, CLI. | Pre-Release (`make_latest=false`) |
| **`v1.1.0-alpha.2`** | [`v1.1.0-alpha.2 — Model Management Registry & REST/CLI Inference Platform`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/releases/tag/v1.1.0-alpha.2) | [`9f7d264fb7f03d234b337eb6987d0a684bf0aa85`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/commit/9f7d264fb7f03d234b337eb6987d0a684bf0aa85) | `2026-12-05 03:19:23 +0530` | `2026-12-05` | Centralized `models/registry.json`, pre-load SHA-256 verification across loaders, Flask REST API, and `scc-infer` CLI. | Pre-Release (`make_latest=false`) |
| **`v1.1.0-beta.1`** | [`v1.1.0-beta.1 — Integrated Hybrid Metaheuristic Optimization System`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/releases/tag/v1.1.0-beta.1) | [`a5dad6acd2a61239ed44ea5e471105a8c2d1e7e9`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/commit/a5dad6acd2a61239ed44ea5e471105a8c2d1e7e9) | `2026-12-05 03:19:23 +0530` | `2026-12-05` | Pure-Python PSO/GWO/WOA/GA/HHO optimizers, adaptive controller, 11-param enhancement, sensitivity, ablation, and `scc-optimize` CLI. | Pre-Release (`make_latest=false`) |
| **`v1.1.0-rc.1`** | [`v1.1.0-rc.1 — Automated Test Suite & Platform Release Candidate`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/releases/tag/v1.1.0-rc.1) | [`9714162fb0b9392884a4adb6d5cb1c940f35b52b`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/commit/9714162fb0b9392884a4adb6d5cb1c940f35b52b) | `2026-12-05 03:19:25 +0530` | `2026-12-05` | Automated `unittest` suite (`11` end-to-end tests across all subsystems), updated README, and platform documentation. | Pre-Release (`make_latest=false`) |

> Full forensic audit details and commit-by-commit evidence live in [HISTORICAL_RELEASE_ROADMAP.md](../../HISTORICAL_RELEASE_ROADMAP.md).

---

## 3. Semantic Versioning Strategy

Releases follow [Semantic Versioning 2.0.0](https://semver.org/) formatted as `vMAJOR.MINOR.PATCH`:

| Format | Trigger Criteria in This Repository |
| :--- | :--- |
| **`v0.X.0`** | Retrospective historical research milestones (`v0.2.0`–`v0.7.0`) capturing pre-release October 2025 – February 2026 development phases. |
| **`v1.0.0`** | First official stable public research release (`2026-12-04`): Apache-2.0 licensing, dependency consistency, checkpoint provenance clarity, inference security hardening, and CI validation. |
| **`v1.X.0` (`MINOR`)** | New research capabilities, verified model/attention tracks, dataset protocols, or non-breaking inference tooling improvements. |
| **`v1.X.Y` (`PATCH`)** | Bug fixes in preprocessing/export/inference scripts, reproducibility errata, dependency patches, or documentation corrections without changing model APIs or reported baselines. |
| **`v2.0.0` (`MAJOR`)** | Breaking changes to training/inference pipelines, incompatible checkpoint/label schemas, CLI interface rewrites, or multi-class deployment restructuring. |
| **`vX.Y.Z-alpha.N` / `beta.N` / `rc.N`** | Pre-release tags for early reproducibility audits or release candidates prior to locking a final release tag. |

**Discipline Rule:** Documentation rewrites alone do **not** justify bumping or publishing a stable research release tag without completing functional, licensing, and reproducibility prerequisites.

---

## 4. Published & Planned Release Roadmap

### Published Releases (`v0.1.0` – `v1.1.0-rc.1`)
- **`v0.1.0` – `v0.9.0`:** Retrospective historical milestones and pre-releases (`make_latest=false`) preserving original research progression from dataset stratification (`2025-10-10`) through HPO (`2025-11-04`), CNN baselines/fine-tuning/benchmarking (`2025-11-17` – `2025-12-20`), CBAM/Swin/ViT attention (`2025-12-31` – `2026-01-04`), multi-class 37k scaling (`2026-01-15`), binary ViT iterations (`2026-02-10`), initial inference prototypes (`2026-02-25`), modular docs (`2026-12-03`), and evaluation/inference hardening (`2026-12-04`).
- **[`v1.0.0 — Initial Research Release`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/releases/tag/v1.0.0) (`2026-12-04`, Latest):** Consolidates all historical tracks alongside root **Apache-2.0 [LICENSE](../../LICENSE)** & **[NOTICE](../../NOTICE)** (`Copyright 2026 Kshama Mishra`), modular [docs/](../README.md), configurable 3-way [split_dataset.py](../../skin%20cancer%20metaheriquest/d1/split_dataset.py), deterministic [evaluate_checkpoint.py](../../scripts/evaluate_checkpoint.py), hardened Flask inference servers, race-free release CI, and verified release assets (`scripted_mobilenet_v3.pt` `13,435,293` B + `checksums-v1.0.0.txt` `91` B).
- **`v1.1.0-alpha.1` – `v1.1.0-rc.1` (`2026-12-05`, Pre-Releases):** Granular engineering releases delivering the unified `skin_cancer_pipeline` experimentation engine, verified `models/registry.json` & REST/CLI inference platform, pure-Python hybrid metaheuristic optimization & ablation suite, and automated `unittest` test suite.

### Planned Future Stable Releases (`v1.1.0` – `v2.0.0`)

> The milestones below describe **upcoming stable releases** once `v1.1.0-rc.1` exits release-candidate verification.

- **`v1.1.0` — Unified `skin_cancer_pipeline` Platform Stable Cut:** Final promotion of `v1.1.0-rc.1` (experimentation engine, verified registry/REST inference platform, hybrid metaheuristic optimization & ablation suite, and CI test execution) after final release-candidate soak verification.
- **`v2.0.0` — Major Research Pipeline Update:** Reserved for breaking architectural/API overhauls, 14-class production inference API + `labels.json` schema updates, or multi-cohort clinical validation.

---

## 5. Release Assets Governance

GitHub automatically generates `Source code (zip)` and `Source code (tar.gz)` for every release—do not upload duplicate source archives.

| Asset Candidate | Appropriateness | Mandatory Verification Before Attaching |
| :--- | :--- | :--- |
| **Research Documentation PDF** | Appropriate (subject to publisher copyright) | Verify copyright permissions (do not upload paywalled Springer LNEE PDFs unless open-access/author-manuscript rules allow). |
| **Model Architecture Diagrams** | Appropriate | Export clean SVG/PNG visuals accurate to verified numbers (`assets/banner.svg`). |
| **Experiment Result Summaries** | Appropriate | Include CSV/JSON/Markdown summaries distinguishing validation vs. test splits and citing exact notebook paths. |
| **Trained Model Checkpoints** | Conditionally Appropriate | Verify file loads cleanly under documented framework versions, includes architecture + preprocessing + label mapping, complies with license, and publish `SHA-256` checksum. |
| **Inference-Ready TorchScript Model** | Appropriate (once verified) | Export cleanly via `export_to_torchscript.py`, run `/predict` smoke test via `server.py`, document resolution/normalization, and publish `SHA-256` checksum. |
| **Configuration Examples** | Appropriate | Include sanitized `.json` / `.yaml` / `.env.example` files with zero credentials or local paths. |
| **Raw Datasets (`d.zip`, `n.zip`, `edited.zip`)** | **Not Appropriate** | **Never** upload raw medical image datasets due to size, licensing/redistribution constraints, and privacy governance. |

### Checksums of Repository Source Checkpoints

| File | Size | Observed SHA-256 | Current Release Suitability |
| :--- | :---: | :--- | :--- |
| `5 models with 4 optimizers/MobileNetV3Large-SGD/best_mobilenetv3large_model.keras` | 21.1 MB | `57D9CB3218838E9C18A64B17F89D025D664FF1B48AD06D105452CADB1EFD4240` | Valid Keras 3 `.keras` ZIP (`config.json` Functional); requires TensorFlow 2.16+ / Keras 3 |
| `VIT/vit-87.88%/final_vit_pytorch.pt` | 12.5 MB | `5768D0CC2816A752DB522CBAE0216F22B48907F0C521004EFC3C274A023B0589` | Loads via `torch.load(..., weights_only=True)` (`312`-key `mobilenet_v3_large` `OrderedDict`); exported to `scripted_mobilenet_v3.pt` in `v1.0.0` |

---

## 6. Release Workflow & Automation

- **Release Configuration:** [.github/release.yml](../../.github/release.yml) categorizes automatically generated GitHub release notes into research, feature, dataset, optimization, bug-fix, documentation, and security groups while excluding maintenance noise.
- **Release Note Template:** [.github/RELEASE_TEMPLATE.md](../../.github/RELEASE_TEMPLATE.md) defines the standardized structure for every published release (omitting empty sections).
- **Lightweight Release CI:** [.github/workflows/release.yml](../../.github/workflows/release.yml) triggers on `v*` SemVer tags and published releases (excluding non-SemVer tag patterns) with per-tag concurrency (`cancel-in-progress: false`) and read-only `contents: read` permissions. It enforces SemVer tag format, runs `python scripts/validate_repo.py` mandatorily on modern releases where `scripts/validate_repo.py` exists, and emits an explicit notice with `python -m compileall -q .` fallback syntax checks on historical pre-validator tags (`v0.2.0`–`v0.7.0`).

---

## 7. Staging Platform Release `1.2.5` (Branch `release/1.2.5-staging`)

- **Base Commit:** `dfbae96db07b7026e88d9c7f0db2953b0b5a9606` (`main`, after PR #24 & PR #25)
- **Target Region & Runtime:** AWS ECS Fargate **`ap-southeast-2` (Sydney)**, `X86_64`, `APP_VERSION=1.2.5` injected at build time and overridden by `infra/terraform/ecs.tf`, `worker_desired_count = 0` in staging, Alembic head `0004_rate_limit_counters` (**zero** DB schema migrations in `1.2.5`).
- **Key Fixes & Hardening:**
  - **Backend/API & Worker:** API-key rotation active/revoked/expired/lock/scope checks (`BUG-01`), refresh-token PostgreSQL row lock/CAS (`BUG-02`), admin S3 artifact download ownership fix (`BUG-03`), server-generated usage-dedupe UUID (`BUG-04`), plain-text traceback redaction (`BUG-05`), preserve `input.zip` on commit retry exhaustion (`BUG-07`), post-commit storage deletes (`BUG-08`), duplicate registration `IntegrityError -> 409` (`BUG-09`), HTTP exception header preservation (`BUG-10`), worker `RESEARCH_ROLE_MODE=api` guard (`BUG-11`), and bounded `readline(4096)` subprocess stream draining.
  - **ML & Image Validation:** Thread-safe PIL `MAX_IMAGE_PIXELS` / warnings lock (`ML-01` / `BUG-06`), bounded graceful executor drain before clearing registry on shutdown (`ML-02`). Model weights (`VIT/vit-87.88%/final_vit_pytorch.pt`, SHA-256 `5768D0CC2816A752DB522CBAE0216F22B48907F0C521004EFC3C274A023B0589`, 312-key `mobilenet_v3_large`), labels (`0=benign, 1=malignant`), and `PredictionResponse` schema are unchanged.
  - **Container Hardening (Option 1):** Pinned `python:3.11-slim@sha256:d53230baf257e695b3d3096b8bfe47bb24ebde171eb74b9d3c5164cf017849cf`, HTTPS Debian apt upgrade asserting `passwd`/`login.defs >= 1:4.17.5-0+deb13u1` (DSA-6714-1), pinned RDS CA bundle SHA-256 (`90a6f1a7978a1b1b096dca6c57511ca48d3b8cf052f8e704baf358f34ea2f21b`), `uvicorn --no-server-header`, `**/tests/` in `.dockerignore`, and `dpkg --purge --force-remove-essential perl-base` as the final root step before `USER appuser`.
  - **SDKs (`0.1.0`, local fixes on branch — unpublished):** Python (`Retry-After` finiteness, strict `mypy`, `pyproject.toml` build bounds, `model_id`/`base_url` validation), TypeScript (`baseURL` query/fragment & `predict` `modelId` validation), and Java (`baseUrl`/`modelId` validation, `OffsetDateTime` offset parsing, timeout test stability).
- **Verified Container Image & Scans (`skin-cancer-ai-staging-api:1.2.5`):**
  - OCI Index Digest: `sha256:217516332eff1619a3825cb6a390ce153a23a16d0129bc0c97763ab200467b51`
  - `linux/amd64` Manifest Digest: `sha256:94115a12c9a9436ec1d6658c86a64030eb040bbe6bd0267c4a04c26341cab3a1` (`443,408,007` B compressed)
  - ECR Basic `scanOnPush`: **`CRITICAL: 0, HIGH: 4, MEDIUM: 2`** (down from `1.2.4` `CRITICAL: 2, HIGH: 6, MEDIUM: 6`)
  - Trivy `0.76.2`: **`CRITICAL: 0`**, `HIGH: 50, MEDIUM: 63` (`113` rows / `47` unique CVEs), `0` secrets, `0` `perl`/`shadow`, `0` Python CVEs
- **Known Limitations:**
  - `pillow==13.0.0` `CVE-2026-137940` (`GHSA-rr9w-vmjp-9cg9`, `4.7 MEDIUM`, `fix_versions=[]`) waived as double-unreachable (no `ImageMath` usage; TIFF rejected by magic-byte/format allowlist).
  - Remaining ECR findings are unpatched local-only `util-linux` / `dpkg` advisories.
  - `torch==2.13.0` emits `torch.jit.*` deprecation warnings (non-blocking; migrate in future PyTorch upgrade).
  - All three **`1.0.0` GA SDKs** are now publicly published and clean-consumer verified: Python [`skin-cancer-ai==1.0.0`](https://pypi.org/project/skin-cancer-ai/) (PyPI), TypeScript [`skin-cancer-ai@1.0.0`](https://www.npmjs.com/package/skin-cancer-ai) (npm, Sigstore provenance), and Java [`io.github.kshama-1104:skin-cancer-ai:1.0.0`](https://repo.maven.apache.org/maven2/io/github/kshama-1104/skin-cancer-ai/1.0.0/) (Maven Central, GPG RSA-4096).
  - Live staging integration (`POST /api/v1/predict`, model `mobilenet_v3_large_vit8788` / `MobileNetV3Large`, **not** a Vision Transformer) passed across Direct API (`HTTP 200`) and all three published `1.0.0` SDKs with matching outputs; the temporary `predict:write` key was revoked (`HTTP 401` verified), the temporary QA account was deactivated and locked (not deleted), and the ALB security group was restored identically. *(Staging integration validation only — not production certification.)*
  - Staging ALB runs restricted `HTTP:80` without an ACM certificate yet (`CORS_ALLOWED_ORIGINS` placeholder pending real frontend origin).
- **Rollback:** Re-pin `api_image_tag`, `worker_image_tag`, and `migrate_image_tag` in gitignored `staging.tfvars` back to the last known good immutable ECR tag (e.g., `"1.2.3"`), preserve `api_cpu = 512` and `worker_desired_count = 0`, and apply a reviewed saved Terraform plan (`skip_destroy = true` + ECS circuit breaker auto-rollback; no DB downgrade required). See [PHASE_4_DEPLOYMENT_GUIDE.md](../api/PHASE_4_DEPLOYMENT_GUIDE.md).

### 7.1 Staging API Patch `1.2.6` (Current Live `skin-cancer-ai-staging-api:5`)

- **Deployment Status:** Live and healthy on AWS ECS Fargate (`ap-southeast-2`, `api:5`, `APP_VERSION=1.2.6`, `1/1/0`, ALB target group `healthy`); `worker` remains `0/0/0` (`worker:3`), `migrate` stays at `0004_rate_limit_counters` (zero schema migrations added).
- **Changes over `1.2.5`:** Redacted PostgreSQL readiness error logging, `connect_timeout=5`, and `UsageService` DB error isolation (`4ce16be`); Java SDK multipart publisher and plaintext `http://` HTTP/1.1 fixes (`f72d781`).
- **Verified Container Image & Scans (`skin-cancer-ai-staging-api:1.2.6`):**
  - OCI Index Digest: `sha256:34a2c9b20610cb38dd2af91c8b8197297b0af03f08c71e6fcf19c4f0065603c4`
  - `linux/amd64` Manifest Digest: `sha256:edc8284aeaa31b4dcfd64114ec385abefe3450906fa5b627e08e5e5596c85872` (`443,408,237` B compressed)
  - ECR Basic `scanOnPush`: **`CRITICAL: 0, HIGH: 4, MEDIUM: 5, UNDEFINED: 3`** (non-reachable `util-linux` residual risk accepted for staging); Trivy `0.76.2`: **`CRITICAL: 0`**, `0` secrets.
- **Note on Historical References:** The release branch retains its original name `release/1.2.5-staging` and the `1.2.5` section above remains preserved for historical traceability.

---

## 8. Signed GHCR API Release `1.2.7` (Tag `api-v1.2.7`)

> **Important Distinction:** `api-v1.2.6` remains an untouched historical **unsigned** GHCR release (`sha256:9f0873997ee84cb0730c59b0691be670b8c9a838bdda41eac1a428f4f7f57e36`). `api-v1.2.7` is the first cryptographically **signed and attested** GHCR API container release. AWS ECS Fargate staging continues running `skin-cancer-ai-staging-api:5` (`1.2.6`, AWS ECR) unchanged.

| Field | Verified Value |
| :--- | :--- |
| **API Version / Tag** | `1.2.7` / `api-v1.2.7` (annotated tag object `fe24e15cf8284bfa5b8fe86864374d372b88e56c`) |
| **Source Commit** | `7bce4eff8fbb4c33372d21157ceda9b4d4317625` (PR #45 merge commit) |
| **Workflow Run** | [`publish-ghcr.yml` run `53155764920`](https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/actions/runs/53155764920) *(build, push, SBOM, attestations & Cosign signing succeeded; in-workflow Cosign v3 stderr check fixed in follow-up PR)* |
| **Image Reference** | `ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api:1.2.7` |
| **OCI Index Digest** | `sha256:7557e2e31722cbe424935966ed2850189160c92e0b6809fc0511967604389b45` |
| **`linux/amd64` Manifest** | `sha256:ad3dc439b095cf40de8c205c03888ca9f3a2a2d9a359afbd7ec3c998091f881f` |
| **Attestation Manifest** | `sha256:2f071dfff808d41587254c33bd0a176c847f62b320e5512e9972d4d6e5a8d147` |
| **Runtime User / Platform** | `appuser` (non-root) / `linux/amd64` |
| **Cosign Keyless Verification** | **`SIGNATURE_VALID`** (`cosign v3.1.7`, SHA-256 `be12bfd0f59136ea1c044edbca976a15b448a931239c58e020edc90dd6721695`, claims validated, transparency log verified offline, CA cert verified) |
| **OIDC Signer Identity** | `^https://github\.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/\.github/workflows/publish-ghcr\.yml@refs/tags/api-v[0-9]+\.[0-9]+\.[0-9]+$` (`https://token.actions.githubusercontent.com`) |
| **SLSA Provenance v1** | **`PROVENANCE_VALID`** (`gh attestation verify --predicate-type https://slsa.dev/provenance/v1`, exit `0`) |
| **Signed SPDX-2.3 SBOM** | **`SBOM_VALID`** (`gh attestation verify --predicate-type https://spdx.dev/Document`, exit `0`; `212` packages, `subject_matches_amd64: true`) |
| **Independent Consumer Verifier** | `python scripts/verify_ghcr_consumer.py` → **`overall_status: PASS` (exit `0`)** |
| **Runtime Validation** | Anonymous digest pull succeeded; Docker `HEALTHCHECK=healthy`; `RUNTIME_EXEC_USER=appuser`; `GET /health` `200` (`version: "1.2.7"`); `GET /ready` `200` (`mobilenet_v3_large_vit8788`, `cpu`); `GET /api/v1/models` `200` (`MobileNetV3-Large`, `sha256_verified: true`) |

### Pull & Independent Verification Commands

```bash
# 1. Pull by immutable digest (no credentials required)
docker pull --platform linux/amd64 \
  ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api@sha256:7557e2e31722cbe424935966ed2850189160c92e0b6809fc0511967604389b45

# 2. Verify Cosign keyless signature & Rekor transparency log
cosign verify \
  ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api@sha256:7557e2e31722cbe424935966ed2850189160c92e0b6809fc0511967604389b45 \
  --certificate-identity-regexp '^https://github\.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/\.github/workflows/publish-ghcr\.yml@refs/tags/api-v[0-9]+\.[0-9]+\.[0-9]+$' \
  --certificate-oidc-issuer 'https://token.actions.githubusercontent.com'

# 3. Verify GitHub OIDC-signed SLSA v1 provenance & SPDX-2.3 SBOM
gh attestation verify \
  oci://ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api@sha256:7557e2e31722cbe424935966ed2850189160c92e0b6809fc0511967604389b45 \
  --repo Kshama-1104/Skin_Cancer_Classification_Pipeline \
  --predicate-type https://slsa.dev/provenance/v1

gh attestation verify \
  oci://ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api@sha256:7557e2e31722cbe424935966ed2850189160c92e0b6809fc0511967604389b45 \
  --repo Kshama-1104/Skin_Cancer_Classification_Pipeline \
  --predicate-type https://spdx.dev/Document

# 4. Run the repository's fail-closed consumer verifier
python scripts/verify_ghcr_consumer.py \
  --digest sha256:7557e2e31722cbe424935966ed2850189160c92e0b6809fc0511967604389b45 \
  --expected-commit 7bce4eff8fbb4c33372d21157ceda9b4d4317625 \
  --expected-version 1.2.7
```

> **Disclaimer:** Research-only AI platform (`MobileNetV3Large` model checkpoint `mobilenet_v3_large_vit8788`, not a Vision Transformer). Not intended for clinical diagnosis or medical screening.
