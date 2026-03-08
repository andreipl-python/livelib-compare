import sys
import time
import json
import re
from itertools import combinations
from collections import defaultdict

import requests
from bs4 import BeautifulSoup


BASE_URL = "https://www.livelib.ru"
DEFAULT_URL = "https://www.livelib.ru/book/222767/editions/1012343318"
DELAY_BETWEEN_REQUESTS = 2

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
    "Accept-Encoding": "gzip, deflate, br",
}


def create_session():
    session = requests.Session()
    session.headers.update(HEADERS)
    return session


def get_edition_links(session, url):
    """Собирает ссылки на все издания со страницы изданий.

    Ссылки на издания имеют формат /book/ID-slug и находятся
    в элементах <a class="book-item__title">.
    """
    print(f"[*] Открываю страницу изданий: {url}")
    resp = session.get(url, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    links = set()
    # Ищем ссылки на книги в карточках изданий (только /book/, не /work/)
    for a in soup.find_all("a", class_="book-item__title", href=True):
        href = a["href"]
        if not re.match(r"^/book/\d+", href):
            continue
        if href.startswith("/"):
            href = BASE_URL + href
        clean = href.split("?")[0].split("#")[0]
        links.add(clean)

    # Фоллбэк: ищем /book/ID ссылки напрямую
    if not links:
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if re.match(r"^/book/\d+", href):
                full = BASE_URL + href.split("?")[0].split("#")[0]
                links.add(full)

    print(f"[+] Найдено {len(links)} ссылок на издания")
    return sorted(links)


def get_edition_contents(session, edition_url):
    """Заходит на страницу издания и извлекает блок 'Содержание'."""
    print(f"  [*] Загружаю: {edition_url}")
    try:
        resp = session.get(edition_url, timeout=15)
        resp.raise_for_status()
    except Exception as e:
        print(f"    [!] Ошибка загрузки: {e}")
        return {
            "url": edition_url,
            "title": "Ошибка",
            "year": "",
            "isbn": "",
            "label": "Ошибка",
            "contents": [],
        }

    soup = BeautifulSoup(resp.text, "html.parser")
    page_text = resp.text

    # Название
    title = "Без названия"
    h1 = soup.find("h1")
    if h1:
        title = h1.get_text(strip=True)

    # Год и ISBN
    year = ""
    isbn = ""
    year_match = re.search(r"Год издания[^<]*?(\d{4})", page_text, re.DOTALL)
    if year_match:
        year = year_match.group(1)
    isbn_match = re.search(r"ISBN[^<]*?([\d][\d\-X]{8,})", page_text, re.DOTALL)
    if isbn_match:
        isbn = isbn_match.group(1)

    # Издательство
    publisher = ""
    pub_match = soup.find("a", class_="bc-info__link", href=re.compile(r"/publisher/"))
    if pub_match:
        publisher = pub_match.get_text(strip=True)

    # Ищем содержание — /work/ ссылки внутри блока bc-info__content
    contents = []

    for info_item in soup.find_all("li", class_="bc-info__item_with_sections"):
        info_content = info_item.find("div", class_="bc-info__content")
        if not info_content:
            continue
        work_links = info_content.find_all("a", href=re.compile(r"^/work/"))
        if len(work_links) >= 2:
            for wl in work_links:
                text = wl.get_text(strip=True)
                if text and len(text) > 1:
                    contents.append(text)
            break

    # Фильтруем мусор и удаляем дубликаты, сохраняя порядок
    GARBAGE = {"произведение", "смотреть", "развернуть", "свернуть", "содержание"}
    seen = set()
    unique_contents = []
    for item in contents:
        normalized = item.strip().lower()
        if any(normalized.startswith(g) for g in GARBAGE):
            continue
        if re.match(r"^смотреть \d+$", normalized):
            continue
        if normalized not in seen and len(normalized) > 1:
            seen.add(normalized)
            unique_contents.append(item.strip())

    label = title
    if year:
        label += f" ({year})"
    if publisher:
        label += f" [{publisher}]"
    if isbn:
        label += f" ISBN: {isbn}"

    print(f"    [+] {label}: {len(unique_contents)} произведений")

    return {
        "url": edition_url,
        "title": title,
        "year": year,
        "isbn": isbn,
        "publisher": publisher,
        "label": label,
        "contents": unique_contents,
    }


def compare_editions(editions):
    """Сравнивает содержания всех изданий между собой."""
    groups = defaultdict(list)
    for ed in editions:
        if ed["contents"]:
            key = tuple(sorted([c.lower() for c in ed["contents"]]))
            groups[key].append(ed)

    no_contents = [ed for ed in editions if not ed["contents"]]

    print("\n" + "=" * 80)
    print("РЕЗУЛЬТАТЫ СРАВНЕНИЯ СОДЕРЖАНИЙ")
    print("=" * 80)

    group_num = 0
    for key, group_editions in groups.items():
        group_num += 1
        if len(group_editions) > 1:
            print(
                f"\n--- ГРУППА {group_num} (ОДИНАКОВОЕ содержание, {len(group_editions)} изданий) ---"
            )
        else:
            print(f"\n--- ГРУППА {group_num} (уникальное содержание) ---")

        for ed in group_editions:
            print(f"  * {ed['label']}")
            print(f"    URL: {ed['url']}")

        print(f"  Произведения ({len(key)}):")
        for item in sorted(key):
            print(f"    - {item}")

    if no_contents:
        print(f"\n--- БЕЗ СОДЕРЖАНИЯ ({len(no_contents)} изданий) ---")
        for ed in no_contents:
            print(f"  * {ed['label']}")
            print(f"    URL: {ed['url']}")

    # Попарное сравнение (только для изданий с содержанием)
    editions_with_contents = [ed for ed in editions if ed["contents"]]
    if len(editions_with_contents) >= 2:
        print("\n" + "=" * 80)
        print("ПОПАРНОЕ СРАВНЕНИЕ")
        print("=" * 80)

        for ed1, ed2 in combinations(editions_with_contents, 2):
            set1 = set(c.lower() for c in ed1["contents"])
            set2 = set(c.lower() for c in ed2["contents"])

            if set1 == set2:
                status = "== ОДИНАКОВЫЕ"
            else:
                common = set1 & set2
                only1 = set1 - set2
                only2 = set2 - set1
                status = (
                    f"!= РАЗЛИЧАЮТСЯ (общих: {len(common)}, "
                    f"только в 1-м: {len(only1)}, только во 2-м: {len(only2)})"
                )

            print(f"\n  [{ed1['label']}]")
            print(f"  vs [{ed2['label']}]")
            print(f"  -> {status}")

            if set1 != set2:
                only1 = set1 - set2
                only2 = set2 - set1
                if only1:
                    print(f"    Только в 1-м:")
                    for item in sorted(only1):
                        print(f"      - {item}")
                if only2:
                    print(f"    Только во 2-м:")
                    for item in sorted(only2):
                        print(f"      - {item}")

    return groups


def save_results(editions, filename="results.json"):
    """Сохраняет результаты в JSON файл."""
    data = []
    for ed in editions:
        data.append(
            {
                "title": ed["title"],
                "year": ed["year"],
                "isbn": ed["isbn"],
                "publisher": ed.get("publisher", ""),
                "url": ed["url"],
                "contents": ed["contents"],
            }
        )

    with open(filename, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"\n[+] Результаты сохранены в {filename}")


def main():
    url = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_URL
    session = create_session()

    # 1. Собираем ссылки на издания
    edition_links = get_edition_links(session, url)

    if not edition_links:
        print("[!] Не удалось найти ссылки на издания. Проверьте URL.")
        return

    # 2. Парсим содержание каждого издания
    print(f"\n[*] Начинаю парсинг содержания {len(edition_links)} изданий...\n")
    editions = []
    for i, link in enumerate(edition_links, 1):
        print(f"[{i}/{len(edition_links)}]")
        edition_data = get_edition_contents(session, link)
        editions.append(edition_data)
        time.sleep(DELAY_BETWEEN_REQUESTS)

    # 3. Сравниваем содержания
    compare_editions(editions)

    # 4. Сохраняем результаты
    save_results(editions)

    print("\n[*] Готово!")


if __name__ == "__main__":
    main()
