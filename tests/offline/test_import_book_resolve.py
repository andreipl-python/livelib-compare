"""Резолв книги при импорте с fantlab: автоматически — только по ISBN.

Инцидент 23.12.2026: сборник Бядули 1997 года (ISBN 5-7880-0686-4, на
LiveLib отсутствует) молча сопоставился по названию с изданием 2006 года
(ISBN 985-02-0874-0). Совпадение по названию+автору не различает издания
одного произведения, поэтому без ISBN-хита — только экран выбора.
"""

import pytest

from livelib_compare.infrastructure import book_search_http, import_store
from livelib_compare.interfaces.api import import_routes

pytestmark = pytest.mark.offline

TITLE_HIT = {
    "url": "https://www.livelib.ru/book/1000943512-syarebranaya-tabakerka-zmitrok-byadulya",
    "author": "Змітрок Бядуля",
    "title": "Сярэбраная табакерка",
}
ISBN_HIT = {
    "url": "https://www.livelib.ru/book/1000000001-isbn-hit",
    "author": "Змітрок Бядуля",
    "title": "Сярэбраная табакерка",
}


@pytest.fixture
def env(monkeypatch):
    state = {"saved": None, "launched": [], "isbn_index": {}, "errors": set()}

    class FakeBrowserSession:
        """Имитация BrowserSearchSession: браузер проходит ddos-guard."""

        def __init__(self, *a, **kw):
            state["browser_used"] = True

        def close(self):
            pass

        def get(self, url, timeout=None, headers=None):
            # дочитка страниц книг (28.12.2026): год/ISBN карточек
            state.setdefault("browser_gets", []).append(url)
            html = state.get("book_pages", {}).get(url, "")
            return type("R", (), {"status_code": 200 if html else 403,
                                  "text": html, "url": url})()

    def fake_find(query, session=None, max_results=10, **kw):
        # блокировка ddos-guard бьёт только HTTP — браузерную сессию
        # (fake или настоящую) она не касается
        in_browser = isinstance(session, FakeBrowserSession)
        state.setdefault("queries", []).append((query, in_browser))
        if query in state["errors"] and not in_browser:
            return {"hits": [], "error": "http_404"}
        if query in state["isbn_index"]:
            return {"hits": [dict(state["isbn_index"][query])], "error": None}
        if query[:1].isdigit():
            return {"hits": [], "error": None}
        # копии обязательны (28.12.2026): дочитка пишет year/isbn прямо в
        # словарь кандидата — разделяемый TITLE_HIT протекал загрязнением
        # между тестами (год 1997 прошлого теста «подтверждал» следующий)
        return {"hits": [dict(TITLE_HIT)], "error": None}

    class _Tasks:
        def launch_search(self, url, items):
            state["launched"].append(url)
            return "task-1"

    class _Container:
        content_tasks = _Tasks()

    monkeypatch.setattr(book_search_http, "find_books_verbose", fake_find)
    monkeypatch.setattr(import_store, "save_pending", lambda p: state.__setitem__("saved", p))
    monkeypatch.setattr(import_routes, "get_container", lambda: _Container())
    # cookies профиля в офлайн-тестах не поднимаем: иначе headless-запуск
    # playwright на каждый прогон — секунды на ровном месте
    import livelib_compare.application.series_workflows as sw

    monkeypatch.setattr(sw, "fetch_livelib_session_data", lambda: ([], ""))
    # браузерная эскалация — подменённая сессия вместо настоящего chromium
    import livelib_compare.infrastructure.work_search_http as wsh

    monkeypatch.setattr(wsh, "BrowserSearchSession", FakeBrowserSession)
    state["browser_used"] = False
    return state


def _payload(isbn):
    return {
        "source": "fantlab",
        "book_title": "Сярэбраная табакерка",
        "book_authors": ["Змітрок Бядуля"],
        "isbn": isbn,
        "items": [{"kind": "work", "author": "Змітрок Бядуля", "title": "Салавей", "line": "x"}],
    }


def _run(payload):
    import_routes._resolve_impl(payload, payload["items"])


def test_isbn_not_found_never_auto_matches_by_title(env):
    _run(_payload("5-7880-0686-4"))
    assert env["launched"] == []
    saved = env["saved"]
    assert saved["status"] == "book_not_found"
    assert saved["not_found_reason"] == "isbn_not_found"
    assert saved["candidates"][0]["url"] == TITLE_HIT["url"]


