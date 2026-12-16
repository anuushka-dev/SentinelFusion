# Local deployment and rollback

Ubuntu on WSL2 is the primary runtime. The Windows browser and optional Windows sensor reach the service through localhost. See [installation](installation.md).

## Docker profiles

The base Compose service builds a locked CPU image and dashboard, runs unprivileged with a read-only root filesystem, stores mutable data in its own volume, and publishes only `127.0.0.1:8000`. It can run without a camera or model.

~~~bash
docker compose up --build --wait
docker compose exec -T foundation sentinelfusion pair
docker compose down
~~~

| Profile | Compose files and scope |
| --- | --- |
| CPU network and dashboard | `compose.yaml`. The default profile leaves capture and vision disabled. |
| CPU vision | Add `-f compose.vision.yaml` after `-f compose.yaml`. Import the approved checkpoint into the container state volume first. |
| CUDA vision | Add `-f compose.gpu.yaml`. Requires working GPU passthrough, the approved checkpoint in the state volume and the compatible driver. |
| Isolated training | Add `-f compose.training.yaml --profile training` and run the `training` service. Set `SENTINELFUSION_INPUT_DIR` to an approved read-only input directory. The training container has no network. |

The container uses a separate private state volume. Transfer only verified model manifests and their digest-named artifact files or official pretrained weights. Create files as the container runtime user and keep them private. The trained archive and developer machine's SQLite history stay local. Container SQLite 3.46.1 uses rollback journaling. On Ubuntu with the managed Python build, SQLite 3.54.1 uses WAL.

On the target laptop the final CPU image passed isolated replay and the RTX 3050 was visible to Docker. The detector started with CUDA and processed a synthetic frame inside a network-isolated container using a read-only mount of the locked WSL wheels and the hash-checked checkpoint in temporary state. This exercise verifies GPU passthrough and detector compatibility. The separate CUDA image build was stopped during a slow repeat download of the CUDA dependencies. Its packaging gate remains open.

The packaged CPU training image `sha256:87222fdf2981862a6ab10d8eae5e2176318eff058ce97e93771c3bbe8b354210` completed one scratch epoch and held-out split evaluation on synthetic images with a read-only root, writable temporary filesystem, and `--network none`. The writable temporary filesystem provided by Compose is required by the locked TorchVision runtime. Standalone CPU vision image packaging and actual camera validation remain open.

## Migration and rollback

The audited sibling checkout remains the migration reference. The runtime uses four versioned flow features and freshly trained allowlisted artifacts. It reads no legacy joblib files. Preserve the current source revision, lockfile, known image digest and trusted artifacts before upgrading. Stop the service before a consistent state-volume backup and retain the old release with its matching state schema. On rollback, restore that known image and compatible backed-up state. A normal `docker compose down` preserves the named state volume.

## Release scope

The local candidate runs without mandatory paid services. Project licensing remains subject to ownership and distribution review. Datasets, raw telemetry, credentials, and model weights are excluded from these source/build artifacts. Hosted CI, any public release, and any remote deployment require separate authorization. [Verification report](phase-reports/phases-03-13.md) · [Security review](security.md)
