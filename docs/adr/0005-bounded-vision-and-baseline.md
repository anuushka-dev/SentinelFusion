# ADR 0005 · Bounded vision and local performance

Status · Accepted for the local candidate, 8 December 2026

The browser submits one frame at a time when an active camera session exists. The local service bounds image bytes and dimensions, limits detector output and transfers that output back to the CPU once per frame. The detector returns person boxes and counts. Using the CPU profile keeps camera setup independent of CUDA availability.

The local CPU and CUDA runs produced 10.84 and 9.81 frames per second respectively on blank 320 × 320 frames. CUDA p95 fell from 132.01 to 123.49 ms after the output transfer change, while CPU p95 increased. Repeat these runs on consented camera input and measure delivery and drops before changing deployment defaults. Keep the current native model path until another runtime demonstrates parity and a repeatable improvement. [Benchmark report](../benchmarks.md)
