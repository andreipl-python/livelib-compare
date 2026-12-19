#!/usr/bin/env python
"""Live read-only regression gate (LLC-047).

Запускает tests/live/readonly и формирует compatibility report:
passed/failed/blocked/external outage. Результаты сохраняются в
tests/live/artifacts/regression_gate/<timestamp>.json и в diagnostics store.

Не является блокирующим шагом offline commits: при недоступности сайта
verdict будет inconclusive, а не regressions_detected.

Использование:
    venv312/Scripts/python.exe scripts/live_regression_gate.py
"""

import json
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Base"))
sys.path.insert(0, str(ROOT / "tests" / "live"))

from regression_gate_report import build_report, exit_code_for, parse_junit_report  # noqa: E402

ARTIFACTS_DIR = ROOT / "tests" / "live" / "artifacts" / "regression_gate"


def main():
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    with tempfile.TemporaryDirectory() as tmp:
        junit_path = Path(tmp) / "junit.xml"
        cmd = [
            sys.executable,
            "-m",
            "pytest",
            "tests/live/readonly",
            "--live-readonly",
            "-q",
            "--tb=short",
            "-p",
            "no:cacheprovider",
            f"--junitxml={junit_path}",
        ]
        proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")

        runner_note = ""
        if junit_path.is_file():
            results = parse_junit_report(junit_path)
        else:
            # pytest упал до формирования report — infrastructure outage
            runner_note = (proc.stdout or "")[-500:] + (proc.stderr or "")[-500:]
            results = [
                {
                    "test": "pytest_runner",
                    "status": "external_outage",
                    "detail": "junitxml не создан; pytest завершился кодом " + str(proc.returncode),
                    "duration": 0.0,
                }
            ]

    report = build_report(results, runner_note=runner_note)
    report["generated_at"] = datetime.now(timezone.utc).isoformat()
    report["pytest_exit_code"] = proc.returncode

    report_path = ARTIFACTS_DIR / f"{timestamp}.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    # сохранение в diagnostics store (sanitized JSONL)
    try:
        from diagnostics_store import append_diagnostic_event

        append_diagnostic_event(
            {
                "type": "live_regression_gate",
                "operation": "readonly_compatibility_check",
                "result": report["verdict"],
                "context": {
                    "counts": report["counts"],
                    "total": report["total"],
                    "report_file": str(report_path),
                },
            }
        )
    except Exception as exc:  # diagnostics не должны ломать gate
        print(f"[!] diagnostics event не записан: {exc}", file=sys.stderr)

    counts = report["counts"]
    print(f"verdict: {report['verdict']}")
    print(
        f"passed={counts.get('passed', 0)} failed={counts.get('failed', 0)} "
        f"blocked={counts.get('blocked', 0)} external_outage={counts.get('external_outage', 0)} "
        f"total={report['total']}"
    )
    for item in results:
        if item["status"] != "passed":
            print(f"  [{item['status']}] {item['test']}: {item['detail'][:120]}")
    print(f"report: {report_path}")

    return exit_code_for(report)


if __name__ == "__main__":
    sys.exit(main())
