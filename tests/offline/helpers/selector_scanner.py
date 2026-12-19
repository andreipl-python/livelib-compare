"""Static extraction of DOM dependencies for selector inventory tests."""

import ast
import re
from pathlib import Path

TARGET_FILES = (
    "Base/browser.py",
    "Base/parsers.py",
    # LLC-058: монолит разделён — DOM editor в live adapter, workflows в application
    "Base/livelib_compare/infrastructure/content_editor_live.py",
    "Base/livelib_compare/application/content_workflows.py",
    # extraction перенесён из parsers.py (LLC-045) — DOM knowledge живёт здесь
    "Base/livelib_compare/infrastructure/parsing_extraction.py",
)


def static_string(node):
    """Return a static string value, preserving dynamic f-string placeholders."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = static_string(node.left)
        right = static_string(node.right)
        if left is not None and right is not None:
            return left + right
    if isinstance(node, ast.JoinedStr):
        parts = []
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                parts.append(value.value)
            else:
                parts.append("{dynamic}")
        return "".join(parts)
    return None


def _function_mapper(tree):
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node

    def enclosing_function(node):
        current = node
        while current in parents:
            current = parents[current]
            if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return current.name
        return "<module>"

    return enclosing_function


def scan_file(path):
    """Extract statically visible DOM dependencies from one Python file."""
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    function_of = _function_mapper(tree)
    rows = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Attribute):
            method = node.func.attr
        elif isinstance(node.func, ast.Name):
            method = node.func.id
        else:
            continue

        found = []
        if method in {"locator", "get_by_text"} and node.args:
            value = static_string(node.args[0])
            if value is not None:
                found.append(("direct", method, value))
        elif method == "evaluate" and node.args:
            script = static_string(node.args[0])
            if script:
                pattern = r"(querySelector(?:All)?|getElementById)\(\s*(['\"])(.*?)\2"
                for match in re.finditer(pattern, script, re.S):
                    found.append(("embedded_js", match.group(1), match.group(3)))
        elif method in {"find", "find_all"}:
            # ``str.find`` is not a BeautifulSoup dependency. The scanner is
            # intentionally static and lightweight, so exclude the conventional
            # text variables used for decoded HTML/Flight payloads.
            receiver = node.func.value
            if isinstance(receiver, ast.Name) and receiver.id in {
                "payload",
                "text",
                "html",
                "page_text",
                "script_text",
                "body",
            }:
                continue
            signature = []
            if node.args:
                value = static_string(node.args[0])
                signature.append(value if value is not None else ast.unparse(node.args[0]))
            for keyword in node.keywords:
                if keyword.arg in {"class_", "href", "title", "name", "id"}:
                    value = static_string(keyword.value)
                    rendered = value if value is not None else ast.unparse(keyword.value)
                    signature.append(f"{keyword.arg}={rendered}")
            if signature:
                found.append(("bs4", method, ",".join(signature)))

        for kind, dependency_method, value in found:
            rows.append(
                {
                    "kind": kind,
                    "method": dependency_method,
                    "value": value,
                    "file": str(path).replace("\\", "/"),
                    "line": node.lineno,
                    "function": function_of(node),
                }
            )
    return rows


def scan_targets(root):
    """Extract dependencies from all files covered by the inventory."""
    rows = []
    for relative in TARGET_FILES:
        rows.extend(scan_file(Path(root) / relative))
    return rows


def fingerprints(rows):
    """Return canonical fingerprints used for inventory comparison."""
    return {(row["kind"], row["method"], row["value"]) for row in rows}


def inventory_fingerprints(inventory):
    """Expand inventory method lists into canonical fingerprints."""
    result = set()
    for entry in inventory["entries"]:
        for selector in entry["selectors"]:
            for method in selector["methods"]:
                result.add((selector["kind"], method, selector["value"]))
    return result
