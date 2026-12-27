"""Offline regression checks for the API contracts inventory.

These tests intentionally compare documentation with source code. They do not
validate that the current contracts are good; they protect the factual baseline
needed for subsequent refactoring.
"""

import ast
import json
import re
from collections import Counter
from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]
CONTRACTS_PATH = ROOT / "docs" / "api_contracts.json"
API_PACKAGE_PATH = ROOT / "Base" / "livelib_compare" / "interfaces" / "api"
INDEX_PATH = ROOT / "Base" / "templates" / "index.html"
PARSERS_PATH = ROOT / "Base" / "parsers.py"
CONTENT_EDITOR_PATH = ROOT / "Base" / "livelib_compare" / "application" / "content_workflows.py"  # LLC-058: workers перенесены
SERIES_WORKFLOWS_PATH = ROOT / "Base" / "livelib_compare" / "application" / "series_workflows.py"


def _contracts():
    return json.loads(CONTRACTS_PATH.read_text(encoding="utf-8"))


def _flask_routes():
    routes = set()
    for module_path in sorted(API_PACKAGE_PATH.glob("*_routes.py")):
        routes |= _flask_routes_in_file(module_path)
    return routes


def _flask_routes_in_file(module_path):
    tree = ast.parse(
        module_path.read_text(encoding="utf-8"), filename=str(module_path)
    )
    routes = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for dec in node.decorator_list:
            if not isinstance(dec, ast.Call):
                continue
            func = dec.func
            if not (
                isinstance(func, ast.Attribute)
                and func.attr == "route"
                and isinstance(func.value, ast.Name)
                and func.value.id in {"app", "flask_app", "bp"}
            ):
                continue
            if not dec.args or not isinstance(dec.args[0], ast.Constant):
                continue
            path = dec.args[0].value
            methods = {"GET"}
            for keyword in dec.keywords:
                if keyword.arg == "methods" and isinstance(keyword.value, (ast.List, ast.Tuple)):
                    methods = {
                        elt.value
                        for elt in keyword.value.elts
                        if isinstance(elt, ast.Constant)
                    }
            for method in methods:
                routes.add((method, path))
    return routes


def _documented_routes(contracts):
    return {
        (method, endpoint["path"])
        for endpoint in contracts["endpoints"]
        for method in endpoint["methods"]
    }


def _frontend_backend_paths():
    text = INDEX_PATH.read_text(encoding="utf-8")
    pattern = re.compile(
        r"(?:fetch|EventSource|window\.open)\(\s*[`'\"]([^`'\"]+)"
    )
    return {
        match.group(1)
        for match in pattern.finditer(text)
        if match.group(1).startswith("/")
    }


def _flask_path_regex(path):
    pattern = re.escape(path)
    pattern = re.sub(r"<[^/]+?>", r"[^/]+", pattern)
    return re.compile("^" + pattern + "$")


def _normalize_frontend_template_path(path):
    return re.sub(r"\$\{[^}]+?\}", "<template-param>", path)


def _result_holder_writes_by_function(path):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    writes = {}
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef):
            continue
        keys = set()
        for child in ast.walk(node):
            if not isinstance(child, ast.Assign):
                continue
            for target in child.targets:
                if not isinstance(target, ast.Subscript):
                    continue
                if not (
                    isinstance(target.value, ast.Name)
                    and target.value.id == "result_holder"
                    and isinstance(target.slice, ast.Constant)
                    and isinstance(target.slice.value, str)
                ):
                    continue
                keys.add(target.slice.value)
        writes[node.name] = keys
    return writes


def test_inventory_is_valid_and_covers_exactly_50_endpoint_method_pairs():
    contracts = _contracts()
    assert contracts["schema_version"] == 1
    assert len(contracts["endpoints"]) == 49
    assert len(_documented_routes(contracts)) == 50
    path_counts = Counter(e["path"] for e in contracts["endpoints"])
    assert len(path_counts) == 45
    assert {path for path, count in path_counts.items() if count > 1} == {
        "/settings",
        "/saved/<save_id>",
        "/viz/<save_id>",
        "/diagnostics/events",
    }
    # These three paths intentionally repeat with different methods; all other
    # paths appear once.


def test_inventory_matches_all_flask_routes_and_methods():
    contracts = _contracts()
    assert _documented_routes(contracts) == _flask_routes()


def test_inventory_covers_all_frontend_backend_callers():
    contracts = _contracts()
    documented = [endpoint["path"] for endpoint in contracts["endpoints"]]
    frontend_paths = _frontend_backend_paths()
    unmatched = []
    for frontend_path in sorted(frontend_paths):
        normalized_frontend_path = _normalize_frontend_template_path(frontend_path)
        if not any(_flask_path_regex(path).match(normalized_frontend_path) for path in documented):
            unmatched.append(frontend_path)
    assert unmatched == []


def test_frontend_documents_at_least_one_caller_for_used_endpoints():
    contracts = _contracts()
    missing = [
        f"{','.join(endpoint['methods'])} {endpoint['path']}"
        for endpoint in contracts["endpoints"]
        if endpoint["path"] not in {"/", "/viz/<save_id>/rename", "/diagnostics/events", "/diagnostics/summary", "/diagnostics/export", "/queue/state", "/update_content_preview"}
        and not endpoint["frontend_callers"]
    ]
    assert missing == []


def test_documented_task_result_keys_match_backend_result_writes():
    contracts = _contracts()
    parsers_writes = _result_holder_writes_by_function(PARSERS_PATH)
    content_writes = _result_holder_writes_by_function(CONTENT_EDITOR_PATH)
    series_writes = _result_holder_writes_by_function(SERIES_WORKFLOWS_PATH)

    scopes = {
        "parse_edition": (parsers_writes, {"run_parser"}),
        "parse_books": (parsers_writes, {"run_books_parser"}),
        "parse_author": (parsers_writes, {"run_author_parser"}),
        "fill_content": (content_writes, {"run_content_filler", "_smart_merge_content", "_finish_fill"}),
        "search_content": (content_writes, {"run_content_search"}),
        "load_content": (content_writes, {"run_load_content"}),
        "update_content": (content_writes, {"run_update_content", "_finish_fill"}),
        "copy_content": (content_writes, {"run_copy_content", "run_content_filler", "_finish_fill"}),
        "series_index": (series_writes, {"run_series_index"}),
    }

    for task_type, (writes, function_names) in scopes.items():
        actual = set().union(*(writes.get(name, set()) for name in function_names))
        documented = set(contracts["task_types"][task_type]["result_keys"])
        assert documented == actual, task_type


def test_every_background_task_endpoint_references_a_documented_task_type():
    contracts = _contracts()
    task_types = set(contracts["task_types"])
    missing = []
    for endpoint in contracts["endpoints"]:
        if "task_id" in endpoint["success_response_keys"] and endpoint["task_type"] not in task_types:
            missing.append(endpoint["path"])
    assert missing == []


def test_inventory_explicitly_marks_known_contract_discrepancies():
    contracts = _contracts()
    discrepancies = "\n".join(
        item
        for endpoint in contracts["endpoints"]
        for item in endpoint["discrepancies"]
    )
    for expected_fragment in (
        "premod_results",
        "Raw livelib_password",
        "path traversal",
        "no current frontend caller",
        "writes no result keys",
    ):
        assert expected_fragment in discrepancies
