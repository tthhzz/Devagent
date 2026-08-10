from __future__ import annotations

from pathlib import Path
import sys

import pytest

from devagent.config import MCPServerConfig
from devagent.mcp import project_context_server
from devagent.mcp.manager import MCPManager
from devagent.tools import ToolRegistry


def test_project_context_tools_return_provenance(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "README.md").write_text(
        "# Demo\n\nDeployment policy uses staging.", encoding="utf-8"
    )
    knowledge = tmp_path / ".devagent" / "knowledge"
    knowledge.mkdir(parents=True)
    (knowledge / "runbook.md").write_text(
        "Rollback requires a release id.", encoding="utf-8"
    )
    monkeypatch.setattr(project_context_server, "ROOT", tmp_path)

    overview = project_context_server.project_overview()
    result = project_context_server.search_project_knowledge("rollback")

    assert "README.md" in overview
    assert "runbook.md:1" in result
    assert "release id" in result


@pytest.mark.asyncio
async def test_project_context_server_connects_over_stdio(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# MCP demo", encoding="utf-8")
    manager = MCPManager()
    manager.load_configs([MCPServerConfig(
        name="project-context",
        command=sys.executable,
        args=["-m", "devagent.mcp.project_context_server"],
        env={"DEVAGENT_PROJECT_ROOT": str(tmp_path)},
    )])
    registry = ToolRegistry()
    try:
        result = await manager.register_all_tools(registry)
        assert result.errors == []
        names = {tool.name for tool in registry.list_tools()}
        assert "mcp_project-context_project_overview" in names
        assert "mcp_project-context_search_project_knowledge" in names
    finally:
        await manager.shutdown()
