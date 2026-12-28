# -*- coding: utf-8 -*-
"""Визуальная проверка UI: скриншоты всех экранов и проверка геометрии.

Запуск: venv312/Scripts/python.exe tests/ui_snapshots.py [--out DIR] [--only SCREEN ...]

Инструмент разработчика, не входит в offline gate (нужен Chromium Playwright).
Сам поднимает приложение на свободном порту, заполняет экраны синтетическими
данными (сеть и LiveLib не используются) и снимает каждый экран при
1920×1080 и 1366×768 в масштабах 100/120/140%.

Проверки (exit code 1 при нарушении):
- активный экран не выходит за нижний край окна, шапка на месте;
- кнопки терминала «Свернуть»/«Остановить» видны целиком;
- на экранах с прокруткой последний элемент достижим прокруткой.

Скриншоты — в tests/artifacts/ui (каталог в .gitignore).
"""

import argparse
import json
import os
import sys
import threading
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "Base"))
DEFAULT_OUT = ROOT / "tests" / "artifacts" / "ui"
SIZES = [(1920, 1080), (1366, 768)]
SCALES = ["1", "1.2", "1.4"]


def _cover(i):
    hue = (i * 47) % 360
    svg = (f"<svg xmlns='http://www.w3.org/2000/svg' width='200' height='300'>"
           f"<rect width='200' height='300' fill='hsl({hue},45%,35%)'/></svg>")
    return "data:image/svg+xml," + urllib.parse.quote(svg)


def _fixtures():
    """Синтетические данные всех экранов."""
    a = [f"Стихотворение номер {k}" for k in range(1, 40)]
    b = a[:30] + ["Поэма «Мороз, Красный нос»", "Крестьянские дети"]
    pubs = ["Эксмо", "АСТ", "Азбука", "Художественная литература", "Детская литература"]
    eds = []
    for i in range(6):
        eds.append(dict(url=f"https://www.livelib.ru/book/{1000 + i}", title="Некрасов Николай. Собрание сочинений в 3 томах. Том 1",
                        year=str(1990 + i), publisher=pubs[i % 5], isbn="978-5-00-000000-0", cover=_cover(i) if i % 3 else "", contents=a))
    for i in range(4):
        eds.append(dict(url=f"https://www.livelib.ru/book/{2000 + i}", title="Николай Некрасов. Кому на Руси жить хорошо",
                        year=str(2000 + i), publisher=pubs[(i + 1) % 5], cover=_cover(10 + i), contents=b))
    for i in range(7):
        eds.append(dict(url=f"https://www.livelib.ru/book/{3000 + i}", title=f"Николай Некрасов. Избранное (вариант {i})",
                        year=str(2010 + i), publisher=pubs[(i + 2) % 5], cover=_cover(20 + i) if i % 2 else "", contents=a[:10 + i * 3]))
    for i in range(3):
        eds.append(dict(url=f"https://www.livelib.ru/book/{4000 + i}", title="Некрасов. Стихотворения", year="", publisher="", cover="", contents=[]))
    books = [dict(url=f"https://www.livelib.ru/book/{5000 + i}", title=f"Книга автора номер {i} с длинным названием для проверки переноса",
                  year=str(1950 + i), publisher=pubs[i % 5], cover=_cover(30 + i) if i % 5 else "", authors=["Николай Некрасов"],
                  is_volume=i % 7 == 0, is_anthology=i % 9 == 0, is_collection=i % 5 == 0) for i in range(36)]
    items, results = [], []
    for i in range(30):
        sep, txt = i in (0, 12), i == 20
        # строка 25 — тип «новое произведение»: держит в снапшотах селекты
        # формы/языка и 4-сегментный контроль типа, чтобы их раскладка
        # проверялась регрессионно, а не глазами пользователя (инцидент
        # 21.12.2026 — селекты и сегмент выезжали за пределы колонок)
        nw = i == 25
        it = dict(original=f"Николай Некрасов. Произведение {i} (поэма, 1863)", title=f"Произведение {i}", search_title=f"Произведение {i}",
                  translator="Пер. С. Маршак" if i % 8 == 3 else "", is_separator=sep, is_text=txt, is_work=not (sep or txt or nw),
                  is_new_work=nw, work_form="8" if nw else "", work_lang="be" if nw else "ru",
                  author="Николай Некрасов")
        items.append(it)
        if sep or txt or i % 6 == 5:
            results.append(dict(search_title=it["search_title"], is_separator=sep, is_text=txt, is_new_work=nw, options=[], best_match=None, searched=True))
        else:
            sc = [1500, 1200, 700, 300][i % 4]
            opts = [dict(value=f"w{i}_{k}", text=f"Николай Некрасов. «Произведение {i}{' (вариант ' + str(k) + ')' if k else ''}»{' , поэма' if i % 4 else ''}",
                         score=sc - k * 200, breakdown=[["author", 1000], ["title", 500], ["length", -47]]) for k in range(3)]
            results.append(dict(search_title=it["search_title"], is_new_work=nw, options=opts, best_match=opts[0], searched=True))
    # стихотворения: дополнение названия, сомнительный тёзка, карточка с первой строкой
    full = "Юдифь («Какой мудрейшею из мудрых пифий...»)"
    for i, cards in ((1, [("name", "Юдифь", "101")]), (2, [("name", "Сон", "102"), ("namesake", "Сон («Другое начало...»)", "9")]),
                     (4, [("full", "Сон («Застонал я...»)", "104"), ("line", "Застонал я от сна дурного", "1002509823"), ("name", "Сон", "1003994401")])):
        results[i]["best_match"] = {**results[i]["best_match"], "value": cards[0][2], "text": f"Николай Гумилёв. «{cards[0][1]}» , стихотворение"}
        results[i]["poem"] = dict(title=full, complete=True, cards=[dict(kind=k, title=t, value=v) for k, t, v in cards])
    log = [f"[{10 + i // 60:02d}:{i % 60:02d}] Обработка издания {i}/240: https://www.livelib.ru/book/{1000 + i}-nekrasov-sobranie-sochinenij-v-treh-tomah — найдено {i % 30} произведений"
           for i in range(240)]
    history = [dict(url=f"https://www.livelib.ru/book/{i}/editions", mode=["editions", "books", "viz"][i % 3], count=10 + i,
                    label=f"Запрос номер {i} — издания", date="19.12.2026, 10:00") for i in range(8)]
    return eds, books, items, results, log, history


