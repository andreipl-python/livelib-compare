"""Contract tests единого premoderation search use case (LLC-048).

Поиск произведений переведён на прямой HTTP POST к /content/searchwork
(без браузера — 20.12.2026): endpoint отвечает за доли секунды, а каскад
«фамилия+название → название» заменил подстановку полного имени автора
в запрос (она обнуляла AND-выдачу при любом расхождении метаданных).
Тесты мокают HTTP-швы: fetch_livelib_cookies / make_session / searchwork.
"""

import threading
from queue import Queue

import pytest

import content_editor
from livelib_compare.application import content_workflows
from livelib_compare.application import series_workflows
from livelib_compare.infrastructure import work_search_http

pytestmark = pytest.mark.offline


@pytest.fixture
def fake_http(monkeypatch):
    """HTTP-швы заменены fakes: сеть и браузер не трогаются, троттлинг выключен."""
    state = {"queries": [], "responses": {}}

    def fake_searchwork(query, session, log_queue=None):
        state["queries"].append(query)
        return state["responses"].get(query, ([], 0))

    monkeypatch.setattr(
        series_workflows, "fetch_livelib_session_data",
        lambda: ([{"name": "x", "value": "y"}], "UA-test"),
    )
    monkeypatch.setattr(work_search_http, "make_session", lambda cookies, user_agent="": object())
    monkeypatch.setattr(work_search_http, "searchwork", fake_searchwork)
    monkeypatch.setattr(work_search_http, "_warmup", lambda session: None)
    monkeypatch.setattr(
        work_search_http, "fetch_book_head",
        lambda url, session: {"authors": ["Лев Толстой"], "title": "Война и мир"},
    )
    monkeypatch.setattr(content_workflows, "send_telegram_notification", lambda *a, **k: None)
    # вежливый троттлинг в боевом коде — 1с на пункт; в тестах не нужен
    import time

    monkeypatch.setattr(time, "sleep", lambda s: None)
    return state


def _run(works):
    log_queue = Queue()
    holder = {}
    cancel = threading.Event()
    content_editor.run_content_search(
        "https://www.livelib.ru/book/1", works, log_queue, holder, cancel
    )
    return holder, log_queue


def _hit(title, author="Лев Толстой", wid="12345", score_hint=True):
    """Опция выдачи, гарантированно проходящая скоринг для точного названия."""
    return {"text": f"{author}. «{title}», роман", "value": wid}


def test_result_schema_preserved(fake_http):
    """Result keys contract: idx/search_title/options/best_match/searched."""
    fake_http["responses"]["Война и мир"] = ([_hit("Война и мир")], 1)
    holder, _ = _run([{"search_title": "Война и мир", "score_title": "Война и мир"}])
    results = holder["search_results"]
    assert len(results) == 1
    entry = results[0]
    for key in ("idx", "search_title", "is_separator", "options", "best_match", "searched"):
        assert key in entry, key
    assert entry["searched"] is True
    assert entry["best_match"]["value"] == "12345"
    assert len(entry["options"]) <= 5


def test_separator_and_text_not_searched(fake_http):
    holder, _ = _run(
        [
            {"search_title": "", "is_separator": True},
            {"search_title": "текст", "is_text": True},
            {"search_title": "Рассказ"},
        ]
    )
    results = holder["search_results"]
    assert results[0]["searched"] is False
    assert results[1]["searched"] is False
    assert results[2]["searched"] is True
    # сетевых запросов — ровно столько, сколько реально ищемых пунктов (без separators)
    assert all("Рассказ" in q for q in fake_http["queries"])
    assert len(fake_http["queries"]) >= 1


def test_cascade_narrow_query_first(fake_http):
    """При известном авторе первый запрос — «фамилия + название» (узкий)."""
    fake_http["responses"]["Толстой Казнь"] = ([_hit("Казнь")], 1)
    _run([{"search_title": "Казнь", "score_title": "Казнь", "author": "Лев Толстой"}])
    assert fake_http["queries"][0] == "Толстой Казнь"
    # попадание в узком запросе — широкий fallback не выполняется
    assert "Казнь" not in fake_http["queries"][1:]


def test_cascade_broad_fallback_when_narrow_empty(fake_http):
    """Узкий запрос пуст/нет best — fallback на голое название."""
    # узкий запрос ничего не дал, широкий — нашёл
    fake_http["responses"]["Телепатия"] = ([_hit("Телепатия", author="Агния Барто")], 1)
    holder, _ = _run(
        [{"search_title": "Телепатия", "score_title": "Телепатия", "author": "Агния Барто"}]
    )
    assert fake_http["queries"][0] == "Барто Телепатия"
    assert "Телепатия" in fake_http["queries"][1:]
    assert holder["search_results"][0]["best_match"] is not None


