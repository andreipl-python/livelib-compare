@echo off
rem Полная live acceptance validation всех функций приложения.
rem Запускается вручную с отключённым VPN. Занимает примерно 20-40 минут.
rem Весь вывод пишется в tests\artifacts\full_validation_log.txt для последующего анализа.
cd /d %~dp0
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1

if not exist tests\artifacts mkdir tests\artifacts
set LOG=tests\artifacts\full_validation_log.txt

echo ================================================== > %LOG%
echo Full live acceptance validation — %DATE% %TIME% >> %LOG%
echo ================================================== >> %LOG%

echo [1/2] Проверка доступности livelib.ru...
venv312\Scripts\python.exe -X utf8 -c "import requests,sys; r=requests.get('https://www.livelib.ru',timeout=20); print('livelib.ru status:',r.status_code)" >> %LOG% 2>&1
if errorlevel 1 (
    echo ОШИБКА: livelib.ru недоступен — проверьте, что VPN отключён. >> %LOG%
    echo Подробности в %LOG%
    type %LOG%
    pause
    exit /b 1
)

echo [2/2] Запуск полной валидации (20-40 минут, множество браузерных сессий)...
echo Проверяются: load content, update (delete-all/reorder/targeted), fill (works/separator/text),
echo copy из публичной книги, research, content search, preview/stale-fingerprint roundtrip.
venv312\Scripts\python.exe -m pytest tests/live/write/test_controlled_write.py tests/live/write/test_full_acceptance.py -v -s -p no:cacheprovider --no-header --live-write --live-write-confirm=I_ACCEPT_LIVELIB_WRITE --live-write-controlled -ra >> %LOG% 2>&1
echo PYTEST_EXIT=%ERRORLEVEL% >> %LOG%
echo ================================================== >> %LOG%
echo Завершено — %DATE% %TIME% >> %LOG%

echo.
echo Готово. Последние строки лога:
echo --------------------------------------------------
powershell -NoProfile -Command "Get-Content '%LOG%' -Tail 30"
echo --------------------------------------------------
echo Полный лог: %LOG%
echo Теперь можно включить VPN и сообщить мне о результате.
pause
