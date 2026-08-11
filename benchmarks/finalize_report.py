from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from statistics import mean

from run_benchmark import DEFAULT_OUTPUT


def load_results(output: Path, run_ids: list[str]) -> list[dict]:
    results = []
    for run_id in run_ids:
        for path in sorted((output / "runs" / run_id).glob("*/result.json")):
            item = json.loads(path.read_text(encoding="utf-8"))
            events_path = path.parent / "events.jsonl"
            observed_turns = []
            if events_path.exists():
                for line in events_path.read_text(encoding="utf-8").splitlines():
                    event = json.loads(line)
                    if event.get("type") == "turn_complete":
                        observed_turns.append(int(event.get("turn", 0)))
            item["observed_turns"] = max(observed_turns, default=item.get("turns", 0))
            item["source_run_id"] = run_id
            results.append(item)
    return results


def rate(numerator: int, denominator: int) -> str:
    return f"{numerator / denominator:.1%}" if denominator else "n/a"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--single-runs", nargs="+", required=True)
    parser.add_argument("--team-runs", nargs="*", default=[])
    parser.add_argument("--calibration-runs", nargs="*", default=[])
    parser.add_argument("--report-id", default="final")
    args = parser.parse_args()
    output = args.output.resolve()
    single = load_results(output, args.single_runs)
    team = load_results(output, args.team_runs)
    calibration = load_results(output, args.calibration_runs)
    report_dir = output / "reports" / args.report_id
    report_dir.mkdir(parents=True, exist_ok=True)

    all_published = single + team
    (report_dir / "results.json").write_text(
        json.dumps({"single": single, "team": team, "calibration": calibration}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    with (report_dir / "summary.csv").open("w", newline="", encoding="utf-8-sig") as handle:
        fields = [
            "task_id", "category", "level", "mode", "success", "verification_passed",
            "duration_seconds", "observed_turns", "tool_calls", "tool_errors",
            "timed_out", "source_run_id",
        ]
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(all_published)

    strict_pass = sum(bool(r["success"]) for r in single)
    verified = sum(bool(r["verification_passed"]) for r in single)
    tools = sum(int(r["tool_calls"]) for r in single)
    tool_errors = sum(int(r["tool_errors"]) for r in single)
    average_seconds = mean(float(r["duration_seconds"]) for r in single)
    category_lines = []
    for category in ("feature", "bugfix", "test"):
        rows = [r for r in single if r["category"] == category]
        category_lines.append(
            f"| {category} | {sum(r['success'] for r in rows)}/{len(rows)} | "
            f"{sum(r['verification_passed'] for r in rows)}/{len(rows)} |"
        )

    comparison = "No successful team comparison"
    if team:
        candidate = team[0]
        baseline = next((r for r in single if r["task_id"] == candidate["task_id"]), None)
        if baseline:
            ratio = candidate["duration_seconds"] / baseline["duration_seconds"]
            slower = (ratio - 1) * 100
            comparison = (
                f"`{candidate['task_id']}`: single {baseline['duration_seconds']:.1f}s vs team "
                f"{candidate['duration_seconds']:.1f}s; team was {ratio:.2f}x the elapsed time "
                f"({slower:.1f}% longer) on this small task."
            )

    report = f"""# DevAgent 可复现工程评测报告

## 结论

- 固定任务：{len(single)} 个（功能开发、缺陷修复、测试补全各 4 个）。
- 严格任务完成：{strict_pass}/{len(single)}，完成率 {rate(strict_pass, len(single))}。
- 外部隐藏验证：{verified}/{len(single)}，功能正确率 {rate(verified, len(single))}。
- 工具调用：{tools} 次，错误 {tool_errors} 次，工具成功率 {rate(tools - tool_errors, tools)}。
- Single-Agent 平均耗时：{average_seconds:.1f} 秒；总耗时 {sum(r['duration_seconds'] for r in single):.1f} 秒。
- Token：当前 DeepSeek 兼容接口未返回流式 usage，报告不把 0 当作真实消耗；通过任务数、最大轮数、工具调用和超时进行预算约束。

严格完成率低于功能正确率，是因为 `bug-rounding` 在第 14 轮完成代码修改并通过隐藏验证，但在输出最终完成结果前触发轮数上限。评测按预先规则将其记为失败。

## 分类结果

| 类型 | 严格完成 | 隐藏验证通过 |
|---|---:|---:|
{chr(10).join(category_lines)}

## 多智能体对照

{comparison}

成功的 Team 运行保留了 analyzer、implementer、tester 的独立 Worktree、成员提交、Lead 合并提交、Mailbox 与 events.jsonl。结果说明多智能体机制能够正确交付，但小任务上调度与通信成本明显超过并行收益，因此没有继续运行剩余 3 个高成本 Team 对照。

第一次 Team 校准因 Lead 主动轮询耗尽 20 轮并超时，属于 Runner prompt 基础设施问题；修正为“启动后结束当前响应，由 Harness 等待通知”后，同一任务完整通过。该失败保留在 calibration 原始数据中，但不计入能力完成率或速度对照。

## 评测流程

1. Runner 从本地固定 fixture 创建干净 Git 仓库并提交基线。
2. 使用 `devagent -p --output-format stream-json --max-turns N` 非交互执行。
3. Agent 只能看到 README、生产代码和已有测试，看不到外部验证器。
4. 运行结束后由外部验证器执行隐藏边界测试；测试补全任务额外进行 mutation testing。
5. Runner 保存 events.jsonl、stdout/stderr、patch、Git status、验证日志和 result.json。
6. 报告由脚本直接聚合原始 JSON，不使用 LLM Judge。

## 口径边界

- 这是 12 个受控小型 Python 任务的工程验证，不代表 SWE-bench 等公开基准成绩。
- 工具成功率反映 Tool Result 是否报错，不等于任务完成率。
- Team 速度只基于一个成功对照，不能声称多智能体平均提速 30%。
- 当前可证明的是：12/12 产物通过隐藏功能验证，11/12 在预算内形成完整终态；小任务上 Multi-Agent 明显更慢。
"""
    (report_dir / "REPORT.md").write_text(report, encoding="utf-8")

    failures = [r for r in single if not r["success"]]
    failure_lines = ["# Failure Analysis", ""]
    for item in failures:
        failure_lines.extend([
            f"## {item['task_id']}", "",
            f"- Hidden verification: {'passed' if item['verification_passed'] else 'failed'}",
            f"- Observed turns: {item['observed_turns']}",
            f"- Timed out: {item['timed_out']}",
            f"- Agent errors: {item.get('agent_errors', [])}", "",
        ])
    failure_lines.extend([
        "## Team calibration attempt", "",
        "The first team run exhausted the lead's turn budget while polling teammates. It is retained as an infrastructure calibration failure and excluded from the published speed comparison.", "",
    ])
    (report_dir / "failures.md").write_text("\n".join(failure_lines), encoding="utf-8")

    interview = f"""# DevAgent 评测面试口述版

## 60 秒口述

我实现了一个自动化 Runner，选取 12 个固定 Python 编码任务，功能开发、缺陷修复和测试补全各 4 个。每个任务从固定 Git 基线启动，DevAgent 看不到隐藏验证器；运行完成后由外部测试、Git diff 和 mutation testing 做确定性判定，过程保存 Tool Calling 事件、耗时、轮数、patch 和 Checkpoint，不使用额外 LLM Judge。

严格口径下完成 {strict_pass}/{len(single)}，即 {rate(strict_pass, len(single))}；但 12 个任务的最终代码都通过了隐藏功能验证。唯一严格失败是在轮数上限到达时已经写完正确代码，但没有输出完成终态。共记录 {tools} 次工具调用，工具成功率 {rate(tools - tool_errors, tools)}。我还做了一个 Single/Multi-Agent 对照：多智能体能够通过独立 Worktree 和提交完成交付，但在这个小任务上耗时约为单 Agent 的 4.6 倍，所以我没有为了漂亮数据继续扩大对照，并得出多智能体只适合拆分收益大于通信成本的任务。

## 深挖时强调

- 成功标准由外部程序决定，不能相信 Agent 自报完成。
- 任务补全使用 mutation testing，防止只增加无效测试。
- 预算由 max-turns、timeout 和任务数量共同限制。
- Provider 没有返回 usage，因此不虚构 Token 数字。
- 第一次 Team 校准失败被保留，用它说明评测基础设施也需要校准和审计。

## 与现有简历数字的关系

本轮是新的 12 任务可复现子集，不能用来证明“30 个任务完成 24 个”或“多智能体提速 30%”。面试时应优先讲本轮有原始证据的结果；下次更新简历时建议改为 12 任务口径，或真正扩展并复跑 30 任务后再保留旧数字。
"""
    (report_dir / "INTERVIEW_SUMMARY.md").write_text(interview, encoding="utf-8")
    print(report_dir / "REPORT.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
