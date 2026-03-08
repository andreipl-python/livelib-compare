"""Тест: Playwright с Edge для LiveLib (без VPN)"""

URL = "https://www.livelib.ru/book/222767/editions/1012343318"

print("=" * 60)
print("ТЕСТ: Playwright + Edge (headless)")
print("=" * 60)
try:
    from playwright.sync_api import sync_playwright

    pw = sync_playwright().start()
    browser = pw.chromium.launch(headless=True)
    page = browser.new_page()
    print("  Браузер запущен, загружаю страницу...")
    page.goto(URL, timeout=60000)

    # Ждём реальный контент (reCAPTCHA решится автоматически)
    try:
        page.wait_for_selector("a.book-item__title", timeout=20000)
        print("  Контент загружен!")
    except:
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(5000)
        print("  Таймаут селектора, проверяю что получили...")

    html = page.content()
    browser.close()
    pw.stop()

    print(f"  Length: {len(html)}")
    print(f"  Has editions: {'book-item__title' in html}")
    rate_limited = len(html) < 10000 and "ratelimitcaptcha" in html
    print(f"  Rate-limited: {rate_limited}")

    if "book-item__title" in html:
        from bs4 import BeautifulSoup
        import re

        soup = BeautifulSoup(html, "html.parser")
        links = set()
        for a in soup.find_all("a", class_="book-item__title", href=True):
            href = a["href"]
            if re.match(r"^/book/\d+", href):
                links.add(href)
        print(f"  Найдено изданий: {len(links)}")
except Exception as e:
    print(f"  ERROR: {e}")

print()
print("ГОТОВО. Скопируйте вывод и покажите мне.")
