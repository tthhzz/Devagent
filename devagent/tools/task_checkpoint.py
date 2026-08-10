from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from devagent.tools.base import Tool, ToolResult


class TaskCheckpointParams(BaseModel):
    action: Literal[
        "show", "update", "complete", "complete_with_degradation",
        "fail", "interrupt",
    ]
    objective: str = ""
    completed: list[str] = Field(default_factory=list)
    next_steps: list[str] = Field(default_factory=list)
    artifacts: list[str] = Field(default_factory=list)
    notes: str = ""
    failure_reason: str = ""


class TaskCheckpoint(Tool):
    name = "TaskCheckpoint"
    description = (
        "Persist or inspect long-running task state. Use update after meaningful "
        "milestones and complete only after verification, so interrupted work can resume."
    )
    params_model = TaskCheckpointParams
    category = "write"

    def __init__(self, work_dir: str) -> None:
        self._path = Path(work_dir) / ".devagent" / "task-checkpoint.json"

    async def execute(self, params: BaseModel) -> ToolResult:
        assert isinstance(params, TaskCheckpointParams)
        if params.action == "show":
            if not self._path.exists():
                return ToolResult(output="No active task checkpoint")
            return ToolResult(output=self._path.read_text(encoding="utf-8"))

        existing: dict = {}
        if self._path.exists():
            try:
                existing = json.loads(self._path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                existing = {}
        status_by_action = {
            "update": "in_progress",
            "complete": "completed",
            "complete_with_degradation": "completed_with_degradation",
            "fail": "failed",
            "interrupt": "interrupted",
        }
        payload = {
            **existing,
            "status": status_by_action[params.action],
            "objective": params.objective or existing.get("objective", ""),
            "completed": params.completed or existing.get("completed", []),
            "next_steps": params.next_steps or existing.get("next_steps", []),
            "artifacts": params.artifacts or existing.get("artifacts", []),
            "notes": params.notes or existing.get("notes", ""),
            "failure_reason": params.failure_reason or existing.get("failure_reason", ""),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temp = self._path.with_suffix(".tmp")
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(self._path)
        return ToolResult(output=f"Task checkpoint {payload['status']}: {self._path}")
