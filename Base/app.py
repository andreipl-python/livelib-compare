"""
LiveLib Compare — Flask application entry point.
Routes only; all logic is in dedicated modules.
"""

import sys
import re
import queue

from flask import Flask, render_template, request, Response, jsonify, send_file

from config import (
    APP_VERSION,
    RE_AUTHOR_URL,
    RE_BOOK_URL,
    load_settings,
    save_settings,
    resource_path,
)
from logging_system import (
    log_startup,
    log_info,
    log_error,
    get_log_file_path,
    get_log_size_info,
    export_logs_combined,
)
from text_processing import normalize_content_list
from parsers import run_parser, run_books_parser, run_author_parser
from content_editor import (
    run_content_filler,
    run_content_search,
    run_update_content,
    run_load_content,
    run_copy_content,
    research_items_sync,
)
from tasks import tasks, create_task, start_background, stream_generator
from storage import (
    list_saved,
    save_result,
    load_saved,
    delete_saved,
    rename_saved,
    list_viz,
    save_viz,
    load_viz,
    delete_viz,
    rename_viz,
)
from fun_facts import get_random_fact


app = Flask(__name__, template_folder=resource_path("templates"))


@app.after_request
def add_no_cache(response):
    if response.content_type and "text/html" in response.content_type:
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response


@app.route("/")
def index():
    return render_template("index.html", version=APP_VERSION)


# ── Settings ──


@app.route("/settings", methods=["GET"])
def get_settings():
    s = load_settings()
    pwd = s.get("livelib_password", "")
    s["livelib_password_masked"] = ("*" * len(pwd)) if pwd else ""
    return jsonify(s)


@app.route("/settings", methods=["POST"])
def post_settings():
    body = request.json or {}
    current = load_settings()
    if "livelib_login" in body:
        current["livelib_login"] = body["livelib_login"].strip()
    if "livelib_password" in body and body["livelib_password"] != current.get(
        "livelib_password_masked", ""
    ):
        current["livelib_password"] = body["livelib_password"]
    if "telegram_chat_id" in body:
        current["telegram_chat_id"] = body["telegram_chat_id"].strip()
    save_settings(current)
    return jsonify({"ok": True})


# ── Parsing ──


@app.route("/parse", methods=["POST"])
def start_parse():
    url = request.json.get("url", "").strip()
    if not url or "livelib.ru" not in url:
        return jsonify({"error": "Некорректный URL"}), 400

    task_id, log_q, result, cancel_evt = create_task("parse_edition")
    start_background(run_parser, (url, log_q, result, cancel_evt))
    return jsonify({"task_id": task_id})


@app.route("/parse_books", methods=["POST"])
def start_parse_books():
    urls = request.json.get("urls", [])
    clean = []
    bad = []
    for i, u in enumerate(urls, 1):
        u = u.strip()
        if not u:
            continue
        u = u.split("?")[0].split("#")[0]
        if RE_BOOK_URL.match(u):
            clean.append(u)
        else:
            bad.append(str(i))
    if bad:
        return (
            jsonify(
                {
                    "error": f"Некорректные ссылки (строки {', '.join(bad)}). Формат: https://www.livelib.ru/book/1234567890-название"
                }
            ),
            400,
        )
    if len(clean) < 2:
        return jsonify({"error": "Нужно минимум 2 корректные ссылки на книги"}), 400
    if len(clean) > 20:
        return jsonify({"error": "Максимум 20 ссылок"}), 400

    task_id, log_q, result, cancel_evt = create_task("parse_books")
    start_background(run_books_parser, (clean, log_q, result, cancel_evt))
    return jsonify({"task_id": task_id})


@app.route("/parse_author", methods=["POST"])
def start_parse_author():
    url = request.json.get("url", "").strip()
    if not url or not RE_AUTHOR_URL.match(url):
        return (
            jsonify(
                {
                    "error": "Некорректный URL автора. Формат: https://www.livelib.ru/author/12345/latest/paper-... или /top/paper-..."
                }
            ),
            400,
        )

    task_id, log_q, result, cancel_evt = create_task("parse_author")
    start_background(run_author_parser, (url, log_q, result, cancel_evt))
    return jsonify({"task_id": task_id})


# ── Content ──


