# Phase 1 Repository & Inference Audit

**Date:** 2026-12-07  
**Scope:** Core AI Platform API (`api/`) — Phase 1 Readiness Audit  
**Disclaimer:** All models and metrics in this repository are strictly for academic research and educational purposes and are **not** certified for clinical diagnosis or patient care.

---

## 1. Repository & Workspace State

- **Workspace Layout:** Contains the research notebook tracks (`37k dataset train models/`, `5 model with finetune/`, `5 model with finetune early stopage/`, `5 models with 4 optimizers/`, `6 models normal training/`, `CBAM and other/`, `VIT/`, `skin cancer metaheriquest/`), legacy Flask prototypes (`skin cancer deploy web page/`), legacy Keras CLI scripts (`skin cancer checker/`), the unified Python package (`skin_cancer_pipeline/`), `models/registry.json`, `docs/`, `scripts/`, `tests/`, and a pre-existing multi-phase `backend/` directory.
- **Git Metadata Note:** The current workspace directory is an extracted source archive (`-main`) without a `.git/` directory, so Git branch operations (`feature/core-ai-api`) cannot be executed locally in this workspace without initializing or cloning the upstream Git repository.
- **Existing Flask & Package Preservation:** Phase 1 builds a dedicated, standalone Core AI Platform API under `api/` while preserving `skin cancer deploy web page/` and `skin_cancer_pipeline/` unmodified.

---

## 2. Existing Inference Architecture

The repository contains three distinct inference layers:

1. **Legacy TorchScript Flask Server (`skin cancer deploy web page/server.py`)**
   - Uses `skin cancer deploy web page/inference_utils.py` and `skin cancer deploy web page/labels.json`.
   - Loads `MODEL_PATH` (default `model.pt`) **at module import time** (`MODEL = load_model(MODEL_PATH)`), causing application startup and test imports to fail if no model file exists at `MODEL_PATH`.
   - Prefers TorchScript archives (`torch.jit.load(..., map_location="cpu")`); rejects raw `state_dict` mappings with an explicit `RuntimeError` directing users to `export_to_torchscript.py`.
   - Enforces optional `MODEL_SHA256` verification via `verify_file_sha256`.
   - Exposes `GET /`, `GET /health`, and `POST /predict` (multipart `"image"` field, `png`/`jpg`/`jpeg`/`webp`, `MAX_CONTENT_LENGTH = 16 MB`, `Image.MAX_IMAGE_PIXELS = 25_000_000`).

2. **`timm`-Based Flask Deployment Variants (`skin cancer deploy web page/d1/`, `d2/`, `d5/`, `df/`)**
   - Instantiate `timm.create_model(MODEL_NAME, pretrained=False, num_classes=2)` (defaulting to `vit_base_patch16_224`) and load `state_dict` weights via `inference_utils.load_timm_classifier` (`torch.load(..., weights_only=True)`).
   - `d1/app.py`, `d2/app.py`, `d2/app1.py`, and `d5/app.py` load the model at import time and crash if `MODEL_PATH` is missing.
   - `df/app.py` catches loading failures, exposes `model_loaded: false`, and optionally downloads from `DRIVE_FILE_ID` / `HF_HUB_REPO` only when `MODEL_SHA256` is pinned.
   - `d1/app.py` and `d2/app.py` include clinical-sounding fields (`risk_level`, `cancer_percentage`) that must **not** be carried into the Phase 1 Core AI Platform API.

3. **Unified Package (`skin_cancer_pipeline/inference/`)**
   - `registry.py`: `ModelRegistry` and `ModelSpec` backed by `models/registry.json`.
   - `preprocess.py`: `PreprocessConfig`, `preprocess_pil_image`, `compute_file_sha256`, `verify_file_sha256`, `safe_load_checkpoint`, `extract_state_dict`.
   - `loader.py`: `load_verified_model` supporting `torchscript` (`torch.jit.load`) and `pytorch_state_dict` (`skin_cancer_pipeline.experiment.models.build_model` + `strict=True`), plus dummy forward output-shape verification `(1, num_classes)`. Fails closed on `keras` backend.
   - `predictor.py`: `InferenceService` with in-memory model caching and `check_readiness` / `predict_pil`.
   - `api.py`: Hardened Flask REST API (`GET /health`, `GET /ready`, `GET /models`, `POST /predict`).

---

## 3. Verified Model Artifacts & Provenance

An exhaustive search of the local workspace (`*.pt`, `*.pth`, `*.keras`, `*.h5`, `*.onnx`) found **exactly two** local model checkpoint files:

