from __future__ import annotations

import ast
import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from devagent.tools.base import SKIP_DIRS, Tool, ToolResult


CACHE_VERSION = 1
MAX_INDEXED_FILES = 10_000
INDEX_SKIP_DIRS = SKIP_DIRS | {".devagent", ".pytest_cache", ".ruff_cache"}
SymbolKind = Literal[
    "any", "class", "function", "async_function", "method", "async_method", "constant"
]


class Params(BaseModel):
    query: str = Field(
        default="",
        description="Symbol name, qualified name, signature, or file path to search for",
    )
    path: str = Field(default=".", description="Limit results to this project-relative path")
    kind: SymbolKind = Field(default="any", description="Optional symbol kind filter")
    limit: int = Field(default=50, ge=1, le=200, description="Maximum results")
    refresh: bool = Field(
        default=False,
        description="Ignore the persistent cache and rebuild all Python AST entries",
    )


@dataclass(frozen=True)
class Symbol:
    name: str
    qualname: str
    kind: str
    path: str
    line: int
    end_line: int
    signature: str
    doc: str


class _SymbolVisitor(ast.NodeVisitor):
    def __init__(self, relative_path: str) -> None:
        self.relative_path = relative_path
        self.scope: list[tuple[str, str]] = []
        self.symbols: list[Symbol] = []

    def _qualname(self, name: str) -> str:
        return ".".join([part for part, _ in self.scope] + [name])

    @staticmethod
    def _doc(node: ast.AST) -> str:
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            return ""
        value = ast.get_docstring(node, clean=True)
        return value.splitlines()[0].strip() if value else ""

    @staticmethod
    def _unparse(value: ast.AST) -> str:
        try:
            return ast.unparse(value)
        except (AttributeError, ValueError):
            return ""

    def _add(self, node: ast.AST, name: str, kind: str, signature: str = "") -> None:
        self.symbols.append(
            Symbol(
                name=name,
                qualname=self._qualname(name),
                kind=kind,
                path=self.relative_path,
                line=int(getattr(node, "lineno", 1)),
                end_line=int(getattr(node, "end_lineno", getattr(node, "lineno", 1))),
                signature=signature,
                doc=self._doc(node),
            )
        )

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        bases = ", ".join(filter(None, (self._unparse(base) for base in node.bases)))
        signature = f"class {node.name}({bases})" if bases else f"class {node.name}"
        self._add(node, node.name, "class", signature)
        self.scope.append((node.name, "class"))
        self.generic_visit(node)
        self.scope.pop()

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        inside_class = bool(self.scope) and self.scope[-1][1] == "class"
        is_async = isinstance(node, ast.AsyncFunctionDef)
        if inside_class:
            kind = "async_method" if is_async else "method"
        else:
            kind = "async_function" if is_async else "function"
        prefix = "async def" if is_async else "def"
        arguments = self._unparse(node.args)
        returns = self._unparse(node.returns) if node.returns else ""
        signature = f"{prefix} {node.name}({arguments})"
        if returns:
            signature += f" -> {returns}"
        self._add(node, node.name, kind, signature)
        self.scope.append((node.name, kind))
        self.generic_visit(node)
        self.scope.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        if not self.scope:
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id.isupper():
                    self._add(node, target.id, "constant", target.id)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if not self.scope and isinstance(node.target, ast.Name) and node.target.id.isupper():
            annotation = self._unparse(node.annotation)
            signature = f"{node.target.id}: {annotation}" if annotation else node.target.id
            self._add(node, node.target.id, "constant", signature)
        self.generic_visit(node)


