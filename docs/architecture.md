# SentinelFusion architecture

Phase 01 design for review · 7 December 2026

SentinelFusion monitors explicitly authorized Windows or WSL interfaces, counts people with permission, and shows observations and alerts on a local dashboard. A network intrusion alert is independent of camera state. A correlated alert describes timing between two observations and never attributes a network event to a person.

The [prototype audit](prototype-audit.md) documents the starting point. See the [threat model](threat-model.md), [decision records](adr/README.md), and [roadmap](roadmap.md) for controls, alternatives and gates.

## Runtime topology

~~~mermaid
flowchart LR
    subgraph WIN["Windows host"]
        CAM["Camera with browser permission"]
        UI["Local browser dashboard and preview"]
        META["Authorized Windows sensor"]
        CAM --> UI
    end
    subgraph WSL["Ubuntu on WSL2"]
        API["FastAPI HTTP and WebSocket"]
        NET["Authorized sensor input and feature adapter"]
        ML["CPU network classifier"]
        VIS["Person-count worker on CPU or CUDA"]
        F["Fusion and independent alerts"]
        DB[("SQLite and event history")]
        API -->|"Allowed sensor events"| NET
        API -->|"Ephemeral video frames"| VIS
        NET --> ML --> F
        VIS --> F
        F --> DB
        DB --> API
    end
    UI <-->|"One verified local origin"| API
    META -->|"Scoped sensor credential"| API
    DB -.->|"Optional minimized alerts"| OUT["Notification endpoint"]
~~~

| Placement | Decision and verification |
| --- | --- |
| Windows host | The operator uses the browser for explicit video-only permission, preview and a stop control. The Windows sensor runs separately and gains access only to specifically authorized interfaces. |
| WSL2 | Ubuntu 26.04.1 LTS x86-64 is installed and runs in NAT mode. It is the primary environment for development, locked packages, CPU network inference, vision, training and SQLite. Keep working checkout, venv, caches and event database on the Linux filesystem when implementing. |
| Local connection | Prefer one Windows browser origin at `http://localhost:8000` and a WSL IPv4 loopback listener on `127.0.0.1`. The Windows sensor uses the verified local relay with its own credential. Confirm host-to-guest localhost, exact origin, LAN rejection and restart in Phase 02. If forwarding fails, report the environment issue and retain the closed default. |
| Real traffic visibility | NAT limits what the guest can observe about Windows traffic. Label sources as Windows native, WSL, or container and report measured scope separately. Start with native Windows interface counters and guest-local counters. Evaluate Windows flow metadata as a separate Phase 06 capture capability. |
| Container | Optional CPU and GPU profiles, with host camera and Windows sensor outside containers. Publish only on Windows loopback. A listener may bind the private container interface when required for port publishing. Backend entry points still verify the host/origin and credentials. No privileged container or Docker socket mount. |
| Resource profiles | Default CPU for backend and network ML. Explicit CPU vision and optional CUDA vision. Allow GPU training or live GPU vision within a resource budget, with only one GPU workload by default. If configured fallback is available, expose the active device and reduced throughput. |

