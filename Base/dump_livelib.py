"""Diagnostic script: login to LiveLib, walk through the content editing flow,
and save HTML snapshots of every step so we can extract exact selectors."""

import os, time
from playwright.sync_api import sync_playwright

PW_PROFILE = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
    "LiveLibCompare", "pw_profile",
)
BOOK_URL = "https://www.livelib.ru/book/1002671854-dedushka-mazaj-i-zajtsy-na-nekrasov"
LOGIN = "zlobny_sow"
PASSWORD = "vfvf123"
OUT = os.path.join(os.path.dirname(__file__), "_dump")
os.makedirs(OUT, exist_ok=True)

def save(page, name):
    path = os.path.join(OUT, f"{name}.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(page.content())
    print(f"  -> saved {path} ({len(page.content())} chars)")

pw = sync_playwright().start()
os.makedirs(PW_PROFILE, exist_ok=True)
try:
    ctx = pw.chromium.launch_persistent_context(PW_PROFILE, headless=False, channel="chrome")
except Exception:
    ctx = pw.chromium.launch_persistent_context(PW_PROFILE, headless=False)
page = ctx.pages[0] if ctx.pages else ctx.new_page()

# Step 1: Main page + login
print("[1] Opening livelib.ru ...")
page.goto("https://www.livelib.ru", timeout=60000, wait_until="domcontentloaded")
page.wait_for_timeout(3000)
save(page, "01_main_page")

# Check if login needed
login_btn = page.locator("a:has-text('Войти'), button:has-text('Войти')").first
try:
    needs_login = login_btn.is_visible(timeout=5000)
except Exception:
    needs_login = False

if needs_login:
    print("[2] Logging in ...")
    login_btn.click()
    page.wait_for_timeout(2000)
    save(page, "02_login_popup")

    page.locator("button:has-text('Войти по почте'), a:has-text('Войти по почте')").first.click()
    page.wait_for_timeout(2000)
    save(page, "03_login_form")

    pwd = page.locator("input[type='password']").first
    pwd.wait_for(state="visible", timeout=5000)
    # Fill login field — visible text input before password
    for inp in [page.locator("input[type='text']"), page.locator("input[type='email']")]:
        try:
            if inp.last.is_visible(timeout=1000):
                inp.last.fill(LOGIN)
                break
        except Exception:
            continue
    pwd.fill(PASSWORD)
    page.wait_for_timeout(500)
    page.locator("button[type='submit']:has-text('Войти'), button:has-text('Войти')").last.click()
    page.wait_for_timeout(5000)
    save(page, "04_after_login")
    print("  Login done")
else:
    print("[2] Already logged in")

# Step 2: Book page (authenticated)
print("[3] Opening book page ...")
page.goto(BOOK_URL, timeout=60000, wait_until="domcontentloaded")
page.wait_for_timeout(3000)
save(page, "05_book_page_auth")

# Step 3: Click pencil -> contents editing
print("[4] Navigating to contents editing ...")
# We know from debug: the link is /book/1002671854/contents
link = page.locator("a[href*='/contents']").first
try:
    if link.is_visible(timeout=3000):
        link.click()
        page.wait_for_timeout(3000)
except Exception:
    # fallback: try summary
    page.locator("summary:has-text('Содержание')").first.click()
    page.wait_for_timeout(1000)
    page.locator("a[href]").filter(has_text="").first.click()
    page.wait_for_timeout(3000)

save(page, "06_contents_edit_page")

# Step 4: Click "Добавить новый пункт"
print("[5] Clicking 'Добавить новый пункт' ...")
page.locator("a:has-text('Добавить новый пункт')").first.click()
page.wait_for_timeout(2000)
save(page, "07_modal_add_item")

# Step 5: Select "Произведение" radio
print("[6] Selecting 'Произведение' radio ...")
page.locator("label:has-text('Произведение')").last.click()
page.wait_for_timeout(1500)
save(page, "08_modal_work_selected")

# Step 6: Fill search and click "Найти"
print("[7] Filling search ...")
search_inp = page.locator("input[name='search[text]']").first
search_inp.click()
search_inp.fill("Крестьянские дети")
page.wait_for_timeout(500)
save(page, "09_search_filled")

print("[8] Clicking 'Найти' ...")
page.locator("input[type='submit'], button:has-text('Найти')").first.click()
page.wait_for_timeout(3000)
save(page, "10_search_results")

# Step 7: Check for select dropdown
print("[9] Checking results ...")
sel = page.locator("select")
if sel.count() > 0:
    print(f"  Found <select> with {sel.first.locator('option').count()} options")
else:
    print("  No <select> found — checking for other result elements")
    # Log all visible elements that might be results
    save(page, "10b_no_select_debug")

print("\n=== DONE. HTML files saved to", OUT)
print("Close the browser window manually when done reviewing.")

# Keep browser open for inspection
input("Press Enter to close browser...")
ctx.close()
pw.stop()
