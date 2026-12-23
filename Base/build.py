# -*- coding: utf-8 -*-
"""Единый build script LiveLibCompare (LLC-077).

Одна команда воспроизводимой сборки:

    venv312/Scripts/python.exe Base/build.py            # полная сборка с проверками
    venv312/Scripts/python.exe Base/build.py --skip-tests   # без offline suite

Этапы:
1. pre-build: консистентность версии (config.APP_VERSION — единственный источник),
   compileall всего package, структурные spec-тесты, опционально быстрый offline suite;
2. PyInstaller onedir build по LiveLibCompare.spec;
3. post-build: exe/_internal/templates/static/playwright driver существуют,
   build_info.json (version+timestamp+schema) записывается в dist для диагностики.

Старые build artifacts (прежние onefile exe) не удаляются — см. риски backlog.
"""

import argparse
import compileall
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
SPEC = BASE_DIR / "LiveLibCompare.spec"
DIST_DIR = BASE_DIR / "dist" / "LiveLibCompare"
VENV_PYTHON = PROJECT_ROOT / "venv312" / "Scripts" / "python.exe"

BUILD_INFO_SCHEMA_VERSION = 1


def get_app_version():
    """Читает единственный источник версии — config.APP_VERSION (regex без import side effects)."""
    src = (BASE_DIR / "config.py").read_text(encoding="utf-8")
    match = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', src, re.M)
    if not match:
        raise RuntimeError("APP_VERSION не найден в config.py")
    return match.group(1)


def validate_version(version):
    """Семантическая версия X.Y.Z — защита от ручной рассинхронизации."""
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise RuntimeError(f"APP_VERSION '{version}' не соответствует X.Y.Z")
    return version


def compute_version_bump(current, part):
    """Чистая логика инкремента semver — вынесена для offline-тестов."""
    major, minor, patch = (int(x) for x in current.split("."))
    if part == "minor":
        minor, patch = minor + 1, 0
    elif part == "major":
        major, minor, patch = major + 1, 0, 0
    else:
        patch += 1
    return f"{major}.{minor}.{patch}"


def bump_version(part="patch", config_path=None, iss_path=None):
    """Инкремент версии при сборке: каждая сборка получает новый номер.

    Обновляет оба носителя версии атомарно по смыслу контракта
    test_distribution: config.APP_VERSION (единственный источник) и
    installer.iss #define AppVersion. LF endings сохраняются.
    """
    config_path = config_path or BASE_DIR / "config.py"
    iss_path = iss_path or BASE_DIR / "installer.iss"
    src = config_path.read_text(encoding="utf-8")
    match = re.search(r'^(APP_VERSION\s*=\s*")(\d+\.\d+\.\d+)(")', src, re.M)
    if not match:
        raise RuntimeError("APP_VERSION не найден в config.py для bump")
    old_version = match.group(2)
    new_version = compute_version_bump(old_version, part)

    new_src = src[:match.start()] + match.group(1) + new_version + match.group(3) + src[match.end():]
    config_path.write_text(new_src, encoding="utf-8", newline="\n")

    iss = iss_path.read_text(encoding="utf-8")
    new_iss, count = re.subn(
        r'(#define AppVersion ")\d+\.\d+\.\d+(")',
        r"\g<1>" + new_version + r"\g<2>",
        iss,
    )
    if count:
        iss_path.write_text(new_iss, encoding="utf-8", newline="\n")

    print(f"[build] версия увеличена: {old_version} -> {new_version}")
    return new_version


def python_executable():
    """Интерпретатор сборки: venv312 если есть, иначе текущий."""
    return str(VENV_PYTHON) if VENV_PYTHON.exists() else sys.executable


def run_step(label, cmd, cwd=BASE_DIR):
    print(f"[build] {label}…", flush=True)
    result = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True)
    if result.returncode != 0:
        print(result.stdout[-2000:])
        print(result.stderr[-2000:])
        raise RuntimeError(f"шаг '{label}' завершился с кодом {result.returncode}")
    return result


def pre_build_checks(skip_tests):
    version = validate_version(get_app_version())
    print(f"[build] версия приложения: {version}")

    # compileall: синтаксис всего runtime кода до дорогой сборки
    if not compileall.compile_dir(str(BASE_DIR / "livelib_compare"), quiet=2, force=True):
        raise RuntimeError("compileall: синтаксические ошибки в livelib_compare")
    for module in ("app.py", "config.py", "browser.py", "tasks.py", "tray.py", "updater.py", "appwindow.py", "single_instance.py", "release.py"):
        if not compileall.compile_file(str(BASE_DIR / module), quiet=2, force=True):
            raise RuntimeError(f"compileall: синтаксическая ошибка в {module}")
    print("[build] compileall ok")

    # структурные проверки spec — быстрые, без браузера
    py = python_executable()
    run_step(
        "structural spec tests",
        [py, "-m", "pytest", "tests/offline/test_build_spec.py", "-q",
         "--no-header", "-x"],
        cwd=PROJECT_ROOT,
    )
    print("[build] spec structural tests ok")

    if not skip_tests:
        run_step(
            "offline suite",
            [py, "-m", "pytest", "tests/offline", "-q",
             "--ignore=tests/offline/test_live_readonly_regression.py", "-x",
             "--no-header"],
            cwd=PROJECT_ROOT,
        )
        print("[build] offline suite ok")
    return version


