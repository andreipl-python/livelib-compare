# -*- coding: utf-8 -*-
"""Post-build smoke tests packaged app (LLC-080).

Запуск: venv312/Scripts/python.exe Base/postbuild_smoke.py

Проверки без LiveLib write operations и без раскрытия секретов:
1. bundle completeness — exe/templates/static/build_info/playwright driver;
2. secrets scan — plaintext токены/пароли не должны попасть в bundle;
3. launch smoke — exe стартует, index и API endpoints отвечают 200;
4. browser runtime status — offline-capable: наличие bundled driver и
   browsers.json manifest, БЕЗ скачивания Chromium (network не требуется).

Exit code 0 — все проверки пройдены; 1 — broken packaging обнаружен.
"""

import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DIST_DIR = BASE_DIR / "dist" / "LiveLibCompare"
EXE = DIST_DIR / "LiveLibCompare.exe"
SMOKE_PORT = 5000

FAILURES = []


def check(label, ok, detail=""):
    status = "ok" if ok else "FAIL"
    print(f"[smoke] {label}: {status}" + (f" — {detail}" if detail and not ok else ""))
    if not ok:
        FAILURES.append(label)
    return ok


def check_bundle_completeness():
    internal = DIST_DIR / "_internal"
    check("exe exists", EXE.is_file())
    check("templates", (internal / "templates" / "index.html").is_file())
    check("static js", (internal / "static" / "js" / "app.js").is_file())
    check("static css", (internal / "static" / "css" / "app.css").is_file())
    check("playwright driver node", (internal / "playwright" / "driver" / "node.exe").is_file())
    check("playwright cli.js", (internal / "playwright" / "driver" / "package" / "cli.js").is_file())
    check("playwright browsers.json", (internal / "playwright" / "driver" / "package" / "browsers.json").is_file())
    check("pymorphy3 dicts", (internal / "pymorphy3_dicts_ru").exists())
    build_info = internal / "build_info.json"
    if check("build_info.json", build_info.is_file()):
        try:
            info = json.loads(build_info.read_text(encoding="utf-8"))
            check("build_info version", bool(info.get("app_version")))
        except (OSError, json.JSONDecodeError):
            check("build_info version", False, "невалидный json")


def check_no_secrets_in_bundle():
    """Bundle не должен содержать plaintext секреты пользователя или хардкод токены.

    Сканируются только текстовые файлы разумного размера; бинарники пропускаются —
    искомые паттерны специфичны для известных рисков проекта.
    """
    patterns = {
        "telegram bot token": re.compile(r"\d{8,10}:[A-Za-z0-9_-]{30,}"),
        "livelib password literal": re.compile(r"livelib_password[\"']\s*[:=]\s*[\"'][^\"'\s]{4,}"),
    }
    internal = DIST_DIR / "_internal"
    hits = []
    scan_ext = {".py", ".js", ".html", ".json", ".txt", ".pyc"}
    for file in internal.rglob("*"):
        if not file.is_file() or file.suffix.lower() not in scan_ext:
            continue
        if file.stat().st_size > 5 * 1024 * 1024:
            continue
        try:
            content = file.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        # пользовательские settings никогда не должны попасть в bundle
        if "livelib_password" in content and "settings.json" in file.name:
            hits.append((file.name, "user settings"))
        for name, pattern in patterns.items():
            if pattern.search(content):
                hits.append((file.name, name))
    check("no secrets in bundle", not hits, "; ".join(f"{f}:{n}" for f, n in hits[:5]))


def _http_ok(path, timeout=5):
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{SMOKE_PORT}{path}", timeout=timeout
        ) as resp:
            return resp.status == 200
    except Exception:
        return False


def check_launch_smoke():
    if not EXE.is_file():
        check("launch smoke", False, "exe отсутствует")
        return
    env = dict(os.environ)
    proc = subprocess.Popen(
        [str(EXE)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env,
    )
    try:
        deadline = time.monotonic() + 30
        up = False
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                break
            if _http_ok("/"):
                up = True
                break
            time.sleep(0.5)
        check("exe launches and serves index", up)
        if not up:
            return
        check("api /settings responds", _http_ok("/settings"))
        check("api /queue/state responds", _http_ok("/queue/state"))
        check("api /diagnostics/summary responds", _http_ok("/diagnostics/summary"))
        check("static bindings.js served", _http_ok("/static/js/bindings.js"))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


def check_browser_runtime_offline():
    """Offline-capable browser runtime проверка: driver в bundle валиден,
    манифест читается — без скачивания Chromium из сети."""
    pkg = DIST_DIR / "_internal" / "playwright" / "driver" / "package"
    browsers_json = pkg / "browsers.json"
    if not browsers_json.is_file():
        check("browser runtime manifest", False, "browsers.json отсутствует")
        return
    try:
        data = json.loads(browsers_json.read_text(encoding="utf-8"))
        chromium = next(b for b in data.get("browsers", []) if b.get("name") == "chromium")
        check("browser runtime manifest", bool(chromium.get("revision")))
    except (OSError, json.JSONDecodeError, StopIteration) as exc:
        check("browser runtime manifest", False, str(exc))


def main():
    if not DIST_DIR.exists():
        print("[smoke] dist отсутствует — сначала выполните сборку")
        return 1
    check_bundle_completeness()
    check_no_secrets_in_bundle()
    check_browser_runtime_offline()
    check_launch_smoke()
    if FAILURES:
        print(f"[smoke] FAILURES: {len(FAILURES)} — {FAILURES}")
        return 1
    print("[smoke] все проверки пройдены")
    return 0


if __name__ == "__main__":
    sys.exit(main())