def _fill_report():
    """Отчёт заполнения со всеми видами итогов."""
    kinds = ["linked", "created", "pages", "text", "separator", "kept", "text_fallback", "skipped",
             "dry_run", "extra", "deleted", "delete_failed", "not_done", "failed"]
    warn = {"text_fallback": "совпадений на LiveLib не найдено", "failed": "новое произведение без автора — укажите автора",
            "skipped": "сайт ответил, что такой пункт уже есть в содержании", "not_done": "до этой строки дело не дошло",
            "delete_failed": "после удаления строка всё ещё на сайте"}
    rows = []
    for i in range(42):
        k = kinds[i % len(kinds)]
        rows.append(dict(result=k, source="" if k in ("extra", "deleted", "delete_failed") else f"Николай Гумилёв. «Стихотворение {i}» («Созидающий башню сорвется...»), стихотворение, стр. {i}-{i + 1}",
                         title=f"Стихотворение {i} («Созидающий башню сорвется...»)", author="Николай Гумилёв", previous="Стихотворение" if k == "created" else "",
                         url="" if k in ("text", "separator", "text_fallback") else f"https://www.livelib.ru/work/{1000 + i}", pages=f"{i}-{i + 1}",
                         old_pages="1-2" if k == "pages" else "", note=warn.get(k, ""), attention=k in warn, form="пьеса" if i % 3 else "",
                         form_status="added" if k == "linked" and i % 3 else "", form_missing=k in ("linked", "kept") and i % 3 == 0,
                         check_cards=[{"title": "Созидающий башню сорвется", "value": "7", "kind": "line"}, {"title": "Стихотворение", "value": "8", "kind": "name"}] if i == 0 else []))
    counts = {k: 3 for k in kinds}
    return dict(status="attention", book_url="https://www.livelib.ru/book/1002971761-pisma", book_title="Полное собрание сочинений в десяти томах. Том 8. Письма",
                was_empty=False, error="", duration_sec=754, counts=counts, attention=15, cards_saved=17, cards_total=18, originals_missing=1, forms_added=2, forms_missing=2, contents_url="https://www.livelib.ru/book/1002971761/contents", cleared=0, moved=4, move_failed=0, verified=True, check_cards=2, site_total=39, rows=rows)


