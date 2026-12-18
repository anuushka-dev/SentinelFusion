# SentinelFusion

SentinelFusion is a local dashboard for reviewing network events and optional person counts. The service runs in Ubuntu on WSL2 and pairs with a Windows browser. Network alerts and camera observations remain separate. Live inputs require permission.

## Run in GitHub Codespaces

[Open SentinelFusion local checks in Codespaces](https://codespaces.new/anuushka-dev/SentinelFusion). Choose `V1` and select **Automatic demo** under **Dev container configuration**. Click **Create codespace**. Setup starts the project and checks that it responds. Open `.devcontainer/demo/startup.log` to see progress and look for `Ready`. Keep ports private.

For manual startup, use the default configuration and run this in **Terminal → New Terminal** from the repository root.

```sh
bash .devcontainer/run.sh
```

The codespace runs the Linux service with sensors and delivery off. It builds the dashboard and installs the CPU dependencies for the offline tests. In a second terminal, run the checks against loopback.

```sh
curl -fsS http://127.0.0.1:8010/api/v1/health
curl -fsS http://127.0.0.1:8010/api/v1/readiness
PYTHONPATH=src .venv/bin/python -m pytest -q
```

Keep port 8010 private. The service accepts local browser origins only. Use the [WSL installation](docs/installation.md) for pairing, archived models and authorized live inputs.

For manual runs, press **Ctrl+C** to stop the server. For either mode, save your changes and [stop the codespace](https://github.com/codespaces) to end compute usage. The automatic demo starts again when you resume the codespace.

## Start with replay

1. Follow the [installation guide](docs/installation.md) to set up the service and build the dashboard.
2. Run `bash scripts/run-local.sh serve` from the project root in Ubuntu. In another terminal there, run `bash scripts/run-local.sh pair` to pair the [local dashboard](http://localhost:8000/) in Windows Chrome.
3. With the archived data and model installed, choose **Offline replay → Run archived replay** to inspect recorded examples. Leave live inputs off for this walkthrough.

The [dashboard guide](docs/dashboard.md) covers the interface. For the scope of each observation and the limits of the evaluation, see [network coverage](docs/network-monitoring.md) and [model evaluation](docs/evaluation.md).

## Project documentation

- [Architecture](docs/architecture.md) · [Security](SECURITY.md) · [Deployment](docs/deployment.md)
- [Vision profiles and training](docs/gpu-training.md) · [Verification results](docs/phase-reports/phases-03-13.md)
- [Prototype audit](docs/prototype-audit.md) · [Roadmap](docs/roadmap.md) · [Third-party notices](docs/third-party-notices.md)
