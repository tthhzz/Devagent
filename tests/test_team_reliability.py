from __future__ import annotations

import json
from pathlib import Path

import pytest

from devagent.permissions import (
    DangerousCommandDetector,
    PathSandbox,
    PermissionChecker,
    PermissionMode,
    RuleEngine,
)
from devagent.teams.manager import TeamManager
from devagent.teams.models import AgentTeam, BackendType, TeammateInfo
from devagent.agents.tool_filter import build_teammate_tools
from devagent.tools import create_default_registry
from devagent.tools.base import Tool
from devagent.tools.bash import Bash, Params as BashParams
from devagent.tools.task_checkpoint import TaskCheckpoint, TaskCheckpointParams
from devagent.tools.write_file import Params as WriteParams


@pytest.mark.asyncio
async def test_default_tools_resolve_relative_paths_from_bound_workdir(tmp_path: Path) -> None:
    registry = create_default_registry(work_dir=str(tmp_path))
    tool = registry.get("WriteFile")
    assert tool is not None

    result = await tool.execute(WriteParams(file_path="nested/result.txt", content="ok"))

    assert result.is_error is False
    assert (tmp_path / "nested" / "result.txt").read_text(encoding="utf-8") == "ok"


@pytest.mark.asyncio
async def test_teammate_bash_rejects_main_repo_and_parent_traversal(tmp_path: Path) -> None:
    main = tmp_path / "repo"
    worktree = main / ".devagent" / "worktrees" / "worker"
    worktree.mkdir(parents=True)
    tool = Bash(work_dir=str(worktree), protected_roots=[str(main)])

    absolute = await tool.execute(BashParams(command=f'cd "{main}" && git status'))
    traversal = await tool.execute(BashParams(command="cd .. && git status"))

    assert absolute.is_error is True
    assert "Worktree isolation denied" in absolute.output
    assert traversal.is_error is True


@pytest.mark.asyncio
async def test_teammate_registry_binds_relative_writes_to_worktree(tmp_path: Path) -> None:
    main = tmp_path / "repo"
    worktree = main / ".devagent" / "worktrees" / "worker"
    main.mkdir()
    worktree.mkdir(parents=True)
    parent = create_default_registry(work_dir=str(main))
    manager = object()

    teammate = build_teammate_tools(
        parent_registry=parent,
        team_manager=manager,  # coordination tools are not executed in this test
        team_name="team",
        agent_id="agent",
        agent_name="worker",
        backend_type=BackendType.IN_PROCESS.value,
        worktree_path=str(worktree),
        parent_repo_path=str(main),
    )
    write = teammate.get("WriteFile")
    assert write is not None

    result = await write.execute(WriteParams(file_path="owned.txt", content="worktree"))

    assert result.is_error is False
    assert (worktree / "owned.txt").read_text(encoding="utf-8") == "worktree"
    assert not (main / "owned.txt").exists()
    assert teammate.get("EnterWorktree") is None
    assert teammate.get("ExitWorktree") is None


def test_enforced_sandbox_cannot_be_bypassed(tmp_path: Path) -> None:
    root = tmp_path / "worktree"
    root.mkdir()
    checker = PermissionChecker(
        detector=DangerousCommandDetector(),
        sandbox=PathSandbox(str(root), allow_temp=False),
        rule_engine=RuleEngine(),
        mode=PermissionMode.BYPASS,
        enforce_path_sandbox=True,
    )
    tool = create_default_registry(work_dir=str(root)).get("WriteFile")
    assert tool is not None

    decision = checker.check(tool, {"file_path": str(tmp_path / "outside.txt")})

    assert decision.effect == "deny"
    assert "强制路径沙箱" in decision.reason


@pytest.mark.asyncio
async def test_checkpoint_preserves_objective_and_records_degradation(tmp_path: Path) -> None:
    tool = TaskCheckpoint(str(tmp_path))
    await tool.execute(TaskCheckpointParams(action="update", objective="ship safely", completed=["baseline"]))

    await tool.execute(TaskCheckpointParams(
        action="complete_with_degradation",
        completed=["baseline", "fallback used"],
        failure_reason="primary worker interrupted",
    ))

    data = json.loads((tmp_path / ".devagent" / "task-checkpoint.json").read_text(encoding="utf-8"))
    assert data["status"] == "completed_with_degradation"
    assert data["objective"] == "ship safely"
    assert data["failure_reason"] == "primary worker interrupted"


def test_team_manager_marks_orphaned_inprocess_member_interrupted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    repo = tmp_path / "repo"
    worktree = repo / ".devagent" / "worktrees" / "worker"
    worktree.mkdir(parents=True)
    monkeypatch.setattr("devagent.teams.models.Path.home", lambda: home)
    monkeypatch.setattr("devagent.teams.manager.Path.home", lambda: home)
    team_dir = home / ".devagent" / "teams" / "recovery"
    team = AgentTeam(
        name="recovery",
        lead_agent_id="lead-id",
        config_path=str(team_dir / "config.json"),
        repo_root=str(repo),
        members=[TeammateInfo(
            name="worker",
            agent_id="agent-1",
            agent_type="teammate",
            model="inherit",
            worktree_path=str(worktree),
            backend_type=BackendType.IN_PROCESS.value,
            is_active=False,
            status="idle",
            prompt="finish task",
            branch="worker-branch",
        )],
    )
    team.save()

    manager = TeamManager(worktree_manager=type("WT", (), {"repo_root": str(repo)})())

    recovered = manager.get_team("recovery")
    assert recovered is not None
    assert recovered.members[0].status == "interrupted"
    events = repo / ".devagent" / "runs" / "recovery" / "events.jsonl"
    assert "member_interrupted" in events.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_interrupted_member_is_retried_once_in_existing_worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    repo = tmp_path / "repo"
    worktree = repo / ".devagent" / "worktrees" / "worker"
    worktree.mkdir(parents=True)
    monkeypatch.setattr("devagent.teams.models.Path.home", lambda: home)
    monkeypatch.setattr("devagent.teams.manager.Path.home", lambda: home)
    team_dir = home / ".devagent" / "teams" / "retry"
    team = AgentTeam(
        name="retry",
        lead_agent_id="lead-id",
        config_path=str(team_dir / "config.json"),
        repo_root=str(repo),
        members=[TeammateInfo(
            name="worker",
            agent_id="agent-1",
            agent_type="teammate",
            model="inherit",
            worktree_path=str(worktree),
            backend_type=BackendType.IN_PROCESS.value,
            status="running",
            is_active=True,
            prompt="finish task",
            branch="worker-branch",
        )],
    )
    team.save()
    manager = TeamManager(worktree_manager=type("WT", (), {"repo_root": str(repo)})())
    calls: list[tuple[str, str, str]] = []

    async def retry(team_name: str, member: TeammateInfo):
        calls.append((team_name, member.name, member.worktree_path))
        from devagent.tools.base import ToolResult
        return ToolResult(output="started")

    manager.set_retry_callback(retry)
    retried = await manager.auto_retry_interrupted()
    again = await manager.auto_retry_interrupted()

    assert retried == ["retry/worker"]
    assert again == []
    assert calls == [("retry", "worker", str(worktree))]
