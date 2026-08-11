from __future__ import annotations

import json
from pathlib import Path

import pytest

from devagent.tools import create_default_registry
from devagent.tools.code_symbols import CodeSymbols, Params, SymbolIndex


@pytest.mark.asyncio
async def test_indexes_python_symbols_and_signatures(tmp_path: Path) -> None:
    (tmp_path / "service.py").write_text(
        '''\
MAX_RETRIES = 3

class OrderService:
    """Coordinates order operations."""

    async def submit(self, order_id: str) -> bool:
        return True

def build_service(name: str = "default") -> OrderService:
    return OrderService()
''',
        encoding="utf-8",
    )
    tool = CodeSymbols(str(tmp_path))

    result = await tool.execute(Params(query="OrderService"))

    assert not result.is_error
    assert "service.py:3-7 [class] OrderService" in result.output
    assert "service.py:6-7 [async_method] OrderService.submit" in result.output
    assert "Coordinates order operations." in result.output

    constants = await tool.execute(Params(kind="constant"))
    assert "MAX_RETRIES" in constants.output


@pytest.mark.asyncio
async def test_incrementally_reuses_changes_and_removes_files(tmp_path: Path) -> None:
    source = tmp_path / "module.py"
    source.write_text("def before():\n    return 1\n", encoding="utf-8")
    tool = CodeSymbols(str(tmp_path))

    first = await tool.execute(Params(query="before"))
    second = await tool.execute(Params(query="before"))
    assert "parsed=1" in first.output
    assert "reused=1" in second.output

    source.write_text("def after(value: int):\n    return value\n", encoding="utf-8")
    changed = await tool.execute(Params(query="after"))
    assert "parsed=1" in changed.output
    assert "def after(value: int)" in changed.output
    assert "before" not in changed.output

    source.unlink()
    removed = await tool.execute(Params(query="after"))
    assert "removed=1" in removed.output
    assert "No symbols matched." in removed.output


@pytest.mark.asyncio
async def test_reports_syntax_errors_without_failing_search(tmp_path: Path) -> None:
    (tmp_path / "good.py").write_text("class Healthy:\n    pass\n", encoding="utf-8")
    (tmp_path / "broken.py").write_text("def broken(:\n", encoding="utf-8")

    result = await CodeSymbols(str(tmp_path)).execute(Params(query="Healthy"))

    assert not result.is_error
    assert "errors=1" in result.output
    assert "Healthy" in result.output


@pytest.mark.asyncio
async def test_rejects_path_outside_project(tmp_path: Path) -> None:
    result = await CodeSymbols(str(tmp_path)).execute(Params(path=".."))

    assert result.is_error
    assert "outside the project root" in result.output


def test_cache_is_persisted_under_devagent_runtime_directory(tmp_path: Path) -> None:
    (tmp_path / "sample.py").write_text("def sample():\n    pass\n", encoding="utf-8")

    symbols, stats = SymbolIndex(tmp_path).sync()
    cache = tmp_path / ".devagent" / "cache" / "symbol-index.json"

    assert symbols
    assert stats["parsed"] == 1
    assert cache.is_file()
    payload = json.loads(cache.read_text(encoding="utf-8"))
    assert payload["version"] == 1
    assert "sample.py" in payload["files"]


def test_default_registry_exposes_code_symbols(tmp_path: Path) -> None:
    registry = create_default_registry(work_dir=str(tmp_path))

    tool = registry.get("CodeSymbols")
    assert isinstance(tool, CodeSymbols)
    assert tool.category == "read"