class SymbolIndex:
    """Persistent, incremental Python symbol index scoped to one repository."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()
        self.cache_path = self.root / ".devagent" / "cache" / "symbol-index.json"

    def _load(self, refresh: bool) -> dict:
        if refresh or not self.cache_path.is_file():
            return {"version": CACHE_VERSION, "files": {}}
        try:
            payload = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {"version": CACHE_VERSION, "files": {}}
        if payload.get("version") != CACHE_VERSION or not isinstance(payload.get("files"), dict):
            return {"version": CACHE_VERSION, "files": {}}
        return payload

    def _save(self, payload: dict) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.cache_path.with_suffix(f".tmp-{os.getpid()}")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        temporary.replace(self.cache_path)

    def _python_files(self) -> tuple[list[Path], bool]:
        files: list[Path] = []
        truncated = False
        for path in self.root.rglob("*.py"):
            try:
                relative = path.relative_to(self.root)
                resolved = path.resolve()
            except ValueError:
                continue
            if resolved != self.root and self.root not in resolved.parents:
                continue
            if any(part in INDEX_SKIP_DIRS for part in relative.parts) or not path.is_file():
                continue
            files.append(path)
            if len(files) >= MAX_INDEXED_FILES:
                truncated = True
                break
        return sorted(files), truncated

    def sync(self, refresh: bool = False) -> tuple[list[Symbol], dict[str, int | bool]]:
        previous = self._load(refresh)
        previous_files = previous["files"]
        current_files: dict[str, dict] = {}
        parsed = reused = errors = 0
        paths, truncated = self._python_files()

        for path in paths:
            relative = path.relative_to(self.root).as_posix()
            try:
                stat = path.stat()
            except OSError:
                continue
            fingerprint = f"{stat.st_mtime_ns}:{stat.st_size}"
            cached = previous_files.get(relative)
            if cached and cached.get("fingerprint") == fingerprint:
                current_files[relative] = cached
                reused += 1
                if cached.get("error"):
                    errors += 1
                continue

            parsed += 1
            try:
                source = path.read_text(encoding="utf-8-sig")
                tree = ast.parse(source, filename=relative)
                visitor = _SymbolVisitor(relative)
                visitor.visit(tree)
                entry = {
                    "fingerprint": fingerprint,
                    "symbols": [asdict(symbol) for symbol in visitor.symbols],
                    "error": "",
                }
            except (OSError, UnicodeError, SyntaxError) as exc:
                errors += 1
                entry = {"fingerprint": fingerprint, "symbols": [], "error": str(exc)}
            current_files[relative] = entry

        payload = {"version": CACHE_VERSION, "files": current_files}
        if refresh or current_files != previous_files or not self.cache_path.exists():
            self._save(payload)

        symbols = [
            Symbol(**item)
            for entry in current_files.values()
            for item in entry.get("symbols", [])
        ]
        stats: dict[str, int | bool] = {
            "files": len(current_files),
            "parsed": parsed,
            "reused": reused,
            "removed": len(set(previous_files) - set(current_files)),
            "symbols": len(symbols),
            "errors": errors,
            "truncated": truncated,
        }
        return symbols, stats


class CodeSymbols(Tool):
    name = "CodeSymbols"
    description = (
        "Search an incremental Python AST symbol index for classes, functions, methods, "
        "async functions, constants, signatures, and source locations. Use it to locate "
        "code before ReadFile; the index refreshes changed files by mtime and size."
    )
    params_model = Params
    category = "read"
    is_concurrency_safe = False

    def __init__(self, work_dir: str = ".") -> None:
        self.work_dir = str(Path(work_dir).resolve())
        self.index = SymbolIndex(self.work_dir)

    def _resolve_filter(self, path: str) -> tuple[Path | None, str]:
        root = Path(self.work_dir)
        candidate = Path(path)
        if not candidate.is_absolute():
            candidate = root / candidate
        resolved = candidate.resolve()
        if resolved != root and root not in resolved.parents:
            return None, "path is outside the project root"
        return resolved, ""

    @staticmethod
    def _score(symbol: Symbol, query: str) -> int:
        if not query:
            return 1
        lowered = query.casefold()
        name = symbol.name.casefold()
        qualname = symbol.qualname.casefold()
        if name == lowered or qualname == lowered:
            return 100
        if name.startswith(lowered) or qualname.startswith(lowered):
            return 80
        haystack = " ".join(
            [name, qualname, symbol.signature.casefold(), symbol.path.casefold(), symbol.doc.casefold()]
        )
        terms = lowered.split()
        if terms and all(term in haystack for term in terms):
            return 60 + sum(term in name for term in terms) * 5
        return 0

    async def execute(self, params: Params) -> ToolResult:
        path_filter, error = self._resolve_filter(params.path)
        if path_filter is None:
            return ToolResult(output=f"Error: {error}", is_error=True)
        if not path_filter.exists():
            return ToolResult(output=f"Error: path not found: {params.path}", is_error=True)

        symbols, stats = self.index.sync(refresh=params.refresh)
        root = Path(self.work_dir)
        matches: list[tuple[int, Symbol]] = []
        for symbol in symbols:
            symbol_path = (root / symbol.path).resolve()
            if path_filter.is_file():
                if symbol_path != path_filter:
                    continue
            elif symbol_path != path_filter and path_filter not in symbol_path.parents:
                continue
            if params.kind != "any" and symbol.kind != params.kind:
                continue
            score = self._score(symbol, params.query.strip())
            if score:
                matches.append((score, symbol))

        matches.sort(key=lambda item: (-item[0], item[1].path, item[1].line, item[1].qualname))
        header = (
            "Symbol index: "
            f"files={stats['files']}, symbols={stats['symbols']}, parsed={stats['parsed']}, "
            f"reused={stats['reused']}, removed={stats['removed']}, errors={stats['errors']}"
        )
        if stats["truncated"]:
            header += f", truncated_at={MAX_INDEXED_FILES}"
        if not matches:
            return ToolResult(output=header + "\nNo symbols matched.")

        lines = [header]
        for _, symbol in matches[: params.limit]:
            location = f"{symbol.path}:{symbol.line}"
            if symbol.end_line != symbol.line:
                location += f"-{symbol.end_line}"
            detail = symbol.signature or symbol.qualname
            line = f"{location} [{symbol.kind}] {symbol.qualname} — {detail}"
            if symbol.doc:
                line += f" — {symbol.doc}"
            lines.append(line)
        if len(matches) > params.limit:
            lines.append(f"... {len(matches) - params.limit} more matches")
        return ToolResult(output="\n".join(lines))