def test_strict_isbn_hit_resolves_to_preview_without_search(env):
    """ISBN-хит НЕ запускает поиск (24.12.2026): сначала предпросмотр —
    сверка ссылки и разметка типов архивариусом; поиск стартует кнопкой
    «Найти совпадения». Иначе контур молча искал 200+ заведомо текстовых
    позиций академических собраний."""
    env["isbn_index"]["5788006864"] = ISBN_HIT
    _run(_payload("5-7880-0686-4"))
    assert env["launched"] == []
    assert env["saved"]["status"] == "book_resolved"
    assert env["saved"]["book_url"] == ISBN_HIT["url"]
    assert env["saved"]["match_method"] == "isbn"


def test_no_isbn_shows_choice_screen(env):
    _run(_payload(""))
    assert env["launched"] == []
    assert env["saved"]["not_found_reason"] == "no_isbn"
    assert env["saved"]["candidates"]


def test_invalid_isbn_shows_choice_screen(env):
    _run(_payload("5-7880-0686-5"))
    assert env["launched"] == []
    assert env["saved"]["not_found_reason"] == "isbn_invalid"
    assert env["saved"]["isbn_rejected"] == "5-7880-0686-5"


def test_blocked_http_escalates_to_browser_and_finds(env):
    """HTTP заблокирован → эскалация в браузер → кандидаты находятся,
    search_blocked в pending НЕ выставляется (инцидент 23.12.2026:
    «Полесские были» есть на LiveLib, а контур предлагал создать дубликат)."""
    # автор совпадает с карточкой заглушки поиска: чужие авторы теперь
    # отфильтровываются из похожих (24.12.2026)
    env["errors"].update(["Полесские были Змітрок Бядуля", "Полесские были Бядуля"])
    payload = _payload("")
    payload["book_title"] = "Полесские были"
    payload["book_authors"] = ["Змітрок Бядуля"]
    _run(payload)
    assert env["browser_used"] is True
    saved = env["saved"]
    assert saved["candidates"], "браузерный поиск должен вернуть кандидатов"
    assert "search_blocked" not in saved


def test_blocked_everywhere_sets_search_blocked_flag(env):
    """Запросы падают и в браузере тоже ничего — честный флаг search_blocked:
    ноль кандидатов здесь не «книги нет», а «проверить не удалось»."""
    # все запросы падают, браузерная сессия по fake не лечит —
    # имитация: digits-only ответы пусты, текстовые запросы blocked везде
    env["errors"].update(["Полесские были Борис Саченко", "Полесские были Саченко"])
    payload = _payload("")
    payload["book_title"] = "Полесские были"
    payload["book_authors"] = ["Борис Саченко"]
    # ломаем и браузерный путь: fake_find отвечает ошибкой даже в браузере
    import livelib_compare.infrastructure.book_search_http as bsh

    orig = bsh.find_books_verbose

    def always_blocked(query, session=None, max_results=10, **kw):
        if query in env["errors"]:
            return {"hits": [], "error": "http_404"}
        return orig(query, session=session, max_results=max_results)

    # monkeypatch уже отработал в fixture — патчим напрямую на время прогона
    bsh.find_books_verbose = always_blocked
    try:
        _run(payload)
    finally:
        bsh.find_books_verbose = orig
    saved = env["saved"]
    assert saved.get("search_blocked") is True
    assert not saved["candidates"]


def test_working_http_never_searches_via_browser(env):
    """Штатный путь: HTTP отвечает — ПОИСК в браузер не переезжает.

    Инвариант 23.12.2026 переформулирован 28.12.2026: браузер теперь может
    подниматься за дочиткой годов/ISBN карточек кандидатов (запрошенное
    сопоставление по году — на машине с ddos-guard страницы книг по HTTP
    недоступны в принципе), но поисковые запросы по нему не идут.
    """
    _run(_payload(""))
    assert not any(in_browser for _, in_browser in env.get("queries", []))


