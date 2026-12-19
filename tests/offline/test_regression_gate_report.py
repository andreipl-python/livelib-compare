"""Offline tests live regression gate report classification (LLC-047)."""

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "live"))

from regression_gate_report import (  # noqa: E402
    build_report,
    classify_case,
    exit_code_for,
    parse_junit_report,
)


def _case(xml_fragment):
    return ET.fromstring(xml_fragment)


def test_passed_case():
    case = _case('<testcase classname="t" name="x" time="1.0"/>')
    assert classify_case(case) == ("passed", "")


def test_failed_contract_is_failed():
    case = _case(
        '<testcase classname="t" name="x"><failure message="assert rows == 4">details</failure></testcase>'
    )
    status, _ = classify_case(case)
    assert status == "failed"


def test_network_failure_is_external_outage_not_failed():
    """Ключевое различие gate: outage сети не считается regression selectors."""
    case = _case(
        '<testcase classname="t" name="x"><failure message="Timeout 30000ms exceeded">net::ERR_CONNECTION_TIMED_OUT</failure></testcase>'
    )
    status, _ = classify_case(case)
    assert status == "external_outage"


def test_captcha_skip_is_blocked():
    case = _case(
        '<testcase classname="t" name="x"><skipped message="captcha challenge не пройдена">captcha</skipped></testcase>'
    )
    status, _ = classify_case(case)
    assert status == "blocked"


def test_auth_skip_is_blocked():
    case = _case(
        '<testcase classname="t" name="x"><skipped message="вход не завершён">manual login required</skipped></testcase>'
    )
    status, _ = classify_case(case)
    assert status == "blocked"


def test_parse_junit_report_multiple(tmp_path):
    xml = """<?xml version="1.0"?>
    <testsuite tests="3">
      <testcase classname="a" name="ok" time="0.5"/>
      <testcase classname="a" name="bad"><failure message="assert 1 == 2"/></testcase>
      <testcase classname="a" name="skip"><skipped message="captcha"/></testcase>
    </testsuite>"""
    path = tmp_path / "junit.xml"
    path.write_text(xml, encoding="utf-8")
    results = parse_junit_report(path)
    assert len(results) == 3
    assert [r["status"] for r in results] == ["passed", "failed", "blocked"]
    assert results[0]["duration"] == 0.5


def test_build_report_verdicts():
    base = {"test": "t", "detail": "", "duration": 0.0}
    ok = build_report([dict(base, status="passed")])
    assert ok["verdict"] == "compatible"
    reg = build_report([dict(base, status="passed"), dict(base, status="failed")])
    assert reg["verdict"] == "regressions_detected"
    inc = build_report([dict(base, status="blocked"), dict(base, status="external_outage")])
    assert inc["verdict"] == "inconclusive"
    empty = build_report([])
    assert empty["verdict"] == "inconclusive"
    # outage + passed: regressions нет, но часть проверок не выполнилась — compatible,
    # т.к. failed отсутствуют и хотя бы часть прошла
    mixed = build_report([dict(base, status="passed"), dict(base, status="external_outage")])
    assert mixed["verdict"] == "compatible"


def test_exit_codes():
    assert exit_code_for({"verdict": "compatible"}) == 0
    assert exit_code_for({"verdict": "regressions_detected"}) == 1
    assert exit_code_for({"verdict": "inconclusive"}) == 2


def test_gate_runner_script_exists_and_is_offline_safe():
    """Runner не запускается при импорте и не требует сети для import."""
    runner = ROOT / "scripts" / "live_regression_gate.py"
    assert runner.is_file()
    text = runner.read_text(encoding="utf-8")
    assert 'if __name__ == "__main__":' in text
    assert "--live-readonly" in text
    assert "live_regression_gate" in text  # diagnostics event type
