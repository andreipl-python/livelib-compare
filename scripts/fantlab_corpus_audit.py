# -*- coding: utf-8 -*-
"""Аудитор корпуса fantlab (29.12.2026): прогон разбора по сохранённым
страницам изданий и поиск подозрительных случаев автоматическими детекторами.

Зачем: частные баги разбора (Б2/Б3/Б6/Б7) находились глазами по жалобам.
Корпус из тысяч изданий позволяет перейти к системному обходу: детекторы
сигнатур «разбор наверняка неверен» выбирают подозрительные случаи, они
группируются, и каждая группа разбирается один раз — либо чинится разбор
(с регрессионным тестом), либо признаётся нормой.

Ключевое решение: извлечение выполняет НАСТОЯЩИЙ код extension/content.js
в headless-браузере (playwright) — никакого дублирования логики на python,
иначе аудитор проверял бы дубликат, а не производственный путь. Затем
пункты проходят convert_items из домена — полный конвейер импорта.

Использование:
    venv312/Scripts/python.exe scripts/fantlab_corpus_audit.py [--limit N]

Выход: <корпус>/audit_report.json (все случаи) и audit_report.md (группы
с примерами). Перезапускаем в любой момент — корпус пополняется.
"""
import argparse
import io
import json
import os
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
        t = (it.get("search_title") or it.get("title") or "").strip()
        if re.fullmatch(r"\d{1,4}", t):
            out.append({"title": t, "author": (it.get("author") or "")[:60]})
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
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="потолок изданий (0 — все)")
    args = ap.parse_args()

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ids = []
    with io.open(INDEX_PATH, encoding="utf-8") as f:
        for line in f:
            rec = json.loads(line)
            if rec.get("has_content"):
                ids.append(rec["id"])
    ids.sort()
    if args.limit:
        ids = ids[: args.limit]
    print("изданий с содержанием: %d" % len(ids))

    from livelib_compare.domain.fantlab_import import convert_items
    from playwright.sync_api import sync_playwright

    js = extraction_js()
    eval_src = "(function(){" + js + "})()"

    stats = {"editions": 0, "items": 0, "works": 0, "sections": 0,
             "parse_failures": 0, "no_content_block": 0}
    findings = {name: [] for name in DETECTORS}
    started = time.time()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page()
        for n, eid in enumerate(ids):
            path = os.path.join(PAGES_DIR, "edition%d.html" % eid)
            if not os.path.exists(path):
                continue
            html = io.open(path, encoding="utf-8", errors="replace").read()
            try:
                page.set_content(html, wait_until="load", timeout=10000)
                out = page.evaluate(eval_src)
            except Exception as exc:
                stats["parse_failures"] += 1
                if stats["parse_failures"] < 5:
                    print("  сбой разбора edition%d: %s" % (eid, exc))
                continue
            data = json.loads(out) if out else None
            if not data or not data.get("items"):
                stats["no_content_block"] += 1
                continue
            raw = data["items"]
            lang = (data.get("meta") or {}).get("lang") or ""
            try:
                conv = convert_items(raw, lang)
            except Exception:
                conv = []
            stats["editions"] += 1
            stats["items"] += len(raw)
            stats["works"] += sum(1 for it in raw if it.get("kind") == "work")
            stats["sections"] += sum(1 for it in raw if it.get("kind") == "section")
            for name, detector in DETECTORS.items():
                try:
                    cases = detector(eid, raw, conv)
                except Exception:
                    cases = []
                for case in cases:
                    case["edition"] = eid
                    findings[name].append(case)
            if (n + 1) % 200 == 0:
                rate = (n + 1) / max(time.time() - started, 0.1)
                print("  %d/%d изданий (%.1f/с)…" % (n + 1, len(ids), rate))
        browser.close()

    report = {"stats": stats, "findings": findings,
              "counts": {k: len(v) for k, v in findings.items()}}
    with io.open(REPORT_JSON, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)

    lines = ["# Аудит корпуса fantlab", ""]
    lines.append(
        "Изданий обработано: %(editions)d, пунктов: %(items)d "
        "(произведений %(works)d, разделов %(sections)d). "
        "Сбоев разбора: %(parse_failures)d, без блока содержания: "
        "%(no_content_block)d." % stats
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

    print("готово за %.0f с: %s" % (time.time() - started, REPORT_MD))
    for name, count in sorted(report["counts"].items(), key=lambda kv: -kv[1]):
        print("  %-24s %d" % (name, count))


if __name__ == "__main__":
    main()