def test_ratelimit_isbn_escalates_to_browser_and_hits(env):
    """Инцидент 24.12.2026: ISBN 978-5-17-193768-3 есть на LiveLib, но HTTP
    упирается в rate-limit captcha — браузер находит книгу по ISBN, и
    запускается поиск, а не экран «создать новую книгу»."""
    isbn = "978-5-17-193768-3"
    env["isbn_index"]["9785171937683"] = ISBN_HIT
    env["errors"].update(["9785171937683", "5171937680"])
    _run(_payload(isbn))
    assert env["browser_used"] is True
    assert env["saved"]["status"] == "book_resolved"
    assert env["saved"]["book_url"] == ISBN_HIT["url"]


class _FakeResp:
    def __init__(self, text, url="https://www.livelib.ru/find/books/x", status=200):
        self.text = text
        self.url = url
        self.status_code = status


class _FakeSess:
    def __init__(self, resp):
        self.resp = resp
        self.headers = {}

    def get(self, url, timeout=None, headers=None):
        self.last_headers = headers
        return self.resp


def test_find_books_detects_ratelimit_page_with_status_200():
    """LiveLib отдаёт свою капчу со статусом 200 редиректом — это блокировка,
    а не «ничего не найдено»."""
    page = _FakeResp(
        '<div id="captcha-show"><h1>Пожалуйста, подождите пару секунд</h1></div>'
        '<form action="/service/ratelimitcaptcha" method="POST">',
        url="https://www.livelib.ru/service/ratelimitcaptcha",
    )
    res = book_search_http.find_books_verbose("9785171937683", session=_FakeSess(page))
    assert res == {"hits": [], "error": "ratelimit"}


def test_find_books_normal_page_with_ddos_scripts_is_not_blocked():
    """На нормальной выдаче строка «ddos-guard» в служебных скриптах не
    превращает её в блокировку."""
    html = ("x" * 5000 + '<a href="/book/1001-kniga" title="Автор - Книга">'
            + "<script>ddos-guard</script>")
    res = book_search_http.find_books_verbose("Книга", session=_FakeSess(_FakeResp(html)))
    assert res["error"] is None and res["hits"][0]["title"] == "Книга"
    empty = book_search_http.find_books_verbose(
        "Книга", session=_FakeSess(_FakeResp("x" * 5000 + "<script>ddos-guard</script>")))
    assert empty == {"hits": [], "error": None}


def test_find_books_requests_html_not_ajax_json():
    """Инцидент 24.12.2026: сессия с X-Requested-With получала от LiveLib
    JSON-фрагмент, где ISBN-поиск пуст. Заголовок снимается на запросе,
    а JSON-ответ всё равно разворачивается."""
    sess = _FakeSess(_FakeResp(
        r'{"error_code":0,"content":"<a href=\"\/book\/1018423906-schaste\" '
        r'title=\"&lt;не указано&gt; - Счастье\">","last_page":false}'))
    res = book_search_http.find_books_verbose("Счастье", session=sess)
    assert sess.last_headers["X-Requested-With"] is None
    assert res["error"] is None
    assert res["hits"][0]["url"].endswith("/book/1018423906-schaste")
    assert res["hits"][0]["author"] == "<не указано>"


def test_title_alone_is_queried_when_author_spelling_differs(env, monkeypatch):
    """Инцидент 24.12.2026: «Чэрці ў коміне» + «Павел Місько» — пусто (автор
    в индексе LiveLib «Мисько»), а по одному названию книга находится.
    Голое название раньше искалось только у заголовков длиннее 4 слов."""
    hit = {"url": "https://www.livelib.ru/book/1018835131-chertsi-komine-pavel-misko",
           "author": "Павел Місько", "title": "Чэрці ў коміне (сборник)"}
    asked = []

    def fake_find(query, session=None, max_results=10, **kw):
        asked.append(query)
        return {"hits": [hit] if query == "Чэрці ў коміне" else [], "error": None}

    monkeypatch.setattr(book_search_http, "find_books_verbose", fake_find)
    payload = _payload("")
    payload["book_title"] = "Чэрці ў коміне"
    payload["book_authors"] = ["Павел Місько"]
    _run(payload)
    assert "Чэрці ў коміне" in asked
    assert env["saved"]["candidates"][0]["url"] == hit["url"]


