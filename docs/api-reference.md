# Local API

The service listens on loopback by default. Public endpoints expose only health and readiness. The dashboard, operator APIs and WebSocket use a paired local session. Browser writes and WebSocket upgrades check the exact same origin. The Windows sensor uses a separately scoped token. Raw addresses and camera frames are excluded from history.

| Endpoint | Role |
| --- | --- |
| GET `/api/v1/health` and `/api/v1/readiness` | Liveness and configured component readiness. Readiness can return 503. |
| POST or DELETE `/api/v1/session` | Redeem a one-use CLI pairing code or revoke the current session. |
| GET `/api/v1/state` and `/api/v1/models` | Scope, status, bounded queue, runtime metrics and model registry. The models response includes `archive_counts` with held-out tn, fp, fn and tp counts when the evaluation matches the model artifact, dataset and threshold. |
| PUT `/api/v1/models/network` | Validate and switch the network model within the local operator session. |
| GET `/api/v1/events` and `/api/v1/alerts` | Mode-scoped history with decimal cursor and bounded limit. Event history supports kind and observation time bounds. |
| WS `/api/v1/stream` | Resume committed events using mode and cursor. A retention reset asks the client to refresh history. With `mode=live&watch_site=true`, browser snapshots arrive in separate `type=browser` messages without a history cursor. Replay omits site updates. |
| POST `/api/v1/ingest/windows` | Versioned Windows counter sample with bounded rate, size and timestamp skew. |
| GET `/api/v1/windows/interfaces` | Paired operator lists Windows adapters through WSL. |
| GET `/api/v1/windows/traffic` | Paired memory-only host inventory, connection information, session byte totals and a bounded recent packet list. Each packet has a nullable `process`. The separate `app_usage` rows contain `process`, `rx`, `tx` and `packets`. Null means unattributed. `app_window_s` is 30 and `attribution` reports available Windows owner sources. |
| PUT `/api/v1/windows/watch` | Add or remove a named observed app from the current monitor's review list. |
| POST `/api/v1/alerts/simulate` | Create a local service-rule example in test history and return the resulting alert. |
| GET `/api/v1/phone` and POST `/api/v1/phone/{action}` | Read the local phone destination and delivery status, or prepare, enable, test or disable ntfy delivery. All writes require a paired same-origin operator. |
| PUT or DELETE `/api/v1/windows/monitor` | Start monitoring one named Windows interface with an explicit flow-capture choice, or stop the managed monitor. Unpairing its initiating dashboard session also stops it. |
| POST or DELETE `/api/v1/chrome/token` | Paired operator issues, replaces or revokes the extension's memory-only token. |
| POST `/api/v1/ingest/chrome` | A scoped bearer token reports a focused hostname (`active`), a request to display the last observation when the dashboard is viewed or Chrome loses focus (`dashboard`), a non-shareable page (`idle`), or the end of sharing (`stopped`). Only active updates accept optional `page` totals with nonnegative integer `transfer_bytes`, `measured` and `resources`. The operator reads them from `/state` under `browser.page`. They expire with the hostname after 90 seconds without a new observation. |
| POST `/api/v1/replay` | Isolated run ID and at most 64 typed counter, flow or person observations. |
| POST `/api/v1/replay/archived` | Score six held-out rows from the local prepared dataset. Verify the dataset digest against the model, pin the model for that run and tag results as replay. |
| POST or DELETE `/api/v1/vision/session` | Open or stop the paired browser camera lease. |
| POST `/api/v1/vision/frame` | Single bounded image inference. Attach the current session ID and image content type. |
| GET `/api/v1/schema` | Authenticated generated OpenAPI specification. |

For new flow predictions, `is_intrusion` preserves the model’s threshold decision. A `review_only` value of `single_packet` or `zero_duration` prevents independent and correlated automated alerts for that observation. The flag itself remains in event history. Older rows can omit the field.

The authenticated history uses Pydantic’s discriminated payloads. It carries an observation time, ingestion time, source and source-session identity, event ID, mode, replay run and model version where applicable. Counts and timestamps remain visible only to the paired operator.
