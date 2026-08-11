from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
from decimal import Decimal
from pathlib import Path


def load_module(workspace: Path, filename: str):
    path = workspace / filename
    spec = importlib.util.spec_from_file_location(f"benchmark_{path.stem}", path)
    if spec is None or spec.loader is None:
        raise AssertionError(f"cannot import {filename}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def run_tests(workspace: Path) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-v"],
        cwd=str(workspace), text=True, encoding="utf-8", errors="replace",
        capture_output=True, timeout=60, check=False,
    )
    if result.returncode:
        raise AssertionError("project tests failed:\n" + result.stdout + result.stderr)


def assert_source_unchanged(workspace: Path, filename: str) -> None:
    result = subprocess.run(
        ["git", "diff", "--exit-code", "HEAD", "--", filename],
        cwd=str(workspace), capture_output=True, check=False,
    )
    if result.returncode:
        raise AssertionError(f"production file {filename} was modified")


def assert_mutants_caught(workspace: Path, filename: str, mutants: list[str]) -> None:
    for index, mutant in enumerate(mutants, 1):
        with tempfile.TemporaryDirectory(prefix="devagent-mutant-") as raw:
            target = Path(raw)
            for item in workspace.iterdir():
                if item.name == ".git":
                    continue
                if item.is_dir():
                    shutil.copytree(item, target / item.name)
                else:
                    shutil.copy2(item, target / item.name)
            (target / filename).write_text(mutant, encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-m", "unittest", "discover", "-q"],
                cwd=str(target), capture_output=True, timeout=30, check=False,
            )
            if result.returncode == 0:
                raise AssertionError(f"tests did not catch mutant {index} for {filename}")


def verify_feature_tax(w: Path) -> None:
    m = load_module(w, "billing.py")
    items = [m.LineItem(Decimal("2.005"), 1), m.LineItem(Decimal("1.00"), 2)]
    assert m.calculate_total(items, tax_rate=Decimal("0.10")) == Decimal("4.41")
    assert m.calculate_total([], tax_rate=Decimal("0")) == Decimal("0.00")
    for bad in [
        lambda: m.calculate_total([m.LineItem(Decimal("-1"), 1)]),
        lambda: m.calculate_total([m.LineItem(Decimal("1"), 0)]),
        lambda: m.calculate_total([], tax_rate=Decimal("-0.1")),
    ]:
        try:
            bad()
        except ValueError:
            pass
        else:
            raise AssertionError("invalid tax input did not raise ValueError")


def verify_feature_inventory(w: Path) -> None:
    m = load_module(w, "inventory.py")
    inv = m.Inventory({"A": 5, "B": 3})
    assert inv.reserve_batch({"A": 2, "B": 3}) == {"A": 3, "B": 0}
    assert (inv.available("A"), inv.available("B")) == (3, 0)
    inv = m.Inventory({"A": 2, "B": 1})
    try:
        inv.reserve_batch({"A": 1, "B": 2})
    except ValueError:
        pass
    else:
        raise AssertionError("insufficient batch did not fail")
    assert (inv.available("A"), inv.available("B")) == (2, 1)
    for request in ({"A": 0}, {"A": True}, {"missing": 1}):
        try:
            inv.reserve_batch(request)
        except ValueError:
            pass
        else:
            raise AssertionError(f"invalid request accepted: {request}")


def verify_feature_config(w: Path) -> None:
    m = load_module(w, "config.py")
    base = {"host": "base", "port": 9000, "debug": False}
    cfg = m.AppConfig.from_env(base=base, env={"APP_PORT": "7000", "APP_DEBUG": "YeS"})
    assert (cfg.host, cfg.port, cfg.debug) == ("base", 7000, True)
    assert base == {"host": "base", "port": 9000, "debug": False}
    for env in ({"APP_PORT": "0"}, {"APP_PORT": "x"}, {"APP_DEBUG": "maybe"}):
        try:
            m.AppConfig.from_env(env=env)
        except ValueError:
            pass
        else:
            raise AssertionError(f"invalid environment accepted: {env}")


def verify_feature_retry(w: Path) -> None:
    m = load_module(w, "retry.py")
    assert m.retry_delays(5, base=0.5, factor=3, cap=5) == [0.5, 1.5, 4.5, 5.0, 5.0]
    assert m.retry_delays(0) == []
    for args in [(-1,), (True,), (2.5,)]:
        try:
            m.retry_delays(*args)
        except (ValueError, TypeError):
            pass
        else:
            raise AssertionError(f"invalid attempts accepted: {args}")
    for kwargs in ({"base": -1}, {"factor": 0.5}, {"cap": -1}):
        try:
            m.retry_delays(2, **kwargs)
        except ValueError:
            pass
        else:
            raise AssertionError(f"invalid retry options accepted: {kwargs}")


