# -*- coding: utf-8 -*-
"""Сборщик корпуса содержаний fantlab для аудита разбора (29.12.2026).

Идёт последовательно по номерам изданий (edition1, edition2, ...), вежливо,
с паузами и дрожанием, сохраняет HTML страниц в папку корпуса и ведёт
журнал index.jsonl — по строке на издание. Умеет продолжать после обрыва:
уже скачанные номера пропускаются.

Запуск:
    python scripts/fantlab_corpus_collector.py

Остановка — просто завершить процесс; повторный запуск продолжит с места.
Признаки блокировки сайта (403/429/капча) — сборщик останавливается сам,
чтобы не долбить fantlab.
"""
import io
import json
import os
import random
import sys
import time

import requests

# корпус вне репозитория: сотни мегабайт HTML не место в git
CORPUS_DIR = os.environ.get(
    "FANTLAB_CORPUS_DIR", r"C:\Users\Andrei\CascadeProjects\fantlab_corpus"
)
PAGES_DIR = os.path.join(CORPUS_DIR, "pages")
INDEX_PATH = os.path.join(CORPUS_DIR, "index.jsonl")
STATE_PATH = os.path.join(CORPUS_DIR, "state.json")

# цель: хотя бы 5000 изданий с содержанием; потолок номера — защита от
# бесконечного обхода пустоты за хвостом каталога
TARGET_WITH_CONTENT = 10500
MAX_EDITION_ID = 400000
FIRST_EDITION_ID = 1

DELAY_MIN = 1.8
DELAY_MAX = 3.4

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


def _load_state():
    try:
        with io.open(STATE_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"next_id": FIRST_EDITION_ID, "with_content": 0, "downloaded": 0}


def _save_state(state):
    tmp = STATE_PATH + ".tmp"
    with io.open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f)
    os.replace(tmp, STATE_PATH)


def _append_index(rec):
    with io.open(INDEX_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _already_done():
    done = set()
    if os.path.exists(INDEX_PATH):
        with io.open(INDEX_PATH, encoding="utf-8") as f:
            for line in f:
                try:
                    done.add(json.loads(line)["id"])
                except (ValueError, KeyError):
                    pass
    return done


def _pid_alive(pid):
    # windows: проверка через tasklist без зависимостей
    import subprocess
    out = subprocess.run(
        ["tasklist", "/FI", "PID eq %d" % pid, "/NH"],
        capture_output=True, text=True,
    ).stdout
    return str(pid) in out


def main():
    os.makedirs(PAGES_DIR, exist_ok=True)
    # защита от двойного запуска: параллельные копии удваивали бы нагрузку
    # на fantlab (инцидент 29.12.2026 — три экземпляра от повторных стартов)
    lock_path = os.path.join(CORPUS_DIR, "collector.pid")
    if os.path.exists(lock_path):
        try:
            old_pid = int(io.open(lock_path, encoding="utf-8").read().strip())
        except (ValueError, OSError):
            old_pid = 0
        if old_pid and _pid_alive(old_pid):
            print("уже запущен: pid=%d — выход" % old_pid, flush=True)
            return
    with io.open(lock_path, "w", encoding="utf-8") as f:
        f.write(str(os.getpid()))
    state = _load_state()
    done = _already_done()
    session = requests.Session()
    session.headers.update({"User-Agent": UA})

    consecutive_blocks = 0
    ed = state["next_id"]
    print(
        "старт: id=%d, скачано=%d, с содержанием=%d, цель=%d"
        % (ed, state["downloaded"], state["with_content"], TARGET_WITH_CONTENT),
        flush=True,
    )

    while state["with_content"] < TARGET_WITH_CONTENT and ed <= MAX_EDITION_ID:
        if ed in done:
            ed += 1
            continue
        url = "https://fantlab.ru/edition%d" % ed
        try:
            resp = session.get(url, timeout=30)
        except requests.RequestException as exc:
            print("id=%d сетевая ошибка: %s — пауза минута" % (ed, exc), flush=True)
            time.sleep(60)
            continue

        # только явные статусы ограничения: слово «captcha» встречается в
        # шапке обычных страниц fantlab (ссылки в шаблоне) и не признак блока
        if resp.status_code in (403, 429, 503):
            consecutive_blocks += 1
            print(
                "id=%d признак блокировки (%d) подряд %d"
                % (ed, resp.status_code, consecutive_blocks),
                flush=True,
            )
            if consecutive_blocks >= 3:
                print("стоп: сайт ограничивает доступ, продолжите позже", flush=True)
                break
            time.sleep(120)
            continue
        consecutive_blocks = 0

        if resp.status_code == 404:
            _append_index({"id": ed, "status": 404})
            ed += 1
            state["next_id"] = ed
            _save_state(state)
            time.sleep(random.uniform(0.4, 0.9))
            continue

        if resp.status_code != 200:
            print("id=%d статус %d — пропуск" % (ed, resp.status_code), flush=True)
            _append_index({"id": ed, "status": resp.status_code})
            ed += 1
            state["next_id"] = ed
            _save_state(state)
            time.sleep(random.uniform(DELAY_MIN, DELAY_MAX))
            continue

        html = resp.text
        has_content = "element-of-list" in html
        path = os.path.join(PAGES_DIR, "edition%d.html" % ed)
        with io.open(path, "w", encoding="utf-8") as f:
            f.write(html)
        state["downloaded"] += 1
        if has_content:
            state["with_content"] += 1
        _append_index(
            {
                "id": ed,
                "status": 200,
                "bytes": len(html.encode("utf-8")),
                "has_content": has_content,
            }
        )
        ed += 1
        state["next_id"] = ed
        _save_state(state)

        if state["downloaded"] % 50 == 0:
            print(
                "прогресс: id=%d, скачано=%d, с содержанием=%d"
                % (ed, state["downloaded"], state["with_content"]),
                flush=True,
            )
        time.sleep(random.uniform(DELAY_MIN, DELAY_MAX))

    print(
        "финиш: id=%d, скачано=%d, с содержанием=%d"
        % (ed, state["downloaded"], state["with_content"]),
        flush=True,
    )


if __name__ == "__main__":
    sys.exit(main())
