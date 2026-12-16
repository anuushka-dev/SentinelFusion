# Laptop benchmark report

8 December 2026 · Ubuntu on WSL2, CPython 3.15.2, PyTorch 2.14.1, TorchVision 0.29.1, XGBoost CPU 3.4.1 and NVIDIA RTX 3050 Laptop GPU with 4,096 MiB. CUDA used the cu126 wheel profile with Windows driver 566.14.

The [workload manifest](../benchmarks/workload.json) describes the fixtures. Each row uses sequential calls with 40 measured iterations. The vision fixture uses a synthetic blank 320 × 320 RGB image and three warmups. Network timing measures a fixed four-feature vector after one warmup. Fusion timing ends at the in-process policy decision. The health measurement makes loopback HTTP requests.

| Component | Baseline p95 | Current p95 | Baseline rate | Current rate |
| --- | ---: | ---: | ---: | ---: |
| CPU SSDLite | 97.61 ms | 110.59 ms | 11.72 FPS | 10.84 FPS |
| CUDA SSDLite | 132.01 ms | 123.49 ms | 9.70 FPS | 9.81 FPS |
| Network scoring, CPU profile | 0.465 ms | 0.500 ms | — | — |
| Fusion decision, CPU profile | 0.017 ms | 0.026 ms | — | — |
| WSL HTTP health | 2.663 ms | — | — | — |

CUDA reserved 84 MiB and allocated 48.55 MiB at peak in both runs, measured by PyTorch. Process RSS after the candidate benchmark was 515.54 MiB in the CPU profile and 1,262.67 MiB in the CUDA profile. The allocator number covers PyTorch allocations and excludes other driver or process costs.

Person inference now makes one device-to-CPU transfer for the bounded detector output. The CUDA p95 decreased in this run. CPU timing worsened, and the CUDA throughput difference was small. These samples do not establish a repeatable speedup. The provisional 15 FPS target was missed. Keep CPU available and use the measured rates to choose an appropriate frame submission interval. Browser decode, upload, queue wait, flow observation windows and persistence are outside these component timings. [Optimization decision](adr/0005-bounded-vision-and-baseline.md)

The [replay pipeline workload](../benchmarks/replay_pipeline.py) drained 768 synthetic flow/count inputs at 1,267 inputs/s and persisted 768 alerts. Each 64-input batch took 44.89–56.53 ms from enqueue to drain. A separate immediate burst of 96 inputs into the 64-event queue accepted 64 and reported 32 drops. This uses a temporary local fixture classifier and SQLite state. Observed live flow throughput, camera latency, GPU OOM recovery and capture-to-alert latency remain open. [Raw pipeline measurements](../benchmarks/results/replay-pipeline.json)

Baseline profiles contain aggregate measurements. The candidate JSON files add all 40 samples per measured metric. [CPU baseline](../benchmarks/results/benchmark.json) · [CUDA baseline](../benchmarks/results/gpu-benchmark.json) · [CPU candidate](../benchmarks/results/cpu-after.json) · [CUDA candidate](../benchmarks/results/gpu-after.json)

For another CPU run in Ubuntu with the model and checkpoint already installed:

~~~bash
NETWORK_MODEL_ID=xgboost VISION_DEVICE=cpu bash scripts/run-local.sh benchmark --runs 40 --vision
~~~

For CUDA use the CUDA environment and set `VISION_DEVICE=cuda`. Add `--http` only while the configured local service is running. See the [GPU training and inference guide](gpu-training.md).

Run the pipeline with `"$(bash scripts/setup-wsl.sh --print-env)/bin/python" benchmarks/replay_pipeline.py` from the workspace.
