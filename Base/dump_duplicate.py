"""Diagnostic: navigate book page -> contents edit -> add duplicate -> capture response"""

import os, time, json
from playwright.sync_api import sync_playwright

PW_PROFILE = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
    "LiveLibCompare",
    "pw_profile",
)
BOOK_URL = "https://www.livelib.ru/book/1002671854-dedushka-mazaj-i-zajtsy-na-nekrasov"
OUT = os.path.join(os.path.dirname(__file__), "_dump")
os.makedirs(OUT, exist_ok=True)


def save(page, name):
    path = os.path.join(OUT, f"{name}.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(page.content())
    print(f"  -> saved {path}")


pw = sync_playwright().start()
os.makedirs(PW_PROFILE, exist_ok=True)
try:
    ctx = pw.chromium.launch_persistent_context(
        PW_PROFILE, headless=False, channel="chrome"
    )
except Exception:
    ctx = pw.chromium.launch_persistent_context(PW_PROFILE, headless=False)
page = ctx.pages[0] if ctx.pages else ctx.new_page()

# Track ALL dialog events
dialogs = []


def on_dialog(dialog):
    print(f"  *** DIALOG: type={dialog.type}, message={dialog.message}")
    dialogs.append({"type": dialog.type, "message": dialog.message})
    dialog.dismiss()


page.on("dialog", on_dialog)

# Track console messages
console_msgs = []


def on_console(msg):
    txt = msg.text.lower()
    if any(
        w in txt for w in ["содержани", "already", "уже", "error", "alert", "duplicate"]
    ):
        print(f"  *** CONSOLE: {msg.text[:200]}")
        console_msgs.append(msg.text)


page.on("console", on_console)

# Intercept AJAX responses related to content saving
ajax_responses = []


def on_response(response):
    url = response.url
    if (
        "livelib.ru" in url
        and response.request.method == "POST"
        and "yandex" not in url
        and "google" not in url
        and "posthog" not in url
    ):
        try:
            body = response.text()
        except Exception:
            body = "<binary>"
        print(f"  *** AJAX: {response.status} POST {url[:100]}")
        print(f"      body: {body[:400]}")
        ajax_responses.append(
            {"url": url, "status": response.status, "body": body[:3000]}
        )


page.on("response", on_response)

# Step 1: Open book page
print("[1] Opening book page...")
page.goto(BOOK_URL, timeout=60000, wait_until="domcontentloaded")
page.wait_for_timeout(3000)

# Step 2: Navigate to contents editing via link
print("[2] Navigating to contents edit...")
link = page.locator("a[href*='/contents']").first
link.click()
page.wait_for_timeout(3000)
save(page, "20_contents_edit")

# Step 3: Extract JS function sources AFTER page loaded
print("[3] Extracting JS functions...")
for fn_name in [
    "save_content",
    "searchwork_content",
    "content_select_work",
    "get_content",
]:
    try:
        src = page.evaluate(
            f"typeof {fn_name} === 'function' ? {fn_name}.toString() : 'NOT_FOUND'"
        )
        if src != "NOT_FOUND":
            print(f"  {fn_name}: {len(src)} chars")
            with open(
                os.path.join(OUT, f"{fn_name}_source.js"), "w", encoding="utf-8"
            ) as f:
                f.write(src)
        else:
            print(f"  {fn_name}: NOT FOUND")
    except Exception as e:
        print(f"  {fn_name}: ERROR {e}")

# Step 4: Click "Добавить новый пункт"
print("\n[4] Clicking 'Добавить новый пункт'...")
page.locator("#content-add").click()
page.wait_for_timeout(2000)

# NOW extract functions again (they may load with the form)
print("[4b] Re-extracting JS functions after form loaded...")
for fn_name in ["save_content", "searchwork_content", "content_select_work"]:
    try:
        src = page.evaluate(
            f"typeof {fn_name} === 'function' ? {fn_name}.toString() : 'NOT_FOUND'"
        )
        if src != "NOT_FOUND":
            print(f"  {fn_name}: {len(src)} chars")
            with open(
                os.path.join(OUT, f"{fn_name}_source.js"), "w", encoding="utf-8"
            ) as f:
                f.write(src)
        else:
            print(f"  {fn_name}: NOT FOUND (still)")
    except Exception as e:
        print(f"  {fn_name}: ERROR {e}")

# Step 5: Select "Произведение" and search
print("\n[5] Selecting 'Произведение' radio...")
page.locator("input[name='content\\[is_section\\]'][value='0']").check()
page.wait_for_timeout(1000)

print("[6] Searching for 'Крестьянские дети'...")
search_inp = page.locator("#search-work")
search_inp.click()
search_inp.fill("Крестьянские дети")
page.wait_for_timeout(300)
page.locator("#searchbtn").click()
page.wait_for_timeout(3000)

# Step 6: Select first Некрасов option
print("[7] Selecting first Некрасов option...")
holder = page.locator("#result-work-holder")
options = holder.locator("span.select-option[data-value]:not([data-value='0'])")
opt_count = options.count()
print(f"  Options: {opt_count}")

if opt_count > 0:
    best = 0
    for oi in range(opt_count):
        txt = options.nth(oi).text_content() or ""
        if "некрасов" in txt.lower():
            best = oi
            break
    sel_text = (options.nth(best).text_content() or "").strip()
    print(f"  Selected: {sel_text[:100]}")

    page.locator("div.current-select-work").click()
    page.wait_for_timeout(500)
    options.nth(best).scroll_into_view_if_needed()
    options.nth(best).click(force=True)
    page.wait_for_timeout(800)

    # Step 7: Click save — capture EVERYTHING
    print("\n[8] Clicking 'Сохранить' — watching for duplicate mechanism...")
    dialogs.clear()
    console_msgs.clear()
    ajax_responses.clear()

    page.locator("input[name='btn_save']").click()
    page.wait_for_timeout(4000)

    save(page, "21_after_save_duplicate")

    print(f"\n{'='*60}")
    print(f"DIALOGS captured: {len(dialogs)}")
    for d in dialogs:
        print(f"  type={d['type']}, msg={d['message']}")
    print(f"\nCONSOLE msgs: {len(console_msgs)}")
    for c in console_msgs:
        print(f"  {c[:200]}")
    print(f"\nAJAX responses: {len(ajax_responses)}")
    for r in ajax_responses:
        print(f"  {r['status']} {r['url'][:100]}")
        print(f"  body: {r['body'][:500]}")

    # Check page for any visible messages
    print(f"\nVisible messages on page:")
    body_text = page.locator("body").text_content() or ""
    for phrase in ["уже находится", "уже есть", "дубликат", "duplicate", "already"]:
        if phrase.lower() in body_text.lower():
            idx = body_text.lower().index(phrase.lower())
            print(
                f"  Found '{phrase}' in page text at pos {idx}: ...{body_text[max(0,idx-50):idx+100]}..."
            )

    with open(os.path.join(OUT, "duplicate_results.json"), "w", encoding="utf-8") as f:
        json.dump(
            {"dialogs": dialogs, "console": console_msgs, "ajax": ajax_responses},
            f,
            ensure_ascii=False,
            indent=2,
        )

print("\n=== DONE ===")
input("Press Enter to close browser...")
ctx.close()
pw.stop()
