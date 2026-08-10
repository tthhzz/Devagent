from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel

from devagent.tools.base import Tool, ToolResult

if TYPE_CHECKING:
    from devagent.teams.manager import TeamManager


class TeamControlParams(BaseModel):
    team_name: str
    member: str
    action: Literal["stop", "retry"]


class TeamControlTool(Tool):
    name = "TeamControl"
    description = "Stop a teammate or retry an interrupted/failed teammate in its persisted worktree."
    params_model = TeamControlParams
    category = "command"

    def __init__(self, manager: TeamManager) -> None:
        self._manager = manager

    async def execute(self, params: BaseModel) -> ToolResult:
        p: TeamControlParams = params  # type: ignore[assignment]
        team = self._manager.get_team(p.team_name)
        member = team.get_member(p.member) if team else None
        if member is None:
            return ToolResult(output=f"Member '{p.member}' not found", is_error=True)
        if p.action == "stop":
            ok = self._manager.stop_member(p.team_name, p.member)
            return ToolResult(output=f"Member '{p.member}' stopped." if ok else "Unable to stop member", is_error=not ok)
        if member.status not in {"interrupted", "failed", "cancelled"}:
            return ToolResult(output=f"Member '{p.member}' is {member.status}; retry is only allowed for interrupted/failed/cancelled members.", is_error=True)
        if self._manager._retry_callback is None:
            return ToolResult(output="Retry callback is not configured", is_error=True)
        member.retry_count += 1
        team.save()
        result = await self._manager._retry_callback(p.team_name, member)
        return result
