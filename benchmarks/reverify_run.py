from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from run_benchmark import BENCHMARK_DIR, DEFAULT_OUTPUT, REPO_ROOT, write_summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("run_id")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--tasks", nargs="*", default=[])
    args = parser.parse_args()
    run_root = args.output.resolve() / "runs" / args.run_id
    results = []
    for result_path in sorted(run_root.glob("*/result.json")):
        result = json.loads(result_path.read_text(encoding="utf-8"))
        if args.tasks and result["task_id"] not in args.tasks:
            results.append(result)
            continue
        env = os.environ.copy()
        env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
        completed = subprocess.run(
            [sys.executable, str(BENCHMARK_DIR / "verifiers.py"), result["task_id"], result["workspace"]],
            cwd=str(REPO_ROOT), env=env, text=True, encoding="utf-8",
            errors="replace", capture_output=True, timeout=90, check=False,
        )
        (result_path.parent / "verification.log").write_text(
            completed.stdout + completed.stderr, encoding="utf-8"
        )
        result["verification_passed"] = completed.returncode == 0
        result["success"] = bool(
            result["verification_passed"]
            and not result["timed_out"]
            and result["result_emitted"]
        )
        result.setdefault("audit_notes", []).append("reverified after verifier infrastructure fix")
        result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        results.append(result)
        print(result["task_id"], "PASS" if result["success"] else "FAIL")
    write_summary(results, args.output.resolve(), args.run_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
