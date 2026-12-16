# ADR 0003 · Versioned events, SQLite and offline recovery

**Status** Proposed

The audited prototype shares JSONL files across writers and uses event shapes that differ between inference, alerts and demos. Its frontend polling can display stale information. It also gates capture on public internet access.

Use typed event envelopes and store committed observations, independent alerts, correlation decisions and optional outbox records with a single SQLite writer. Use the WSL Linux filesystem, migration versions, transaction-scoped uniqueness, WAL on a verified fixed SQLite version, bounded retention, and short transactions. Keep JSONL for deliberate diagnostic export and offline fixtures when appropriately sanitized. A PostgreSQL service or durable message broker would add operational dependency for a single laptop. Revisit that decision if measured concurrency or recovery needs exceed SQLite.

Use REST for health, commands and bounded history, and WebSocket for real-time state and committed events. Preserving REST keeps simple operator diagnostics possible. A polling-only setup would repeatedly read history at idle or under backlog. Server-sent events are an alternative for a read-only stream, but WebSockets fit the blueprint’s stream contract. Use authenticated same-origin browser sessions, explicit replay scopes, committed DB sequence for resumable delivery, and bounded per-client queues.

Measure internet, local connection and sensor state independently. The runtime ships with required local assets after explicit setup. Failed reads or delivery must signal degraded state with reason codes. Recover from local service restart and resume history within retention. Keep optional remote notifications off and never gate local alerts on the remote channel. Phase 08 verifies transaction and reconnect behavior. Phase 10 verifies actual disconnection and recovery.
