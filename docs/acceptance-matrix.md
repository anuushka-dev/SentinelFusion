# SentinelFusion acceptance matrix

Verification gates · 8 December 2026

The [latest verification report](phase-reports/phases-03-13.md) records executed checks and blockers. The [Phase 01](phase-reports/phase-01.md) and [Phase 02](phase-reports/phase-02.md) reports cover the architecture and foundation. A verified result applies to the stated environment and test scope.

| Requirement | Evidence to accept | Owning phase | Current status |
| --- | --- | --- | --- |
| F01 · Preserve and audit | Inventory, dated source commit, archive provenance, migration decisions and reproducible prototype or migration smoke baseline. | 00, 02 | **VERIFIED** audit and Phase 02 migration smoke baseline. **BLOCKED** original working baseline. |
| F02 · Reproducible dataset | Repeated clean preprocessing produces equivalent content and stable schemas. Verify no cross-split groups, fit only on training, and confirm every model feature has a live source. | 03 | **VERIFIED** identical prepared digest and separated feature vectors. **BLOCKED** capture-session independence and authorized live feature parity. |
| F03 · Selectable network models | Compare baseline and candidate on same split. Validate registry/model integrity, schema, score calibration, CPU latency and rollback after rejection. | 04, 06 | **VERIFIED** frozen archive-split evaluation, artifact rejection and local selection. **BLOCKED** current live calibration. |
| F04 · Selectable vision models | Compare supported models on shared held-out scenes. Verify weights, license, latency, memory and rollback. Keep experimental options gated by results. | 05 | **VERIFIED** official checkpoint, native CPU/CUDA inference, both CPU training paths and resume on synthetic data. **BLOCKED** accuracy comparison and weight redistribution review. |
| F05 · Authorized network telemetry | Known benign activity changes observed counters. Compare Windows, WSL and container scope, timestamp alignment, drop counters and offline/disabled states. Confirm absence of unmatched capture. | 06 | **VERIFIED** Windows Wi-Fi packet metadata, both traffic directions and live XGBoost scoring on the target, plus Windows and WSL counter checks. **BLOCKED** standard WSL raw-socket permission and independent live feature-parity checks. |
| F06 · Person count and consent | Verify video-only Start, permission denial, revocation and immediate Stop. Measure per-scene count errors, validate person-only output and inspect storage for image absence. | 05, 09 | **VERIFIED** simulated browser denial. **BLOCKED** authorized real camera and scene-level accuracy checks. |
| F07 · Correlation and independent alerts | Verify 4/5 counts, score and 5 s boundaries, either input order, duplicates, staleness, skew, mixed modes, cooldown and missing camera with an independent positive. Confirm explanatory fields. | 07 | **VERIFIED** local policy and replay regression fixtures. |
| F08 · Real-time dashboard and history | Verify event visibility with persisted cursor after restart, reconnect backfill, cursor expiry, duplicate elimination and truthful empty, replay, stale and disconnected states. | 08, 09 | **VERIFIED** local persisted history, cursor use, live/replay isolation, browser stream reconnect and deduplication. Remaining device and failure gates are in the [report](phase-reports/phases-03-13.md). |
| F09 · Offline essentials | Disconnect real internet after setup. Confirm locally available capture, inference, UI and alerts remain operational, then reconnect without notification duplicates. | 10 | **VERIFIED** isolated CPU image with no network for dashboard, auth and replay inference. **BLOCKED** physical Wi-Fi test. Optional phone dispatch deduplication has fixture coverage. **BLOCKED** physical handset receipt. |
| F10 · Local and container profiles | Repeat clean WSL install, health/readiness, Windows loopback access, non-loopback denial, container CPU smoke and real WSL and container GPU checks where configured. | 02, 05, 13 | **VERIFIED** WSL install, CPU image and Windows localhost, native CUDA vision and CUDA inference in an isolated container using mounted locked wheels. **IMPLEMENTED** separate Compose vision profiles. See the report for packaging and training checks. |
| F11 · Quality and security | Execute lint, types, tests, dependency/secret/container scans and access controls. Record failures and remediation for high-risk findings. | 02, 11, 13 | **VERIFIED** local quality and scoped dependency checks. **FAILED** CPU image scan gate with 47 remaining high records. See the [security review](security.md). |
| F12 · Evidence and release | Reproduction guides, manifests, model cards, notices, benchmark evidence and rollback on the target laptop. Approve license and release scope. | 03–05, 12, 13 | **VERIFIED** local runbooks, model/data records and synthetic benchmark. **FAILED** provisional 15 FPS GPU target. **BLOCKED** release gate. |

## Preliminary scorecard

| Area | Metric and provisional target | Evidence rules |
| --- | --- | --- |
| Network ML | Macro-F1, per-class recall, PR-AUC and benign false-positive rate. Approve operating criteria after validation and before held-out scoring. | Report class counts, confusion matrix, calibration and feature parity. Record shift on consented benign local observations. |
| Vision | mAP50/mAP50–95, recall and precision. Track exact count rate and mean absolute error by scene and count. Start near 320 × 320 where supported. | Compare shared held-out scenes. Record frame sizes, model ID, sampled frames, device and permission conditions. |
| API | P95 ≤200 ms on normal lightweight local calls. Record P50/P95/P99, throughput and error counts. | Use fixed workloads with concurrency and warm-up reported. Check authorization failure paths separately. |
| Vision throughput and GPU | ≥15 FPS on target GPU if feasible, peak VRAM ≤3.5 GB for the planned workload, measured drops and OOM behavior. | Measure CPU and GPU profiles separately with no competing training. Record inference latency and queue drops. |
| Fusion | ≤100 ms from availability of both required inputs to a correlation decision, zero duplicates on the retry fixture. | Measure end-to-end alert latency separately, including flow observation windows, ingestion and persistence. |
| Ingestion and recovery | Identify sustainable observed flows/s, accepted/dropped data, reconnect duration and restart recovery. | Bound workload to approved local observations or replay fixtures. Report coverage separately for each sensor. |
| Quality | Target ≥90% coverage of critical core paths with meaningful assertions. | Record important behavior tests and any justified coverage exception. |

The owner approved one local pass through Phases 03–13. The release gate requires separate approval.
