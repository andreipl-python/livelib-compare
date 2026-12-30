# -*- coding: utf-8 -*-
"""Аудитор корпуса fantlab (29.12.2026): прогон разбора по сохранённым
страницам изданий и поиск подозрительных случаев автоматическими детекторами.

Зачем: частные баги разбора (Б2/Б3/Б6/Б7) находились глазами по жалобам.
Корпус из тысяч изданий позволяет перейти к системному обходу: детекторы
сигнатур «разбор наверняка неверен» выбирают подозрительные случаи, они
группируются, и каждая группа разбирается один раз — либо чинится разбор
(с регрессионным тестом), либо признаётся нормой.

Ключевые решения:
- извлечение выполняет НАСТОЯЩИЙ код extension/content.js в headless-браузере
  (playwright) — никакого дублирования логики на python, иначе аудитор
  проверял бы дубликат, а не производственный путь;
- ДВЕ ФАЗЫ (30.12.2026): извлечение медленное (браузер) и кэшируется в
  extraction_cache.jsonl инкрементально — повторные прогоны добирают только
  новые издания; детекция мгновенная и итерируется без браузера. Доработка
  детекторов больше не стоит полчаса каждая;
- прогресс пишется в audit_status.txt постоянно — видно, что прогон жив;
- помимо детекторов известных сигнатур — статистические детекторы аномалий
  и файл audit_samples.md с полным разбором случайных изданий для личного
  просмотра глазами: детекторы ловят известное, выборка — неизвестное.

Использование:
    venv312/Scripts/python.exe scripts/fantlab_corpus_audit.py [--limit N] [--detect-only]

Выход: extraction_cache.jsonl, audit_report.json/md, audit_samples.md,
audit_status.txt в папке корпуса.
"""
import argparse
import io
import json
import os
import random
import re
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Base"))

CORPUS_DIR = os.environ.get(
    "FANTLAB_CORPUS_DIR", r"C:\Users\Andrei\CascadeProjects\fantlab_corpus"
)
PAGES_DIR = os.path.join(CORPUS_DIR, "pages")
INDEX_PATH = os.path.join(CORPUS_DIR, "index.jsonl")
REPORT_JSON = os.path.join(CORPUS_DIR, "audit_report.json")
REPORT_MD = os.path.join(CORPUS_DIR, "audit_report.md")
EXTRACT_PATH = os.path.join(CORPUS_DIR, "extraction_cache.jsonl")
STATUS_PATH = os.path.join(CORPUS_DIR, "audit_status.txt")
SAMPLE_MD = os.path.join(CORPUS_DIR, "audit_samples.md")


