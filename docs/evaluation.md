# Model evaluation

| Evidence | How to rerun |
| --- | --- |
| Split counts, label conflicts and feature-group disjointness | `sentinelfusion data validate` after preparing the hashed archived member. |
| Network model comparison and per-family results | `sentinelfusion train network`, then `sentinelfusion evaluate --model-id xgboost`. The per-family report uses a representative group label. |
| Vision experiment evaluation | `sentinelfusion evaluate --model-id ssdlite-experimental --dataset /path/to/consented-scenes.json`. Uses count error and single-class bounding-box precision, recall and AP on separate splits. |
| Inference and API timing | `sentinelfusion benchmark --vision --http` with the local service running. A blank synthetic frame measures runtime cost. |

The [network card](model-cards/network.md) lists held-out results. The grouped dataset does not include original capture-session identity, which limits generalization claims. No consented human test set was supplied. The [vision card](model-cards/vision.md) records the approved downloaded checkpoint and the distinction between synthetic checks and camera accuracy.

## Automatic alert eligibility · 16 December 2026

**VERIFIED** The operating points stayed fixed. The same archived rows went through each model before and after the evidence rule. The 29,793 validation rows were used in earlier calibration and selection. On the separate 15,125-row test split the evidence rule deferred 12 rows, one labeled positive. Deferred positives count as missed automatic alerts. These counts precede freshness, cooldown and actual notification delivery.

| Model | True negatives | False positives | False negatives | True positives | Precision | Recall | Benign false-positive rate |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Project XGBoost | 11,570 | 175 | 168 | 3,212 | 94.83% | 95.03% | 1.49% |
| Local forest | 11,576 | 169 | 192 | 3,188 | 94.97% | 94.32% | 1.44% |
| Experimental MLP | 11,531 | 214 | 535 | 2,845 | 93.00% | 84.17% | 1.82% |
| Logistic baseline | 11,710 | 35 | 3,376 | 4 | 10.26% | 0.12% | 0.30% |

The XGBoost rule moved one false positive and one true positive to manual review. Its overall archived accuracy was unchanged. The one deferred positive carried the representative PORTSCAN label. Coverage and recall for less common families can be much lower than the aggregate rate. The logistic baseline missed 3,376 of 3,380 positives. The live dashboard therefore offers the three main models, and keeps baseline evaluation available in the CLI.

From the Ubuntu project directory, run `PYTHONPATH=src "$(bash scripts/setup-wsl.sh --print-env)/bin/python" scripts/evaluate-alert-policy.py`. Use `--output NEW_FILE` for a new report. The local dashboard reads `reports/alert-policy-v1.json` under the configured state directory. It omits missing, inconsistent or mismatched model counts. Use `--live-limit 1000` to compare current unlabeled Windows summaries separately. [Reproduction script](../scripts/evaluate-alert-policy.py) · [Model card](model-cards/network.md)

**BLOCKED** Laptop-specific attack recall and false alarm rates require independently labeled observations. Local score reproduction verifies the inference path only. The four feature inputs cannot identify a website or establish that a particular device or person caused an intrusion.

## Windows Wi-Fi model comparison · 14 December 2026

**VERIFIED** local inference. The latest 100 retained live Windows flow summaries at the time of the check covered 12 December 13:21:40 through 13 December 21:02:56 UTC. The check loaded all three installed artifacts through the registry and evaluated the same four recorded features for each flow. XGBoost (threshold 0.53), the experimental MLP (0.69) and the local forest (0.67) each flagged 0 of 100. All decisions agreed. This was a read-only comparison. The live selection stayed on XGBoost.

**VERIFIED** repeat comparison. On a later sample of 100 retained Windows flow summaries from 13 December 21:08:40 to 21:12:47 UTC, XGBoost flagged one flow, the experimental MLP flagged two and the local forest flagged two. All three decisions agreed on 98 flows. Identical inputs and the same manifest thresholds were used. The read-only comparison generated no alerts.

**BLOCKED** field accuracy. These observations have no independently verified normal or intrusion labels. Accuracy, recall and false-positive rate for this Wi-Fi sample cannot be calculated.
