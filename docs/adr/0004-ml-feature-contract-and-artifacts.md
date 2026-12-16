# ADR 0004 · Shared feature contract and artifact trust

**Status** Proposed

The prototype and archived XGBoost experiment agree on feature names. Direction grouping, units and missing-value fallbacks differ between live extraction and the dataset. Archive metrics therefore provide historical context while a new validation baseline is built.

Start with one versioned set of features computable from the authorized runtime, with definitions, units, ordering, direction, time windows and valid/missing semantics. Record provenance for data and create deterministic capture-group or time splits before fitting transforms or selecting features. Use a validation split for the selection and calibration policy. Evaluate the frozen model once per experiment on a held-out split. Retain the experiment metadata and evaluate false positives on consented benign observations. Compare a simple CPU baseline against XGBoost first. Use pandas and PyArrow so existing feature code and Parquet assets remain familiar, with memory-aware streaming for larger inputs. Consider Polars if a benchmark justifies changing the primary dataframe library.

Prefer native XGBoost JSON/UBJ with a schema-validated manifest and declarative coefficients, scaling or calibration for simple transformations. Keep a verified artifact registry outside the API startup logic. Evaluate other formats only when the supported toolchain can verify provenance and numerical parity. No legacy joblib load or in-place conversion in the application. For vision use person-only outputs from one approved lightweight pretrained adapter, then add validated fine-tuned or from-scratch candidates if the license, workload and metrics support them. Track model source and weight licenses separately from Python library code.

Acceptance requires offline fixtures to match feature values, supported ranges and units for both training and serving. A rejected model must leave the last healthy selection intact. Require repeatable held-out evaluation and compatibility checks before promotion. Phases 03–06 own the concrete manifests, metrics, training and live validation.
