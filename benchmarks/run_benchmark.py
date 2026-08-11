from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


BENCHMARK_DIR = Path(__file__).resolve().parent
REPO_ROOT = BENCHMARK_DIR.parent
DEFAULT_OUTPUT = REPO_ROOT.parent / "devagent-benchmark-results"


def run_process(
    command: list[str],
    *,
    cwd: Path,
    timeout: int,
    env: dict[str, str] | None = None,
) -> tuple[int, str, str, bool]:
    process = subprocess.Popen(
        command,
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    timed_out = False
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        else:
            process.kill()
        stdout, stderr = process.communicate()
    return process.returncode or 0, stdout, stderr, timed_out


def git(cwd: Path, *args: str) -> tuple[int, str]:
    completed = subprocess.run(
        ["git", *args], cwd=str(cwd), text=True, encoding="utf-8",
        errors="replace", capture_output=True, check=False,
    )
    return completed.returncode, completed.stdout + completed.stderr


def initialize_workspace(task_id: str, workspace: Path) -> None:
    template = BENCHMARK_DIR / "fixtures" / task_id
    if not template.is_dir():
        raise FileNotFoundError(f"Missing fixture: {template}")
    if workspace.exists():
        shutil.rmtree(workspace)
    shutil.copytree(template, workspace)
    git(workspace, "init", "-q")
    git(workspace, "config", "user.name", "DevAgent Benchmark")
    git(workspace, "config", "user.email", "benchmark@local.invalid")
    git(workspace, "add", ".")
    code, output = git(workspace, "commit", "-q", "-m", "benchmark baseline")
    if code:
        raise RuntimeError(f"Failed to create baseline commit: {output}")


def parse_events(stdout: str) -> tuple[list[dict[str, Any]], list[str]]:
    events: list[dict[str, Any]] = []
    invalid: list[str] = []
    for line in stdout.splitlines():
        if not line.strip():
            continue
        try:
            value = json.loads(line)
            if isinstance(value, dict):
                events.append(value)
            else:
                invalid.append(line)
        except json.JSONDecodeError:
            invalid.append(line)
    return events, invalid


def team_prompt(task: dict[str, Any], run_tag: str) -> str:
    return f"""Use the multi-agent workflow for this task. Create a team named bench-{task['id']}-{run_tag}.
Create three shared tasks and spawn exactly three teammates: analyzer (read-only contract analysis), implementer (production code only), and tester (tests only). Each teammate must use its assigned Git Worktree, communicate through SendMessage, and report its branch and commit. After they finish, inspect TeamStatus, integrate the implementation and tests into the current branch, run the full test suite, and report the final evidence. Do not delete the team before evidence is recorded.

Important non-interactive scheduling rule: after creating the team, tasks, and teammates, do not poll TeamStatus, Git branches, files, or mailboxes. End the current response immediately with a short message that the team was started. The harness will wait without model calls and will resume you when teammate notifications arrive. Only then inspect final status, integrate commits, and verify.

Task to solve:
{task['prompt']}"""


def summarize_events(events: list[dict[str, Any]]) -> dict[str, Any]:
    tool_results = [e for e in events if e.get("type") == "tool_result"]
    result_events = [e for e in events if e.get("type") == "result"]
    usage_events = [e for e in events if e.get("type") == "usage"]
    usage = {"input_tokens": 0, "output_tokens": 0}
    if result_events:
        usage.update(result_events[-1].get("usage") or {})
    elif usage_events:
        usage.update({
            "input_tokens": usage_events[-1].get("input_tokens", 0),
            "output_tokens": usage_events[-1].get("output_tokens", 0),
        })
    return {
        "result_emitted": bool(result_events),
        "turns": result_events[-1].get("num_turns", 0) if result_events else 0,
        "input_tokens": int(usage.get("input_tokens") or 0),
        "output_tokens": int(usage.get("output_tokens") or 0),
        "usage_available": bool(
            int(usage.get("input_tokens") or 0)
            or int(usage.get("output_tokens") or 0)
        ),
        "tool_calls": len(tool_results),
        "tool_errors": sum(bool(e.get("is_error")) for e in tool_results),
        "tool_success_rate": (
            round((len(tool_results) - sum(bool(e.get("is_error")) for e in tool_results)) / len(tool_results), 4)
            if tool_results else 0.0
        ),
        "agent_errors": [e.get("message", "") for e in events if e.get("type") == "error"],
    }


def run_task(task: dict[str, Any], mode: str, output_root: Path, run_id: str) -> dict[str, Any]:
    task_key = task["id"] if mode == "single" else f"{task['id']}--team"
    workspace = output_root / "workspaces" / run_id / task_key
    run_dir = output_root / "runs" / run_id / task_key
    run_dir.mkdir(parents=True, exist_ok=True)
    initialize_workspace(task["id"], workspace)

    unique_tag = hashlib.sha1(f"{run_id}:{task['id']}".encode()).hexdigest()[:8]
    prompt = task["prompt"] if mode == "single" else team_prompt(task, unique_tag)
    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    command = [
        sys.executable, "-m", "devagent", "--mode", "bypassPermissions",
        "-p", prompt, "--output-format", "stream-json",
        "--max-turns", str(14 if task["level"] == "L1" else 20),
    ]
    started = time.monotonic()
    return_code, stdout, stderr, timed_out = run_process(
        command,
        cwd=workspace,
        timeout=int(task["timeout_seconds"] if mode == "single" else 900),
        env=env,
    )
    duration = time.monotonic() - started
    (run_dir / "stdout.log").write_text(stdout, encoding="utf-8")
    (run_dir / "stderr.log").write_text(stderr, encoding="utf-8")
    events, invalid_lines = parse_events(stdout)
    with (run_dir / "events.jsonl").open("w", encoding="utf-8") as handle:
        for event in events:
            handle.write(json.dumps(event, ensure_ascii=False) + "\n")

    verify_command = [sys.executable, str(BENCHMARK_DIR / "verifiers.py"), task["id"], str(workspace)]
    verify_code, verify_out, verify_err, verify_timeout = run_process(
        verify_command, cwd=REPO_ROOT, timeout=90, env=env,
    )
    (run_dir / "verification.log").write_text(verify_out + verify_err, encoding="utf-8")
    _, patch = git(workspace, "diff", "--binary", "HEAD")
    _, status = git(workspace, "status", "--short")
    (run_dir / "patch.diff").write_text(patch, encoding="utf-8")
    (run_dir / "git-status.txt").write_text(status, encoding="utf-8")

    event_summary = summarize_events(events)
    result = {
        "task_id": task["id"],
        "category": task["category"],
        "level": task["level"],
        "mode": mode,
        "success": bool(verify_code == 0 and not timed_out and event_summary["result_emitted"]),
        "verification_passed": verify_code == 0,
        "agent_return_code": return_code,
        "timed_out": timed_out,
        "verification_timed_out": verify_timeout,
        "duration_seconds": round(duration, 3),
        "invalid_output_lines": len(invalid_lines),
        "workspace": str(workspace),
        "run_dir": str(run_dir),
        **event_summary,
    }
    (run_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def write_summary(results: list[dict[str, Any]], output_root: Path, run_id: str) -> None:
    reports = output_root / "reports" / run_id
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    passed = sum(r["success"] for r in results)
    total_tools = sum(r["tool_calls"] for r in results)
    tool_errors = sum(r["tool_errors"] for r in results)
    lines = [
        f"# DevAgent Benchmark Report — {run_id}", "",
        f"- Runs: {len(results)}", f"- Passed: {passed}",
        f"- Task success rate: {passed / len(results):.1%}" if results else "- Task success rate: n/a",
        f"- Tool success rate: {(total_tools - tool_errors) / total_tools:.1%}" if total_tools else "- Tool success rate: n/a",
        (
            f"- Total input/output tokens: {sum(r['input_tokens'] for r in results)}/"
            f"{sum(r['output_tokens'] for r in results)}"
            if all(r["usage_available"] for r in results)
            else "- Token usage: unavailable from provider; turns and tool calls are enforced as the budget"
        ), "",
        "| Task | Mode | Result | Seconds | Turns | Tools | Tool errors | Tokens (in/out) |", "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for r in results:
        lines.append(
            f"| {r['task_id']} | {r['mode']} | {'PASS' if r['success'] else 'FAIL'} | "
            f"{r['duration_seconds']} | {r['turns']} | {r['tool_calls']} | {r['tool_errors']} | "
            + (f"{r['input_tokens']}/{r['output_tokens']} |" if r["usage_available"] else "n/a |")
        )
    (reports / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tasks", nargs="*", default=[])
    parser.add_argument("--mode", choices=["single", "team"], default="single")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--run-id", default="")
    args = parser.parse_args()

    manifest = json.loads((BENCHMARK_DIR / "manifest.json").read_text(encoding="utf-8"))
    selected = [t for t in manifest if not args.tasks or t["id"] in set(args.tasks)]
    missing = set(args.tasks) - {t["id"] for t in selected}
    if missing:
        raise SystemExit(f"Unknown tasks: {', '.join(sorted(missing))}")
    if args.mode == "team":
        selected = [t for t in selected if t["parallelizable"]]
    run_id = args.run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    args.output.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []
    for index, task in enumerate(selected, 1):
        print(f"[{index}/{len(selected)}] {task['id']} ({args.mode})", flush=True)
        result = run_task(task, args.mode, args.output.resolve(), run_id)
        results.append(result)
        usage_text = (
            str(result["input_tokens"] + result["output_tokens"])
            if result["usage_available"] else "n/a"
        )
        print(
            f"  -> {'PASS' if result['success'] else 'FAIL'} "
            f"{result['duration_seconds']}s tokens={usage_text}",
            flush=True,
        )
        write_summary(results, args.output.resolve(), run_id)
    print(f"Report: {args.output.resolve() / 'reports' / run_id / 'REPORT.md'}")
    return 0 if all(r["success"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
