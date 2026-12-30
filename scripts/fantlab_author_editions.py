# -*- coding: utf-8 -*-
"""Докачка всех изданий конкретных авторов в корпус fantlab (30.12.2026).

Зачем: основной сборщик идёт по номерам подряд и покрывает каталог
случайно-равномерно. Для аудита разбора нужна полнота по ключевым авторам
Архивариуса — Гумилёв и Брэдбери первыми: все их издания гарантированно
попадают в корпус независимо от того, где остановился сквозной обход.

Список изданий автора отдаётся одной страницей /autor<id>/alleditions
(пагинации нет). Сами издания качаются теми же правилами, что основной
сборщик: вежливые паузы, те же имена файлов и формат index.jsonl,
дедупликация по уже скачанным.

Использование:
    venv312/Scripts/python.exe scripts/fantlab_author_editions.py [autor_id ...]
    (без аргументов — Гумилёв 3778 и Брэдбери 7)
"""
import io
import json
import os
import random
import re
import sys
import time

import requests

CORPUS_DIR = os.environ.get(
    "FANTLAB_CORPUS_DIR", r"C:\Users\Andrei\CascadeProjects\fantlab_corpus"
)
PAGES_DIR = os.path.join(CORPUS_DIR, "pages")
INDEX_PATH = os.path.join(CORPUS_DIR, "index.jsonl")

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)
DELAY_MIN, DELAY_MAX = 1.8, 3.0

DEFAULT_AUTHORS = {3778: "Николай Гумилёв", 7: "Рэй Брэдбери"}


def _already_downloaded():
    out = set()
    if os.path.exists(INDEX_PATH):
        with io.open(INDEX_PATH, encoding="utf-8") as f:
            for line in f:
                try:
                    out.add(json.loads(line)["id"])
                except ValueError:
                    continue
    return out


def _append_index(rec):
    with io.open(INDEX_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def edition_ids_of_author(session, autor_id):
    """Все номера изданий автора — одной страницей, без пагинации."""
    resp = session.get("https://fantlab.ru/autor%d/alleditions" % autor_id, timeout=40)
    resp.raise_for_status()
    return sorted(set(int(x) for x in re.findall(r"/edition(\d+)\b", resp.text)))


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    author_ids = [int(x) for x in sys.argv[1:]] or sorted(DEFAULT_AUTHORS)

    session = requests.Session()
    session.headers.update({"User-Agent": UA})
    done = _already_downloaded()

    todo = []
    for aid in author_ids:
        ids = edition_ids_of_author(session, aid)
        name = DEFAULT_AUTHORS.get(aid, "autor%d" % aid)
        new = [e for e in ids if e not in done]
        print("%s (autor%d): изданий %d, новых к докачке %d"
              % (name, aid, len(ids), len(new)), flush=True)
        todo.extend(new)
        time.sleep(random.uniform(1.0, 2.0))

    todo = sorted(set(todo))
    print("всего к докачке: %d (~%.0f мин)" % (len(todo), len(todo) * 2.4 / 60), flush=True)

    consecutive_blocks = 0
    downloaded = 0
    for n, ed in enumerate(todo):
        url = "https://fantlab.ru/edition%d" % ed
        try:
            resp = session.get(url, timeout=30)
        except requests.RequestException as exc:
            print("edition%d сетевая ошибка: %s — пауза минута" % (ed, exc), flush=True)
            time.sleep(60)
            continue

        if resp.status_code in (403, 429, 503):
            consecutive_blocks += 1
            print("edition%d признак блокировки (%d) подряд %d"
                  % (ed, resp.status_code, consecutive_blocks), flush=True)
            if consecutive_blocks >= 3:
                print("стоп: сайт ограничивает доступ — прервано, продолжите позже", flush=True)
                return 1
            time.sleep(120)
            continue
        consecutive_blocks = 0

        if resp.status_code != 200:
            _append_index({"id": ed, "status": resp.status_code})
            time.sleep(random.uniform(DELAY_MIN, DELAY_MAX))
            continue

        html = resp.text
        has_content = "element-of-list" in html
        with io.open(os.path.join(PAGES_DIR, "edition%d.html" % ed), "w", encoding="utf-8") as f:
            f.write(html)
        downloaded += 1
        _append_index({"id": ed, "status": 200,
                       "bytes": len(html.encode("utf-8")), "has_content": has_content})
        if downloaded % 50 == 0:
            print("прогресс: %d/%d докачано" % (downloaded, len(todo)), flush=True)
        time.sleep(random.uniform(DELAY_MIN, DELAY_MAX))

    print("финиш: докачано %d изданий" % downloaded, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
