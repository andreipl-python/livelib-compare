"""Публикация релиза LiveLib Compare в GitHub Releases.

Пайплайн:
1. build.py — полная сборка exe с offline gate (без прямого вызова PyInstaller);
2. компиляция установщика Inno Setup (ISCC);
3. git commit версии + tag vX.Y.Z (если ещё не созданы);
4. создание GitHub release и загрузка setup.exe — через gh CLI
   либо напрямую через API с GITHUB_TOKEN.

Использование:
    python release.py              — полный пайплайн
    python release.py --installer  — только сборка exe + установщика
    python release.py --publish    — только публикация уже собранного installer
"""

import json
import os
import re
import subprocess
import sys
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(BASE_DIR)
GITHUB_REPO = "andreipl-python/livelib-compare"

ISCC_CANDIDATES = [
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "InnoSetup7", "ISCC.exe"),
    os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "Inno Setup 6", "ISCC.exe"),
    os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Inno Setup 6", "ISCC.exe"),
    os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Inno Setup 7", "ISCC.exe"),
    os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "Inno Setup 7", "ISCC.exe"),
]


def run(cmd, cwd=BASE_DIR, capture=False):
    print("[release]", " ".join(str(c) for c in cmd))
    return subprocess.run(
        cmd, cwd=cwd, capture_output=capture, text=True, check=True
    )


def read_version():
    src = open(os.path.join(BASE_DIR, "config.py"), encoding="utf-8").read()
    return re.search(r'APP_VERSION = "([^"]+)"', src).group(1)


def find_iscc():
    for path in ISCC_CANDIDATES:
        if os.path.exists(path):
            return path
    raise RuntimeError(
        "Inno Setup 6 не найден: установите jrsoftware.org/isdl.php "
        "или положите ISCC.exe в стандартный каталог"
    )


def build_exe():
    run([sys.executable, "build.py"])


def build_installer():
    run([find_iscc(), "installer.iss"])
    version = read_version()
    installer = os.path.join(
        BASE_DIR, "dist", f"LiveLibCompare-{version}-setup.exe"
    )
    if not os.path.exists(installer):
        raise RuntimeError(f"установщик не создан: {installer}")
    print("[release] installer ok:", installer)
    return installer


def git_tag(version):
    """Коммит версии и annotated tag, если их ещё нет."""
    tag = f"v{version}"
    existing = subprocess.run(
        ["git", "tag", "-l", tag], cwd=REPO_ROOT, capture_output=True, text=True
    ).stdout.strip()
    if existing:
        print(f"[release] tag {tag} уже существует")
        return tag
    # версионные правки build.py фиксируем отдельным коммитом
    subprocess.run(
        ["git", "add", "Base/config.py", "Base/installer.iss"], cwd=REPO_ROOT, check=True
    )
    diff = subprocess.run(
        ["git", "diff", "--cached", "--quiet"], cwd=REPO_ROOT
    )
    if diff.returncode != 0:
        run(["git", "commit", "-m", f"Версия {version}"], cwd=REPO_ROOT)
    run(["git", "tag", "-a", tag, "-m", f"LiveLib Compare {version}"], cwd=REPO_ROOT)
    print(f"[release] tag {tag} создан (push выполнит publish)")
    return tag


def find_gh():
    """gh CLI из PATH или пользовательского каталога установки."""
    import shutil

    if shutil.which("gh"):
        return "gh"
    local = os.path.join(
        os.environ.get("LOCALAPPDATA", ""), "Programs", "ghcli", "bin", "gh.exe"
    )
    if os.path.exists(local):
        return local
    return None


def gh_cli_available():
    gh = find_gh()
    if not gh:
        return False
    try:
        subprocess.run([gh, "--version"], capture_output=True, check=True)
        return True
    except (OSError, subprocess.CalledProcessError):
        return False


