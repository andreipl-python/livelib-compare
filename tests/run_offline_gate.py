# -*- coding: utf-8 -*-
"""Единый offline regression gate (LLC-082).

Запуск: venv312/Scripts/python.exe tests/run_offline_gate.py [--report PATH]

Единая команда объективного критерия готовности изменений — выполняется перед
значимыми изменениями и релизом. Suite не обращается к LiveLib и сети: live
tests живут отдельно в tests/live и сюда не входят.

Особенности:
- фиксированный порядок и единый junit report для сравнения прогонов;
- timing summary: suite должен оставаться быстрым (< 120 секунд ориентир);
- exit code 0 только если ВСЕ тесты зелёные — flaky не маскируются ретраями;
- категорийный inventory в выводе: unit/integration/API/storage/parser/frontend.
"""

import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REPORT = ROOT / "tests" / "artifacts" / "offline_gate_report.xml"

# ориентир производительности — регрессия скорости suite тоже regression
DURATION_BUDGET_SECONDS = 120

CATEGORY_PATTERNS = {
    "api": ("test_api_", "test_update_confirmed", "test_premod_contract",
            "test_backend_smoke", "test_password_contract"),
    "storage": ("test_storage_", "test_atomic_json", "test_snapshot_store",
                "test_persistence", "test_settings_service", "test_secrets"),
    "parser": ("test_parser", "test_parsing", "test_text_processing",
               "test_live_editor_readonly_structure", "test_live_public_pages_structure"),
    "frontend": ("test_viz_module", "test_compare_module", "test_content_module",
                 "test_edit_content_module", "test_feature_modules", "test_event_bindings",
                 "test_static_assets", "test_update_plan_ui", "test_diagnostics_ui",
                 "test_task_stream_js", "test_api_client_js"),
    "domain": ("test_domain_", "test_smart_merge", "test_merge_", "test_update_preview"),
    "browser": ("test_browser_", "test_navigation_guard", "test_first_run",
                "test_content_editor_"),
    "build": ("test_build_", "test_distribution", "test_postbuild", "test_clean_validation"),
}


def categorize(test_files):
    coverage = {}
    for path in sorted(test_files):
        name = path.stem
        category = "other"
        for cat, patterns in CATEGORY_PATTERNS.items():
            if any(name.startswith(p) or p in name for p in patterns):
                category = cat
                break
        coverage.setdefault(category, []).append(name)
    return coverage


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", default=str(DEFAULT_REPORT))
    parser.add_argument("-q", "--quiet", action="store_true")
    args = parser.parse_args()

    report = Path(args.report)
    report.parent.mkdir(parents=True, exist_ok=True)

    test_files = sorted((ROOT / "tests" / "offline").glob("test_*.py"))
    coverage = categorize(test_files)
    print("[gate] категорийное покрытие offline suite:")
    for cat, files in sorted(coverage.items()):
        print(f"[gate]   {cat}: {len(files)} модулей")

    py = ROOT / "venv312" / "Scripts" / "python.exe"
    executable = str(py) if py.exists() else sys.executable
    cmd = [
        executable, "-m", "pytest", "tests/offline", "-q",
        f"--junitxml={report}",
        "--no-header",
    ]
    if not args.quiet:
        cmd.append("-ra")
    started = time.monotonic()
    result = subprocess.run(cmd, cwd=str(ROOT))
    duration = time.monotonic() - started

    tail = result.returncode
    print(f"[gate] длительность: {duration:.1f}s (бюджет {DURATION_BUDGET_SECONDS}s)")
    print(f"[gate] junit report: {report}")
    if duration > DURATION_BUDGET_SECONDS:
        print("[gate] WARNING: suite стал медленнее бюджета — проверьте тяжёлые тесты")
    if tail == 0:
        print("[gate] PASSED — объективный критерий готовности выполнен")
    else:
        print("[gate] FAILED — изменения не готовы; flaky tests чинить, не игнорировать")
    return tail


if __name__ == "__main__":
    sys.exit(main())
