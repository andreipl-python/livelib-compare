"""Управление локальным Chromium runtime для Playwright.

Модуль не выполняет установку или запуск браузера при импорте. Он связывает
revision Chromium с установленной версией Playwright, проверяет целостность
installation и выполняет контролируемый repair без удаления чужих файлов.
"""

import importlib.metadata
import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, replace
from datetime import datetime, timezone

from diagnostics_store import (
    EVENT_TYPE_CHROMIUM_DOWNLOAD_FAILED,
    EVENT_TYPE_CHROMIUM_RUNTIME_INSTALL_RETRY,
    EVENT_TYPE_CHROMIUM_RUNTIME_INSTALL_STARTED,
    EVENT_TYPE_CHROMIUM_RUNTIME_MISSING,
    EVENT_TYPE_CHROMIUM_RUNTIME_VERIFIED,
    EVENT_TYPE_CHROMIUM_VERIFICATION_FAILED,
)


STATE_MISSING = "missing"
STATE_INSTALLING = "installing"
STATE_VERIFIED = "verified"
STATE_FAILED = "failed"

RUNTIME_MANIFEST_NAME = "livelib-runtime-manifest.json"
INSTALL_MARKER = "INSTALLATION_COMPLETE"


@dataclass(frozen=True)
class BrowserRuntimeManifest:
    """Совместимая пара Playwright/Chromium из manifest самого Playwright."""

    playwright_version: str
    chromium_revision: str
    browser_version: str
    source_path: str

    def to_dict(self):
        return {
            "playwright_version": self.playwright_version,
            "chromium_revision": self.chromium_revision,
            "browser_version": self.browser_version,
            "source_path": self.source_path,
        }


@dataclass(frozen=True)
class BrowserRuntimeStatus:
    """Наблюдаемое состояние локального browser runtime."""

    state: str
    browsers_path: str
    manifest: BrowserRuntimeManifest
    chromium_dir: str
    headless_shell_dir: str
    chromium_executable: str | None = None
    headless_shell_executable: str | None = None
    verification_errors: tuple[str, ...] = ()
    error_category: str | None = None
    message: str | None = None

    def to_dict(self):
        return {
            "state": self.state,
            "browsers_path": self.browsers_path,
            "manifest": self.manifest.to_dict(),
            "chromium_dir": self.chromium_dir,
            "headless_shell_dir": self.headless_shell_dir,
            "chromium_executable": self.chromium_executable,
            "headless_shell_executable": self.headless_shell_executable,
            "verification_errors": list(self.verification_errors),
            "error_category": self.error_category,
            "message": self.message,
        }


class BrowserRuntimeError(RuntimeError):
    """Понятная ошибка подготовки browser runtime."""

    def __init__(self, message, category, status=None):
        super().__init__(message)
        self.category = category
        self.status = status


