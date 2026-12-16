# Architecture decision records

The [Phase 01 report](../phase-reports/phase-01.md) records the architecture checks. The [implementation report](../phase-reports/phases-03-13.md) records current evidence and open decisions.

| Record | Decision |
| --- | --- |
| [ADR 0001](0001-wsl2-runtime-and-sensors.md) | Ubuntu WSL2 for development and runtime, with native Windows boundaries. |
| [ADR 0002](0002-dependencies-and-licensing.md) | Linux wheels and locked CPU/CUDA profiles, with MIT proposed for owned project code. |
| [ADR 0003](0003-events-storage-and-offline.md) | Versioned events, a single SQLite writer and local-first recovery. |
| [ADR 0004](0004-ml-feature-contract-and-artifacts.md) | One versioned feature contract and vetted artifacts backed by leakage-safe evaluations. |
| [ADR 0005](0005-bounded-vision-and-baseline.md) | Bounded person inference and CPU/CUDA measurements on the target laptop. |
