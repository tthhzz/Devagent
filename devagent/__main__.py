# 来源：公众号@小林coding
# 后端八股网站：xiaolincoding.com
# Agent网站：xiaolinnote.com
# 简历模版：jianli.xiaolinnote.com

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
import time
from pathlib import Path

from devagent.config import ConfigError, load_config
from devagent.hooks import HookConfigError, HookEngine, load_hooks
from devagent.permissions import PermissionMode


def main() -> None:
    # 先确保 .devagent/ 目录存在，否则下面写 debug.log 会因目录不存在而崩溃
    Path(".devagent").mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(message)s",
        filename=".devagent/debug.log",
        filemode="w",
    )

    parser = argparse.ArgumentParser(prog="devagent", description="DevAgent AI coding assistant")
    parser.add_argument(
        "--mode",
        choices=[m.value for m in PermissionMode],
        default=None,
        help="Permission mode (overrides config.yaml)",
    )
    parser.add_argument(
        "-p",
        metavar="PROMPT",
        default=None,
        help="Run non-interactively: execute the prompt and print the result to stdout",
    )
    parser.add_argument(
        "--output-format",
        choices=["text", "stream-json"],
        default="text",
        help="Output format for -p mode: 'text' (default) prints final text, 'stream-json' emits NDJSON events",
    )
    parser.add_argument(
        "--max-turns",
        type=int,
        default=0,
        help="Maximum agent loop iterations in non-interactive -p mode (0 means unlimited)",
    )
    parser.add_argument(
        "--remote",
        action="store_true",
        default=False,
        help="Start in remote mode: WebSocket server on 0.0.0.0:18888 with browser UI",
    )
    args = parser.parse_args()

    try:
        config = load_config()
    except ConfigError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    mode_str = args.mode if args.mode else config.permission_mode
    permission_mode = PermissionMode(mode_str)

    try:
        hooks = load_hooks(config.raw_hooks)
    except HookConfigError as e:
        print(f"Hook config error: {e}", file=sys.stderr)
        sys.exit(1)

    hook_engine = HookEngine(hooks) if hooks else None

    if args.p is not None:
        output_format = getattr(args, "output_format", "text")
        if args.max_turns < 0:
            parser.error("--max-turns must be >= 0")
        asyncio.run(_run_prompt(
            config, permission_mode, hook_engine, args.p, output_format, args.max_turns
        ))
        return

    # Remote 模式：启动 WebSocket 服务器，浏览器访问 http://localhost:18888
    if args.remote:
        from devagent.remote import RemoteServer

        server = RemoteServer(
            providers=config.providers,
            mcp_servers=config.mcp_servers,
            hook_engine=hook_engine,
        )
        asyncio.run(server.run())
        return

    from devagent.app import DevAgentApp

    driver_class = None
    if os.name == "nt":
        from devagent.terminal_driver import ReducedMouseWindowsDriver

        driver_class = ReducedMouseWindowsDriver

    app = DevAgentApp(
        providers=config.providers,
        permission_mode=permission_mode,
        mcp_servers=config.mcp_servers,
        hook_engine=hook_engine,
        enable_fork=config.enable_fork,
        enable_verification_agent=config.enable_verification_agent,
        worktree_config=config.worktree,
        teammate_mode=config.teammate_mode,
        enable_coordinator_mode=config.enable_coordinator_mode,
        sandbox_config=config.sandbox,
        driver_class=driver_class,
    )
    # On Windows the reduced driver keeps click/wheel events but deliberately
    # disables high-volume mouse-motion reporting, which VS Code/ConPTY may
    # echo as raw ``ESC[<...M`` text.
    app.run(mouse=True)


