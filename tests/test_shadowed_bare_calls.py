"""A locally bound callable cannot name a module's imported callable."""
from pathlib import Path

import pytest

from code_review_graph.graph import GraphStore
from code_review_graph.incremental import get_db_path
from code_review_graph.tools.build import build_or_update_graph


@pytest.mark.parametrize(
    ("extension", "definition", "caller"),
    [
        ("py", 'def helper(): return "import"\n', '''from lib import helper

def by_param(helper):
    return helper()

def by_local(fn):
    helper = fn
    return helper()

def by_import():
    return helper()

def by_closure(helper):
    def inner():
        return helper()
    return inner()

def by_global():
    global helper
    return helper()
'''),
        ("ts", 'export function helper() { return "import"; }\n',
         '''import { helper } from './lib.ts';
export function by_param(helper: () => string) { return helper(); }
export function by_local() { const helper = () => 'local'; return helper(); }
export function by_import() { return helper(); }
export function by_closure(helper: () => string) {
  function inner() { return helper(); }
  return inner();
}
export function by_block() {
  { const helper = () => 'local'; helper(); }
  return helper();
}
'''),
    ],
)
def test_bare_calls_do_not_link_shadowed_imports(tmp_path: Path, extension, definition, caller):
    root = tmp_path.resolve()
    (root / ".code-review-graph").mkdir()
    (root / f"lib.{extension}").write_text(definition)
    (root / f"use.{extension}").write_text(caller)
    result = build_or_update_graph(full_rebuild=True, repo_root=str(root))
    assert result["status"] == "ok", result
    with GraphStore(get_db_path(root)) as store:
        rows = store._conn.execute(
            "SELECT source_qualified, target_qualified, line, confidence_tier FROM edges "
            "WHERE kind='CALLS' AND target_qualified=? ORDER BY line",
            (f"{root}/lib.{extension}::helper",),
        ).fetchall()
        found = [(row["source_qualified"].split("::")[-1], row["line"]) for row in rows]
    expected = [("by_import", 11 if extension == "py" else 4)]
    if extension == "py":
        expected.append(("by_global", 20))
    else:
        expected.append(("by_block", 11))
    assert found == expected


@pytest.mark.parametrize(
    ("extension", "source", "import_lines"),
    [
        ("py", """from lib import helper
def outer(helper=helper()):
    return helper()
def comprehensions():
    return [helper() for helper in helper() if helper()]
def another():
    return [helper() for x in [1] for helper in helper()]
def after_comprehension():
    [x for helper in [] for x in []]
    return helper()
""", {2, 5, 7, 10}),
        ("ts", """import {helper} from './lib.ts';
function destructured({helper}: any) { return helper(); }
function hoisted(xs: any[]) { helper(); for(var helper of xs) helper(); }
function block(xs: any[]) { for(const helper of xs) helper(); return helper(); }
function alternative(x: number) {
  switch(x) { case 0: let helper = () => 1; helper(); break; default: helper(); }
  return helper();
}
""", {4, 7}),
    ],
)
def test_lexical_boundaries_and_query(tmp_path: Path, extension, source, import_lines):
    from code_review_graph.tools import query_graph

    root = tmp_path.resolve()
    (root / ".code-review-graph").mkdir()
    definition = "def helper(): return 1\n" if extension == "py" else (
        "export function helper() { return 1; }\n"
    )
    (root / f"lib.{extension}").write_text(definition)
    (root / f"use.{extension}").write_text(source)
    assert build_or_update_graph(full_rebuild=True, repo_root=str(root))["status"] == "ok"
    target = f"{root}/lib.{extension}::helper"
    result = query_graph(pattern="callers_of", target=target, repo_root=str(root))
    assert result["status"] == "ok"
    assert {row["call_site"]["line"] for row in result["results"]} == import_lines
    with GraphStore(get_db_path(root)) as store:
        rows = store._conn.execute(
            "SELECT target_qualified, confidence_tier, extra FROM edges "
            "WHERE kind='CALLS' AND target_qualified='helper'",
        ).fetchall()
        assert rows
        assert all(row["confidence_tier"] == "UNRESOLVED" for row in rows)
