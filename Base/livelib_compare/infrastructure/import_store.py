# -*- coding: utf-8 -*-
"""Хранилище ожидающего импорта содержания (из расширения fantlab).

Импорт приходит POST'ом в любой момент — интерфейс может быть закрыт.
Храним последнее событие в JSON-файле рядом с match_cache; фронтенд
опрашивает /api/import_content/pending и поднимает мастер содержания.
После того как Архивариус открыл импорт, файл очищается (одноразовость).
"""
import json
import os
import time

DEFAULT_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
    "LiveLibCompare",
)


def _path():
    return os.path.join(DEFAULT_DIR, "pending_import.json")


def save_pending(payload):
    data = dict(payload)
    data["received_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        with open(_path(), "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
    except OSError:
        pass
    return data


def read_pending(clear=False):
    try:
        with open(_path(), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    if clear:
        try:
            os.remove(_path())
        except OSError:
            pass
    return data