The current Windows driver also exposes the RTX 3050 to the WSL guest. Phase 01 verified visibility with `nvidia-smi` and `/dev/dxg`. It did not run PyTorch, a camera, a sensor, or containers. Microsoft documents localhost forwarding and differences between NAT and mirrored mode. Browser camera permission requires an eligible local secure context. [WSL networking](https://learn.microsoft.com/windows/wsl/networking) · [Linux filesystem placement](https://learn.microsoft.com/en-us/windows/wsl/filesystems) · [Browser secure contexts](https://developer.mozilla.org/en-US/docs/Web/Security/Defenses/Secure_Contexts) · [NVIDIA CUDA on WSL](https://docs.nvidia.com/cuda/wsl-user-guide/)

## Components and interfaces

| Boundary | Input and output | Failure behavior |
| --- | --- | --- |
| Sensor to ingest | A registered sensor submits authenticated batches of versioned interface counters, finalized flow observations and heartbeats. Each producer has a stable source ID, per-session ID and sequence. | Reject wrong source, scope, schema or principal. Report stale, access denied, unsupported and drops. Counters only remain valid when per-flow features are unavailable. |
| Observation to feature adapter | Versioned flow observations use explicit direction, units, duration and observation quality. The adapter produces an ordered feature vector only when the selected contract can be satisfied. | Reject incompatible schemas, incomplete observations and invalid numerics with typed outcomes. A long-lived or clipped flow does not silently become a fully observed flow. |
| Model inference | CPU classifier consumes a compatible feature vector. Vision worker consumes bounded video frames from a permitted session. Successful outputs carry model ID, artifact version and measured inference latency. | Unavailable or degraded state on missing assets, failed validation, stop or overload. Keep the last healthy selection after a failed switch. |
| Fusion | Pure policy consumes typed predictions, count observations and source health. A separate application service persists any alerts. | Missing or stale input marks correlation unavailable. A valid network positive still produces its configured independent alert. |
| Storage and transport | One writer persists normalized observations, health transitions, alerts and optional outbox entries. REST reads bounded history. WebSocket streams committed data and current state. | Backpressure is explicit. Restart resumes from durable state and refreshes sensor state before correlation. |
| Browser | Uses same-origin human sessions to request health/model state, history and stream events. Authenticated camera upload is scoped to the active permission session. Preview stays in the browser. | Show opt-in, permission denied, disconnected, stale, unavailable, empty and replay states. Pause display separately from stopping capture. |

### Event contract v1

Represent events as a discriminated union using `kind` and `schema_version: 1`. The persisted envelope is defined below. Remote ingest supplies observation fields. The service owns ingestion fields, authenticated source identity, and committed cursors. Unknown kinds or schema versions receive a typed refusal.

| Field | Type and rule |
| --- | --- |
| `event_id`, `kind`, `schema_version` | Stable UUID generated once per source observation or derived alert, a supported event kind, and schema version integer. Retries reuse the same ID. |
| `source_id`, `source_session_id`, `source_seq` | Registered source ID, capture session UUID, and positive monotonic per-session sequence for producer events. The service validates producer IDs against the authenticated scope. |
| `mode`, `replay_run_id` | `live`, `replay` or `test`. Require an isolated run ID in replay/test and omit it for live. Assign modes through authorized ingestion paths. |
| `observed_at`, `ingested_at` | UTC RFC 3339. Source observation timestamp uses window end for flow inference and capture time for vision. The server assigns ingestion time. Use monotonic clocks for durations and timeouts. |
| `health_state`, `reason_code` | `ready`, `degraded`, `unavailable`, or `disabled`. Typed reason and current scoped status accompany status changes or quality flags. Invalid observations are ineligible for alerts. |
| `model` | Required on successful inference. Object containing model ID, artifact version, input contract version and calibration version where relevant. |
| `payload`, `cursor` | Payload typed by `kind`. The database assigns a monotonic 64-bit sequence, serialized as a decimal string, for committed history and stream resume. |

| Kind | Payload and units |
| --- | --- |
| `interface_sample` | Scope, interface ID, interval and observed byte/packet deltas with reset, loss and elapsed-time indicators. Rates derive from known deltas. No inferred return traffic. |
| `flow_observation` | Pseudonymous direction-aware flow ID, protocol, time window, per-direction counters, available timing/header-derived summaries, quality flags and capture contract version. Keep endpoint addresses transient by default. |
| `intrusion_prediction` | Flow event ID, model class, `is_intrusion`, calibrated intrusion score in `[0,1]`, and inference latency in milliseconds. The model manifest defines the independent alert decision and known limitations. |
| `person_count` | Active camera session ID, frame sequence, nonnegative count when valid, and inference latency in milliseconds. Unavailable camera state is a status event. Zero denotes a valid observation with no detected people. |
| `sensor_status` | Scope, capability and health, time of last accepted observation, configured interval, bounded queue depth and monotonic counters for drops or capture gaps. |
| `alert` | `network` or `correlated`, severity, policy version, stable deduplication key, evidence event IDs, and short human-readable reason. No identifying information about people. |

**Initial limits.** The generic event queue starts at 1,024 items. Give alert persistence and sensor status reserved capacity. Apply bounded batches, deadlines and per-client limits at ingress. Use a single latest-frame slot per camera session as the initial vision policy. Validate frame media type, dimensions and byte size before decode. Track producer gaps and queue drops separately. Explicitly signal loss when a saturated process cannot accept data.

### Fusion and clocks

- A valid positive from the selected network model produces a network alert subject to its independent policy. Correlation additionally needs a valid current count of at least five, a calibrated intrusion score of at least 0.85, and an absolute observation-time gap of at most five seconds. These thresholds start as configurable experimental defaults.
- Use a ten-second freshness window initially, measured against the evaluation clock. Use live UTC for live decisions and a run-scoped virtual clock for replay. Use monotonic time for elapsed freshness and cooldown within a process where applicable. Reject future timestamps or excessive skew using a configured tolerance. Invalidate disconnected or stopped sources and require fresh observations after restart.
- Candidate selection is deterministic. Among eligible same-mode person observations in the active session, use the closest observation timestamp and break ties by stable event ID. A bounded window can receive either input first. Expire unmatched observations and discard pairs across modes or replay runs. Evaluate repeated input IDs idempotently.
- Persist a unique key for each policy version and alert evidence pair. Apply a separate 30-second initial cooldown keyed by policy, mode/run, scope and alert type within a transaction. Cooldown for correlated alerts must not suppress an independent network alert. Show correlation as an association in the dashboard.

## Local API, persistence and offline behavior

The target REST API uses `/api/v1/health`, `/api/v1/readiness`, `/api/v1/models`, `/api/v1/events`, `/api/v1/alerts` and a separate authenticated sensor ingest path under `/api/v1/ingest`. Use typed feature and error responses. Administrative actions and optional notifications require a local operator session. Dashboard event delivery uses `/api/v1/stream`. Camera frames use a separately scoped, authenticated local channel. Keep the service alive and expose disabled components when optional models or sensors are absent. Readiness reports the availability of the selected profile.

For event history, use keyset pagination by committed `cursor` and explicit filters for mode, time range and kind. A subscriber resumes from its last committed cursor. The service replays durable events up to a watermark, hands off to the live stream in cursor order, and tells the client to reload bounded history if the cursor is older than retention. The client deduplicates apply by cursor or event ID and displays the connection and observation-age states independently. Keep video frames, packet payloads, raw interfaces/addresses and credentials out of history and stream payloads by default.

Use SQLite WAL on the WSL Linux filesystem or a Linux-local container volume, one writer and short read transactions. Persist derived alerts and relevant outbox rows atomically. Apply idempotency at ingest and delivery with unique keys. Start with seven-day event retention, bounded disk use, and a bounded outbox only if opt-in delivery is approved. Health reports storage failure and retention gaps. Preserve durable local history across restart, subject to retention. Check the SQLite version reported by the selected Python runtime before enabling WAL. [SQLite WAL](https://sqlite.org/wal.html)

Use independent state for browser connection, local API reachability, sensor health and configured delivery destination reachability. Local inference and history use cached, validated weights and locally bundled UI assets. Network loss does not disable any still-available local sensor or camera. Report missing local artifacts explicitly. If outbound delivery is enabled, send only a minimized alert, then retry with a bounded backoff and retention window using the same outbox ID.

## Dataset and model path

1. Record source, acquisition date, terms, file hashes and feature definitions. Retain capture groups and time separately from model features when available. Split by appropriate capture or chronological group before fitting imputation, preprocessing, feature selection or calibration. Deduplicate across groups and hold an independent split.
2. Compare a simple logistic or tree baseline and CPU XGBoost on identical splits. Use validation for model selection, calibrated operating points and class penalties. Preserve final test integrity and report per-class results, low sample counts and shift on authorized benign live observations. A compact neural network can follow later under the same contract.
3. Share a versioned training and serving feature contract with units, direction, order, types, valid ranges, time windows and missing-value rules. Prove parity with benign offline fixtures. Require every retained feature to have a valid authorized live source. Rebuild the archive experiment only through a reproducible, separately approved path.
4. Store trusted manifests with source, license, sha256, file size, model ID and revision, input contract, preprocessing/calibration version, label order, threshold, dependency profiles, evaluation, limitations and creation date. Prefer native XGBoost JSON/UBJ for the booster and use a declarative fitted transformer or a separately verified portable format for other model components. Promote validated registry entries atomically and keep the last healthy configuration on failure.
5. Start vision evaluation with an approved lightweight pretrained person detector, then compare eligible fine-tuned and experimental from-scratch candidates. Runtime outputs are person-only. Use separated scenes, consented samples and a memory budget. Evaluate counts separately from box metrics and cache vetted assets only during approved setup.

## Target repository tree

Create a directory when its owning phase needs it. Detailed contracts and migrations belong to the phase that validates them.

~~~text
AGENTS.md                    phase instructions
README.md  SECURITY.md       operator and security entry points
LICENSE  CHANGELOG.md        release documents after ownership review
pyproject.toml  uv.lock       WSL/Linux dependency profiles
.python-version  .env.example
.gitignore  .dockerignore  compose.yaml
src/sentinelfusion/
  core/  domain/  cli/       types, config, logging, diagnostics
  network/  ml/  vision/     sensors, feature contracts, training, inference
  fusion/  alerts/           deterministic policy and optional delivery
  storage/  api/  workers/   persistence, transport, worker lifecycle
  telemetry/                 health, timing and loss indicators
frontend/                    React and TypeScript
agents/windows_sensor/        native authorized capture and forwarding
configs/                     training, models and runtime
data/manifests/               data recipes and source checksums
artifacts/                    local validated models and generated reports
scripts/  docker/             setup and delivery entry points
tests/  benchmarks/           fixtures, contracts, local performance checks
docs/  .github/workflows/     engineering evidence and CI
~~~

Raw datasets, private captures, credentials, generated models and runtime databases stay outside version control. The sibling checkout is the source baseline and the Downloads archive is an artifact reference. The choice of an implementation checkout is a review decision before repository writes beyond these documents.