async def _run_prompt(
    config,
    permission_mode,
    hook_engine,
    prompt: str,
    output_format: str = "text",
    max_turns: int = 0,
) -> None:
    from devagent.agent import (
        Agent,
        CompactNotification,
        ErrorEvent,
        LoopComplete,
        PermissionRequest,
        PermissionResponse,
        RetryEvent,
        StreamText,
        ThinkingText,
        ToolResultEvent,
        ToolUseEvent,
        TurnComplete,
        UsageEvent,
    )
    from devagent.client import create_client, resolve_context_window
    from devagent.conversation import ConversationManager
    from devagent.memory.instructions import load_instructions
    from devagent.permissions import (
        DangerousCommandDetector,
        PathSandbox,
        PermissionChecker,
        RuleEngine,
    )
    from devagent.tools import create_default_registry
    from devagent.agents.loader import AgentLoader
    from devagent.agents.task_manager import TaskManager
    from devagent.agents.trace import TraceManager
    from devagent.tools.agent_tool import AgentTool
    from devagent.tools.impl.tool_search import ToolSearchTool
    from devagent.tools.install_skill import InstallSkillTool
    from devagent.tools.load_skill import LoadSkill
    from devagent.skills.loader import SkillLoader
    from devagent.memory.auto_memory import MemoryManager
    from devagent.mcp import MCPManager
    from devagent.teams.manager import TeamManager
    from devagent.teams.models import BackendType
    from devagent.tools.team_create import TeamCreateTool
    from devagent.tools.team_delete import TeamDeleteTool
    from devagent.worktree import WorktreeManager
    from devagent.config import WorktreeConfig

    is_json = output_format == "stream-json"

    def emit_json(obj: dict) -> None:
        """输出一行 NDJSON 到 stdout"""
        print(json.dumps(obj, ensure_ascii=False), flush=True)

    provider = config.providers[0]
    client = create_client(provider)
    # 第 2 层：尽力从 provider 自动拉取模型的 context window（缓存在 provider 上）。
    # 不会抛异常或阻塞启动；失败则退化到映射表。
    await resolve_context_window(provider)
    work_dir = os.getcwd()
    home = Path.home()

    checker = PermissionChecker(
        detector=DangerousCommandDetector(),
        sandbox=PathSandbox(work_dir),
        rule_engine=RuleEngine(
            user_rules_path=home / ".devagent" / "permissions.yaml",
            project_rules_path=Path(work_dir) / ".devagent" / "permissions.yaml",
            local_rules_path=Path(work_dir) / ".devagent" / "permissions.local.yaml",
        ),
        mode=permission_mode,
    )

    instructions = load_instructions(work_dir)
    memory_manager = MemoryManager(work_dir)
    registry = create_default_registry(work_dir=work_dir)
    load_skill_tool = LoadSkill()
    install_skill_tool = InstallSkillTool()
    registry.register(load_skill_tool)
    registry.register(install_skill_tool)
    registry.register(ToolSearchTool(registry, protocol=provider.protocol))

    skill_loader = SkillLoader(work_dir)
    skill_loader.load_all()
    load_skill_tool.set_loader(skill_loader)
    install_skill_tool.set_loader(skill_loader)

    mcp_manager: MCPManager | None = None
    mcp_instructions = ""
    if config.mcp_servers:
        mcp_manager = MCPManager()
        mcp_manager.load_configs(config.mcp_servers)
        connect_result = await mcp_manager.register_all_tools(registry)
        sections = []
        for server in connect_result.servers:
            sections.append(f"## {server.name}\n{server.instructions}".strip())
        if sections:
            mcp_instructions = "# MCP Server Instructions\n\n" + "\n\n".join(sections)

    agent = Agent(
        client=client,
        registry=registry,
        protocol=provider.protocol,
        work_dir=work_dir,
        permission_checker=checker,
        context_window=provider.get_context_window(),
        instructions_content=instructions,
        memory_manager=memory_manager,
        hook_engine=hook_engine,
        max_iterations=max_turns,
    )
    load_skill_tool.set_agent(agent)
    catalog = skill_loader.get_catalog()
    if catalog:
        agent.set_skill_catalog(
            "You can use the following Skills:\n\n"
            + "\n".join(f"- {name}: {description}" for name, description in catalog)
            + "\n\nIf the request matches a Skill, call LoadSkill to activate it."
        )

    wt_cfg = config.worktree or WorktreeConfig()
    wt_manager = WorktreeManager(
        repo_root=work_dir,
        symlink_directories=wt_cfg.symlink_directories,
    )
    trace_manager = TraceManager()
    task_manager = TaskManager()
    agent_loader = AgentLoader(work_dir, enable_verification=config.enable_verification_agent)
    agent_loader.load_all()
    team_manager = TeamManager(worktree_manager=wt_manager, trace_manager=trace_manager)

    agent_tool = AgentTool(
        agent_loader=agent_loader,
        task_manager=task_manager,
        trace_manager=trace_manager,
        parent_agent=agent,
        enable_fork=config.enable_fork,
        provider_config=provider,
        worktree_manager=wt_manager,
        team_manager=team_manager,
    )
    team_manager.set_retry_callback(agent_tool.retry_member)
    team_manager.set_task_cancel_callback(task_manager.cancel)
    registry.register(agent_tool)
    from devagent.tools.send_message import SendMessageTool
    from devagent.tools.task_create import TaskCreateTool
    from devagent.tools.task_get import TaskGetTool
    from devagent.tools.task_list import TaskListTool
    from devagent.tools.task_update import TaskUpdateTool
    from devagent.tools.team_control import TeamControlTool
    from devagent.tools.team_status import TeamStatusTool
    registry.register(TeamStatusTool(team_manager))
    registry.register(TeamControlTool(team_manager))
    for restored_team_name in team_manager.list_teams():
        registry.register(SendMessageTool(
            team_manager, restored_team_name, agent.agent_id, "lead"
        ))
        registry.register(TaskCreateTool(team_manager, restored_team_name, "lead"))
        registry.register(TaskGetTool(team_manager, restored_team_name))
        registry.register(TaskListTool(team_manager, restored_team_name))
        registry.register(TaskUpdateTool(team_manager, restored_team_name))
    await team_manager.auto_retry_interrupted()
    registry.register(TeamCreateTool(
        team_manager=team_manager,
        parent_agent=agent,
        teammate_mode="in-process",
        is_interactive=False,
        enable_coordinator_mode=config.enable_coordinator_mode,
    ))
    registry.register(TeamDeleteTool(team_manager=team_manager, parent_agent=agent))

    def drain_notifications() -> list[str]:
        notes: list[str] = []
        for t in task_manager.poll_completed():
            notes.append(
                f"<task-notification>\n<task_id>{t.id}</task_id>\n"
                f"<status>{t.status}</status>\n<result>{t.result}</result>\n"
                f"</task-notification>"
            )
        notes.extend(team_manager.drain_lead_mailbox())
        return notes

    def drain_mailbox_only() -> list[str]:
        return team_manager.drain_lead_mailbox()

    agent.notification_fn = drain_mailbox_only

    # 使用事件驱动的 agent.run()，支持 text 和 stream-json 两种输出格式
    conv = ConversationManager()
    conv.add_user_message(prompt)
    if mcp_instructions:
        conv.add_system_reminder(mcp_instructions)

    start = time.monotonic()
    text_buf = ""
    total_input = 0
    total_output = 0
    tool_calls: list[dict] = []

    async for event in agent.run(conv):
        if isinstance(event, StreamText):
            text_buf += event.text
            if is_json:
                emit_json({"type": "assistant", "text": event.text})

        elif isinstance(event, ThinkingText):
            if is_json:
                emit_json({"type": "thinking", "text": event.text})

        elif isinstance(event, ToolUseEvent):
            tool_calls.append({"name": event.tool_name, "is_error": False})
            if is_json:
                emit_json({
                    "type": "tool_use",
                    "tool_name": event.tool_name,
                    "tool_id": event.tool_id,
                    "args": event.arguments,
                })

        elif isinstance(event, ToolResultEvent):
            # 回填最后一个同名 tool_call 的 is_error
            if tool_calls:
                tool_calls[-1]["is_error"] = event.is_error
            if is_json:
                emit_json({
                    "type": "tool_result",
                    "tool_name": event.tool_name,
                    "tool_id": event.tool_id,
                    "output": event.output,
                    "is_error": event.is_error,
                    "elapsed": round(event.elapsed, 3),
                })

        elif isinstance(event, UsageEvent):
            total_input = event.input_tokens
            total_output = event.output_tokens
            if is_json:
                emit_json({
                    "type": "usage",
                    "input_tokens": event.input_tokens,
                    "output_tokens": event.output_tokens,
                })

        elif isinstance(event, TurnComplete):
            if is_json:
                emit_json({"type": "turn_complete", "turn": event.turn})

        elif isinstance(event, LoopComplete):
            # 最终结果：stream-json 输出 result 行，text 模式直接打印文本
            elapsed_ms = int((time.monotonic() - start) * 1000)
            if is_json:
                emit_json({
                    "type": "result",
                    "result": text_buf,
                    "duration_ms": elapsed_ms,
                    "num_turns": event.total_turns,
                    "tool_calls": tool_calls,
                    "usage": {
                        "input_tokens": total_input,
                        "output_tokens": total_output,
                    },
                    "stop_reason": "end_turn",
                })
            else:
                print(text_buf, end="", flush=True)
            break

        elif isinstance(event, ErrorEvent):
            if is_json:
                emit_json({"type": "error", "message": event.message})
            else:
                print(f"Error: {event.message}", file=sys.stderr, flush=True)

        elif isinstance(event, CompactNotification):
            if is_json:
                emit_json({"type": "compact", "message": event.message})

        elif isinstance(event, RetryEvent):
            if is_json:
                emit_json({"type": "retry", "reason": event.reason})

        elif isinstance(event, PermissionRequest):
            # -p 非交互模式：自动批准所有权限请求
            event.future.set_result(PermissionResponse.ALLOW)

    # 如果有 team 在运行，轮询等待 teammate 完成
    if not team_manager._teams:
        if mcp_manager is not None:
            await mcp_manager.shutdown()
        return

    for i in range(90):
        await asyncio.sleep(2)
        running = {k: not t.done() for k, t in task_manager._async_tasks.items()}
        completed_ids = [t.id for t in task_manager._tasks.values() if t.status != "running"]
        print(f"[poll {i}] running={running} completed={completed_ids} teams={list(team_manager._teams.keys())} queue_size={task_manager._notify_queue.qsize()}", file=sys.stderr, flush=True)
        notes = drain_notifications()
        if not notes:
            has_running = any(v for v in running.values())
            if not has_running:
                print(f"[poll {i}] no running tasks, breaking", file=sys.stderr, flush=True)
                break
            continue
        for note in notes:
            conv.add_system_reminder(note)
        # 后续 team 轮询仍用 run_to_completion，避免重复事件循环
        last_result = await agent.run_to_completion(
            "Teammate notifications received. Process them and continue.", conv
        )
        if is_json:
            emit_json({"type": "assistant", "text": last_result})
        else:
            print(last_result, flush=True)

    if mcp_manager is not None:
        await mcp_manager.shutdown()


if __name__ == "__main__":
    main()