@app.route("/normalize_content", methods=["POST"])
def api_normalize_content():
    body = request.json or {}
    raw_text = body.get("text", "")
    if not raw_text.strip():
        return jsonify({"error": "Текст пуст"}), 400
    items = normalize_content_list(raw_text)
    return jsonify({"items": items})


@app.route("/fill_content", methods=["POST"])
def start_fill_content():
    body = request.json or {}
    book_url = body.get("url", "").strip()
    items = body.get("items", [])

    if not book_url or not RE_BOOK_URL.match(book_url.split("?")[0].split("#")[0]):
        return (
            jsonify(
                {
                    "error": "Некорректный URL книги. Формат: https://www.livelib.ru/book/1234567890-название"
                }
            ),
            400,
        )
    if not items:
        return jsonify({"error": "Список произведений пуст"}), 400

    task_id, log_q, result, cancel_evt = create_task("fill_content")
    start_background(run_content_filler, (book_url, items, log_q, result, cancel_evt))
    return jsonify({"task_id": task_id})


@app.route("/search_content", methods=["POST"])
def start_search_content():
    body = request.json or {}
    book_url = body.get("url", "").strip()
    items = body.get("items", [])

    if not book_url or not RE_BOOK_URL.match(book_url.split("?")[0].split("#")[0]):
        return jsonify({"error": "Некорректный URL книги"}), 400
    if not items:
        return jsonify({"error": "Список пуст"}), 400

    task_id, log_q, result, cancel_evt = create_task("search_content")
    start_background(
        run_content_search, (book_url, items, log_q, result, cancel_evt, task_id)
    )
    return jsonify({"task_id": task_id})


@app.route("/research_items", methods=["POST"])
def api_research_items():
    """Re-search one or more items synchronously."""
    body = request.json or {}
    book_url = body.get("book_url", "").strip()
    items = body.get("items", [])

    if not book_url or not items:
        return jsonify({"error": "book_url и items обязательны", "results": {}})

    log_q = queue.Queue()
    try:
        results = research_items_sync(book_url, items, log_q)
    except Exception as e:
        return jsonify({"error": str(e), "results": {}})

    return jsonify({"results": results})


@app.route("/load_active_content", methods=["POST"])
def api_load_active_content():
    """Start background task to load existing content from book page."""
    body = request.json or {}
    book_url = body.get("url", "").strip()

    if not book_url or not RE_BOOK_URL.match(book_url.split("?")[0].split("#")[0]):
        return jsonify({"error": "Некорректный URL книги"}), 400

    task_id, log_q, result, cancel_evt = create_task("load_content")
    start_background(run_load_content, (book_url, log_q, result, cancel_evt))
    return jsonify({"task_id": task_id})


@app.route("/update_content", methods=["POST"])
def start_update_content():
    """Update content with diff algorithm."""
    body = request.json or {}
    book_url = body.get("url", "").strip()
    items = body.get("items", [])
    premod_results = body.get("premod_results", [])

    if not book_url or not RE_BOOK_URL.match(book_url.split("?")[0].split("#")[0]):
        return jsonify({"error": "Некорректный URL книги"}), 400

    # Empty items list = delete all content (allowed)

    # Build final items using premod_results
    final_items = []
    for i, item in enumerate(items):
        fi = dict(item)
        if premod_results and i < len(premod_results):
            pr = premod_results[i]
            if pr.get("best_match"):
                fi["_premod_value"] = pr["best_match"].get("value", "")
                fi["_premod_text"] = pr["best_match"].get("text", "")
            if pr.get("searched") and not pr.get("best_match"):
                fi["_force_text"] = True
        if not fi.get("_premod_value") and not fi.get("_force_text"):
            wid = fi.get("work_id", "")
            if wid and fi.get("is_work"):
                fi["_premod_value"] = wid
        final_items.append(fi)

    task_id, log_q, result, cancel_evt = create_task("update_content")
    start_background(
        run_update_content, (book_url, final_items, log_q, result, cancel_evt)
    )
    return jsonify({"task_id": task_id})


@app.route("/copy_content", methods=["POST"])
def start_copy_content():
    body = request.json or {}
    source_url = body.get("source_url", "").strip()
    target_url = body.get("target_url", "").strip()

    for label, url in [("источника", source_url), ("получателя", target_url)]:
        if not url or not RE_BOOK_URL.match(url.split("?")[0].split("#")[0]):
            return (
                jsonify(
                    {
                        "error": f"Некорректный URL книги-{label}. Формат: https://www.livelib.ru/book/1234567890-название"
                    }
                ),
                400,
            )

    task_id, log_q, result, cancel_evt = create_task("copy_content")
    start_background(
        run_copy_content, (source_url, target_url, log_q, result, cancel_evt)
    )
    return jsonify({"task_id": task_id})


