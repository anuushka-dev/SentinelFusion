# SentinelFusion

SentinelFusion is a local dashboard for reviewing network events and optional person counts. The service runs in Ubuntu on WSL2 and pairs with a Windows browser. Network alerts and camera observations remain separate. Live inputs require permission.

## Start with replay

1. Follow the [installation guide](docs/installation.md) to set up the service and build the dashboard.
2. Run `bash scripts/run-local.sh serve` from the project root in Ubuntu. In another terminal there, run `bash scripts/run-local.sh pair` to pair the [local dashboard](http://localhost:8000/) in Windows Chrome.
3. With the archived data and model installed, choose **Offline replay → Run archived replay** to inspect recorded examples. Leave live inputs off for this walkthrough.

The [dashboard guide](docs/dashboard.md) covers the interface. For the scope of each observation and the limits of the evaluation, see [network coverage](docs/network-monitoring.md) and [model evaluation](docs/evaluation.md).

## Project documentation

- [Architecture](docs/architecture.md) · [Security](SECURITY.md) · [Deployment](docs/deployment.md)
- [Vision profiles and training](docs/gpu-training.md) · [Verification results](docs/phase-reports/phases-03-13.md)
- [Prototype audit](docs/prototype-audit.md) · [Roadmap](docs/roadmap.md) · [Third-party notices](docs/third-party-notices.md)