def _merge_preview():
    """План слияния со всеми видами решений — через настоящий планировщик."""
    from livelib_compare.application.preview import build_fill_badge_rows
    from livelib_compare.domain.policies import plan_smart_merge

    def row(cid, title, wid="", pages=""):
        return dict(content_id=str(cid), title=title, work_id=wid, pages=pages, is_section=not wid, position=cid)

    def item(title, **kw):
        return dict(search_title=title, title=title, author="Николай Гумилёв", **kw)

    rows = [row(1, "———ПЬЕСЫ———"), row(2, "Игра (Драматическая сцена)", "10", "28-32"), row(3, "Гондла", "11", "100-160"),
            row(4, "Актеон"), row(5, "Дитя Аллаха (Арабская сказка)", "12"), row(6, "Красота Морни"), row(7, "Заметки", "13"),
            row(8, "Шквал море", "14"), row(9, "Лишняя строка", "15"), row(10, "Жизнь Будды", "16", "285-288")]
    items = [item("ПЬЕСЫ", is_separator=True), item("Игра", _premod_value="10", _add_form="7", pages="28-32", _author_touched=True),
             item("Гондла", _premod_value="11", pages="101-161"),
             item("Актеон", _premod_value="20", _premod_text="Николай Гумилёв. «Актеон», пьеса"),
             item("Дитя Аллаха", _premod_value="21", _premod_text="Николай Гумилёв. «Дитя Аллаха», пьеса"),
             item("Красота Морни", is_new_work=True, work_form="7", work_lang="ru"), item("Заметки", is_text=True), item("Шквал"),
             item("Жизнь Будды", is_new_work=True), item("Зеленый тюльпан", _premod_value="22", _premod_text="Николай Гумилёв. «Зеленый тюльпан»", pages="307-309"),
             item("Новая пьеса", is_new_work=True, work_form="7", work_lang="ru"), item("Указатель", is_text=True),
             item("Улыбка", translator="Лев Жданов", _translator_touched=True, _premod_value="23", _premod_text="Рэй Брэдбери. «Улыбка», Л. Жданов , рассказ"),
             item("Земляничное окошко", translator="Лев Жданов", _translator_touched=True, _premod_value="24", _premod_text="Рэй Брэдбери. «Земляничное окошко», Н. Галь , рассказ"),
             item("Юдифь", _premod_value="25", _premod_text="Николай Гумилёв. «Юдифь» , стихотворение", _rename={"from": "Юдифь", "to": "Юдифь («Какой мудрейшею из мудрых пифий...»)"}),
             item("Сон", _premod_value="26", _premod_text="Николай Гумилёв. «Сон («Застонал я от сна дурного...»)» , стихотворение", _check_cards=[{"title": "Застонал я от сна дурного", "value": "1002509823", "kind": "line"}, {"title": "Сон", "value": "1003994401", "kind": "name"}]),
             item("ПРИЛОЖЕНИЯ", is_separator=True)]
    return dict(existing_count=len(rows), badge_rows=build_fill_badge_rows(plan_smart_merge(items, rows)))


def _scenarios():
    eds, books, items, results, log, history = _fixtures()
    j = lambda v: json.dumps(v, ensure_ascii=False)  # noqa: E731
    edit_items = [dict(it, _original=True) for it in items]
    return {
        "input": f"localStorage.setItem('llc-history',{j(json.dumps(history, ensure_ascii=False))});renderHistory();showScreen('screen-input');switchMode('editions')",
        "results": f"allEditions={j(eds)};selectedSet.clear();populateFilters();renderResults();showScreen('screen-results');"
                   "document.querySelectorAll('.group-section').forEach(s=>s.classList.add('open'))",
        "viz": f"vizBooks={j(books)};vizAuthorName='Николай Некрасов';populateVizFilters();applyVizFilters();showScreen('screen-viz')",
        "terminal": "resetTerminal();showScreen('screen-terminal');const t=document.getElementById('terminal');"
                    f"{j(log)}.forEach(l=>{{const d=document.createElement('div');d.className='line log-info';d.textContent=l;t.appendChild(d)}});"
                    "t.scrollTop=t.scrollHeight;document.getElementById('progress-bar').style.width='45%';",
        "fill_report": "resetTerminal();showScreen('screen-terminal');"
                       f"LLC.fillReport.show(document.getElementById('terminal'),{j(_fill_report())})",
        "fill_merge": f"fillMergeCtx={{preview:{j(_merge_preview())}}};showFillMergeOverlay()",
        "content_preview": f"showScreen('screen-input');switchMode('content');contentNormalizedItems={j(items)};renderContentPreview();"
                           "document.getElementById('content-widgets').style.display='none';document.getElementById('content-step-preview').style.display=''",
        "premod": f"contentNormalizedItems={j(items)};premodSearchResults={j(results)};showScreen('screen-input');switchMode('content');"
                  "document.getElementById('content-widgets').style.display='none';document.getElementById('content-step-premod').style.display='';renderPremodResults()",
        "edit": f"editItems={j(edit_items)};editSearchResults={j(results)};editDeletedRows=new Set([4]);editChangedRows=new Set([7]);"
                "showScreen('screen-input');switchMode('content');document.getElementById('content-widgets').style.display='none';"
                "document.getElementById('content-step-edit').style.display='';renderEditContent()",
        "compare": f"allEditions={j(eds)};renderResults();showScreen('screen-results');selectedSet=new Set([0,6,10,11]);openCompare()",
        "settings": "openSettings()",
    }


