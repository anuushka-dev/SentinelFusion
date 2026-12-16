# Phase 02 report · Engineering foundation

7 December 2026 · Foundation verified locally · Awaiting Phase 03 approval

## Scope and outcome

The implementation lives in the current `NIDS` workspace. The original prototype is the sibling source reference. The foundation includes a Python package and uv lock, Windows-to-WSL setup, typed settings, JSON logging, a diagnostic CLI, two versioned API routes, baseline tests, a pinned-action CI workflow, and a minimal local container definition. See the [installation guide](../installation.md).

The app loads no models during startup. It exposes health and readiness, rejects invalid configuration and unexpected Host headers, and disables network capture, webcam access and outbound behavior. SQLite is reported by the doctor without opening a database. Network/vision models and storage are owned by later phases.

## Verification

| Check | Result |
| --- | --- |
| Windows Python parsing, PowerShell parser and setup help | **VERIFIED**, exit 0. Ten Python files and `pyproject.toml` parsed. PowerShell setup parsed and exposed help. The Bash setup uses LF. |
| Git ignore rules and prototype integrity | **VERIFIED**, exit 0. A temporary Git repo confirmed `.env`, secrets, databases, captures and model artifacts are ignored and `.env.example` stays visible. The sibling prototype is still at `cd2a25e` and all 69 files match the Phase 00 index. |
| Ubuntu tools | **VERIFIED** uv 0.13.13 archive checksum and release version. The first lock attempt timed out waiting for the managed Python install lock. Ubuntu’s existing Python 3.14.4 resolved and installed the fallback environment. The managed 3.15.2 interpreter downloaded successfully after 12 minutes 24 seconds. |
| Clean runtime-only WSL smoke on 3.14.4 | **VERIFIED**, exit 0. `uv sync --locked --no-dev` installed 17 packages in a fresh temporary environment. HTTP health and readiness passed from Ubuntu. Windows IPv4 localhost returned HTTP 200 on port 8000. The listener was `127.0.0.1:8000` and the guest’s non-loopback IPv4 address was unreachable on that port. Unexpected Host received HTTP 400, and startup emitted five JSON records. The test stopped the process and removed its temporary environment. |
| Final development lock and WSL quality gates | **VERIFIED**, exit 0. The lock contains 33 entries and installed 31 packages per Linux environment. `uv sync --locked --offline --check`, imports, CLI help, Ruff lint and format checks, mypy strict checks and pytest passed on Ubuntu’s system Python 3.14.4 and on a fresh managed Python 3.15.2 environment. Both pytest runs passed 14 tests. The active WSL project environment uses 3.15.2. |
| PowerShell setup, repeat setup and native managed smoke | **VERIFIED**, exit 0. `scripts/setup.ps1` and `scripts/setup.ps1 -Check` found the existing lock and packages and made no environment changes. The API running on managed WSL Python 3.15.2 responded to readiness from Windows localhost, and `ss -4` reported the loopback listener on port 8000. The temporary server was stopped. |
| SQLite diagnostics | **VERIFIED** runtime versions. Managed WSL Python reports SQLite 3.54.1, which passes the WAL version check. Ubuntu’s system Python and the container report SQLite 3.46.1. The project has no persistence in Phase 02. Verify a fixed build before enabling WAL in those two profiles. |
| Final Docker Compose smoke | **VERIFIED**, exit 0. Docker Desktop server 29.9.3 built the image from the locked base packages and digest-pinned official images. `docker compose config --quiet` and `docker compose up --build --wait` passed. The service reached healthy on Windows `127.0.0.1:8000`, running as UID/GID 65532 with a read-only filesystem. The test removed its container and network. |

The first format check flagged the exception syntax, and the initial pytest run reported Starlette’s HTTP client deprecation. The final checks passed after formatting and switching the test-only client to the maintained `httpx2` package. The first PowerShell wrapper run found multiple `wsl.exe` installations. Selecting the first executable in command resolution order fixed the invocation. [HTTPX2 package metadata](https://pypi.org/project/httpx2/2.18.0/)

## Gate

The foundation and its local acceptance checks are **VERIFIED**. The final `uv.lock` SHA-256 is `7ef4dffd0c3873b68de495c0b1c27c046d874fbaed532b86c24891d937301f5f`.

Docker Desktop remained running after the smoke test because other containers were active.

Keep capture, vision, telemetry export and outbound notifications disabled in the foundation. The architecture’s GPU tensor/inference tests, live device scope tests, authenticated stream, database writes and offline behavior belong to later phases. GitHub-hosted execution awaits a repository push authorized separately.

Phase 03 requires approval before dataset preparation, acquisition or training. Its opening work is to identify the source/version of the private archive’s dataset, validate terms and grouping information, and define only features that the intended live sensor can produce.