# ── Task streaming ──


@app.route("/stream/<task_id>")
def stream(task_id):
    if task_id not in tasks:
        return "Task not found", 404
    return Response(
        stream_generator(task_id),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.route("/cancel/<task_id>", methods=["POST"])
def cancel_task(task_id):
    if task_id in tasks:
        tasks[task_id]["cancel"].set()
    return jsonify({"ok": True})


@app.route("/results/<task_id>")
def get_results(task_id):
    if task_id not in tasks:
        return jsonify({"error": "Task not found"}), 404
    result = tasks[task_id]["result"]
    return jsonify(result)


# ── Fun facts ──


@app.route("/api/fun-fact")
def api_fun_fact():
    icon, text = get_random_fact()
    return jsonify({"icon": icon, "text": text})


# ── Saved results ──


@app.route("/saved")
def api_list_saved():
    return jsonify(list_saved())


@app.route("/save", methods=["POST"])
def api_save_results():
    result, error = save_result(request.json)
    if error:
        return jsonify({"error": error}), 400
    return jsonify(result)


@app.route("/saved/<save_id>/rename", methods=["POST"])
def api_rename_saved(save_id):
    body = request.json
    new_name = body.get("name", "").strip()
    if not new_name:
        return jsonify({"error": "Укажите название"}), 400
    if not rename_saved(save_id, new_name):
        return jsonify({"error": "Не найдено"}), 404
    return jsonify({"ok": True})


@app.route("/saved/<save_id>")
def api_load_saved(save_id):
    data = load_saved(save_id)
    if data is None:
        return jsonify({"error": "Не найдено"}), 404
    return jsonify(data)


@app.route("/saved/<save_id>", methods=["DELETE"])
def api_delete_saved(save_id):
    delete_saved(save_id)
    return jsonify({"ok": True})


# ── Visualizations ──


@app.route("/viz/list")
def api_viz_list():
    return jsonify(list_viz())


@app.route("/viz/save", methods=["POST"])
def api_viz_save():
    result, error = save_viz(request.json)
    if error:
        return jsonify({"error": error}), 400
    return jsonify(result)


@app.route("/viz/<save_id>")
def api_viz_load(save_id):
    data = load_viz(save_id)
    if data is None:
        return jsonify({"error": "Не найдено"}), 404
    return jsonify(data)


@app.route("/viz/<save_id>", methods=["DELETE"])
def api_viz_delete(save_id):
    delete_viz(save_id)
    return jsonify({"ok": True})


@app.route("/viz/<save_id>/rename", methods=["POST"])
def api_viz_rename(save_id):
    body = request.json
    new_name = body.get("name", "").strip()
    if not new_name:
        return jsonify({"error": "Укажите название"}), 400
    if not rename_viz(save_id, new_name):
        return jsonify({"error": "Не найдено"}), 404
    return jsonify({"ok": True})


# ── Logs ──


@app.route("/logs/info")
def api_logs_info():
    """Return log file size info."""
    return jsonify(
        {
            "path": get_log_file_path(),
            "size_bytes": get_log_size_info(),
        }
    )


@app.route("/logs/download")
def api_logs_download():
    """Download combined log file."""
    import tempfile, datetime as _dt

    combined = export_logs_combined()
    if not combined:
        return jsonify({"error": "Логи пусты"}), 404
    fname = f"livelib_compare_logs_{_dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
    tmp = tempfile.NamedTemporaryFile(
        delete=False, suffix=".txt", mode="w", encoding="utf-8"
    )
    tmp.write(combined)
    tmp.close()
    return send_file(
        tmp.name, as_attachment=True, download_name=fname, mimetype="text/plain"
    )


# ── Entry point ──


if __name__ == "__main__":
    port = 5000
    is_exe = getattr(sys, "_MEIPASS", None) is not None
    log_startup()
    if is_exe:
        from tray import run_with_tray

        run_with_tray(app, port)
    else:
        app.run(debug=True, port=port, threaded=True)
