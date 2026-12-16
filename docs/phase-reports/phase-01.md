# Phase 01 report · Architecture and technical decisions

7 December 2026 · Design evidence verified · Awaiting approval

## Outcome

The [architecture](../architecture.md) defines the WSL2 topology, target tree, event contracts, feature/model interfaces, SQLite persistence and offline operation. The [threat model](../threat-model.md) names trust boundaries and release-blocking controls. The [ADRs](../adr/README.md) record architecture alternatives, dependency evidence and licensing choices. The [roadmap](../roadmap.md) and [acceptance matrix](../acceptance-matrix.md) define migration and verification gates. [AGENTS.md](../../AGENTS.md) records the WSL2-first working environment.

## Executed probes

| Check | Result |
| --- | --- |
| `wsl.exe --version` | **VERIFIED**, exit 0. WSL 3.0.5.0, kernel 6.18.58.1-1. |
| `wsl.exe --list --verbose` and `wsl.exe --status` | Restricted process returned `Wsl/E_ACCESSDENIED` and exit -1. Approved read-only retry returned exit 0. Ubuntu is the default WSL2 distro. `docker-desktop` is also registered as WSL2 and was stopped at enumeration. |
| `wsl.exe --distribution Ubuntu --cd / --exec /bin/sh -c …` | **VERIFIED**, exit 0. Ubuntu 26.04.1 LTS, x86-64, kernel 6.18.58.1-microsoft-standard-WSL2, glibc 2.43, NAT per `wslinfo --networking-mode`, Python 3.14.4. `uv` and `node` were absent from the probed path. Docker CLI 29.9.3 was present. |
| `nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader` on Windows and `/usr/lib/wsl/lib/nvidia-smi` with the same query on Ubuntu | **VERIFIED**. RTX 3050 Laptop GPU with 4,096 MiB and driver 566.14 in both. Guest `/dev/dxg` exists. Windows `nvidia-smi` lists CUDA capability 12.7. GPU enumeration proves visibility. A tensor or model smoke test requires the approved installed environment. |
| `python3 -I -B -S -m sqlite3 -v` inside Ubuntu | **VERIFIED** version observation. Ubuntu’s current Python reports SQLite 3.46.1. A verified fixed build/backport is required before choosing WAL on this runtime. |
| `docker compose version` inside Ubuntu | **VERIFIED**, exit 0. Compose v5.7.0 is visible in the guest. Engine access, image builds and container startup remain pending. |
| Windows `node --version`, `python -I -S -B --version` and `docker --version` | **VERIFIED** host observations. Node 24.22.2, Python 3.15.2 and Docker CLI 29.9.3. |
| Reference checks | **VERIFIED** desktop and guest constraints, 3.15 CPU/CUDA wheel availability for the proposed ML stack, target runtime/license candidates, and the relevant WSL/NVIDIA platform documentation. See [ADR 0002](../adr/0002-dependencies-and-licensing.md). |
| Read-only document and source verification with `python -I -B -S -` | **VERIFIED**, exit 0. Relative links resolved, the matrix covers all 12 requirements and the roadmap covers all 14 phases. The original HEAD and all 69 indexed files matched the Phase 00 baseline, with no staged or non-ignored untracked paths. |

The Ubuntu distro was started for diagnostics. No dependency installation, capture, browser permission request, driver change, network mode change, model loading, training or application implementation was performed.

## Gate

| Phase 01 criterion | Status |
| --- | --- |
| System context, secure defaults, component topology and typed interfaces documented | **VERIFIED** design delivered. |
| WSL2 placement, Windows sensor visibility boundary, CPU/GPU options and offline path documented | **VERIFIED** design delivered. Actual capture and application paths await their implementation gates. |
| Version candidates, no-mandatory-cost path and project/asset licensing decisions documented | **VERIFIED** evidence for candidate selection. Clean lock and owner license approval remain open. |
| Migration, target tree, requirements and preliminary metrics documented | **VERIFIED** design delivered. All performance targets are unmeasured. |
| Architecture approval and Phase 02 checkout | **PLANNED** review. Confirm the implementation checkout and approval to set up the Ubuntu environment. |

Phase 02 starts after approval. Its first validation tasks are a clean CPU lock, Python/SQLite runtime diagnostics, Windows-browser access through WSL2 localhost with LAN denial, and an application health check with sensors disabled. The source checkout and the archived artifacts remain preserved.