def test_progress_visible_during_resolve_and_cleared_after(env, monkeypatch):
    """24.12.2026: после клика по кнопке расширения интерфейс должен сразу
    видеть, что импорт идёт, и текущий этап; после резолва — состояние снято."""
    stages = []
    orig = import_routes._set_progress

    def spy(stage, book_title=None):
        orig(stage, book_title)
        stages.append(import_routes.get_progress())

    monkeypatch.setattr(import_routes, "_set_progress", spy)
    import_routes._set_progress("Получено содержание: 1 пунктов", book_title="Сярэбраная табакерка")
    payload = _payload("978-5-17-193768-3")
    import_routes._resolve_book_and_launch(payload, payload["items"])
    assert stages[0]["book_title"] == "Сярэбраная табакерка"
    assert any("ISBN" in s["stage"] for s in stages)
    assert import_routes.get_progress() is None


def test_resolve_crash_reports_failed_pending(env, monkeypatch):
    """Сбой резолва не должен молча снимать затемнение: pending status=failed."""
    def boom(*a, **kw):
        raise RuntimeError("сломалось")

    monkeypatch.setattr(import_routes, "_resolve_impl", boom)
    payload = _payload("")
    import_routes._resolve_book_and_launch(payload, payload["items"])
    assert env["saved"]["status"] == "failed"
    assert "сломалось" in env["saved"]["error"]
    assert import_routes.get_progress() is None


def test_volume_isbn_searched_before_set_isbn(env, monkeypatch):
    """24.12.2026, edition263279: первый ISBN — комплект, помеченный «(Т. 6)»
    — сам том; поиск идёт по тому первым."""
    asked = []
    volume_hit = {"url": "https://www.livelib.ru/book/1000000002-volume",
                  "author": "Н.С. Гумилев", "title": "Сочинения. Том шестой"}

    def fake_find(query, session=None, max_results=10, **kw):
        asked.append(query)
        if query in ("5885284636", "9785885284635"):
            return {"hits": [volume_hit], "error": None}
        return {"hits": [], "error": None}

    monkeypatch.setattr(book_search_http, "find_books_verbose", fake_find)
    payload = _payload("")
    payload["isbns"] = [
        {"isbn": "5-93494-080-5", "note": ""},
        {"isbn": "5-88528-463-6", "note": "Т. 6"},
    ]
    _run(payload)
    # том (обе формы) идёт раньше комплекта; комплект вообще не нужен — хит есть
    assert asked[0] in ("5885284636", "9785885284635")
    assert "5934940805" not in asked
    assert env["saved"]["status"] == "book_resolved"
    assert env["saved"]["book_url"] == volume_hit["url"]
    assert env["saved"]["isbns"][1]["note"] == "Т. 6"
    assert all(e["valid"] for e in env["saved"]["isbns"])


def test_set_isbn_used_when_volume_not_found(env, monkeypatch):
    """Том не нашёлся — ищем комплект: он тоже валидная находка по ISBN."""
    set_hit = {"url": "https://www.livelib.ru/book/1000000003-set",
               "author": "Н.С. Гумилев", "title": "Сочинения в 10 т (комплект)"}

    def fake_find(query, session=None, max_results=10, **kw):
        if query == "5934940805":
            return {"hits": [set_hit], "error": None}
        return {"hits": [], "error": None}

    monkeypatch.setattr(book_search_http, "find_books_verbose", fake_find)
    payload = _payload("")
    payload["isbns"] = [
        {"isbn": "5-93494-080-5", "note": ""},
        {"isbn": "5-88528-463-6", "note": "Т. 6"},
    ]
    _run(payload)
    # ISBN комплекта при помеченном томе не доказывает выбор (24.12.2026):
    # его карточка — кандидат на экране выбора, не автопринятие
    assert env["saved"]["status"] == "book_not_found"
    assert [c["url"] for c in env["saved"]["candidates"]] == [set_hit["url"]]


KOMPLEKT_HIT = {
    "url": "https://www.livelib.ru/book/1001145242-komplekt",
    "author": "Николай Гумилёв",
    "title": "Н. С. Гумилев. Полное собрание сочинений в 10 томах (комплект из 8 книг)",
}
TOM_HIT = {
    "url": "https://www.livelib.ru/book/1018835560-sochineniya-tom-shestoj",
    "author": "Николай Гумилёв",
    "title": "Сочинения. Том шестой",
}


def _gumilev_payload():
    return {
        "source": "fantlab",
        "book_title": "Сочинения. Том шестой",
        "book_authors": ["Николай Гумилев"],
        "isbn": "5-93494-080-5",
        "isbns": [
            {"isbn": "5-93494-080-5", "note": ""},
            {"isbn": "5-88528-463-6", "note": "Т. 6"},
        ],
        "items": [{"kind": "work", "author": "Н.С. Гумилев", "title": "Карты", "line": "x"}],
    }


