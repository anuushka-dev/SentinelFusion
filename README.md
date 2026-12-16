# SentinelFusion

SentinelFusion is a local, passive network and person-monitoring application. It runs in Ubuntu on WSL2 and serves a paired dashboard to the Windows browser. Start with replay, or opt in to approved sensors and a permission-based camera session.

For the prepared laptop checkout, run `bash scripts/run-local.sh live` from `~/projects/NIDS` in Ubuntu. Run `bash scripts/run-local.sh pair` in a second Ubuntu terminal in the same directory, then enter the code in the [local dashboard](http://localhost:8000/). Choose a Windows adapter for live rates. Connect the Chrome extension to display the focused website. The [setup guide](docs/installation.md) covers both controls.

- [Install and run](docs/installation.md) · [Dashboard](docs/dashboard.md) · [Deployment](docs/deployment.md)
- [Network monitoring](docs/network-monitoring.md) · [Vision profiles and training](docs/gpu-training.md) · [Model evaluation](docs/evaluation.md)
- [Architecture](docs/architecture.md) · [Security](SECURITY.md) · [Verification results](docs/phase-reports/phases-03-13.md)

The [prototype audit](docs/prototype-audit.md) and [roadmap](docs/roadmap.md) document the migration from the original project. See the [third-party notices](docs/third-party-notices.md) for distribution scope.
