# Network model card · bidirectional-flow-1

SentinelFusion compares weighted logistic regression, CPU XGBoost and a compact PyTorch MLP. The common training-only transform is `log1p` followed by fitted standardization. Separate validation subsets fit a logistic calibration and select operating points. The comparison freezes model and thresholds before evaluating the grouped held-out rows. See the [dataset card](../dataset-card.md) for provenance and representative-family limitations.

| Candidate | Test macro-F1 | Precision | Recall | Benign false-positive rate | Average precision | Status |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Logistic regression | 0.4376 | 0.1026 | 0.0012 | 0.0030 | 0.2938 | Experimental |
| CPU XGBoost | 0.9674 | 0.9481 | 0.9506 | 0.0150 | 0.9875 | Validated on grouped archived split |
| PyTorch MLP | 0.9262 | 0.9301 | 0.8420 | 0.0182 | 0.9444 | Experimental |
| Local parallel-tree forest | 0.9655 | 0.9494 | 0.9435 | 0.0145 | 0.9859 | Experimental |

The dashboard calls the previously trained project XGBoost checkpoint **Pretrained**, the compact neural network **Experimental**, and the locally trained 72-tree forest **Local**. All three use the same four observed flow features. The pretrained network model was trained on the project archive. The local forest used a validation-selected threshold of 0.67. On 15,125 held-out rows it produced 170 false positives and missed 191 positive rows. Use `bash scripts/run-local.sh evaluate --model-id local-forest` for its full evaluation.

XGBoost was selected on validation. Its test confusion matrix contains 11,569 true negatives, 176 false positives, 167 false negatives and 3,213 true positives. The candidate gate requires at least 0.65 recall, 0.70 precision and at most 0.02 benign false-positive rate. The gate is local to this corpus. Low-support class metrics and current domain shift require separate validation.

Models are local artifacts with integrity-checked manifests. The XGBoost booster uses its JSON model representation. Logistic and neural parameters are numeric arrays. The registry checks file digests, feature order, size, shape and finite probe output. Experimental switches require explicit opt-in. The runtime never deserializes the original joblib file. The evaluator report includes calibration, thresholds, test metrics and representative-family recall, and lives under the configured state directory at `reports/network-evaluation.json`.