def _patch_isbn_hits(env, monkeypatch, hits):
    def fake_find(query, session=None, max_results=10, **kw):
        if query[:1].isdigit():
            return {"hits": list(hits), "error": None}
        return {"hits": [], "error": None}

    monkeypatch.setattr(book_search_http, "find_books_verbose", fake_find)


def test_multi_isbn_hits_volume_wins_over_komplekt(env, monkeypatch):
    """Регрессия 24.12.2026 (edition263279): ISBN тома пришит и к комплекту,
    выдача — обе карточки, комплект ПЕРВЫМ. Брать hits[0] = выбирать
    комплект вместо тома. Неоднозначность решает матчер: точное название
    тома + фамилия автора (ё↔е не различаем — «Гумилев»/«Гумилёв»)."""
    _patch_isbn_hits(env, monkeypatch, [KOMPLEKT_HIT, TOM_HIT])
    _run(_gumilev_payload())
    assert env["saved"]["status"] == "book_resolved"
    assert env["saved"]["book_url"] == TOM_HIT["url"]
    assert env["saved"]["match_method"] == "isbn"


def test_multi_isbn_hits_without_winner_go_to_choice_screen(env, monkeypatch):
    """Несколько ISBN-хитов без уверенного совпадения названия — не гадаем:
    все карточки на экран выбора, автопринятия нет."""
    other = {
        "url": "https://www.livelib.ru/book/1000000002-drugoe",
        "author": "Другой Автор",
        "title": "Совсем другая книга",
    }
    _patch_isbn_hits(env, monkeypatch, [KOMPLEKT_HIT, other])
    _run(_gumilev_payload())
    assert env["launched"] == []
    saved = env["saved"]
    assert saved["status"] == "book_not_found"
    urls = [c["url"] for c in saved["candidates"]]
    assert KOMPLEKT_HIT["url"] in urls and other["url"] in urls


def test_single_isbn_hit_still_auto_accepted(env, monkeypatch):
    """Одиночный хит по ISBN доверен без матчера — поведение не изменилось."""
    _patch_isbn_hits(env, monkeypatch, [KOMPLEKT_HIT])
    _run(_gumilev_payload())
    assert env["saved"]["status"] == "book_resolved"
    assert env["saved"]["book_url"] == KOMPLEKT_HIT["url"]


def test_ambiguous_isbn_hits_not_mixed_with_title_noise(env, monkeypatch):
    """Регрессия 24.12.2026 (edition263274): ISBN-карточки без победителя —
    единственные кандидаты; голый поиск по названию («Сочинения. Том
    пятый») подмешивал Дюма и Достоевского и больше не запускается."""
    # номер тома другой — матчер не выбирает, карточки на экран выбора
    other = {"url": "https://www.livelib.ru/book/1002971757-tom-7",
             "author": "Николай Гумилёв",
             "title": "Полное собрание сочинений в десяти томах. Том 7. Статьи"}
    asked = []

    def fake_find(query, session=None, max_results=10, **kw):
        asked.append(query)
        if query[:1].isdigit():
            return {"hits": [KOMPLEKT_HIT, other], "error": None}
        return {"hits": [{"url": "https://www.livelib.ru/book/9-dumas",
                          "author": "Александр Дюма", "title": "Три мушкетера"}],
                "error": None}

    monkeypatch.setattr(book_search_http, "find_books_verbose", fake_find)
    payload = _gumilev_payload()
    payload["book_title"] = "Сочинения. Том пятый"
    _run(payload)
    saved = env["saved"]
    assert saved["not_found_reason"] == "isbn_ambiguous"
    assert [c["url"] for c in saved["candidates"]] == [KOMPLEKT_HIT["url"], other["url"]]
    assert not any(not q[:1].isdigit() for q in asked), "поиск по названию не нужен"


