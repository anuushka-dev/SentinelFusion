# SentinelFusion development roadmap

Architecture and phase roadmap · 8 December 2026

The development blueprint remains the authoritative phase sequence. The [prototype audit](prototype-audit.md) supplies migration evidence. The [architecture](architecture.md) and [acceptance matrix](acceptance-matrix.md) record the architecture and proof required at each gate. The [latest verification report](phase-reports/phases-03-13.md) records the implemented local candidate and outstanding gates.

## Migration plan

1. **Preserve the starting point.** Keep the sibling prototype at audited commit `cd2a25e` as the source reference and the Downloads snapshot as a private archive. `NIDS` is the approved implementation workspace.
2. **Build a small WSL2 foundation.** Initialize the package and lock on Ubuntu, keep capture and delivery disabled and prove an API health endpoint from the Windows browser over a local-only path. Keep the initial app runnable with no legacy artifact or secret. Install only with Phase 02 scope. Use a saved prototype file inventory to review any code copied into the foundation.
3. **Validate data and models offline.** Preserve the old XGBoost report and feature list as references. Close provenance, split and drift gaps before providing a reliable baseline. Port narrow tested API, feature and dashboard boundaries as the replacement paths become available.
4. **Move one sensor path at a time.** Verify Windows counters and WSL scope independently. Add flow features only for measured, authorized sources. Validate camera permission, model identity and healthy counts before joining signals. Route replay to separate fixtures, history and UI states.
5. **Cut over through verified contracts.** Keep the old prototype available privately for comparison. Exercise the new API/history/UI path first with offline fixtures, then with approved live inputs. Retire the shared JSONL reader, fabricated counters, demo controls and active generator from the new runtime. Preserve release and rollback evidence before replacing a working path.

## Phases

| Phase | Scope | Review gate |
| --- | --- | --- |
| 00 | Prototype inventory, round-trip checks where available, migration decisions. | Audit evidence recorded. Working runtime baseline blocked and reasons retained. |
| 01 | WSL2 runtime, threat model, event and ML contracts, dependency and license decisions. | Owner reviews the architecture and approves the Phase 02 checkout and scope. |
| 02 | Engineering foundation in Ubuntu WSL2, uv lock, typed config, CLI, health/readiness, basic CI and initial container smoke target. | Clean CPU verification, local-only listener and compatible interpreter/SQLite. Record hardware checks separately. |
| 03 | Dataset provenance, schema, group/time split, deterministic processing and live feature contract. | Independent splits, train-only fit and authorized live sources for every feature. |
| 04 | Network baseline and candidate models, validated artifact registry, confidence policy. | Measured comparison, feature parity, per-class outcomes and rejected-artifact tests. |
| 05 | Consent-based person detector, CPU/GPU inference and training options only where validated. | Measured count quality, camera permission, device fallback and VRAM budget. |
| 06 | Real Windows and WSL telemetry, model inputs and scope reporting. | Benign authorized traffic changes observed counters. Explicit mode, coverage, gaps and missing features. |
| 07 | Independent network alerts and temporal fusion. | Freshness, threshold, mode, ordering, duplicate and cooldown tests pass. |
| 08 | API contracts, local persistence, bounded lifecycle and WebSocket delivery. | Health, reconnect, restart, backpressure and non-loopback denial verified. |
| 09 | Typed real-time dashboard, histories, preview, model state and accessibility. | Real events delivered end to end with truthful stale/disconnected/replay states. |
| 10 | Offline and recovery, with optional notifications isolated from local functionality. | Internet disconnection and recovery tested on the laptop. Bounded outbox if enabled. |
| 11 | Security and quality automation, dependency/artifact review and tests. | Executed CI/security evidence and disposition for high-risk findings. |
| 12 | Laptop performance measurement and justified optimization. | Repeatable benchmark results with workload, versions, dropped inputs and peak resource use. |
| 13 | Local/Compose delivery, release and rollback docs. | Clean CPU and GPU paths where applicable, verified offline behavior and approved release contents. |

## Decisions still open

| Decision | Owner and timing |
| --- | --- |
| Implementation checkout and ownership of inherited code | `NIDS` holds the foundation. Confirm rights before any inherited assets are incorporated or released. |
| SQLite WAL in the container | The candidate uses WAL on managed WSL SQLite 3.54.1 and rollback journaling on container SQLite 3.46.1. A container WAL change requires a verified fixed build. |
| Raw dataset record, split strategy and final features | Phase 03. Confirm source version and citation, retain grouping evidence, and score only deployable features. |
| Selected GPU and vision models, weight terms | Phase 05. Validate actual CUDA library and tensor compatibility, weight rights and target VRAM after approval. |
| Windows flow source and rights | Phase 06. Compare native metadata capability with any optional capture provider and record observed scope, privilege and cost. |
| Final retention, external notifications and release license | Owner review as needed in Phases 08, 10 and 13. Default to seven days and local-only delivery. MIT applies to project-owned material only after rights review. |