def run_pyinstaller():
    py = python_executable()
    run_step(
        "PyInstaller onedir build",
        [py, "-m", "PyInstaller", str(SPEC.name), "--clean", "--noconfirm"],
    )


def bundle_extension():
    """Chrome-расширение fantlab-импорта — часть продукта: кладём рядом с exe,
    чтобы Архивариус получил всё одним установщиком (23.12.2026).
    Установка: chrome://extensions → режим разработчика → загрузить
    распакованное → папка extension в установленной программе.
    """
    import shutil

    src_dir = BASE_DIR.parent / "extension"
    dst_dir = DIST_DIR / "extension"
    if not (src_dir / "manifest.json").exists():
        raise RuntimeError("extension/manifest.json отсутствует в репозитории")
    # overwrite без удаления папки: destructive cleanup в build script
    # запрещён (test_build_script), а состав файлов расширения стабилен
    shutil.copytree(src_dir, dst_dir, dirs_exist_ok=True)
    print(f"[build] расширение fantlab-импорта -> {dst_dir}")


def post_build_checks(version):
    exe = DIST_DIR / "LiveLibCompare.exe"
    internal = DIST_DIR / "_internal"
    errors = []
    if not (DIST_DIR / "extension" / "manifest.json").exists():
        errors.append("extension/manifest.json отсутствует в дистрибутиве")
    if not exe.exists():
        errors.append("LiveLibCompare.exe отсутствует")
    for required in ("templates/index.html", "static/js/app.js", "static/css/app.css"):
        if not (internal / required).exists():
            errors.append(f"_internal/{required} отсутствует")
    if not (internal / "playwright").exists():
        errors.append("_internal/playwright отсутствует")
    if not (internal / "pymorphy3").exists():
        errors.append("_internal/pymorphy3 отсутствует")
    if errors:
        raise RuntimeError("post-build проверки: " + "; ".join(errors))

    # build metadata для диагностики и version consistency
    info = {
        "schema_version": BUILD_INFO_SCHEMA_VERSION,
        "app_version": version,
        "built_at": datetime.now(timezone.utc).isoformat(),
        "build_type": "onedir",
    }
    (internal / "build_info.json").write_text(
        json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"[build] post-build ok: {exe}")
    return exe


def package_zip(version):
    """Portable ZIP distribution (LLC-078): onedir content под папкой LiveLibCompare/.

    User-local data separation уже обеспечен (LOCALAPPDATA paths) — ZIP можно
    распаковать куда угодно, включая перенос на другую машину без установки.
    """
    import zipfile

    if not DIST_DIR.exists():
        raise RuntimeError("dist отсутствует — сначала выполните сборку")
    zip_name = f"LiveLibCompare-{version}-portable.zip"
    zip_path = BASE_DIR / "dist" / zip_name
    if zip_path.exists():
        zip_path.unlink()  # пересоздание СВОЕГО artifact — не destructive cleanup
    count = 0
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file in sorted(DIST_DIR.rglob("*")):
            if file.is_file():
                arcname = Path("LiveLibCompare") / file.relative_to(DIST_DIR)
                zf.write(file, str(arcname))
                count += 1
    size_mb = zip_path.stat().st_size / 1048576
    print(f"[build] portable zip: {zip_path.name} ({count} файлов, {size_mb:.1f} МБ)")
    return zip_path


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build LiveLibCompare onedir")
    parser.add_argument("--skip-tests", action="store_true",
                        help="пропустить offline suite (spec tests всегда выполняются)")
    parser.add_argument("--check-only", action="store_true",
                        help="только pre-build проверки без сборки")
    parser.add_argument("--zip", action="store_true",
                        help="упаковать portable ZIP после сборки")
    parser.add_argument("--zip-only", action="store_true",
                        help="только упаковать существующий dist в ZIP без пересборки")
    parser.add_argument("--skip-smoke", action="store_true",
                        help="пропустить post-build smoke tests (LLC-080)")
    parser.add_argument("--bump", choices=["patch", "minor", "major", "none"],
                        default="patch",
                        help="инкремент версии перед сборкой (по умолчанию patch; "
                             "none — оставить текущую)")
    args = parser.parse_args(argv)

    # версия увеличивается только при реальной сборке — check-only и zip-only
    # не должны менять исходники
    if args.bump != "none" and not args.check_only and not args.zip_only:
        bump_version(args.bump)

    version = pre_build_checks(skip_tests=args.skip_tests)
    if args.check_only:
        print("[build] check-only: проверки пройдены, сборка не выполнялась")
        return 0
    if args.zip_only:
        package_zip(version)
        return 0
    run_pyinstaller()
    bundle_extension()
    post_build_checks(version)
    if not args.skip_smoke:
        # post-build smoke (LLC-080): запуск exe, endpoints, secrets, browser runtime
        run_step("post-build smoke", [python_executable(), str(BASE_DIR / "postbuild_smoke.py")])
    if args.zip:
        package_zip(version)
    print("[build] сборка завершена успешно")
    return 0


if __name__ == "__main__":
    sys.exit(main())