def test_title_search_drops_other_authors(env, monkeypatch):
    """Поиск по названию: кандидаты чужих авторов в «похожие» не попадают."""
    def fake_find(query, session=None, max_results=10, **kw):
        if query[:1].isdigit():
            return {"hits": [], "error": None}
        return {"hits": [
            {"url": "https://www.livelib.ru/book/9-dumas", "author": "Александр Дюма", "title": "Три мушкетера"},
            {"url": "https://www.livelib.ru/book/8-gum", "author": "Николай Гумилёв", "title": "Сочинения"},
        ], "error": None}

    monkeypatch.setattr(book_search_http, "find_books_verbose", fake_find)
    _run(_gumilev_payload())
    urls = [c["url"] for c in env["saved"]["candidates"]]
    assert urls == ["https://www.livelib.ru/book/8-gum"]


def test_isbn10_bad_checksum_repaired_and_volume_picked(env, monkeypatch):
    """Регрессия 24.12.2026 (edition263276): «5-88528-511-7» — у ISBN-10
    контрольная цифра от 13-значной формы. Раньше ISBN отбрасывался как
    битый, оставался ISBN комплекта, и одиночный хит по нему молча
    выбирал ЧУЖОЙ том (шестой вместо восьмого)."""
    tom8 = {"url": "https://www.livelib.ru/book/1002971761-tom-8",
            "author": "Николай Гумилёв",
            "title": "Полное собрание сочинений в десяти томах. Том 8. Письма"}
    asked = []

    def fake_find(query, session=None, max_results=10, **kw):
        asked.append(query)
        if query == "9785885285117":
            return {"hits": [KOMPLEKT_HIT, tom8], "error": None}
        if query in ("5934940805", "9785934940806"):
            return {"hits": [TOM_HIT], "error": None}
        return {"hits": [], "error": None}

    monkeypatch.setattr(book_search_http, "find_books_verbose", fake_find)
    payload = _gumilev_payload()
    payload["book_title"] = "Сочинения. Том восьмой"
    payload["isbns"] = [{"isbn": "5-93494-080-5", "note": ""},
                        {"isbn": "5-88528-511-7", "note": "Т. 8"}]
    _run(payload)
    saved = env["saved"]
    assert saved["status"] == "book_resolved"
    assert saved["book_url"] == tom8["url"]
    assert asked[0] == "9785885285117"
    assert saved["isbns"][1]["fixed"] == "588528511X"


def test_set_isbn_single_hit_not_auto_accepted(env, monkeypatch):
    """ISBN комплекта (без пометы при наличии помеченного тома) несут
    карточки всех томов: одиночный хит по нему — не доказательство.
    Чужой том отвергается матчером по номеру тома."""
    def fake_find(query, session=None, max_results=10, **kw):
        if query in ("5934940805", "9785934940806"):
            return {"hits": [TOM_HIT], "error": None}
        return {"hits": [], "error": None}

    monkeypatch.setattr(book_search_http, "find_books_verbose", fake_find)
    payload = _gumilev_payload()
    payload["book_title"] = "Сочинения. Том восьмой"
    payload["isbns"] = [{"isbn": "5-93494-080-5", "note": ""},
                        {"isbn": "5-88528-511-X", "note": "Т. 8"}]
    _run(payload)
    saved = env["saved"]
    assert saved["status"] == "book_not_found"
    assert [c["url"] for c in saved["candidates"]] == [TOM_HIT["url"]]


def test_volume_number_picks_right_tome_among_isbn_hits(env, monkeypatch):
    """edition263274: «Сочинения. Том пятый» среди карточек ISBN — комплект
    и «Том 5. Драматургия»; совпадение номера тома решает выбор."""
    tom5 = {"url": "https://www.livelib.ru/book/1002971757-tom-5",
            "author": "Николай Гумилёв",
            "title": "Полное собрание сочинений в десяти томах. Том 5. Драматургия"}
    _patch_isbn_hits(env, monkeypatch, [KOMPLEKT_HIT, tom5])
    payload = _gumilev_payload()
    payload["book_title"] = "Сочинения. Том пятый"
    _run(payload)
    assert env["saved"]["book_url"] == tom5["url"]


def _book_page(year="", isbn="", publisher=""):
    parts = []
    if isbn:
        parts.append('<p class="bc-info__txt">ISBN: <span>%s</span></p>' % isbn)
    if year:
        parts.append('<p class="bc-info__txt">Год издания: %s</p>' % year)
    if publisher:
        # реальная разметка LiveLib (tests/fixtures/dumps/page_book.html)
        parts.append(
            '<li class="bc-edition__item">'
            '<span class="bc-edition__heading">Издательство:</span>'
            '<ul class="bc-edition__links">'
            '<li class="bc-edition__links-item">'
            '<a class="bc-edition__link" href="/publisher/1-x">%s</a>'
            '</li></ul></li>' % publisher)
    return "".join(parts)


