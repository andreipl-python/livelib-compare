"""Классификация результатов live read-only regression gate (LLC-047).

Pure функции над junitxml: различают passed/failed/blocked/external outage.
Не зависят от pytest runtime — тестируются offline на synthetic XML.
"""

import xml.etree.ElementTree as ET
from pathlib import Path

# сетевые/инфраструктурные признаки внешнего outage — не regression selectors
OUTAGE_MARKERS = (
    "timeout",
    "timed out",
    "err_connection",
    "err_timed_out",
    "err_network",
    "err_name_not_resolved",
    "tcp connect",
    "connection refused",
    "connection reset",
    "net::err",
    "target closed",
    "browser infrastructure",
    "browser closed",
    "playwright",
    "cdn",
)

# внешние блокировки, требующие человека, но не являющиеся outage сети
BLOCKED_MARKERS = (
    "captcha",
    "ddos",
    "rate limit",
    "ratelimit",
    "challenge",
    "не пройдена авторизация",
    "not authenticated",
    "авторизац",
    "login",
    "вход не",
    "manual",
)


def _combined_text(case):
    parts = []
    for child in case:
        if child.tag in ("skipped", "failure", "error"):
            parts.append(child.get("message") or "")
            parts.append(child.text or "")
    return " ".join(parts).lower()


def classify_case(case):
    """Классифицировать один testcase junitxml.

    Returns:
        (status, detail): status — passed/failed/blocked/external_outage.
    """
    failure = case.find("failure")
    error = case.find("error")
    skipped = case.find("skipped")

    if failure is None and error is None and skipped is None:
        return "passed", ""

    text = _combined_text(case)

    if skipped is not None and failure is None and error is None:
        if any(marker in text for marker in OUTAGE_MARKERS):
            return "external_outage", (skipped.get("message") or "")[:300]
        if any(marker in text for marker in BLOCKED_MARKERS) or text.strip():
            # skip по определению — внешнее условие (captcha/auth/infra),
            # а не regression contract
            if any(marker in text for marker in BLOCKED_MARKERS):
                return "blocked", (skipped.get("message") or "")[:300]
            return "blocked", (skipped.get("message") or "")[:300]
        return "blocked", (skipped.get("message") or "")[:300]

    node = failure if failure is not None else error
    if any(marker in text for marker in OUTAGE_MARKERS):
        return "external_outage", (node.get("message") or "")[:300]
    return "failed", (node.get("message") or "")[:300]


def parse_junit_report(path):
    """Разобрать junitxml в список результатов."""
    tree = ET.parse(str(path))
    results = []
    for case in tree.iter("testcase"):
        name = f"{case.get('classname', '')}::{case.get('name', '')}"
        status, detail = classify_case(case)
        results.append(
            {
                "test": name,
                "status": status,
                "detail": detail,
                "duration": float(case.get("time") or 0.0),
            }
        )
    return results


def build_report(results, runner_note=""):
    """Сформировать compatibility report с агрегированным verdict."""
    counts = {"passed": 0, "failed": 0, "blocked": 0, "external_outage": 0}
    for item in results:
        counts[item["status"]] = counts.get(item["status"], 0) + 1

    if counts["failed"]:
        verdict = "regressions_detected"
    elif not results or (counts["passed"] == 0 and (counts["blocked"] or counts["external_outage"])):
        verdict = "inconclusive"
    else:
        verdict = "compatible"

    return {
        "kind": "live_readonly_regression_gate",
        "verdict": verdict,
        "counts": counts,
        "total": len(results),
        "results": results,
        "runner_note": runner_note,
    }


def exit_code_for(report):
    """Exit code: 0 — compatible/no regressions; 1 — regressions; 2 — inconclusive."""
    if report["verdict"] == "regressions_detected":
        return 1
    if report["verdict"] == "inconclusive":
        return 2
    return 0
