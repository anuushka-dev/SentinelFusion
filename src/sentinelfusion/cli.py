import argparse
import asyncio
import json
import sys
import tomllib
from collections.abc import Sequence
from pathlib import Path

import uvicorn

from sentinelfusion.api.app import create_app
from sentinelfusion.core.config import ConfigurationError, Settings, load_settings
from sentinelfusion.core.diagnostics import collect_diagnostics
from sentinelfusion.core.logging_config import logging_config
from sentinelfusion.runtime import data_store


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog="sentinelfusion", description="Local passive SentinelFusion monitor"
    )
    commands = root.add_subparsers(dest="command", required=True)
    doctor = commands.add_parser("doctor", help="Report local runtime and configuration")
    doctor.add_argument("--json", action="store_true", help="Output JSON")
    commands.add_parser("serve", help="Serve the local dashboard and API")
    commands.add_parser(
        "windows-interfaces", help="List Windows adapters available to this WSL user"
    )
    live = commands.add_parser(
        "live", help="Serve the dashboard with installed models and optional host measurements"
    )
    live.add_argument(
        "--windows-interface", help="Measure this Windows adapter's receive and transmit rates"
    )
    live.add_argument(
        "--windows-flows",
        action="store_true",
        help="Observe local TCP/UDP headers on the selected Windows adapter using installed Dumpcap/Npcap",
    )
    commands.add_parser("pair", help="Issue a one-use local browser pairing code")
    commands.add_parser("sensor-token", help="Issue a scoped Windows sensor token")

    data = commands.add_parser("data", help="Prepare or verify the locally audited dataset")
    data_modes = data.add_subparsers(dest="operation", required=True)
    prepare = data_modes.add_parser("prepare")
    prepare.add_argument("--archive", type=Path, required=True)
    prepare.add_argument("--output", type=Path)
    prepare.add_argument("--limit", type=int, default=150_000)
    validate = data_modes.add_parser("validate")
    validate.add_argument("--output", type=Path)

    train = commands.add_parser("train", help="Train offline network or consented vision models")
    train_modes = train.add_subparsers(dest="operation", required=True)
    network = train_modes.add_parser("network")
    network.add_argument("--config", type=Path, default=Path("configs/training/network.toml"))
    vision = train_modes.add_parser("vision")
    vision.add_argument("--config", type=Path, default=Path("configs/training/vision.toml"))
    vision.add_argument("--dataset", type=Path, required=True)
    vision.add_argument("--resume", action="store_true", help="Resume a verified checkpoint")

    evaluate = commands.add_parser(
        "evaluate", help="Read a frozen model report or evaluate consented images"
    )
    evaluate.add_argument("--model-id", required=True)
    evaluate.add_argument("--dataset", type=Path)
    weights = commands.add_parser(
        "import-vision-weights", help="Verify and import local TorchVision weights"
    )
    weights.add_argument("source", type=Path)

    bench = commands.add_parser("benchmark", help="Run bounded local component benchmarks")
    bench.add_argument("--runs", type=int, default=30)
    bench.add_argument("--vision", action="store_true")
    bench.add_argument("--http", action="store_true")
    bench.add_argument("--output", type=Path)
    return root


def run_task(args: argparse.Namespace, settings: Settings) -> None:
    state = settings.state_dir
    if args.command == "windows-interfaces":
        from sentinelfusion.network.windows import adapter_info

        print(asyncio.run(adapter_info("list")))
        return
    if args.command in ("pair", "sensor-token"):
        store = data_store(settings)
        try:
            print(store.issue("pairing" if args.command == "pair" else "sensor"))
        finally:
            store.close()
        return
    if args.command == "data":
        from sentinelfusion.ml.dataset import prepare, validate_prepared

        path = args.output or state / "data"
        result = (
            prepare(args.archive, path, args.limit)
            if args.operation == "prepare"
            else validate_prepared(path)
        )
    elif args.command == "train":
        with args.config.open("rb") as stream:
            config = tomllib.load(stream)
        if args.operation == "network":
            from sentinelfusion.ml.training import train

            result = train(
                state / config["prepared_dir"],
                state / config["models_dir"],
                state / config["report"],
                config["include_torch"],
            )
        else:
            from sentinelfusion.ml.vision_training import train_vision

            method, device = config["method"], config["device"]
            if method not in ("fine-tune", "scratch") or device not in ("cpu", "cuda"):
                raise ValueError("Invalid vision training configuration")
            result = train_vision(
                args.dataset,
                state / "weights",
                method,
                device,
                config["epochs"],
                resume=args.resume,
            )
    elif args.command == "evaluate":
        if args.dataset:
            from sentinelfusion.ml.vision_training import evaluate

            result = evaluate(
                args.dataset, state / "weights", args.model_id, settings.vision_device
            )
        else:
            saved = json.loads(
                (state / "reports/network-evaluation.json").read_text(encoding="utf-8")
            )
            if args.model_id == "local-forest" and args.model_id not in saved["models"]:
                result = json.loads((state / "reports/local-forest-evaluation.json").read_text())
            else:
                result = saved["models"][args.model_id]
    elif args.command == "import-vision-weights":
        from sentinelfusion.vision import install_pretrained

        result = {"installed": str(install_pretrained(args.source, state / "weights"))}
    else:
        from sentinelfusion.benchmark import write_benchmark

        result = write_benchmark(
            settings,
            args.output or (state / "reports/benchmark.json"),
            args.runs,
            args.vision,
            args.http,
        )
    print(json.dumps(result, indent=2, allow_nan=False))


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        settings = load_settings()
    except ConfigurationError as exc:
        print(f"Invalid configuration\n{exc}", file=sys.stderr)
        return 2

    if args.command == "doctor":
        report = collect_diagnostics(settings)
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            for key, value in report.items():
                print(f"{key.replace('_', ' ').capitalize()}: {value}")
        return 0 if report["python_supported"] else 1

    if args.command == "live":
        try:
            settings = Settings.model_validate(
                {
                    **settings.model_dump(),
                    "network_model_id": settings.network_model_id or "xgboost",
                    "allow_experimental_network_model": True,
                    "vision_enabled": True,
                    "windows_interface": args.windows_interface or settings.windows_interface,
                    "windows_flows_enabled": args.windows_flows or settings.windows_flows_enabled,
                }
            )
        except ValueError as exc:
            print(f"Invalid live settings\n{exc}", file=sys.stderr)
            return 2
    if args.command not in ("serve", "live"):
        try:
            run_task(args, settings)
        except (ImportError, OSError, RuntimeError, ValueError, KeyError) as exc:
            print(f"Command failed: {exc}", file=sys.stderr)
            return 1
        return 0

    uvicorn.run(
        create_app(settings),
        host=settings.app_host,
        port=settings.app_port,
        log_config=logging_config(settings.log_level),
        access_log=False,
        proxy_headers=False,
        ws_max_size=16_384,
        limit_concurrency=64,
        timeout_keep_alive=5,
        timeout_graceful_shutdown=10,
    )
    return 0