def test_full_author_name_never_in_query(fake_http):
    """Полное имя автора в текст запроса не подставляется никогда:
    оно обнуляет AND-выдачу при любом расхождении метаданных (эксперимент 20.12.2026)."""
    _run([{"search_title": "О времени и о себе", "score_title": "О времени и о себе",
           "author": "Александра Аренштейн"}])
    for q in fake_http["queries"]:
        assert "Александра" not in q


def test_options_preserved_when_best_rejected(fake_http):
    """Кандидаты, отсеченные strict-author фильтром, остаются в options —
    UI «Отвергнутые варианты» строится на них."""
    # чужая работа: автор не совпадает — score < 1000, best отклоняется
    fake_http["responses"]["Аренштейн Шифра"] = (
        [{"text": "Денис Алексеев. «Шифра чужая», роман", "value": "999"}],
        1,
    )
    holder, _ = _run(
        [{"search_title": "Шифра", "score_title": "Шифра", "author": "Сергей Аренштейн"}]
    )
    entry = holder["search_results"][0]
    assert entry["best_match"] is None
    assert len(entry["options"]) >= 1  # отвергнутые варианты видны в UI


def test_string_items_supported(fake_http):
    """Legacy contract: item может быть plain string."""
    fake_http["responses"]["Война и мир"] = ([_hit("Война и мир")], 1)
    holder, _ = _run(["Война и мир"])
    assert holder["search_results"][0]["search_title"] == "Война и мир"
    assert holder["search_results"][0]["searched"] is True


def test_no_match_result(fake_http):
    """Пустая выдача на всех ступенях каскада — честное «не найдено»."""
    holder, _ = _run([{"search_title": "Несуществующее"}])
    entry = holder["search_results"][0]
    assert entry["best_match"] is None
    assert entry["options"] == []
    assert entry["searched"] is True


def test_no_cookies_completes_task(monkeypatch):
    """Нет сессии LiveLib — task завершается с __DONE__, а не зависает."""
    monkeypatch.setattr(series_workflows, "fetch_livelib_session_data", lambda: ([], ""))
    monkeypatch.setattr(content_workflows, "send_telegram_notification", lambda *a, **k: None)
    log_queue = Queue()
    holder = {}
    content_editor.run_content_search(
        "https://x", [{"search_title": "A"}], log_queue, holder, threading.Event()
    )
    assert "search_results" not in holder
    logs = []
    while not log_queue.empty():
        logs.append(log_queue.get())
    assert "__DONE__" in logs


def test_no_browser_in_premoderation_search():
    """DoD structural: премодерационный поиск не использует браузер —
    весь поиск идёт через HTTP-каскад к /content/searchwork."""
    import inspect

    src = inspect.getsource(content_editor.run_content_search)
    assert "ContentEditor(" not in src
    assert "init_browser" not in src
    assert "BrowserSession" not in src
    # unified boundary — HTTP-каскад
    assert "_search_item_cascade" in src
    assert "searchwork" in src


def test_cascade_contract():
    """Каскад: узкий первым, без полного имени, search_alt — последним."""
    import inspect

    src = inspect.getsource(content_workflows._search_item_cascade)
    # фамилия+название формируется до голого названия
    narrow_pos = src.index('f"{filter_author} {search_title}"')
    broad_pos = src.index("queries.append(search_title)")
    assert narrow_pos < broad_pos
    assert "search_alt" in src

def test_cascade_survives_first_query_failure(fake_http, monkeypatch):
    """Транзиентный сбой узкого запроса (404 ddos-guard) не обрывает каскад:
    fallback на голое название всё равно выполняется."""
    import livelib_compare.infrastructure.work_search_http as wsh

    real_fake = wsh.searchwork
    state = {"fails": 1}

    def flaky(query, session, log_queue=None):
        if query.startswith("Барто") and state["fails"]:
            state["fails"] -= 1
            raise RuntimeError("HTTP 404")
        return real_fake(query, session)

    monkeypatch.setattr(wsh, "searchwork", flaky)
    fake_http["responses"]["Телепатия"] = (
        [{"text": "Агния Барто. «Телепатия», стихотворение", "value": "77"}], 1,
    )
    holder, _ = _run(
        [{"search_title": "Телепатия", "score_title": "Телепатия", "author": "Агния Барто"}]
    )
    assert holder["search_results"][0]["best_match"]["value"] == "77"

