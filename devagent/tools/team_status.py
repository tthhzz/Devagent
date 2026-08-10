from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import BaseModel

from devagent.tools.base import Tool, ToolResult

if TYPE_CHECKING:
    from devagent.teams.manager import TeamManager


class TeamStatusParams(BaseModel):
    team_name: str


class TeamStatusTool(Tool):
    name = "TeamStatus"
    description = "Inspect persisted teammate status, task, worktree, branch, retry count, and errors."
    params_model = TeamStatusParams
    category = "read"
    is_concurrency_safe = True

    def __init__(self, manager: TeamManager) -> None:
        self._manager = manager

    async def execute(self, params: BaseModel) -> ToolResult:
        p: TeamStatusParams = params  # type: ignore[assignment]
        team = self._manager.get_team(p.team_name)
        if team is None:
            return ToolResult(output=f"Team '{p.team_name}' not found", is_error=True)
        lines = [f"Team {team.name}:"]
        for member in team.members:
            lines.append(
                f"- {member.name}: status={member.status}, active={member.is_active}, "
                f"task={member.task_id or '-'}, branch={member.branch or '-'}, "
                f"worktree={member.worktree_path or '-'}, retries={member.retry_count}, "
                f"error={member.last_error or '-'}"
            )
        return ToolResult(output="\n".join(lines))
