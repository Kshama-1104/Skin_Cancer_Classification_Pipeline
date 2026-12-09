# Evaluation Guide

All model evaluations in historical notebooks are computed against the **validation split** (`val_loader` / `val_gen`). For **new independent held-out test evaluations** on prepared `test/<class>/` splits, use [scripts/evaluate_checkpoint.py](../../scripts/evaluate_checkpoint.py) with deterministic preprocessing (`Resize(256) -> CenterCrop(224)`).

Supply `--sha256 <expected-digest>` to verify the checkpoint before either TorchScript or state-dict deserialization. A mismatch aborts evaluation without producing a report.

---

## 1. Classification Metrics Computed

- **Overall Validation Accuracy:** Computed via `sklearn.metrics.accuracy_score` on full validation predictions after reloading the best saved checkpoint.
- **Per-Class Report:** `sklearn.metrics.classification_report(..., zero_division=0)` outputting precision, recall, F1-score, support, macro average, and weighted average.
- **Confusion Matrix:** `sklearn.metrics.confusion_matrix` plotted via `seaborn.heatmap`.
- **ROC-AUC:**
  - **PyTorch Notebooks:** `label_binarize` + One-vs-Rest `roc_curve` and `auc` per class, plus **Macro AUC** (mean of available class AUCs).
  - **TF/Keras Fine-Tuning Notebooks:** **Binary ROC-AUC** treating class `'malignant'` as the positive class.

---

## 2. Saved Visual Artifacts

Each experiment folder preserves output plots alongside its notebook, typically including:
- Accuracy vs. Epoch curve (`accuracy.png`, `accuracy_plot.png`, `inception_repl_accuracy.png`)
- Loss vs. Epoch curve (`loss.png`, `loss_plot.png`, `inception_repl_loss.png`)
- Confusion matrix (`confusion_matrix.png`, `inception_repl_confusion_matrix.png`)
- Per-class ROC curve (`roc.png`, `roc_curve.png`, `inception_repl_roc.png`)
- DenseNet optimizer text reports (`5 models with 4 optimizers/DenseNet201-*/densenet201_classification_report*.txt`)
- `37k dataset train models/*/diabetic_eye_results-*.zip` (archived PNG plots for each 14-class ViT run; note the legacy zip folder name `diabetic_eye_results/` from the Colab `GRAPH_DIR` constant, while the plots and confusion matrices inside are for the 14 skin lesion classes).

---

## 3. Image Enhancement Evaluation (`vit_aug.ipynb` Cell 1)

[vit_aug.ipynb](../../skin%20cancer%20metaheriquest/a2/vit_aug.ipynb) (Cell 1) runs a paired visual and quantitative check on 6 original vs. enhanced image pairs, computing:
- Shannon entropy (`ent_orig`, `ent_enh`, `ent_rel_gain`)
- Contrast standard deviation (`cont_orig`, `cont_enh`, `cont_rel_gain`)
- Sobel edge strength (`edge_orig`, `edge_enh`, `edge_rel_gain`)
- Structural Similarity (`ssim`) and Peak Signal-to-Noise Ratio (`psnr`)

Results are saved to `preview_metrics.csv` alongside side-by-side image comparisons.