def publish_with_gh(tag, installer):
    notes = f"LiveLib Compare {tag.lstrip('v')} — установщик Windows."
    gh = find_gh() or "gh"
    try:
        run(
            [
                gh, "release", "create", tag, installer,
                "--repo", GITHUB_REPO,
                "--title", f"LiveLib Compare {tag.lstrip('v')}",
                "--notes", notes,
            ],
            cwd=REPO_ROOT,
        )
    except subprocess.CalledProcessError:
        # релиз с таким тегом уже существует (например, создан при прошлой
        # попытке, оборвавшейся на загрузке) — просто загружаем файл в него
        print(f"[release] релиз {tag} уже существует, загружаю файл в него")
        run(
            [
                gh, "release", "upload", tag, installer,
                "--repo", GITHUB_REPO,
                "--clobber",
            ],
            cwd=REPO_ROOT,
        )


def _github_api(method, url, token, data=None, binary=None, content_type=None):
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "LiveLibCompare-release",
    }
    body = None
    if binary is not None:
        body = binary
        headers["Content-Type"] = content_type or "application/octet-stream"
    elif data is not None:
        body = json.dumps(data).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=120) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def publish_with_token(tag, installer):
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        raise RuntimeError(
            "ни gh CLI, ни GITHUB_TOKEN не доступны — публикация невозможна"
        )
    version = tag.lstrip("v")
    release = _github_api(
        "POST",
        f"https://api.github.com/repos/{GITHUB_REPO}/releases",
        token,
        data={
            "tag_name": tag,
            "name": f"LiveLib Compare {version}",
            "body": f"LiveLib Compare {version} — установщик Windows.",
        },
    )
    upload_url = release["upload_url"].split("{")[0]
    name = os.path.basename(installer)
    with open(installer, "rb") as fh:
        _github_api(
            "POST",
            f"{upload_url}?name={urllib.request.quote(name)}",
            token,
            binary=fh.read(),
            content_type="application/octet-stream",
        )
    print("[release] asset загружен:", name)


def push_refs(tag):
    """Лёгкий пуш коммитов и тега — работает и через медленную сеть."""
    run(["git", "push", "origin", "main"], cwd=REPO_ROOT)
    run(["git", "push", "origin", tag], cwd=REPO_ROOT)


def cleanup_build_outputs():
    """Убирает регенерируемые артефакты сборки после успешной публикации.

    Установщик к этому моменту уже на GitHub — локальные build/ и dist/
    только ломают инвариант чистоты дерева
    (test_no_stray_build_artifacts_in_tree). Вызывается строго после
    успешной загрузки: при падении публикации артефакты остаются
    для повторной попытки.
    """
    import shutil
    for name in ("build", "dist"):
        path = os.path.join(BASE_DIR, name)
        if os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)
            print(f"[release] убрано Base/{name} — пересоздаётся сборкой, "
                  "установщик доступен в GitHub Releases")


def publish(tag, installer):
    push_refs(tag)
    if gh_cli_available():
        publish_with_gh(tag, installer)
    else:
        publish_with_token(tag, installer)
    print(f"[release] опубликовано: https://github.com/{GITHUB_REPO}/releases/tag/{tag}")
    cleanup_build_outputs()


def main():
    args = set(sys.argv[1:])
    installer = None
    if "--publish" not in args:
        build_exe()
        installer = build_installer()
    else:
        version = read_version()
        installer = os.path.join(
            BASE_DIR, "dist", f"LiveLibCompare-{version}-setup.exe"
        )
    if "--installer" in args:
        return
    version = read_version()
    tag = git_tag(version)
    if "--publish" in args:
        publish(tag, installer)
    else:
        # только лёгкий пуш: загрузка 49 МБ установщика через медленную сеть
        # (VPN) надолго подвисает — публикация выполняется отдельной командой
        # `release.py --publish` в быстрой сети
        push_refs(tag)
        print(
            "[release] сборка и пуш готовы; публикация (загрузка установщика): "
            "venv312\\Scripts\\python.exe Base\\release.py --publish"
        )


if __name__ == "__main__":
    main()
