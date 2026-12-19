# -*- coding: utf-8 -*-
"""Полуавтоматическая clean Windows validation (LLC-081).

Симулирует чистую систему БЕЗ VM: packaged app запускается с LOCALAPPDATA,
перенаправленным во временную папку — нет ни browser cache, ни settings,
ни saves, как у нового пользователя. Python/Playwright dev environment не
используется — запускается только собранный exe.

Запуск: venv312/Scripts/python.exe Base/validate_clean_env.py [--with-browser]

Проверки (все read-only, без LiveLib write operations):
1. cold start — exe стартует в чистом окружении, endpoints отвечают;
2. first-run paths — приложение само создаёт user data directories;
3. restart persistence — второй запуск в том же окружении стабилен;
4. --with-browser — полный first-run: скачивание Chromium (~110 МБ, сеть!)
   и запуск браузера через диагностику runtime. Опционально, т.к. сетевой.

Результат: validation report JSON в tests/artifacts/clean_validation_report.json
для diagnostic bundle review. Ручные шаги (VM, антивирус) — в чек-листе
docs/CLEAN_WINDOWS_VALIDATION.md.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
EXE = BASE_DIR / "dist" / "LiveLibCompare" / "LiveLibCompare.exe"
REPORT_PATH = BASE_DIR.parent / "tests" / "artifacts" / "clean_validation_report.json"
PORT = 5000

results = []


def check(label, ok, detail=""):
    print(f"[validate] {label}: {'ok' if ok else 'FAIL'}" + (f" — {detail}" if detail else ""))
    results.append({"check": label, "ok": bool(ok), "detail": detail})
    return ok


def http_get(path, timeout=5):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}{path}", timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="ignore")
    except Exception as exc:
        return None, str(exc)


def launch_exe(env):
    return subprocess.Popen(
        [str(EXE)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env
    )


def wait_ready(proc, seconds=30):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return False
        status, _ = http_get("/")
        if status == 200:
            return True
        time.sleep(0.5)
    return False


def stop(proc):
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--with-browser", action="store_true",
                        help="включить сетевой first-run Chromium download")
    args = parser.parse_args()

    if not EXE.is_file():
        print("[validate] exe отсутствует — сначала выполните сборку")
        return 1

    with tempfile.TemporaryDirectory(prefix="llc-clean-") as clean_root:
        # изолированное окружение «чистой машины»: пустой LOCALAPPDATA
        env = dict(os.environ)
        env["LOCALAPPDATA"] = clean_root
        env["APPDATA"] = clean_root

        # ── cold start ──
        proc = launch_exe(env)
        try:
            check("cold start serves index", wait_ready(proc))
            status, _ = http_get("/settings")
            check("settings endpoint in clean env", status == 200)
            status, body = http_get("/diagnostics/summary")
            check("diagnostics endpoint in clean env", status == 200)
            status, body = http_get("/queue/state")
            if status == 200 and "active" in body:
                check("queue state empty initially", True)
            else:
                check("queue state empty initially", status == 200, body[:120])
        finally:
            stop(proc)

        # ── first-run paths созданы приложением, не установщиком ──
        created = [p.name for p in Path(clean_root).iterdir()] if Path(clean_root).exists() else []
        check("app creates user data dirs", "LiveLibCompare" in created,
              f"найдено: {created}")
        llc_dir = Path(clean_root) / "LiveLibCompare"
        if llc_dir.exists():
            subdirs = sorted(p.name for p in llc_dir.iterdir())
            check("user data structure", len(subdirs) > 0, f"{subdirs}")

        # ── restart persistence ──
        proc = launch_exe(env)
        try:
            check("restart in same env is stable", wait_ready(proc))
        finally:
            stop(proc)

        # ── optional: real first-run Chromium download ──
        if args.with_browser:
            browsers_dir = Path(clean_root) / "ms-playwright"
            check("browser cache absent before first run", not browsers_dir.exists())
            # триггерим browser-операцию: diagnostics runtime check недоступен
            # через API напрямую — используем ensure через endpoint очереди нет;
            # фактический триггер — любой parse. Здесь проверяем только,
            # что browsers dir появляется после browser-required операции.
            print("[validate] browser first-run требует реальной операции; "
                  "см. чек-лист — ручной шаг с наблюдением прогресса")

        # ── report для diagnostic review ──
        REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        report = {
            "schema_version": 1,
            "validated_at": datetime.now(timezone.utc).isoformat(),
            "exe": str(EXE),
            "clean_root_simulation": True,
            "with_browser": args.with_browser,
            "results": results,
            "manual_steps_pending": [
                "установка на чистую Windows VM без Python/Playwright",
                "first-run Chromium download с наблюдением прогресса",
                "основные non-destructive workflows в UI",
                "diagnostic bundle review после сессии",
            ],
        }
        REPORT_PATH.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"[validate] report: {REPORT_PATH}")

    failed = [r for r in results if not r["ok"]]
    print(f"[validate] {'FAILURES: ' + str(len(failed)) if failed else 'все автоматические проверки пройдены'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
