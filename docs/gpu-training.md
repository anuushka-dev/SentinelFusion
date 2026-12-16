# Vision training and CPU/CUDA profiles

Use Ubuntu on WSL2 and the selected Python 3.15.2 environment. The workstation has an RTX 3050 Laptop GPU with 4 GiB VRAM. CPU and CUDA profiles are mutually exclusive. Use `uv sync --locked --group ml --extra vision-cpu` for CPU or `--extra vision-cuda` for the CUDA 12.6 wheel set, with the workspace environment exported as described in the [installation guide](installation.md). Keep heavy GPU training and live vision separate.

For a personal, licensed and consented evaluation corpus, create a local JSON annotation manifest with `consent_and_rights_confirmed: true`, `license`, and `images`. Each image entry has `image` (path relative to the manifest), `scene`, `split` and normalized `boxes` in xyxy order. Use distinct scenes in train, validation and test. The trainer enforces scene separation and exact image deduplication.

~~~bash
sentinelfusion train vision --dataset /path/to/consented-scenes.json
sentinelfusion evaluate --model-id ssdlite-experimental --dataset /path/to/consented-scenes.json
~~~

Use [the vision configuration](../configs/training/vision.toml) for device, method and epochs. Fine-tuning requires the verified TorchVision checkpoint. Scratch initializes the two-class architecture locally. Training uses one frame per step, bounded image dimensions, and hashed weights and optimizer state. Pass `--resume` with the same manifest and method, setting `epochs` to the desired total. Validation and held-out outputs include count MAE, exact count rate, person AP50 and mAP50–95. Both methods completed a one-epoch CPU run and resumed for a second epoch on synthetic shape fixtures. Real person-count quality remains unmeasured.

The [benchmark report](benchmarks.md) records executed measurements. To measure the CUDA variant, use the CUDA environment with `VISION_DEVICE=cuda` and pass `--vision` to `sentinelfusion benchmark`. Explicit CUDA selection reports unavailable if the driver or tensor runtime cannot run.
