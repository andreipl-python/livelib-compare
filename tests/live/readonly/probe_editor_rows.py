"""Live read-only probe структуры existing rows редактора содержания (LLC-031).

Исследовательский скрипт, а не regression test: запускается вручную и
сохраняет sanitized структурные данные в `docs/research/editor_rows/`.
Никаких mutation requests — guards активны на протяжении всей сессии.

Запуск из корня репозитория:
    venv312/Scripts/python.exe tests/live/readonly/probe_editor_rows.py
"""

import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "Base"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from live_editor_support import (
    editor_contents_url,
    ensure_editor_authentication,
    ensure_editor_static_assets_ready,
    fetch_editor_page,
    install_editor_network_guards,
    make_editor_browser_session,
)

OUT_DIR = ROOT / "docs" / "research" / "editor_rows"

# JS extraction: структурные признаки каждой row без пользовательского текста.
EXTRACT_ROWS_JS = """
() => {
    const trs = document.querySelectorAll('#content-table tr[name="drag_content"]');
    return Array.from(trs).map((tr, idx) => {
        const tds = Array.from(tr.querySelectorAll(':scope > td')).map((td) => ({
            classes: td.className || '',
            width: td.getAttribute('width') || '',
            align: td.getAttribute('align') || '',
            tagNames: Array.from(td.children).map((c) => c.tagName.toLowerCase()),
            inputs: Array.from(td.querySelectorAll('input')).map((i) => ({
                type: i.type, name: i.name, id: i.id, classes: i.className || '',
                hasValue: Boolean(i.value),
            })),
            selects: Array.from(td.querySelectorAll('select')).map((s) => ({
                name: s.name, id: s.id, classes: s.className || '',
            })),
            links: Array.from(td.querySelectorAll('a')).map((a) => ({
                hrefPattern: (a.getAttribute('href') || '').replace(/\\d+/g, 'N'),
                classes: a.className || '',
                onclickName: ((a.getAttribute('onclick') || '').match(/^\\s*([\\w$]+)/) || [])[1] || '',
                target: a.target || '',
            })),
            images: Array.from(td.querySelectorAll('img')).map((im) => ({
                srcTail: (im.getAttribute('src') || '').split('/').pop(),
                classes: im.className || '',
                onclickName: ((im.getAttribute('onclick') || '').match(/^\\s*([\\w$]+)/) || [])[1] || '',
                title: im.title || '',
            })),
            spans: Array.from(td.querySelectorAll('span')).map((sp) => ({
                classes: sp.className || '', id: sp.id || '',
            })),
            textLength: (td.textContent || '').trim().length,
        }));
        return {
            index: idx,
            rowId: tr.id,
            classes: tr.className || '',
            attrs: {
                name: tr.getAttribute('name') || '',
                draggable: tr.getAttribute('draggable') || '',
            },
            cellCount: tds.length,
            cells: tds,
            hasWorkLink: Boolean(tr.querySelector('a[href*="/work/"]')),
            hasAuthorLink: Boolean(tr.querySelector('a[href*="/author/"]')),
        };
    });
}
"""

# Информация обмена/positions на уровне таблицы.
EXTRACT_TABLE_JS = """
() => {
    const table = document.querySelector('#content-table');
    const inner = document.querySelector('#content-table-inner');
    const sortable = Boolean(window.jQuery && window.jQuery('#content-table-inner').data('ui-sortable'));
    const result = {
        tableExists: Boolean(table),
        innerExists: Boolean(inner),
        jquerySortableAttached: sortable,
    };
    // inline scripts рядом с таблицей — ищем обработчики sortable/drag
    const scripts = Array.from(document.querySelectorAll('script:not([src])'));
    result.inlineScriptMarkers = [];
    for (const s of scripts) {
        const body = s.textContent || '';
        for (const marker of ['sortable', 'drag_content', 'content-sort', 'saveposition', 'movecontent']) {
            if (body.includes(marker) && !result.inlineScriptMarkers.includes(marker)) {
                result.inlineScriptMarkers.push(marker);
            }
        }
    }
    return result;
}
"""


def sanitize_html_fragment(html):
    """Удаляет пользовательские данные из HTML fragment, сохраняя структуру."""
    # текстовое содержимое заменяем placeholder'ом, ids маскируем
    html = re.sub(r">[^<]+<", lambda m: ">" + re.sub(r"\S", "x", m.group(0)[1:-1])[:40] + "<" if m.group(0)[1:-1].strip() else "><", html)
    html = re.sub(r"/(work|author|book)/\d+", r"/\1/N", html)
    html = re.sub(r"content-tr\d+", "content-trN", html)
    html = re.sub(r"content(-|_)id(-|_)?\d+", r"content\1id\2N", html)
    return html


def extract_row_outer_html(page, max_rows=6):
    """Sanitized outerHTML первых rows каждого визуального типа."""
    return page.evaluate(
        """
        (maxRows) => {
            const trs = document.querySelectorAll('#content-table tr[name="drag_content"]');
            const out = [];
            const seenWork = {yes: 0, no: 0};
            for (const tr of Array.from(trs)) {
                const hasWork = Boolean(tr.querySelector('a[href*="/work/"]'));
                const bucket = hasWork ? 'yes' : 'no';
                if (seenWork[bucket] >= maxRows) continue;
                seenWork[bucket] += 1;
                out.push({hasWorkLink: hasWork, html: tr.outerHTML});
                if (out.length >= maxRows * 2) break;
            }
            return out;
        }
        """,
        max_rows,
    )


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for stale in OUT_DIR.glob("*"):
        if stale.is_file():
            stale.unlink()

    session = make_editor_browser_session()
    mutation_requests = []
    blocked_requests = []
    observed = []

    def ensure_guards():
        if session.page is not None and session.page not in observed:
            install_editor_network_guards(session.page, mutation_requests, blocked_requests)
            observed.append(session.page)

    try:
        ensure_guards()
        edit_url = editor_contents_url()
        html = fetch_editor_page(session, edit_url, "страница редактирования содержания", on_browser_restart=ensure_guards)
        html = ensure_editor_authentication(session, html, edit_url, on_browser_restart=ensure_guards)
        html = ensure_editor_static_assets_ready(session, html)
        page = session.page
        page.wait_for_selector('#content-table tr[name="drag_content"]', timeout=10000)

        rows = page.evaluate(EXTRACT_ROWS_JS)
        table = page.evaluate(EXTRACT_TABLE_JS)
        fragments = extract_row_outer_html(page)

        for i, frag in enumerate(fragments):
            kind = "work" if frag["hasWorkLink"] else "nowork"
            path = OUT_DIR / f"row_{kind}_{i}.html"
            path.write_text(sanitize_html_fragment(frag["html"]), encoding="utf-8")

        analysis = {
            "source": edit_url.split("/contents")[0],
            "row_count": len(rows),
            "table": table,
            "rows": rows,
        }
        (OUT_DIR / "rows_analysis.json").write_text(
            json.dumps(analysis, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"rows: {len(rows)}")
        print(f"table: {json.dumps(table, ensure_ascii=False)}")
        print(f"fragments: {len(fragments)} -> {OUT_DIR}")
        if mutation_requests or blocked_requests:
            print(f"WARNING mutations={mutation_requests} blocked={blocked_requests}")
            return 1
        return 0
    except Exception as exc:
        print(f"PROBE FAILED: {type(exc).__name__}: {exc}")
        return 2
    finally:
        session.close()


if __name__ == "__main__":
    sys.exit(main())