| Artifact Path | Present Locally | Size | Observed SHA-256 | Format & Compatibility |
| :--- | :---: | :---: | :--- | :--- |
| `VIT/vit-87.88%/final_vit_pytorch.pt` | **Yes** | `13,085,163` B (~12.5 MB) | `5768d0cc2816a752db522cbae0216f22b48907f0c521004efc3c274a023b0589` | PyTorch `OrderedDict` `state_dict` (`312` keys), loads cleanly with `weights_only=True`. **Compatible** with `mobilenet_v3_large_256` preset and exportable to TorchScript via `export_to_torchscript.py`. |
| `5 models with 4 optimizers/MobileNetV3Large-SGD/best_mobilenetv3large_model.keras` | **Yes** | `22,128,498` B (~21.1 MB) | `57d9cb3218838e9c18a64b17f89d025d664ff1b48ad06d105452cadb1efd4240` | Keras 3 `.keras` ZIP (`Functional`). Requires `tensorflow>=2.16.0` (not installed, excluded from Phase 1). Also trained/validated with stochastic `val_gen` augmentations. |
| `models/scripted_mobilenet_v3.pt` (GitHub Release `v1.0.0` asset) | **No** | `13,435,293` B (per `releases.md`) | `0b3587b54eba1e30be58ae0b3c2f8b37fb31bdca7c3163305c42fbc405bb9371` (per `models/registry.json`) | TorchScript export of `final_vit_pytorch.pt` (`mobilenet_v3_large_256`). Not stored in Git; must be downloaded from `v1.0.0` release or exported locally using `export_to_torchscript.py`. |
| All `timm` ViT / Swin / ResNet+CBAM / 14-class checkpoints | **No** | — | — | Only `.ipynb` training notebooks (and plot-only PNGs in `VIT/vit-97.70%/`) exist in Git; no weight files are present locally. |

---

## 4. Model Architecture & Checkpoint Compatibility

Direct inspection of `VIT/vit-87.88%/final_vit_pytorch.pt` via `torch.load(..., weights_only=True)` confirms:

- **Critical Misnaming Finding:** Despite its filename (`final_vit_pytorch.pt`) and folder (`VIT/vit-87.88%/`), this checkpoint is **not** a Vision Transformer (`vit_base_patch16_224`) and is **not** compatible with `d1`/`d2`/`d5`/`df`.
- **True Architecture (`mobilenet_v3_large_256`):**
  - Base backbone: `torchvision.models.mobilenet_v3_large` (`features.0.0.weight` ... `features.16.1.*`)
  - Custom classifier head (`classifier`):
    - `classifier.0`: `Linear(in_features=960, out_features=256)` — weight shape `(256, 960)`, bias `(256,)`
    - `classifier.1`: `Hardswish()`
    - `classifier.2`: `Dropout(p=0.2)`
    - `classifier.3`: `Linear(in_features=256, out_features=2)` — weight shape `(2, 256)`, bias `(2,)`
  - Total parameter/buffer keys: `312` (`OrderedDict`).
- **Training Provenance (`VIT/vit-87.88%/vit.ipynb`):**
  - Trained on external `d.zip` (`2,637` train / `660` val binary split).
  - Phase 1: 8 epochs (head only, `AdamW(lr=1e-3)`), Phase 2: 18 epochs (unfrozen backbone, `AdamW(lr=1e-5)`).
  - Reported validation metrics in notebook outputs: **87.88%** validation accuracy, **0.9542** Macro ROC-AUC. (No isolated held-out test set exists in Git.)
- **TorchScript vs. `state_dict` Compatibility:**
  - `final_vit_pytorch.pt` is a raw `state_dict`, so `skin cancer deploy web page/server.py` cannot load it directly without first running `export_to_torchscript.py --preset mobilenet_v3_large_256`.
  - Phase 1 `api/` should support both:
    1. **TorchScript archive (`.pt`)** via `torch.jit.load` (matching `server.py` and the `v1.0.0` release artifact `scripted_mobilenet_v3.pt`), and
    2. **Verified `state_dict` (`VIT/vit-87.88%/final_vit_pytorch.pt`)** using `mobilenet_v3_large_256` + `safe_load_checkpoint` (`weights_only=True`) + SHA-256 verification so Phase 1 works out-of-the-box against the committed local artifact as well as externally mounted TorchScript binaries.

---

## 5. Preprocessing Configuration

Verified from `VIT/vit-87.88%/vit.ipynb` (`val_transform`), `skin cancer deploy web page/inference_utils.py`, and `skin_cancer_pipeline/inference/preprocess.py`:

1. Convert input image to `RGB` (3 channels).
2. `PREPROCESS_MODE = "resize_crop"`:
   - Resize shorter edge to `RESIZE_SIZE = 256` using bilinear interpolation (`PIL.Image.Resampling.BILINEAR`), preserving aspect ratio.
   - Center-crop to `IMAGE_SIZE x IMAGE_SIZE = 224 x 224`.
3. Convert pixel values from `[0, 255]` `uint8` to `[0.0, 1.0]` `float32` tensor in `CHW` layout `(3, 224, 224)`.
4. Apply ImageNet channel-wise normalization:
   - `MEAN = (0.485, 0.456, 0.406)`
   - `STD  = (0.229, 0.224, 0.225)`
   - Formula: `(tensor - mean) / std`
