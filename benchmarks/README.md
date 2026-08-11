# DevAgent Benchmark

This directory contains the reproducible benchmark definition and runner. Runtime
workspaces and reports are written outside the repository by default to
`E:\Desktop\agent\devagent-benchmark-results`.

Quick smoke run:

```powershell
.\.venv\Scripts\python.exe benchmarks\run_benchmark.py --tasks feature-tax bug-pagination
```

The agent never receives `verifiers.py`; verification runs from the benchmark
controller after DevAgent exits.