def test_exact_title_and_year_auto_resolves(env):
    """Автопринятие по названию+году (28.12.2026, edition72645): год —
    недостающий различитель изданий из запрета 23.12.2026; раз он подтверждён
    точно и отрыв от остальных велик, экран выбора — пустая формальность."""
    payload = _payload("")
    payload["edition"] = {"year": "1997"}
    env["book_pages"] = {TITLE_HIT["url"]: _book_page(year="1997", isbn="5-7880-0686-4")}
    _run(payload)
    saved = env["saved"]
    assert saved["status"] == "book_resolved"
    assert saved["match_method"] == "title_year"
    assert saved["book_url"] == TITLE_HIT["url"]


def test_year_mismatch_stays_choice_screen(env):
    """Тот же инцидент 23.12.2026, теперь разрешённый правильно: издание
    другого года НЕ принимается, даже при точном названии и авторе."""
    payload = _payload("")
    payload["edition"] = {"year": "1997"}
    env["book_pages"] = {TITLE_HIT["url"]: _book_page(year="2006")}
    _run(payload)
    assert env["saved"]["status"] == "book_not_found"


def test_unknown_candidate_year_stays_choice_screen(env):
    """Год кандидата не дочитался — «не смогли проверить» не считается
    совпадением: выбор остаётся за архивариусом."""
    payload = _payload("")
    payload["edition"] = {"year": "1997"}
    env["book_pages"] = {TITLE_HIT["url"]: _book_page()}
    _run(payload)
    assert env["saved"]["status"] == "book_not_found"


def test_candidate_year_and_isbn_saved_for_display(env):
    """Дочитанные год и ISBN доезжают до экрана выбора — архивариус
    сверяет издание, не открывая каждую карточку."""
    payload = _payload("")
    payload["edition"] = {"year": "1997"}
    env["book_pages"] = {TITLE_HIT["url"]: _book_page(year="2006", isbn="985-02-0874-0")}
    _run(payload)
    cand = env["saved"]["candidates"][0]
    assert cand["year"] == "2006"
    assert cand["isbn"] == "985-02-0874-0"


def test_candidate_publisher_saved_for_display(env):
    """Издательство дочитывается вместе с годом и ISBN (29.12.2026): у книг
    без ISBN это второй различитель изданий, и архивариус сверяет его
    в списке похожих, не открывая карточки."""
    payload = _payload("")
    payload["edition"] = {"year": "1997"}
    env["book_pages"] = {TITLE_HIT["url"]: _book_page(year="2006", publisher="Аврора")}
    _run(payload)
    assert env["saved"]["candidates"][0]["publisher"] == "Аврора"


def test_sbornik_suffix_title_scores_as_exact(env, monkeypatch):
    """Инцидент 29.12.2026 (edition199176): «Николай Гумилев. Стихи (сборник)»
    — точное издание, а суффикс-пометка LiveLib ломала сравнение названий.
    С годом и издательством fantlab такая карточка обязана выигрывать."""
    hit = {"url": "https://www.livelib.ru/book/1001158467-stihi",
           "author": "Николай Гумилёв", "title": "Николай Гумилев. Стихи (сборник)"}
    other = {"url": "https://www.livelib.ru/book/1000463818-love",
             "author": "Николай Гумилёв", "title": "Стихи о любви"}

    def fake_find2(query, session=None, max_results=10, **kw):
        return {"hits": [dict(hit), dict(other)], "error": None}

    monkeypatch.setattr(book_search_http, "find_books_verbose", fake_find2)
    payload = _payload("")
    payload["book_title"] = "Стихи"
    payload["book_authors"] = ["Николай Гумилёв"]
    payload["edition"] = {"year": "1988", "publisher": "Аврора"}
    env["book_pages"] = {
        hit["url"]: _book_page(year="1988", publisher="Аврора"),
        other["url"]: _book_page(year="1985", publisher="Художественная литература"),
    }
    _run(payload)
    saved = env["saved"]
    if saved["status"] == "book_resolved":
        assert saved["book_url"] == hit["url"]
    else:
        assert saved["candidates"][0]["url"] == hit["url"]
