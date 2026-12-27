"""Язык оригинала произведений из открытого API fantlab."""

import json
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

from livelib_compare.domain.work_langs import lang_code_by_name

API_URL = "https://api.fantlab.ru/work/%s"
WORKERS = 6
TIMEOUT_SECONDS = 8
BUDGET_SECONDS = 40

_cache = {}


def _fetch(work_id):
    request = urllib.request.Request(API_URL % work_id, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as resp:
        return lang_code_by_name(json.load(resp).get("lang"))


def original_langs(work_ids):
    """{fantlab id: код языка LiveLib}. Недоступное просто отсутствует:
    это подсказка, без неё архивариус выберет язык сам."""
    todo = [w for w in dict.fromkeys(work_ids) if str(w).isdigit() and w not in _cache]
    if todo:
        deadline = time.time() + BUDGET_SECONDS
        pool = ThreadPoolExecutor(max_workers=WORKERS)
        futures = {pool.submit(_fetch, w): w for w in todo}
        try:
            for future in as_completed(futures, timeout=max(1, deadline - time.time())):
                try:
                    _cache[futures[future]] = future.result()
                except Exception:
                    pass
        except Exception:
            pass  # время вышло — берём, что успели
        pool.shutdown(wait=False, cancel_futures=True)
    return {w: _cache[w] for w in work_ids if _cache.get(w)}