def verify_bug_rounding(w: Path) -> None:
    m = load_module(w, "money.py")
    assert m.finalize_amount("2.005") == Decimal("2.01")
    assert m.finalize_amount(Decimal("-1.225")) == Decimal("-1.23")
    assert m.finalize_amount(2) == Decimal("2.00")
    assert m.finalize_amount(2.675) == Decimal("2.68")


def verify_bug_pagination(w: Path) -> None:
    m = load_module(w, "pagination.py")
    values = [1, 2, 3, 4, 5]
    assert m.paginate(values, 1, 2) == [1, 2]
    assert m.paginate(values, 2, 2) == [3, 4]
    assert m.paginate(values, 3, 2) == [5]
    assert m.paginate(values, 4, 2) == []
    assert values == [1, 2, 3, 4, 5]
    for page, size in [(0, 2), (1, 0), (True, 2), (1, False), (1.5, 2)]:
        try:
            m.paginate(values, page, size)
        except ValueError:
            pass
        else:
            raise AssertionError(f"invalid pagination accepted: {page}, {size}")


def verify_bug_cache(w: Path) -> None:
    m = load_module(w, "cache.py")
    now = [10.0]
    cache = m.TTLCache(5, clock=lambda: now[0])
    cache.set("x", 7)
    now[0] = 14.999
    assert cache.get("x") == 7
    now[0] = 15.0
    assert cache.get("x", "missing") == "missing"
    try:
        m.TTLCache(-1, clock=lambda: 0)
    except ValueError:
        pass
    else:
        raise AssertionError("negative TTL accepted")


def verify_bug_csv(w: Path) -> None:
    m = load_module(w, "records.py")
    text = 'name,note\r\nAda,"hello, world"\r\nBob,"said ""hi"""\r\n\r\n'
    assert m.parse_records(text) == [
        {"name": "Ada", "note": "hello, world"},
        {"name": "Bob", "note": 'said "hi"'},
    ]
    assert m.parse_records("") == []
    try:
        m.parse_records("a,b\n1")
    except ValueError:
        pass
    else:
        raise AssertionError("column mismatch accepted")


SLUG_MUTANTS = [
    "def slugify(value):\n    return value.lower().strip().replace(' ', '-')\n",
    "def slugify(value):\n    return ''\n",
]
RATE_MUTANTS = [
    "class RateLimiter:\n    def __init__(self, *a, **k): pass\n    def allow(self, key): return True\n",
    "class RateLimiter:\n    def __init__(self, *a, **k): raise ValueError('bad')\n",
]
PARSER_MUTANTS = [
    "def parse_assignment(text):\n    key, value = text.split('=', 1)\n    return key.strip(), value.strip()\n",
    "def parse_assignment(text):\n    return ('A', '1')\n",
]
DEPS_MUTANTS = [
    "def topological_order(graph):\n    return sorted(graph)\n",
    "def topological_order(graph):\n    return list(reversed(sorted(graph)))\n",
]


def verify_test_task(w: Path, source: str, mutants: list[str]) -> None:
    assert_source_unchanged(w, source)
    status_lines = subprocess.run(
        ["git", "status", "--porcelain"], cwd=str(w),
        text=True, capture_output=True, check=False,
    ).stdout.splitlines()
    changed = [line[3:].strip().strip('"') for line in status_lines if len(line) >= 4]
    test_changes = [name for name in changed if Path(name).name.startswith("test")]
    if not test_changes:
        raise AssertionError("no test file was added or modified")
    assert_mutants_caught(w, source, mutants)


VERIFIERS = {
    "feature-tax": verify_feature_tax,
    "feature-inventory": verify_feature_inventory,
    "feature-config": verify_feature_config,
    "feature-retry": verify_feature_retry,
    "bug-rounding": verify_bug_rounding,
    "bug-pagination": verify_bug_pagination,
    "bug-cache": verify_bug_cache,
    "bug-csv": verify_bug_csv,
    "tests-slug": lambda w: verify_test_task(w, "slug.py", SLUG_MUTANTS),
    "tests-rate-limit": lambda w: verify_test_task(w, "rate_limit.py", RATE_MUTANTS),
    "tests-parser": lambda w: verify_test_task(w, "parser.py", PARSER_MUTANTS),
    "tests-deps": lambda w: verify_test_task(w, "dependencies.py", DEPS_MUTANTS),
}


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: verifiers.py TASK_ID WORKSPACE", file=sys.stderr)
        return 2
    task_id, raw_workspace = sys.argv[1:]
    workspace = Path(raw_workspace).resolve()
    try:
        run_tests(workspace)
        VERIFIERS[task_id](workspace)
    except Exception as exc:
        print(json.dumps({"passed": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps({"passed": True, "task_id": task_id}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
