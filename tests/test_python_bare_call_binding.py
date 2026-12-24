"""Python class namespaces are not enclosing function scopes (#1333)."""

from pathlib import Path

from code_review_graph.graph import GraphStore
from code_review_graph.incremental import full_build
from code_review_graph.parser import CodeParser
from code_review_graph.postprocessing import run_post_processing
from code_review_graph.tools import query_graph


def test_python_bare_calls_do_not_bind_methods(tmp_path: Path):
    path = tmp_path / "peer.py"
    path.write_text(
        "from ipaddress import ip_address\n"
        "class Peer:\n"
        "    def ip_address(self):\n"
        "        return ip_address('127.0.0.1')\n"
        "class Report:\n"
        "    def sorted(self):\n"
        "        return sorted([3, 1])\n"
        "def helper():\n"
        "    return 1\n"
        "class Example:\n"
        "    def helper(self):\n"
        "        return 2\n"
        "    def bare(self):\n"
        "        return helper()\n"
        "    def explicit(self):\n"
        "        return self.helper()\n"
        "    @classmethod\n"
        "    def explicit_cls(cls):\n"
        "        return cls.helper()\n"
        "    def nested(self):\n"
        "        def inner():\n"
        "            return 3\n"
        "        return inner()\n"
        "class Body:\n"
        "    def local():\n"
        "        return 4\n"
        "    value = local()\n"
        "    def with_default(self, value=local()):\n"
        "        return value\n"
        "def recurse():\n"
        "    return recurse()\n"
        "def create():\n"
        "    return Example()\n",
        encoding="utf-8",
    )
    _, edges = CodeParser(tmp_path).parse_file(path)
    targets = {edge.line: edge.target for edge in edges if edge.kind == "CALLS"}
    prefix = str(path.resolve()) + "::"
    assert targets == {
        4: "ip_address",
        7: "sorted",
        14: prefix + "helper",
        16: prefix + "Example.helper",
        19: prefix + "Example.helper",
        23: prefix + "Example.inner",
        27: prefix + "Body.local",
        28: prefix + "Body.local",
        31: prefix + "recurse",
        33: prefix + "Example",
    }


def test_bare_call_does_not_reappear_as_caller_or_test(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    lib = repo / "lib.py"
    lib.write_text(
        "class Report:\n"
        "    def sorted(self):\n"
        "        return sorted([3, 1])\n",
        encoding="utf-8",
    )
    (repo / "test_report.py").write_text(
        "from lib import Report\n"
        "def test_builtin():\n"
        "    assert sorted([3, 1]) == [1, 3]\n"
        "def test_report():\n"
        "    assert Report().sorted() == [1, 3]\n",
        encoding="utf-8",
    )
    with GraphStore(repo / ".code-review-graph" / "graph.db") as store:
        full_build(repo, store)
        run_post_processing(store)
    method = f"{lib.resolve()}::Report.sorted"
    for pattern in ("callers_of", "tests_for"):
        result = query_graph(pattern, method, repo_root=str(repo), detail_level="standard")
        assert result["status"] == "ok", result
        names = {entry["name"] for entry in result["results"]}
        assert "test_builtin" not in names
        assert "test_report" in names
        assert "sorted" not in names


def test_bare_name_in_same_leaf_nested_classes(tmp_path: Path):
    path = tmp_path / "nested.py"
    path.write_text(
        "class Outer1:\n"
        "    class Inner:\n"
        "        def sorted(self):\n"
        "            return sorted([2, 1])\n"
        "        def explicit(self):\n"
        "            return self.sorted()\n"
        "class Outer2:\n"
        "    class Inner:\n"
        "        def sorted(self):\n"
        "            return sorted([2, 1])\n"
        "def use_builtin():\n"
        "    return sorted([2, 1])\n",
        encoding="utf-8",
    )
    _, edges = CodeParser(tmp_path).parse_file(path)
    targets = {edge.line: edge.target for edge in edges if edge.kind == "CALLS"}
    assert targets == {
        4: "sorted",
        6: f"{path.resolve()}::Outer1.Inner.sorted",
        10: "sorted",
        12: "sorted",
    }


def test_local_functions_in_same_leaf_classes_keep_scope(tmp_path: Path):
    path = tmp_path / "locals.py"
    path.write_text(
        "class Outer1:\n"
        "    class Inner:\n"
        "        def run(self):\n"
        "            def local():\n"
        "                return 1\n"
        "            return local()\n"
        "class Outer2:\n"
        "    class Inner:\n"
        "        def run(self):\n"
        "            def local():\n"
        "                return 2\n"
        "            return local()\n",
        encoding="utf-8",
    )
    _, edges = CodeParser(tmp_path).parse_file(path)
    targets = {edge.line: edge.target for edge in edges if edge.kind == "CALLS"}
    assert targets == {
        6: f"{path.resolve()}::Outer1.Inner.local",
        12: f"{path.resolve()}::Outer2.Inner.local",
    }


def test_bare_local_does_not_escape_disambiguated_class_scope(tmp_path: Path):
    path = tmp_path / "locals.py"
    path.write_text(
        "class Outer1:\n"
        "    class Inner:\n"
        "        def run(self):\n"
        "            def local():\n"
        "                return 1\n"
        "            return local()\n"
        "class Outer2:\n"
        "    class Inner:\n"
        "        def run(self):\n"
        "            return local()\n",
        encoding="utf-8",
    )
    _, edges = CodeParser(tmp_path).parse_file(path)
    targets = {edge.line: edge.target for edge in edges if edge.kind == "CALLS"}
    assert targets == {6: f"{path.resolve()}::Outer1.Inner.local", 10: "local"}
