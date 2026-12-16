# SentinelFusion requirements

The product is a local passive monitor for authorized interfaces and a camera with explicit browser permission. It must preserve independent network alerts when vision is absent. A correlated alert describes the timing of two signals and carries their evidence IDs.

| Area | Requirement |
| --- | --- |
| Runtime | Run Python, local processing, tests and model training in Ubuntu on WSL2. Keep the Windows browser responsible for permission and preview. Keep mutable runtime state on Linux. |
| Telemetry | Collect only approved passive metadata. Describe observed Windows, WSL and container scope. Label replay separately and expose unavailable or stale sources. |
| Models | Compare reproducible baselines on a held-out split. Version the feature contract and require vetted, hash-checked artifacts. Keep CPU usable and measure the target 4 GiB GPU. |
| Privacy | Start with collection and external delivery off. Use video-only permission, short-lived frames and no frame persistence. Keep private data, secrets and bulky model artifacts outside version control. |
| Dashboard | Render authentic backend events, health, history, model identity and timing. Support local pairing, bounded history and reconnect. |
| Delivery | Provide local and least-privilege container paths, migration and rollback instructions, and evidence for each release gate. Public delivery requires owner approval. |

See the [prototype audit](prototype-audit.md), [architecture](architecture.md) and [acceptance matrix](acceptance-matrix.md).