class BrowserRuntimeManager:
    """Проверка, установка, verification и repair совместимого Chromium."""

    def __init__(
        self,
        browsers_path=None,
        manifest=None,
        diagnostics_store=None,
        command_runner=None,
        launch_verifier=None,
        platform_name=None,
    ):
        if browsers_path is None:
            from config import BROWSERS_PATH

            browsers_path = BROWSERS_PATH
        self.browsers_path = os.path.abspath(str(browsers_path))
        self.manifest = manifest or load_playwright_manifest()
        self.diagnostics_store = diagnostics_store
        self.command_runner = command_runner or self._run_install_command
        self.launch_verifier = launch_verifier or self._verify_launch_with_playwright
        self.platform_name = platform_name or sys.platform
        self._lock = threading.RLock()
        self._last_status = None
        self._launch_verified_fingerprint = None
        self._reset_installer_output_state()

    def _reset_installer_output_state(self):
        """Сбрасывает временное состояние разбора вывода установщика."""
        self._installer_output_tail = deque(maxlen=30)
        self._download_attempts = {}
        self._active_download_title = None
        self._reported_retry_attempts = set()
        self._last_reported_percent = None

    def _runtime_error(self, category, detail, status=None):
        """Создаёт ошибку с понятным пользователю объяснением и техническими деталями."""
        detail = str(detail)
        if category == "network_failed":
            message = (
                "Не удалось скачать Chromium из-за проблемы сети или сервера загрузки. "
                "Проверьте подключение к интернету, прокси и антивирус, затем повторите операцию. "
                f"Технические детали: {detail}"
            )
        elif category == "write_failed":
            message = (
                "Не удалось записать файлы Chromium на диск. "
                f"Проверьте свободное место и доступ к папке {self.browsers_path}, затем повторите операцию. "
                f"Технические детали: {detail}"
            )
        elif category == "verification_failed":
            message = (
                "Chromium скачан, но его файлы не прошли проверку. "
                "Приложение попробует восстановить установку при следующем запуске. "
                f"Технические детали: {detail}"
            )
        elif category == "launch_verification_failed":
            message = (
                "Chromium установлен, но не запускается. Возможно, файлы повреждены, "
                "запуск блокирует антивирус или отсутствует системный компонент. "
                f"Технические детали: {detail}"
            )
        elif category == "repair_quarantine_failed":
            message = (
                "Не удалось переместить повреждённые файлы Chromium в карантин. "
                "Закройте окна браузера и проверьте, не блокирует ли файлы антивирус. "
                f"Технические детали: {detail}"
            )
        elif category == "installer_start_failed":
            message = (
                "Не удалось запустить встроенный установщик Chromium. "
                "Возможно, установка приложения повреждена. "
                f"Технические детали: {detail}"
            )
        elif category == "runtime_error":
            message = (
                "Произошла непредвиденная ошибка при подготовке Chromium. "
                "Функции приложения, которым браузер не нужен, продолжат работать. "
                f"Технические детали: {detail}"
            )
        else:
            message = (
                "Не удалось скачать или установить Chromium. Повторите операцию позже. "
                f"Технические детали: {detail}"
            )
        return BrowserRuntimeError(message, category, status or self._last_status)

    def _classify_install_failure(self):
        """Определяет наиболее полезную категорию отказа по выводу установщика."""
        output = "\n".join(self._installer_output_tail).lower()
        network_markers = (
            "network", "econn", "etimedout", "timeout", "timed out", "dns",
            "enotfound", "certificate", "ssl", "socket", "connection",
            "error: get", "server returned", "502", "503", "504",
        )
        write_markers = (
            "enoent", "eacces", "eperm", "permission", "access is denied",
            "access denied", "no space", "enospc", "disk full", "write failed",
            "mkdir", "rename", "unzip", "extract", "zip end", "invalid zip",
        )
        if any(marker in output for marker in network_markers):
            return "network_failed"
        if any(marker in output for marker in write_markers):
            return "write_failed"
        return "download_failed"

    @property
    def state(self):
        if self._last_status is None:
            return STATE_MISSING
        return self._last_status.state

    @property
    def chromium_dir(self):
        return os.path.join(self.browsers_path, f"chromium-{self.manifest.chromium_revision}")

    @property
    def headless_shell_dir(self):
        return os.path.join(
            self.browsers_path,
            f"chromium_headless_shell-{self.manifest.chromium_revision}",
        )

    def inspect(self):
        """Проверяет installation на диске и возвращает verified/missing статус."""
        chromium_executable, chromium_errors = self._inspect_component(
            "chromium", self.chromium_dir
        )
        shell_executable, shell_errors = self._inspect_component(
            "chromium_headless_shell", self.headless_shell_dir
        )
        errors = tuple(chromium_errors + shell_errors)
        state = STATE_VERIFIED if not errors else STATE_MISSING
        message = (
            "совместимый Chromium runtime проверен"
            if not errors
            else "совместимый Chromium runtime отсутствует или повреждён"
        )
        status = BrowserRuntimeStatus(
            state=state,
            browsers_path=self.browsers_path,
            manifest=self.manifest,
            chromium_dir=self.chromium_dir,
            headless_shell_dir=self.headless_shell_dir,
            chromium_executable=chromium_executable,
            headless_shell_executable=shell_executable,
            verification_errors=errors,
            message=message,
        )
        self._last_status = status
        return status

    def ensure_ready(self, progress_callback=None, verify_launch=False):
        """Возвращает verified runtime, при необходимости выполняя install/repair.

        Повреждённые component directories не удаляются. Они переименовываются в
        quarantine рядом с browser cache, поэтому посторонние файлы сохраняются.
        """
        with self._lock:
            started = time.monotonic()
            initial = self.inspect()
            launch_failure = None
            if initial.state == STATE_VERIFIED:
                if verify_launch and self._launch_verified_fingerprint != self._launch_fingerprint(initial):
                    if progress_callback:
                        self._safe_progress(
                            progress_callback,
                            "[*] Проверяю запуск установленного Chromium...",
                        )
                    try:
                        self.launch_verifier(10000)
                    except Exception as exc:
                        launch_failure = exc
                    else:
                        self._launch_verified_fingerprint = self._launch_fingerprint(initial)
                if launch_failure is None:
                    self._write_runtime_manifest(initial)
                    return initial
                self._emit_event(
                    EVENT_TYPE_CHROMIUM_VERIFICATION_FAILED,
                    stage="verify",
                    result="failed",
                    error_category="launch_verification_failed",
                    message=(
                        f"Chromium найден, но не запускается: {launch_failure}; "
                        "будет выполнено восстановление установки"
                    ),
                    context=self._status_context(initial),
                )
                if progress_callback:
                    self._safe_progress(
                        progress_callback,
                        "[!] Chromium найден, но не запускается. Начинаю восстановление...",
                    )

            if progress_callback:
                self._safe_progress(
                    progress_callback,
                    "[*] Требуется установка или восстановление Chromium (около 110 МБ). Обычно это выполняется один раз...",
                )
            self._transition(
                STATE_INSTALLING,
                initial,
                message="установка или восстановление Chromium выполняется",
            )
            if initial.state != STATE_VERIFIED:
                self._emit_event(
                    EVENT_TYPE_CHROMIUM_RUNTIME_MISSING,
                    stage="inspect",
                    result="missing",
                    message=initial.message,
                    context=self._status_context(initial),
                )
            self._emit_event(
                EVENT_TYPE_CHROMIUM_RUNTIME_INSTALL_STARTED,
                stage="install",
                result="started",
                message="запущена установка совместимого Chromium",
                context=self._status_context(initial),
            )

            try:
                self._reset_installer_output_state()
                self._quarantine_invalid_components(
                    force=launch_failure is not None,
                    progress_callback=progress_callback,
                )
                command, env = self._install_command()
                if progress_callback:
                    self._safe_progress(
                        progress_callback,
                        "[*] Запускаю установщик Chromium...",
                    )
                return_code = self.command_runner(
                    command,
                    env,
                    lambda line: self._handle_installer_output(line, progress_callback),
                )
                if return_code != 0:
                    detail = f"установщик Chromium завершился с кодом {return_code}"
                    category = self._classify_install_failure()
                    raise self._runtime_error(category, detail)

                if progress_callback:
                    self._safe_progress(
                        progress_callback,
                        "[*] Загрузка файлов завершена. Проверяю целостность установки...",
                    )
                installed = self.inspect()
                if installed.state != STATE_VERIFIED:
                    detail = "Chromium установлен не полностью: " + ", ".join(installed.verification_errors)
                    raise self._runtime_error("verification_failed", detail, installed)

                if verify_launch:
                    if progress_callback:
                        self._safe_progress(
                            progress_callback,
                            "[*] Проверяю запуск Chromium...",
                        )
                    try:
                        self.launch_verifier(10000)
                    except Exception as exc:
                        detail = f"Chromium найден, но не запускается: {exc}"
                        raise self._runtime_error("launch_verification_failed", detail, installed)
                    self._launch_verified_fingerprint = self._launch_fingerprint(installed)

                duration_ms = round((time.monotonic() - started) * 1000)
                verified = replace(
                    installed,
                    state=STATE_VERIFIED,
                    message="совместимый Chromium runtime установлен и проверен",
                )
                self._last_status = verified
                self._write_runtime_manifest(verified)
                self._emit_event(
                    EVENT_TYPE_CHROMIUM_RUNTIME_VERIFIED,
                    stage="verify",
                    result="verified",
                    duration_ms=duration_ms,
                    message=verified.message,
                    context=self._status_context(verified),
                )
                if progress_callback:
                    self._safe_progress(progress_callback, "[+] Браузер установлен и проверен!")
                return verified
            except BrowserRuntimeError as exc:
                failed = self._mark_failed(exc)
                exc.status = failed
                raise exc
            except Exception as exc:
                error = self._runtime_error(
                    "runtime_error",
                    f"не удалось подготовить Chromium runtime: {exc}",
                )
                error.status = self._mark_failed(error)
                raise error

    def verify_launch(self, timeout_ms=10000):
        """Выполняет локальный smoke launch Chromium без открытия LiveLib."""
        status = self.inspect()
        if status.state != STATE_VERIFIED:
            raise BrowserRuntimeError(
                "launch verification невозможна: Chromium runtime не установлен",
                "verification_failed",
                status,
            )
        try:
            self.launch_verifier(timeout_ms)
        except Exception as exc:
            error = self._runtime_error(
                "launch_verification_failed",
                f"Chromium найден, но не запускается: {exc}",
                status,
            )
            error.status = self._mark_failed(error)
            raise error
        self._launch_verified_fingerprint = self._launch_fingerprint(status)
        return status

    def _launch_fingerprint(self, status):
        def file_fingerprint(path):
            try:
                stat = os.stat(path)
            except (OSError, TypeError):
                return None
            return stat.st_size, stat.st_mtime_ns

        return (
            status.manifest.playwright_version,
            status.manifest.chromium_revision,
            status.chromium_executable,
            file_fingerprint(status.chromium_executable),
            status.headless_shell_executable,
            file_fingerprint(status.headless_shell_executable),
        )

    def _component_candidates(self, component):
        if component == "chromium":
            if self.platform_name == "win32":
                return (os.path.join("chrome-win64", "chrome.exe"),)
            if self.platform_name == "darwin":
                return (
                    "chrome",
                    "Chromium",
                    "Google Chrome for Testing",
                )
            return (os.path.join("chrome-linux", "chrome"), "chrome")
        if self.platform_name == "win32":
            return (
                os.path.join(
                    "chrome-headless-shell-win64",
                    "chrome-headless-shell.exe",
                ),
            )
        return (
            os.path.join("chrome-headless-shell-linux", "chrome-headless-shell"),
            "chrome-headless-shell",
        )

    def _inspect_component(self, component, directory):
        prefix = "chromium" if component == "chromium" else "headless_shell"
        errors = []
        executable = None
        if not os.path.isdir(directory):
            errors.append(f"{prefix}_directory_missing")
        else:
            marker_path = os.path.join(directory, INSTALL_MARKER)
            if not os.path.isfile(marker_path):
                errors.append(f"{prefix}_installation_incomplete")
            executable = self._find_executable(directory, self._component_candidates(component))
            if executable is None:
                errors.append(f"{prefix}_executable_missing")
            else:
                try:
                    if os.path.getsize(executable) == 0:
                        errors.append(f"{prefix}_executable_empty")
                except OSError:
                    errors.append(f"{prefix}_executable_unreadable")
        return executable, errors

    def _find_executable(self, directory, candidates):
        for candidate in candidates:
            preferred = os.path.join(directory, candidate)
            if os.path.isfile(preferred):
                return preferred
        # Для платформ с известным относительным путём deep fallback не используется:
        # случайный чужой файл с именем chrome.exe не должен делать installation valid.
        # Deep search нужен только для platform layouts, где известно лишь имя binary.
        if any(os.path.dirname(item) for item in candidates):
            return None
        candidate_names = {os.path.basename(item).lower() for item in candidates}
        base_depth = directory.count(os.sep)
        for root, dirs, files in os.walk(directory):
            if root.count(os.sep) - base_depth >= 4:
                dirs[:] = []
                continue
            dirs.sort()
            for filename in sorted(files):
                if filename.lower() in candidate_names:
                    return os.path.join(root, filename)
        return None

    def _install_command(self):
        from playwright._impl._driver import get_driver_env

        node_exe, cli_js = compute_runtime_driver_paths()
        env = get_driver_env()
        env["PLAYWRIGHT_BROWSERS_PATH"] = self.browsers_path
        # Стандартный GC Playwright может удалить browser directories, которые
        # не принадлежат текущей установке. Runtime manager запрещает такой GC,
        # потому что чужие файлы нельзя удалять даже при повторной установке.
        env["PLAYWRIGHT_SKIP_BROWSER_GC"] = "1"
        return [str(node_exe), str(cli_js), "install", "chromium"], env

    def _run_install_command(self, command, env, output_callback):
        try:
            proc = subprocess.Popen(
                command,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
        except OSError as exc:
            raise self._runtime_error(
                "installer_start_failed",
                f"не удалось запустить установщик Chromium: {exc}",
            )
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            line = raw_line.decode("utf-8", errors="ignore").strip()
            if line:
                output_callback(line)
        return proc.wait()

    def _handle_installer_output(self, line, progress_callback):
        """Преобразует технический вывод установщика в понятные события задачи."""
        line = re.sub(r"\x1b\[[0-9;]*m", "", str(line)).strip()
        if not line:
            return
        self._installer_output_tail.append(line)

        download_match = re.match(r"(?i)^downloading\s+(.+?)(?:\s+from\s+\S+.*)?$", line)
        if download_match and not re.search(r"(\d+)%", line):
            title = download_match.group(1).strip()
            normalized_title = title.lower()
            attempt = self._download_attempts.get(normalized_title, 0) + 1
            self._download_attempts[normalized_title] = attempt
            self._active_download_title = normalized_title
            self._last_reported_percent = None
            label = self._component_label(title)
            should_report = True
            if attempt == 1:
                message = f"[*] Скачиваю компонент: {label}..."
            else:
                message = (
                    f"[!] Загрузка не завершилась. Повторяю попытку {attempt} из 5 "
                    f"для компонента «{label}»..."
                )
                retry_key = (normalized_title, attempt)
                should_report = retry_key not in self._reported_retry_attempts
                if should_report:
                    self._reported_retry_attempts.add(retry_key)
                    self._emit_install_retry(attempt, label)
            if progress_callback and should_report:
                self._safe_progress(progress_callback, message)
            return

        retry_match = re.search(r"(?i)\battempt\s*#?(\d+)\b", line)
        if retry_match:
            attempt = int(retry_match.group(1))
            key = (self._active_download_title or "unknown", attempt)
            if attempt > 1 and key not in self._reported_retry_attempts:
                self._reported_retry_attempts.add(key)
                label = self._component_label(self._active_download_title or "Chromium")
                message = (
                    f"[!] Загрузка не завершилась. Повторяю попытку {attempt} из 5 "
                    f"для компонента «{label}»..."
                )
                self._emit_install_retry(attempt, label)
                if progress_callback:
                    self._safe_progress(progress_callback, message)
            return

        if not progress_callback:
            return
        if line.startswith("("):
            return

        size_match = re.search(r"(\d+)%\s+of\s+([\d.]+)\s+MiB", line)
        pct_match = size_match or re.search(r"(\d+)%", line)
        if pct_match:
            pct = int(pct_match.group(1))
            last_pct = self._last_reported_percent
            if pct == last_pct:
                return
            # Не заполняем журнал каждым процентом: реальный установщик выводит
            # примерно десятую часть шкалы, а произвольный вывод ограничиваем шагом 5%.
            if (
                last_pct is not None
                and pct < 100
                and pct > last_pct
                and pct - last_pct < 5
            ):
                return
            self._last_reported_percent = pct
            filled = pct // 5
            bar = "#" * filled + "-" * (20 - filled)
            total_text = f" из {size_match.group(2)} МБ" if size_match else ""
            self._safe_progress(
                progress_callback,
                f"[*] Загрузка: [{bar}] {pct}%{total_text}",
            )
            return

        downloaded_match = re.match(r"(?i)^(.+?)\s+downloaded to\s+.+$", line)
        if downloaded_match:
            title = downloaded_match.group(1).strip()
            label = self._component_label(title)
            self._safe_progress(
                progress_callback,
                f"[+] Загрузка компонента завершена: {label}",
            )
            return

        prefix = "[!]" if re.search(r"(?i)\b(error|failed|failure|exception)\b", line) else "[*]"
        self._safe_progress(progress_callback, f"{prefix} Установщик: {line[:420]}")

    def _component_label(self, title):
        """Возвращает понятное русское название компонента загрузки."""
        lower = str(title).lower()
        if "ffmpeg" in lower:
            return "FFmpeg"
        if "winldd" in lower:
            return "системный компонент Windows"
        if "headless shell" in lower:
            return "фоновая версия Chromium"
        return "Chromium"

    def _emit_install_retry(self, attempt, component):
        """Записывает редкое диагностическое событие повторной попытки загрузки."""
        self._emit_event(
            EVENT_TYPE_CHROMIUM_RUNTIME_INSTALL_RETRY,
            stage="install",
            result="retry",
            message=f"повторная попытка загрузки Chromium: {attempt} из 5",
            context={
                "attempt": attempt,
                "max_attempts": 5,
                "component": component,
                "chromium_revision": self.manifest.chromium_revision,
                "playwright_version": self.manifest.playwright_version,
            },
        )

    def _safe_progress(self, progress_callback, message):
        try:
            progress_callback(message)
        except Exception:
            pass

    def _quarantine_invalid_components(self, force=False, progress_callback=None):
        for component, directory in (
            ("chromium", self.chromium_dir),
            ("chromium_headless_shell", self.headless_shell_dir),
        ):
            if not os.path.lexists(directory):
                continue
            _, errors = self._inspect_component(component, directory)
            if not force and not errors:
                continue
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
            target = os.path.join(
                self.browsers_path,
                f"livelib-quarantine-{os.path.basename(directory)}-{stamp}-{uuid.uuid4().hex[:8]}",
            )
            if progress_callback:
                self._safe_progress(
                    progress_callback,
                    "[*] Перемещаю повреждённые файлы Chromium в карантин перед восстановлением...",
                )
            try:
                os.rename(directory, target)
            except OSError as exc:
                raise self._runtime_error(
                    "repair_quarantine_failed",
                    f"не удалось переместить повреждённую установку в карантин: {exc}",
                )

    def _transition(self, state, base_status, message=None, error_category=None):
        self._last_status = replace(
            base_status,
            state=state,
            message=message,
            error_category=error_category,
        )
        return self._last_status

    def _mark_failed(self, error):
        base = error.status or self._last_status or self.inspect()
        failed = replace(
            base,
            state=STATE_FAILED,
            error_category=error.category,
            message=str(error),
        )
        self._last_status = failed
        event_type = (
            EVENT_TYPE_CHROMIUM_DOWNLOAD_FAILED
            if error.category in {"download_failed", "network_failed", "write_failed", "installer_start_failed"}
            else EVENT_TYPE_CHROMIUM_VERIFICATION_FAILED
        )
        self._emit_event(
            event_type,
            stage="install" if event_type == EVENT_TYPE_CHROMIUM_DOWNLOAD_FAILED else "verify",
            result="failed",
            error_category=error.category,
            message=str(error),
            context=self._status_context(failed),
        )
        return failed

    def _status_context(self, status):
        return {
            "browsers_path": status.browsers_path,
            "playwright_version": status.manifest.playwright_version,
            "chromium_revision": status.manifest.chromium_revision,
            "browser_version": status.manifest.browser_version,
            "chromium_dir": status.chromium_dir,
            "headless_shell_dir": status.headless_shell_dir,
            "verification_errors": list(status.verification_errors),
            "state": status.state,
        }

    def _write_runtime_manifest(self, status):
        payload = {
            "schema_version": 1,
            "verified_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
            "state": status.state,
            "playwright_version": status.manifest.playwright_version,
            "chromium_revision": status.manifest.chromium_revision,
            "browser_version": status.manifest.browser_version,
            "chromium_dir": status.chromium_dir,
            "headless_shell_dir": status.headless_shell_dir,
            "chromium_executable": status.chromium_executable,
            "headless_shell_executable": status.headless_shell_executable,
        }
        path = os.path.join(self.browsers_path, RUNTIME_MANIFEST_NAME)
        tmp_path = path + ".tmp"
        try:
            os.makedirs(self.browsers_path, exist_ok=True)
            with open(tmp_path, "w", encoding="utf-8", newline="") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            os.replace(tmp_path, path)
        except OSError:
            # Manifest является diagnostics artifact, а не условием запуска браузера.
            pass

    def _verify_launch_with_playwright(self, timeout_ms):
        from playwright.sync_api import sync_playwright

        pw = sync_playwright().start()
        try:
            browser = pw.chromium.launch(headless=True, timeout=timeout_ms)
            browser.close()
        finally:
            pw.stop()

    def _emit_event(
        self,
        event_type,
        stage,
        result,
        message,
        context=None,
        duration_ms=None,
        error_category=None,
    ):
        store = self.diagnostics_store
        if store is None:
            try:
                from diagnostics_store import get_diagnostics_store

                store = get_diagnostics_store()
            except Exception:
                return
        message = str(message).strip()
        if len(message) > 1800:
            message = message[:1797] + "..."
        payload = {
            "type": event_type,
            "operation": "chromium_runtime",
            "stage": stage,
            "result": result,
            "message": message,
            "context": context or {},
        }
        if duration_ms is not None:
            payload["duration_ms"] = duration_ms
        if error_category:
            payload["error_category"] = error_category
        try:
            store.append_event(payload)
        except Exception:
            # Диагностика не должна ломать подготовку browser runtime.
            pass


def compute_runtime_driver_paths():
    """Возвращает (node_exe, cli_js) playwright driver с frozen-aware fallback.

    В dev environment используется стандартный механизм playwright. В packaged
    app (sys._MEIPASS) inspect.getfile(playwright) ненадёжен для frozen модулей,
    поэтому путь вычисляется детерминированно из _MEIPASS: collect_all копирует
    driver tree в <bundle>/playwright/driver. Если файлы отсутствует — ошибка
    диагностируется как повреждённая установка приложения, а не как network failure.
    """
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        driver_dir = os.path.join(meipass, "playwright", "driver")
        node_exe = os.path.join(driver_dir, "node.exe")
        cli_js = os.path.join(driver_dir, "package", "cli.js")
        if os.path.isfile(node_exe) and os.path.isfile(cli_js):
            return node_exe, cli_js
        # fallback: возможно, playwright сам умеет разрешать путь в frozen —
        # пробуем стандартный механизм прежде чем сообщать о повреждении
        try:
            from playwright._impl._driver import compute_driver_executable

            return compute_driver_executable()
        except Exception as exc:
            raise BrowserRuntimeError(
                "Не удалось найти встроенный установщик Chromium в каталоге "
                "установки приложения. Возможно, установка повреждена — "
                "переустановите приложение. "
                f"Технические детали: {exc}",
                "installer_start_failed",
            ) from exc
    from playwright._impl._driver import compute_driver_executable

    return compute_driver_executable()


def load_playwright_manifest():
    """Читает revision Chromium из manifest установленного пакета Playwright."""
    _, cli_js = compute_runtime_driver_paths()
    source_path = os.path.join(os.path.dirname(str(cli_js)), "browsers.json")
    try:
        with open(source_path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        raise BrowserRuntimeError(
            f"не удалось прочитать manifest Playwright browsers.json: {exc}",
            "manifest_invalid",
        )
    chromium = None
    for item in data.get("browsers", []):
        if item.get("name") == "chromium":
            chromium = item
            break
    if chromium is None or not str(chromium.get("revision") or "").strip():
        raise BrowserRuntimeError(
            "manifest Playwright не содержит совместимую revision Chromium",
            "manifest_invalid",
        )
    try:
        playwright_version = importlib.metadata.version("playwright")
    except importlib.metadata.PackageNotFoundError:
        playwright_version = "unknown"
    return BrowserRuntimeManifest(
        playwright_version=playwright_version,
        chromium_revision=str(chromium["revision"]),
        browser_version=str(chromium.get("browserVersion") or ""),
        source_path=source_path,
    )

_DEFAULT_RUNTIME_MANAGER = None
_DEFAULT_RUNTIME_MANAGER_LOCK = threading.Lock()


def get_browser_runtime_manager():
    """Возвращает lazily-created runtime manager текущего процесса."""
    global _DEFAULT_RUNTIME_MANAGER
    if _DEFAULT_RUNTIME_MANAGER is None:
        with _DEFAULT_RUNTIME_MANAGER_LOCK:
            if _DEFAULT_RUNTIME_MANAGER is None:
                _DEFAULT_RUNTIME_MANAGER = BrowserRuntimeManager()
    return _DEFAULT_RUNTIME_MANAGER