GEOMETRY_JS = """()=>{const s=document.querySelector('.screen.active');const r=s.getBoundingClientRect();
  const btns=document.querySelector('#screen-terminal.active .terminal-btns');
  return {vh:innerHeight,screenBottom:r.bottom,headerTop:document.querySelector('.header').getBoundingClientRect().top,
          termBtnsBottom:btns?btns.getBoundingClientRect().bottom:null}}"""

LAST_ITEM_JS = """()=>{const s=document.querySelector('.screen.active');s.scrollTop=s.scrollHeight;
  const sc=[...document.querySelectorAll('.screen.active .wz-table')].find(t=>t.offsetParent);
  if(sc)sc.scrollTop=sc.scrollHeight;
  const scope=sc||s;
  const last=[...scope.querySelectorAll('.book-card,.viz-card,tbody tr')].pop();
  return last?last.getBoundingClientRect().bottom:null}"""


def _serve():
    """Приложение на свободном порту в фоновом потоке."""
    import logging
    from werkzeug.serving import make_server
    from livelib_compare.factory import create_app

    logging.getLogger("werkzeug").setLevel(logging.ERROR)

    srv = make_server("127.0.0.1", 0, create_app(), threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}/"


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--only", nargs="*", help="имена экранов из списка сценариев")
    args = ap.parse_args()
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(Path(os.environ.get("LOCALAPPDATA", "")) / "ms-playwright"))
    from playwright.sync_api import sync_playwright

    scenarios = _scenarios()
    names = args.only or list(scenarios)
    args.out.mkdir(parents=True, exist_ok=True)
    srv, url = _serve()
    problems = []
    try:
        with sync_playwright() as p:
            br = p.chromium.launch()
            for w, h in SIZES:
                page = br.new_page(viewport={"width": w, "height": h})
                for scale in SCALES:
                    for name in names:
                        page.goto(url)
                        page.wait_for_load_state("networkidle")
                        page.evaluate(f"localStorage.setItem('llc-scale','{scale}');LLC.ui.applyScale()")
                        page.evaluate(scenarios[name])
                        page.wait_for_timeout(500)
                        tag = f"{name}@{w}x{h}x{scale}"
                        g = page.evaluate(GEOMETRY_JS)
                        if g["screenBottom"] > g["vh"] + 1:
                            problems.append(f"{tag}: экран уходит за край окна ({g['screenBottom']:.0f} > {g['vh']})")
                        if abs(g["headerTop"]) > 1:
                            problems.append(f"{tag}: шапка сдвинута ({g['headerTop']:.0f})")
                        if g["termBtnsBottom"] is not None and g["termBtnsBottom"] > g["vh"]:
                            problems.append(f"{tag}: кнопки терминала за краем окна")
                        page.screenshot(path=str(args.out / f"{name}_{w}x{h}_{scale}.png"))
                        if name in ("results", "viz", "premod", "edit"):
                            bottom = page.evaluate(LAST_ITEM_JS)
                            page.wait_for_timeout(200)
                            if bottom is not None and bottom > g["vh"] + 1:
                                problems.append(f"{tag}: последний элемент недостижим прокруткой ({bottom:.0f} > {g['vh']})")
                page.close()
            br.close()
    finally:
        srv.shutdown()
    print(f"[ui] скриншоты: {args.out}")
    for pr in problems:
        print("[ui] FAIL", pr)
    print("[ui] OK" if not problems else f"[ui] нарушений: {len(problems)}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