5. Add batch dimension -> `(1, 3, 224, 224)`.
6. Model forward pass outputs raw 2-class logits `(1, 2)`, converted to probabilities via `torch.softmax(logits, dim=-1)`.

---

## 6. Class-Label Mapping & Uncertainties

- **Verified Mapping for `final_vit_pytorch.pt` (`mobilenet_v3_large_vit8788`):**
  - `VIT/vit-87.88%/vit.ipynb` uses `torchvision.datasets.ImageFolder(TRAIN_DIR, ...)` and prints `Detected 2 classes: ['benign', 'malignant']` (`360` benign / `300` malignant in val).
  - `ImageFolder` maps sorted folder names alphabetically:
    - Index `0` -> `"benign"`
    - Index `1` -> `"malignant"`
  - Matches `skin cancer deploy web page/labels.json` (`["benign", "malignant"]`).
- **Uncertainties & Limitations:**
  - `models/registry.json` notes for `scripted_mobilenet_v3_v1`: *"verify label order against training data before interpreting class names."* However, `releases.md` confirms `scripted_mobilenet_v3.pt` was exported from `VIT/vit-87.88%/final_vit_pytorch.pt`, so its index order matches `["benign", "malignant"]` when verified against the `v1.0.0` SHA-256 checksum.
  - Any externally supplied custom TorchScript model without verified label mapping metadata must expose `predicted_index` and mark `predicted_label` as `null`/unverified rather than guessing labels.
  - The raw `d.zip` dataset is not in the repository, so independent held-out test-set re-evaluation cannot be performed without supplying an external dataset.

---

## 7. Existing Security Controls

- **Checkpoint Deserialization:** `inference_utils.py`, `server.py`, and `skin_cancer_pipeline/inference/preprocess.py` enforce `torch.load(..., weights_only=True)` with no `weights_only=False` pickle fallback.
- **Integrity Verification:** SHA-256 digest checking (`verify_file_sha256`) before loading checkpoints when an expected hash is configured.
- **Upload Limits in Legacy Flask Apps:** `MAX_CONTENT_LENGTH = 16 MB`, `Image.MAX_IMAGE_PIXELS = 25_000_000`, extension allowlist, in-memory decoding via `io.BytesIO`, loopback-by-default binding (`127.0.0.1`).
- **Gaps in Legacy Flask Apps:**
  - Extension-only checks (`validate_image_extension`) without magic-byte/decoded-format validation (`Image.format` verification).
  - Import-time model loading crashes the process instead of exposing degraded readiness (`GET /ready` returning `503`).
  - `server.py` and `d1`–`df` return raw `str(exc)` on 500 errors, risking internal path or runtime leakage.
  - No `request_id` correlation or structured JSON logging in `skin cancer deploy web page/server.py`.

---

## 8. Missing Components (Addressed in Phase 1 `api/`)

1. Standalone, modular FastAPI application under `api/` with OpenAPI/Swagger UI at `/docs`.
2. Explicit FastAPI lifespan model initialization (never loading models at import time), supporting CPU by default and optional configurable device (`cpu` / `cuda` / `auto`).
3. Separation of liveness (`GET /health`) and readiness (`GET /ready` reflecting actual model availability).
4. Strict verified-only model registry endpoints (`GET /api/v1/models`, `GET /api/v1/models/{model_id}`) that do **not** advertise unverified or missing/unavailable models as usable.
5. Hardened image upload validation: configurable max upload size (default 16 MB), empty-upload rejection, magic-byte / PIL `verify()` + `load()` + format allowlist (`PNG`, `JPEG`, `WEBP`), max decoded pixel count & dimension bounds, and no disk persistence or raw-byte logging.
6. Consistent Pydantic v2 response and error schemas without stack traces, filesystem paths, or medical risk/diagnosis claims.
7. Dedicated `api/tests/` unit and integration suite (distinguishing mocked tests from real-model tests), `api/Dockerfile`, `api/.env.example`, and `docs/api/` documentation.

---

## 9. Known Limitations

- Only one PyTorch checkpoint (`VIT/vit-87.88%/final_vit_pytorch.pt`) is locally present in the repository; the TorchScript release asset (`models/scripted_mobilenet_v3.pt`) is external unless downloaded or exported via `export_to_torchscript.py`.
- `best_mobilenetv3large_model.keras` requires TensorFlow 2.16+ (excluded in Phase 1 to avoid large unrequested ML runtime dependencies).
- Validation accuracy (`87.88%`) was measured in Colab on an unavailable external validation split (`d.zip`); it is not clinical performance and not a held-out clinical trial metric.
- `skin_cancer_pipeline` and `api/` currently require `torchvision` to instantiate `mobilenet_v3_large_256` from `state_dict` (whereas a TorchScript `.pt` archive runs with `torch` alone).