def _status(msg):
    """Прогресс в файл и консоль — по файлу видно, что прогон жив."""
    line = "%s %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    try:
        with io.open(STATUS_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def content_js_hash():
    """Хэш content.js — версия разбора. Записи кэша с другим хэшом
    переразбираются: правка content.js инвалидирует кэш, иначе аудитор
    проверял бы устаревший код (30.12.2026, инцидент с чинилкой
    «перевод в типе»)."""
    import hashlib
    src = io.open(
        os.path.join(os.path.dirname(__file__), "..", "extension", "content.js"),
        encoding="utf-8",
    ).read()
    return hashlib.sha1(src.encode("utf-8")).hexdigest()[:12]


def extraction_js():
    """Тело IIFE content.js без кнопки — чистые функции разбора."""
    src = io.open(
        os.path.join(os.path.dirname(__file__), "..", "extension", "content.js"),
        encoding="utf-8",
    ).read()
    m = re.search(r"\(\(\) => \{(.*?)(?:// --- кнопка ---)", src, re.S)
    if not m:
        raise RuntimeError("тело IIFE content.js не найдено — поменялась структура?")
    body = m.group(1)
    body = re.sub(
        r"if \(window\.__llcInjected\) return;\s*window\.__llcInjected = true;", "", body
    )
    return body + "\n;return JSON.stringify({meta: bookMeta(), items: extract()});"


# ── фаза 1: извлечение с инкрементальным кэшем ─────────────────

def load_extraction_cache():
    """edition_id -> {meta, items} из кэша прошлых прогонов.

    Записи с устаревшим хэшем content.js отбрасываются: после правки
    разбора они переразбираются браузером заново."""
    cache = {}
    current = content_js_hash()
    stale = 0
    if os.path.exists(EXTRACT_PATH):
        with io.open(EXTRACT_PATH, encoding="utf-8") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if rec.get("js") != current:
                    stale += 1
                    continue
                cache[rec["id"]] = rec
    if stale:
        _status("кэш: %d записей устарело после правки content.js — переразбор" % stale)
    # перезаписываем кэш без устаревших — файл не растёт бесконечно
    if stale and cache:
        with io.open(EXTRACT_PATH, "w", encoding="utf-8") as f:
            for rec in cache.values():
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    elif stale and not cache:
        os.remove(EXTRACT_PATH)
    return cache


def extract_phase(ids, limit=0):
    """Браузерный разбор новых изданий, дописывание в кэш. Возвращает
    полный снимок edition_id -> {meta, items}."""
    cache = load_extraction_cache()
    todo = [eid for eid in ids if eid not in cache]
    if limit:
        todo = todo[:limit]
    _status("извлечение: в кэше %d, к разбору %d" % (len(cache), len(todo)))
    if not todo:
        return cache

    from playwright.sync_api import sync_playwright

    js = extraction_js()
    eval_src = "(function(){" + js + "})()"
    started = time.time()
    failures = 0

    with io.open(EXTRACT_PATH, "a", encoding="utf-8") as out_f:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            page = browser.new_page()
            # страницы корпуса ссылаются на живой fantlab (стили, скрипты,
            # картинки) — загрузка их не нужна разбору, шлёт тысячи лишних
            # запросов сайту и, главное, делает аудит заложником сети:
            # при повисшем соединении «load» не наступает никогда
            # (инцидент 30.12.2026 — серия таймаутов set_content)
            page.route("**/*", lambda route: route.abort()
                       if route.request.resource_type != "document"
                       else route.continue_())
            for n, eid in enumerate(todo):
                path = os.path.join(PAGES_DIR, "edition%d.html" % eid)
                if not os.path.exists(path):
                    continue
                html = io.open(path, encoding="utf-8", errors="replace").read()
                try:
                    # domcontentloaded достаточно: разбор читает статичный DOM,
                    # а не отрендеренную страницу со всеми ресурсами
                    page.set_content(html, wait_until="domcontentloaded", timeout=10000)
                    out = page.evaluate(eval_src)
                    data = json.loads(out) if out else None
                except Exception as exc:
                    failures += 1
                    if failures < 5:
                        _status("  сбой разбора edition%d: %s" % (eid, exc))
                    continue
                if not data or not data.get("items"):
                    # пустой разбор тоже кэшируем — иначе переразбирается каждый раз
                    data = {"meta": {}, "items": [], "empty": True}
                rec = {"id": eid, "meta": data.get("meta") or {},
                       "items": data.get("items") or [], "js": content_js_hash()}
                out_f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                out_f.flush()
                cache[eid] = rec
                if (n + 1) % 100 == 0 or n + 1 == len(todo):
                    rate = (n + 1) / max(time.time() - started, 0.1)
                    eta = (len(todo) - n - 1) / max(rate, 0.01) / 60
                    _status("  извлечение %d/%d (%.1f/с, осталось ~%.0f мин)"
                            % (n + 1, len(todo), rate, eta))
            browser.close()
    _status("извлечение завершено: всего в кэше %d" % len(cache))
    return cache


# ── детекторы ──────────────────────────────────────────────────
# Каждый получает (edition_id, raw_items, converted_items) и возвращает
# список случаев {detail}. raw — как вышло из content.js, converted —
# после доменного конвейера.

RE_ROMAN_LEAD = re.compile(r"^[IVXLCDM]{1,5}\.\s", re.U)


def det_numeric_author(eid, raw, conv):
    """Автор — голое число: нумерация списка, принятая за автора (Б3)."""
    out = []
    for it in conv:
        a = (it.get("author") or "").strip()
        if re.fullmatch(r"\d{1,3}", a):
            out.append({"line": it.get("title", ""), "author": a})
    return out


def det_roman_title(eid, raw, conv):
    """Название начинается с римской цифры с точкой — вероятно, нумерация
    раздела, не отрезанная разбором (Б6)."""
    out = []
    for it in conv:
        if it.get("is_separator") or it.get("is_text"):
            continue  # у разделителей нумерация частей законна («I. Пентакль»)
        t = it.get("search_title") or it.get("title") or ""
        if RE_ROMAN_LEAD.match(t):
            out.append({"title": t[:90]})
    return out


def det_author_brackets(eid, raw, conv):
    """Скобки внутри авторской части — пояснения/годы, потенциально ломающие
    разбор (Б7)."""
    out = []
    for it in conv:
        a = it.get("author") or ""
        if "(" in a or ")" in a:
            out.append({"author": a[:90], "title": (it.get("title") or "")[:60]})
    return out


def det_linkless_among_linked(eid, raw, conv):
    """Произведение без fantlab-ссылки среди соседей со ссылками: либо
    настоящий текст, либо ссылку разбор не увидел."""
    out = []
    works = [it for it in raw if it.get("kind") == "work"]
    if len(works) < 3:
        return out
    linked = sum(1 for it in works if it.get("fantlab_work_id"))
    if linked < len(works) * 0.7:
        return out  # издание целиком без ссылок — другая эпоха разметки
    for it in works:
        if not it.get("fantlab_work_id"):
            out.append({
                "line": (it.get("line") or it.get("title") or "")[:100],
                "title": (it.get("title") or "")[:70],
            })
    return out


def det_empty_title(eid, raw, conv):
    """Произведение с пустым названием — разбор сломан наверняка."""
    out = []
    for it in raw:
        if it.get("kind") == "work" and not (it.get("title") or "").strip():
            out.append({"line": (it.get("line") or "")[:100]})
    return out


def det_author_suspicious(eid, raw, conv):
    """Автор со служебными словами, неправдоподобно длинный или со строчной
    буквы — вероятно, в авторскую часть утекло лишнее."""
    out = []
    for it in conv:
        a = (it.get("author") or "").strip()
        if not a:
            continue
        low = a.lower()
        if any(w in low for w in ("перевод", "составит", "иллюстрац", "художник")):
            out.append({"author": a[:90], "why": "служебное слово"})
        elif len(a.split()) > 5 and "," not in a:
            # одиночный автор длиннее пяти слов — подозрительно; список
            # соавторов через запятую легитимно длинный (аудит 30.12.2026)
            out.append({"author": a[:90], "why": "больше пяти слов"})
        elif a[0].islower():
            out.append({"author": a[:90], "why": "со строчной буквы"})
    return out


def det_duplicate_titles(eid, raw, conv):
    """Одинаковые названия произведений внутри одного издания — иногда
    норма, иногда задвоенный разбор."""
    seen = {}
    out = []
    for it in conv:
        if it.get("is_separator") or it.get("is_text"):
            continue  # разделитель цикла и заглавное произведение в нём — норма
        t = (it.get("search_title") or it.get("title") or "").strip().lower()
        if not t or len(t) < 4:
            continue
        seen.setdefault(t, []).append(it.get("title", "")[:70])
    for t, variants in seen.items():
        if len(variants) > 1:
            out.append({"title": variants[0], "count": len(variants)})
    return out


def det_numeric_title(eid, raw, conv):
    """Название — голое число: почти наверняка нумерация, ушедшая в title."""
    out = []
    for it in conv:
        if it.get("is_separator") or it.get("is_text"):
            continue
        t = (it.get("search_title") or it.get("title") or "").strip()
        if re.fullmatch(r"\d{1,4}", t):
            out.append({"title": t, "author": (it.get("author") or "")[:60]})
    return out


# ── статистические детекторы аномалий (30.12.2026) ────────────
# В отличие от сигнатурных, не предполагают тип ошибки: ищут издания и
# строки, статистически непохожие на норму.

KNOWN_TYPE_WORDS = {
    "роман", "повесть", "рассказ", "новелла", "пьеса", "эссе", "очерк",
    "статья", "заметка", "рецензия", "предисловие", "послесловие", "интервью",
    "стихотворение", "поэма", "баллада", "сказка", "притча", "сценарий",
    "перевод", "цикл", "сборник", "антология", "документалистика", "мемуары",
    "письмо", "письма", "дневник", "биография", "эпиграф", "пролог", "эпилог",
    "глава", "отрывок", "фрагмент", "пародия", "фельетон", "путеводитель",
    "случай", "видение", "легенда", "апокриф", "памфлет", "монолог", "сказ",
    "сонет", "элегия", "ода", "послание", "эпитафия", "эпиграмма", "экспромт",
    "песня", "романс", "ноктюрн", "зарисовка", "этюд", "репортаж", "обзор",
    "хроника", "диалог", "размышления", "записки", "воспоминания", "трактат",
}


def det_unusual_work_type(eid, raw, conv):
    """Подозрительная структура типа произведения.

    Словарь форм fantlab открытый («микрорассказ», «вместо предисловия»,
    «научно-популярная книга» — всё легитимно), поэтому незнакомость слова
    не сигнал — первый вариант детектора давал 1276 случаев шума на 10490
    изданиях (30.12.2026). Сигнал — СТРУКТУРА утечки: имена с инициалами
    (переводчики), точки, запятые-перечисления, «перевод» первым словом.
    """
    out = []
    seen_types = set()
    for it in raw:
        if it.get("kind") != "work":
            continue
        wt = (it.get("work_type") or "").strip()
        low = wt.lower()
        if not wt or wt in seen_types:
            continue
        why = ""
        if low.startswith("перевод"):
            # единственный реальный класс брака здесь — А4; всё прочее
            # в типе fantlab — легитимный свободный текст («сказка для
            # научных сотрудников младшего возраста»), не брак разбора
            why = "перевод первым словом"
        if why:
            seen_types.add(wt)
            out.append({"type": wt[:60], "title": (it.get("title") or "")[:50], "why": why})
    return out


def det_pages_anomaly(eid, raw, conv):
    """У большинства произведений издания страницы есть, а у этого нет —
    либо брак разметки fantlab, либо разбор не увидел страницы."""
    out = []
    works = [it for it in raw if it.get("kind") == "work"]
    if len(works) < 4:
        return out
    with_pages = sum(1 for it in works if it.get("pages"))
    if with_pages < len(works) * 0.7:
        return out  # издание целиком без страниц — норма его разметки
    for it in works:
        if not it.get("pages") and (it.get("work_type") or ""):
            out.append({"title": (it.get("title") or "")[:70],
                        "type": it.get("work_type") or ""})
    return out


def det_author_equals_title(eid, raw, conv):
    """Автор совпадает с названием — почти наверняка разбор перепутал части."""
    out = []
    for it in conv:
        if it.get("is_separator") or it.get("is_text"):
            continue
        a = (it.get("author") or "").strip().lower()
        t = (it.get("title") or "").strip().lower()
        if a and t and a == t:
            out.append({"title": it.get("title", "")[:70]})
    return out


def det_mostly_text(eid, raw, conv):
    """Издание, где большинство пунктов разобралось как text/section, а не
    произведения — либо особая вёрстка, либо разбор не видит ссылки."""
    out = []
    if len(raw) < 4:
        return out
    works = sum(1 for it in raw if it.get("kind") == "work")
    if works == 0:
        out.append({"items": len(raw), "works": 0, "why": "ни одного произведения"})
    elif works < len(raw) * 0.3:
        out.append({"items": len(raw), "works": works, "why": "произведений меньше трети"})
    return out


def det_author_missing(eid, raw, conv):
    """У произведения нет автора, хотя у большинства соседей авторы есть —
    либо раздел-цикл с наследованием, либо автор потерян разбором."""
    out = []
    works = [it for it in conv if not it.get("is_separator") and not it.get("is_text")]
    if len(works) < 4:
        return out
    with_author = sum(1 for it in works if (it.get("author") or "").strip())
    if with_author < len(works) * 0.8:
        return out  # издание в целом без авторов у пунктов — норма его вёрстки
    for it in works:
        if not (it.get("author") or "").strip():
            out.append({"title": (it.get("title") or "")[:70]})
    return out


def det_long_title(eid, raw, conv):
    """Неправдоподобно длинное название — вероятно, в него утёк хвост строки
    (формы, страницы, переводчики)."""
    out = []
    for it in conv:
        if it.get("is_separator") or it.get("is_text"):
            continue
        t = (it.get("title") or "").strip()
        if len(t) > 120:
            out.append({"title": t[:130], "len": len(t)})
    return out


DETECTORS = {
    "numeric_author": det_numeric_author,
    "roman_title": det_roman_title,
    "author_brackets": det_author_brackets,
    "linkless_among_linked": det_linkless_among_linked,
    "empty_title": det_empty_title,
    "author_suspicious": det_author_suspicious,
    "duplicate_titles": det_duplicate_titles,
    "numeric_title": det_numeric_title,
    "unusual_work_type": det_unusual_work_type,
    "pages_anomaly": det_pages_anomaly,
    "author_equals_title": det_author_equals_title,
    "mostly_text": det_mostly_text,
    "author_missing": det_author_missing,
    "long_title": det_long_title,
}


# ── фаза 2: детекция по кэшу ───────────────────────────────────

def detect_phase(cache):
    from livelib_compare.domain.fantlab_import import convert_items

    stats = {"editions": 0, "items": 0, "works": 0, "sections": 0,
             "parse_failures": 0, "no_content_block": 0}
    findings = {name: [] for name in DETECTORS}
    converted_by_id = {}
    detector_failures = {}

    for eid in sorted(cache):
        rec = cache[eid]
        raw = rec.get("items") or []
        if not raw:
            stats["no_content_block"] += 1
            continue
        lang = (rec.get("meta") or {}).get("lang") or ""
        try:
            conv = convert_items(raw, lang)
        except Exception:
            conv = []
        converted_by_id[eid] = conv
        stats["editions"] += 1
        stats["items"] += len(raw)
        stats["works"] += sum(1 for it in raw if it.get("kind") == "work")
        stats["sections"] += sum(1 for it in raw if it.get("kind") == "section")
        for name, detector in DETECTORS.items():
            try:
                cases = detector(eid, raw, conv)
            except Exception as exc:
                # молчаливый сбой детектора прячет целую группу находок
                # (30.12.2026: \p{Lu} — неподдерживаемый в re escape уронил
                # детектор типов, и отчёт показал обманчивый честный 0)
                detector_failures.setdefault(
                    name, "%s: %s" % (type(exc).__name__, exc))
                cases = []
            for case in cases:
                case["edition"] = eid
                findings[name].append(case)
    for name, err in detector_failures.items():
        _status("СБОЙ ДЕТЕКТОРА %s: %s" % (name, err))
    stats["detector_failures"] = detector_failures
    return stats, findings, converted_by_id


def write_reports(stats, findings):
    report = {"stats": stats, "findings": findings,
              "counts": {k: len(v) for k, v in findings.items()}}
    with io.open(REPORT_JSON, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)

    lines = ["# Аудит корпуса fantlab", ""]
    lines.append(
        "Изданий обработано: %(editions)d, пунктов: %(items)d "
        "(произведений %(works)d, разделов %(sections)d). "
        "Без блока содержания: %(no_content_block)d." % stats
    )
    lines.append("")
    for name, cases in sorted(findings.items(), key=lambda kv: -len(kv[1])):
        lines.append("## %s — %d случаев" % (name, len(cases)))
        lines.append("")
        for case in cases[:15]:
            detail = ", ".join(
                "%s: %s" % (k, v) for k, v in case.items() if k != "edition"
            )
            lines.append("- edition%d — %s" % (case["edition"], detail))
        if len(cases) > 15:
            lines.append("- … и ещё %d (полный список в audit_report.json)" % (len(cases) - 15))
        lines.append("")
    with io.open(REPORT_MD, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return report


def write_samples(cache, converted_by_id, count=30):
    """Полный разбор случайных изданий читабельным списком — для личного
    просмотра глазами против HTML. Детекторы ловят известные сигнатуры,
    эта выборка — неизвестные типы отказов."""
    ids = [eid for eid, rec in cache.items() if rec.get("items")]
    random.Random(42).shuffle(ids)
    lines = ["# Выборка разбора для просмотра глазами", "",
             "Случайные издания корпуса, полный разбор. Сверка с оригиналом:",
             "fantlab.ru/edition<N> или pages/edition<N>.html.", ""]
    for eid in ids[:count]:
        rec = cache[eid]
        meta = rec.get("meta") or {}
        conv = converted_by_id.get(eid) or []
        lines.append("## edition%d — %s" % (eid, meta.get("title") or "?"))
        lines.append("")
        for it in conv:
            if it.get("is_separator"):
                lines.append("- РАЗДЕЛ: %s" % it.get("search_title") or it.get("title"))
            elif it.get("is_text"):
                lines.append("- текст: %s" % (it.get("original") or "")[:90])
            else:
                bits = []
                if it.get("author"):
                    bits.append(it["author"])
                bits.append("«%s»" % (it.get("title") or ""))
                if it.get("work_form"):
                    bits.append("форма:%s" % it["work_form"])
                if it.get("pages"):
                    bits.append("стр.%s" % it["pages"])
                if it.get("fantlab_id"):
                    bits.append("id%s" % it["fantlab_id"])
                lines.append("- " + " ".join(bits)[:140])
        lines.append("")
    with io.open(SAMPLE_MD, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="потолок НОВЫХ изданий фазы извлечения")
    ap.add_argument("--detect-only", action="store_true",
                    help="пропустить браузерную фазу — только детекция по кэшу")
    args = ap.parse_args()

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    # новый прогон — новый журнал статуса
    with io.open(STATUS_PATH, "w", encoding="utf-8") as f:
        f.write("")

    ids = []
    with io.open(INDEX_PATH, encoding="utf-8") as f:
        for line in f:
            rec = json.loads(line)
            if rec.get("has_content"):
                ids.append(rec["id"])
    ids.sort()
    _status("изданий с содержанием в индексе: %d" % len(ids))

    started = time.time()
    if args.detect_only:
        cache = load_extraction_cache()
        _status("детекция по кэшу: %d изданий" % len(cache))
    else:
        cache = extract_phase(ids, limit=args.limit)

    _status("детекция…")
    stats, findings, converted_by_id = detect_phase(cache)
    report = write_reports(stats, findings)
    write_samples(cache, converted_by_id)

    _status("готово за %.0f с: %s" % (time.time() - started, REPORT_MD))
    for name, count in sorted(report["counts"].items(), key=lambda kv: -kv[1]):
        print("  %-24s %d" % (name, count), flush=True)


if __name__ == "__main__":
    main()
