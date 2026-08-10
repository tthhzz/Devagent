from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from devagent.conversation import Message
from devagent.memory.session import SessionManager
from devagent.prompts import build_environment_context
from devagent.tools.ask_user import AskUserParams, AskUserTool, QuestionItem
from devagent.tools.network import DownloadResource, DownloadResourceParams, FetchURL, FetchURLParams
from devagent.tools.task_checkpoint import TaskCheckpoint, TaskCheckpointParams


@pytest.mark.asyncio
async def test_fetch_url_marks_external_content_untrusted() -> None:
    with patch(
        "devagent.tools.network._download",
        AsyncMock(return_value=(b"documentation", "https://example.com/docs", "text/plain")),
    ):
        result = await FetchURL().execute(FetchURLParams(url="https://example.com/docs"))
    assert result.is_error is False
    assert "untrusted" in result.output
    assert "documentation" in result.output


@pytest.mark.asyncio
async def test_download_resource_stays_in_project_and_records_hash(tmp_path: Path) -> None:
    data = b"asset-data"
    tool = DownloadResource(str(tmp_path))
    with patch(
        "devagent.tools.network._download",
        AsyncMock(return_value=(data, "https://example.com/asset", "application/octet-stream")),
    ):
        result = await tool.execute(
            DownloadResourceParams(url="https://example.com/asset", destination="assets/item.bin")
        )
    assert result.is_error is False
    assert (tmp_path / "assets" / "item.bin").read_bytes() == data
    assert hashlib.sha256(data).hexdigest() in result.output


@pytest.mark.asyncio
async def test_download_resource_rejects_path_escape(tmp_path: Path) -> None:
    result = await DownloadResource(str(tmp_path)).execute(
        DownloadResourceParams(url="https://example.com/asset", destination="../outside.bin")
    )
    assert result.is_error is True
    assert "inside the current project" in result.output


@pytest.mark.asyncio
async def test_checkpoint_is_atomic_and_injected_on_resume(tmp_path: Path) -> None:
    tool = TaskCheckpoint(str(tmp_path))
    result = await tool.execute(TaskCheckpointParams(
        action="update",
        objective="finish migration",
        completed=["schema"],
        next_steps=["tests"],
    ))
    assert result.is_error is False
    checkpoint = tmp_path / ".devagent" / "task-checkpoint.json"
    payload = json.loads(checkpoint.read_text(encoding="utf-8"))
    assert payload["status"] == "in_progress"
    assert not checkpoint.with_suffix(".tmp").exists()
    context = build_environment_context(str(tmp_path))
    assert "Active Task Checkpoint" in context
    assert "finish migration" in context


@pytest.mark.asyncio
async def test_ask_user_cancel_returns_a_tool_result() -> None:
    tool = AskUserTool()
    task = asyncio.create_task(tool.execute(AskUserParams(
        questions=[QuestionItem(type="text", name="choice", message="Choose")]
    )))
    for _ in range(20):
        if tool._pending_event is not None:
            break
        await asyncio.sleep(0)
    assert tool.cancel_pending() is True
    result = await task
    assert result.is_error is True
    assert "cancelled" in result.output


def test_session_recovers_corrupt_metadata(tmp_path: Path) -> None:
    manager = SessionManager(str(tmp_path))
    session = manager.create()
    session.append(Message(role="user", content="continue the migration"))
    session.append(Message(role="assistant", content="working"))
    session_id = session.session_id
    session.close()
    meta_path = tmp_path / ".devagent" / "sessions" / f"{session_id}.meta"
    meta_path.write_text("", encoding="utf-8")

    assert any(meta.id == session_id for meta in manager.list())
    restored = manager.resume(session_id)
    assert restored is not None
    assert [message.content for message in restored.messages] == [
        "continue the migration", "working"
    ]
    restored.session.close()
