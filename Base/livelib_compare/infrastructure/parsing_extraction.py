"""Pure HTML extraction для parsers (LLC-045).

Extraction functions отделены от browser navigation: никаких Playwright
вызовов — только HTML/JSON/payload parsing. Перенесено из legacy `parsers.py`
без изменения поведения; result keys сохранены. `parsers.py` ре-экспортирует
имена для совместимости consumers и test seams.
"""

import json
import re
from collections import defaultdict

from bs4 import BeautifulSoup

from config import (
    BASE_URL,
    GARBAGE_WORDS,
    RE_AUTHOR_HREF,
    RE_BOOK_LINK,
    RE_COVER_URL,
    RE_GARBAGE_LOOK,
    RE_ISBN,
    RE_PUBLISHER,
    RE_VOLUME_TAG,
    RE_SET_TAG,
    RE_COLLECTION_TAG,
    RE_WORK_LINK,
    RE_YEAR,
)


def _iter_next_flight_payloads(html):
    """Возвращает декодированные Next.js Flight payload с dehydrated query state."""
    soup = BeautifulSoup(html, "html.parser")
    prefix = "self.__next_f.push("
    for script in soup.find_all("script"):
        text = script.string or script.get_text() or ""
        body = text.strip()
        if not body.startswith(prefix):
            continue
        if body.endswith(";"):
            body = body[:-1]
        if not body.endswith(")"):
            continue
        try:
            outer = json.loads(body[len(prefix) : -1])
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        if (
            isinstance(outer, list)
            and len(outer) > 1
            and isinstance(outer[1], str)
        ):
            yield outer[1]

def _extract_json_array_at(text, marker_pos):
    """Извлекает сбалансированный JSON-массив после маркера ``\"queries\":``."""
    start = text.find("[", marker_pos + len('"queries":'))
    if start < 0:
        return None

    depth = 0
    in_string = False
    escaped = False
    quote = chr(34)
    backslash = chr(92)

    for pos in range(start, len(text)):
        char = text[pos]
        if in_string:
            if escaped:
                escaped = False
            elif char == backslash:
                escaped = True
            elif char == quote:
                in_string = False
            continue

        if char == quote:
            in_string = True
        elif char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth == 0:
                return text[start : pos + 1]
    return None

def _extract_dehydrated_queries(html):
    """Извлекает записи React Query cache, встроенные в современный HTML LiveLib."""
    queries = []
    seen_hashes = set()
    for payload in _iter_next_flight_payloads(html):
        pos = 0
        while True:
            pos = payload.find('"queries":', pos)
            if pos < 0:
                break
            array_text = _extract_json_array_at(payload, pos)
            pos += 1
            if not array_text:
                continue
            try:
                batch = json.loads(array_text)
            except ValueError:
                continue
            if not isinstance(batch, list):
                continue
            for query in batch:
                if not isinstance(query, dict):
                    continue
                query_hash = query.get("queryHash")
                if query_hash and query_hash in seen_hashes:
                    continue
                if query_hash:
                    seen_hashes.add(query_hash)
                queries.append(query)
    return queries

def _query_payload(query):
    """Возвращает успешный payload из записи dehydrated React Query."""
    if not isinstance(query.get("queryKey"), list):
        return None
    state = query.get("state") or {}
    data = state.get("data") or {}
    if data.get("status") != 200:
        return None
    payload = data.get("payload")
    return payload if isinstance(payload, dict) else None

def _extract_modern_art_edition_state(html):
    """Извлекает detail/detailed/contents/sections state современной публичной страницы издания."""
    result = {"detail": None, "detailed": None, "contents": None, "sections": None}
    for query in _extract_dehydrated_queries(html):
        key = query.get("queryKey")
        if not isinstance(key, list) or len(key) < 2 or key[0] != "artEditions":
            continue
        kind = key[1]
        if kind not in result or result[kind] is not None:
            continue
        if kind == "detailed":
            # подзапросы вида ["artEditions","detailed",id,"similars",...]
            # содержат другие данные — серия живёт только в корневом detailed
            if len(key) != 3:
                continue
        payload = _query_payload(query)
        if payload is not None and "data" in payload:
            result[kind] = payload["data"]
    return result

def _extract_modern_editions_page(html):
    """Возвращает ``(payload, page_number)`` современной страницы списка изданий."""
    for query in _extract_dehydrated_queries(html):
        key = query.get("queryKey")
        if (
            not isinstance(key, list)
            or len(key) < 4
            or key[:2] != ["arts", "editions"]
            or "detailed" not in key
        ):
            continue
        payload = _query_payload(query)
        if payload is None or not isinstance(payload.get("data"), list):
            continue
        page_number = 1
        if "page" in key:
            page_index = key.index("page") + 1
            if page_index < len(key):
                try:
                    page_number = int(key[page_index])
                except (TypeError, ValueError):
                    page_number = 1
        return payload, page_number
    return None

def _canonical_editions_base_url(url):
    clean = url.split("?")[0].split("#")[0].rstrip("/")
    return re.sub(r"/~\d+$", "", clean)

def _normalize_book_href(href):
    """Нормализует относительную/абсолютную ссылку книги LiveLib в канонический абсолютный URL."""
    href = (href or "").strip()
    if not href:
        return ""
    if href.startswith(BASE_URL):
        href = href[len(BASE_URL) :]
    elif href.startswith("https://livelib.ru"):
        href = href[len("https://livelib.ru") :]
    if not RE_BOOK_LINK.match(href):
        return ""
    clean = href.split("?")[0].split("#")[0]
    utility_markers = ("/quotes", "/reviews", "/selections", "/create", "/editions")
    if any(marker in clean for marker in utility_markers):
        return ""
    return BASE_URL + clean

def _modern_edition_links_from_payload(payload):
    links = []
    seen = set()
    for entry in payload.get("data") or []:
        if not isinstance(entry, dict):
            continue
        normalized = _normalize_book_href(entry.get("url"))
        if normalized and normalized not in seen:
            seen.add(normalized)
            links.append(normalized)
    return links

def _modern_content_items(html):
    """Извлекает авторитетные строки содержания из dehydrated state современного издания."""
    state = _extract_modern_art_edition_state(html)
    rows = state.get("contents")
    if not isinstance(rows, list):
        return []

    items = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        title = (row.get("title") or "").strip()
        if not title or len(title) < 2:
            continue
        normalized = title.lower()
        if any(normalized.startswith(g) for g in GARBAGE_WORDS):
            continue
        if RE_GARBAGE_LOOK.match(normalized):
            continue

        work_url = row.get("url") or ""
        is_work = bool(RE_WORK_LINK.match(work_url))
        work_id = ""
        if is_work:
            work_match = re.search(r"/work/(\d+)", work_url)
            work_id = work_match.group(1) if work_match else ""

        authors = row.get("authors") or []
        author_names = []
        if isinstance(authors, list):
            for author in authors:
                if isinstance(author, dict):
                    name = (author.get("full_name") or author.get("title") or "").strip()
                else:
                    name = str(author).strip()
                if name:
                    author_names.append(name)

        pages = str(row.get("pages") or "").strip()
        item_type = (row.get("type") or "").strip()
        comments = (row.get("comments") or "").strip()
        translators = (row.get("translators") or "").strip()

        meta = []
        if item_type:
            meta.append(item_type)
        if author_names:
            meta.append(", ".join(author_names))
        if translators:
            meta.append(translators)
        if comments:
            meta.append(comments)
        if pages:
            meta.append(f"стр. {pages}")
        full_text = title if not meta else title + "\n" + "  ".join(meta)

        items.append(
            {
                "search_title": title,
                "title": title,
                "is_separator": False,
                "is_work": is_work,
                "author": ", ".join(author_names),
                "translator": translators,
                "work_id": work_id,
                "full_text": full_text,
                "pages": pages,
            }
        )
    return items

def classify_editions(editions):
    """Classify editions: same / different / empty."""
    groups = defaultdict(list)
    for ed in editions:
        if ed["contents"]:
            key = tuple(sorted([c.lower() for c in ed["contents"]]))
            groups[key].append(ed)

    if not groups:
        for ed in editions:
            ed["status"] = "empty"
        return editions, groups

    largest_group_key = max(groups, key=lambda k: len(groups[k]))

    for key, group_editions in groups.items():
        status = "same" if key == largest_group_key else "different"
        for ed in group_editions:
            ed["status"] = status
            ed["group_key"] = key

    for ed in editions:
        if not ed["contents"]:
            ed["status"] = "empty"

    return editions, groups

def parse_author_page_books(soup):
    """Extract book metadata from a single author listing page."""
    books = []
    for li in soup.find_all("li", class_="book-item__item"):
        title_a = li.find("a", class_="book-item__title", href=True)
        if not title_a:
            continue
        href = title_a["href"]
        if not RE_BOOK_LINK.match(href):
            continue
        title = title_a.get_text(strip=True)
        title_attr = (title_a.get("title") or "").strip()
        if title_attr and len(title_attr) > len(title):
            title = title_attr
        url = BASE_URL + href.split("?")[0].split("#")[0]

        cover = ""
        img = li.find("img")
        if img:
            cover = (
                img.get("data-pagespeed-lazy-src")
                or img.get("data-src")
                or img.get("data-lazy-src")
                or img.get("src")
                or ""
            )
            if cover and (
                "pagespeed_static" in cover
                or "blank.gif" in cover
                or cover.startswith("data:")
            ):
                cover = ""

        year = ""
        publisher = ""
        series = ""
        for tr in li.find_all("tr"):
            col1 = tr.find("td", class_="book-item-edition__col1")
            if not col1:
                continue
            label = col1.get_text(strip=True).lower()
            val_td = col1.find_next_sibling("td")
            if not val_td:
                continue
            if "год" in label:
                m = re.search(r"\d{4}", val_td.get_text())
                if m:
                    year = m.group()
            elif "издательство" in label:
                pub_a = val_td.find("a")
                publisher = (pub_a or val_td).get_text(strip=True)
            elif "серия" in label:
                # серия — такая же label/value строка в стандартном списке;
                # может быть несколько ссылок — собираем все
                series_links = val_td.find_all("a")
                if series_links:
                    series = ", ".join(
                        dict.fromkeys(
                            a.get_text(strip=True) for a in series_links if a.get_text(strip=True)
                        )
                    )
                else:
                    series = val_td.get_text(strip=True)

        is_volume = bool(RE_VOLUME_TAG.search(title) or RE_SET_TAG.search(title))
        is_collection = bool(RE_COLLECTION_TAG.search(title))

        authors_seen = {}
        for a_tag in li.find_all("a", href=RE_AUTHOR_HREF):
            ahref = a_tag["href"].split("?")[0].split("#")[0]
            if ahref not in authors_seen:
                authors_seen[ahref] = a_tag.get_text(strip=True)
        authors = list(authors_seen.values())
        is_anthology = len(authors_seen) > 1

        books.append(
            {
                "url": url,
                "title": title,
                "year": year,
                "publisher": publisher,
                "series": series,
                "cover": cover,
                "authors": authors,
                "is_volume": is_volume,
                "is_anthology": is_anthology,
                "is_collection": is_collection,
            }
        )
    return books

def merge_parsed_books(raw_html, dom_html):
    """Parse books from both raw server HTML and DOM HTML, merge year/publisher."""
    books_raw = (
        parse_author_page_books(BeautifulSoup(raw_html, "html.parser"))
        if raw_html
        else []
    )
    books_dom = parse_author_page_books(BeautifulSoup(dom_html, "html.parser"))

    if books_raw:
        fb_map = {b["url"]: b for b in books_dom}
        for b in books_raw:
            if not b["year"] or not b["publisher"]:
                fb = fb_map.get(b["url"], {})
                b["year"] = b["year"] or fb.get("year", "")
                b["publisher"] = b["publisher"] or fb.get("publisher", "")
                b["series"] = b.get("series", "") or fb.get("series", "")
        return books_raw
    return books_dom

def get_author_page_count(soup):
    """Detect total pages from pagination block."""
    last = soup.find("a", class_="pagination__page", title="Последняя страница")
    if last and last.get("href"):
        m = re.search(r"~(\d+)", last["href"])
        if m:
            return int(m.group(1))
    pages = soup.find_all("a", class_="pagination__page")
    nums = []
    for p in pages:
        m = re.search(r"~(\d+)", p.get("href", ""))
        if m:
            nums.append(int(m.group(1)))
    return max(nums) if nums else 1

def extract_series_page_meta(html):
    """Метаданные страницы издательской серии `/pubseries/<id>`.

    Возвращает dict: название серии, заявленное в H1 число книг
    (или None), владелец серии из meta-описания («Серию добавил
    пользователь X»). H1 имеет вид «Серия книг «Название» — 267 книг».
    """
    meta = {"title": "", "declared_count": None, "owner": ""}
    if not html:
        return meta
    soup = BeautifulSoup(html, "html.parser")
    h1 = soup.find("h1")
    if h1:
        h1_text = h1.get_text(" ", strip=True)
        m = re.search(r"Серия книг\s*«(.+?)»", h1_text)
        if m:
            meta["title"] = m.group(1).strip()
        else:
            meta["title"] = h1_text.strip()
        m = re.search(r"—\s*([\d\s]+)\s*книг", h1_text)
        if m:
            try:
                meta["declared_count"] = int(m.group(1).replace(" ", "").replace(" ", ""))
            except ValueError:
                pass
    for tag in soup.find_all("meta"):
        content = tag.get("content") or ""
        m = re.search(r"Серию добавил пользователь\s+([\w\-]+)", content)
        if m:
            meta["owner"] = m.group(1)
            break
    return meta


def extract_series_cards(html):
    """Карточки книг на странице издательской серии.

    Каждая карточка — издание внутри серии: порядковый номер в серии,
    edition_id, название, автор, ISBN, год, издательство, текстовое имя
    серии, язык. Разметка серверная: строки `#my-selection-book-list-tr-*`
    с `.brow` внутри `#booklist`.
    """
    cards = []
    if not html:
        return cards
    soup = BeautifulSoup(html, "html.parser")
    rows = soup.find_all("div", id=re.compile(r"^my-selection-book-list-tr-\d+$"))
    for row in rows:
        card = {
            "row_id": row.get("id", "").rsplit("-", 1)[-1],
            "edition_id": "",
            "number": None,
            "title": "",
            "author": "",
            "author_href": "",
            "book_href": "",
            "isbn": "",
            "year": "",
            "publisher": "",
            "series_text": "",
            "language": "",
        }
        link = row.find("a", class_="brow-book-name", href=re.compile(r"^/book/\d+"))
        if link:
            card["title"] = link.get_text(strip=True)
            card["book_href"] = link.get("href", "")
            m = re.search(r"^/book/(\d+)", card["book_href"])
            if m:
                card["edition_id"] = m.group(1)
        if not card["edition_id"]:
            holder = row.find(attrs={"data-edition_id": True})
            if holder:
                card["edition_id"] = str(holder.get("data-edition_id") or "")
        author = row.find("a", class_="brow-book-author")
        if author:
            card["author"] = author.get_text(strip=True)
            card["author_href"] = author.get("href", "")
        topno = row.find("div", class_="brow-topno")
        if topno:
            m = re.search(r"(\d+)", topno.get_text(strip=True))
            if m:
                card["number"] = int(m.group(1))
        details = row.find("div", class_="brow-details")
        if details:
            for tr in details.find_all("tr"):
                cells = tr.find_all("td")
                if len(cells) < 2:
                    continue
                label = cells[0].get_text(strip=True).rstrip(":")
                val_td = cells[1]
                if label == "ISBN":
                    isbn_span = val_td.find("span", attrs={"itemprop": "isbn"})
                    card["isbn"] = (isbn_span or val_td).get_text(strip=True)
                elif label == "Год издания":
                    card["year"] = val_td.get_text(strip=True)
                elif label == "Издательство":
                    pub_span = val_td.find("span", attrs={"itemprop": "publisher"})
                    card["publisher"] = (pub_span or val_td).get_text(strip=True)
                elif label == "Серия":
                    card["series_text"] = val_td.get_text(strip=True)
                elif label == "Язык":
                    card["language"] = val_td.get_text(strip=True)
        if card["edition_id"] or card["title"]:
            cards.append(card)
    return cards


def extract_series_max_page(html):
    """Номер последней страницы пагинации серии по ссылкам вида `/~N`."""
    if not html:
        return 1
    soup = BeautifulSoup(html, "html.parser")
    nums = []
    for a in soup.find_all("a", href=True):
        m = re.search(r"/~(\d+)$", a["href"])
        if m:
            nums.append(int(m.group(1)))
    return max(nums) if nums else 1


def extract_series_history(html):
    """События истории изменений серии `/selection/<id>/history`.

    Каждое событие — строка `tr.row` с двумя ячейками: левая — новая версия
    (сама операция), правая — предыдущая для сравнения; парсится только левая.
    Возвращает список dict: operation («добавление книги», «исключение книги»,
    «редактирование книги», …), user, date_text, edition_id, title, author,
    number. Страница требует авторизации; без неё LiveLib отдаёт пустой каркас.
    """
    events = []
    if not html:
        return events
    soup = BeautifulSoup(html, "html.parser")
    for tr in soup.select("tr.row"):
        # первая ячейка — новая версия, но для «добавления» она пуста
        # (сравнивать не с чем) — тогда событие во второй ячейке
        td = None
        for cell in tr.find_all("td", recursive=False):
            if cell.get_text(strip=True):
                td = cell
                break
        if not td:
            continue
        ev = {
            "operation": "",
            "user": "",
            "date_text": "",
            "edition_id": "",
            "title": "",
            "author": "",
            "number": None,
        }
        # плоские пары «метка: значение»: жирный float-span + следующий div
        for label_span in td.find_all("span", style=re.compile(r"font-weight:\s*bold")):
            label = label_span.get_text(strip=True).rstrip(":")
            value_div = label_span.find_next_sibling("div")
            value = value_div.get_text(" ", strip=True) if value_div else ""
            if label == "Операция":
                ev["operation"] = value
            elif label == "Версия":
                reader = value_div.find("span", class_="reader") if value_div else None
                if reader:
                    ev["user"] = reader.get_text(strip=True)
                rest = value.replace(ev["user"], "", 1).strip(" ,")
                ev["date_text"] = rest
            elif label == "№ п/п":
                m = re.search(r"(\d+)", value)
                if m:
                    ev["number"] = int(m.group(1))
        # ссылок на книгу две: иконка (пустая) и название — берём текстовую
        for book_link in td.find_all("a", href=re.compile(r"/book/\d+")):
            m = re.search(r"/book/(\d+)", book_link.get("href", ""))
            if m and not ev["edition_id"]:
                ev["edition_id"] = m.group(1)
            text = book_link.get_text(strip=True)
            if text and not ev["title"]:
                ev["title"] = text
        author_span = td.find("span", class_="author")
        if author_span:
            links = author_span.find_all("a")
            if links:
                ev["author"] = links[-1].get_text(strip=True)
        if ev["operation"] or ev["edition_id"]:
            events.append(ev)
    return events


def extract_series_from_book_html(html):

    """Лёгкое извлечение названий серий со страницы книги.

    Поддерживает оба формата страниц LiveLib: современную (серия в
    detailed-запросе dehydrated state) и классическую серверную разметку
    (ссылки /series/ и /pubseries/ в блоке bc-edition — авторские циклы
    и издательские серии). Номер книги в цикле (", книга №N") в название
    серии не входит.
    """
    if not html:
        return ""
    names = []
    # классическая серверная разметка: ссылки на серии внутри блока изданий
    soup = BeautifulSoup(html, "html.parser")
    edition_block = soup.find("ul", class_="bc-edition")
    if edition_block:
        for link in edition_block.find_all("a", href=re.compile(r"^/(series|pubseries)/")):
            name = re.sub(r",\s*книга\s*№\s*\d+\s*$", "", link.get_text(strip=True)).strip()
            if name:
                names.append(name)
    # современный формат: detailed-запрос dehydrated state
    detailed = _extract_modern_art_edition_state(html).get("detailed")
    if isinstance(detailed, dict):
        raw = detailed.get("series") or detailed.get("pubseries") or []
        if isinstance(raw, dict):
            raw = [raw]
        if isinstance(raw, list):
            for item in raw:
                if isinstance(item, dict):
                    name = (item.get("title") or item.get("name") or "").strip()
                else:
                    name = str(item).strip()
                if name:
                    names.append(name)
        elif isinstance(raw, str) and raw.strip():
            names.append(raw.strip())
    return ", ".join(dict.fromkeys(names))

def _parse_edition_html(html, edition_url):
    """Parse edition metadata + contents from raw HTML (no browser needed)."""
    soup = BeautifulSoup(html, "html.parser")
    modern_state = _extract_modern_art_edition_state(html)
    detail = modern_state.get("detail") or {}

    title = "Без названия"
    h1 = soup.find("h1")
    if h1:
        title = h1.get_text(strip=True)
    if detail.get("title"):
        title = str(detail["title"]).strip() or title

    year = ""
    if detail.get("publication_year"):
        year = str(detail["publication_year"])
    if not year:
        year_match = RE_YEAR.search(html)
        if year_match:
            year = year_match.group(1)

    isbn = ""
    if detail.get("isbn"):
        isbn = str(detail["isbn"]).strip()
    if not isbn:
        isbn_match = RE_ISBN.search(html)
        if isbn_match:
            isbn = isbn_match.group(1)

    publisher = ""
    publishers = detail.get("publishers") or []
    publisher_names = []
    if isinstance(publishers, list):
        for publisher_item in publishers:
            if isinstance(publisher_item, dict):
                name = (
                    publisher_item.get("title")
                    or publisher_item.get("name")
                    or ""
                ).strip()
            else:
                name = str(publisher_item).strip()
            if name:
                publisher_names.append(name)
    if publisher_names:
        publisher = ", ".join(dict.fromkeys(publisher_names))
    if not publisher:
        pub_match = soup.find("a", class_="bc-info__link", href=RE_PUBLISHER)
        if not pub_match:
            pub_match = soup.find("a", href=RE_PUBLISHER)
        if pub_match:
            publisher = pub_match.get_text(strip=True)

    series = ""
    # серия издания живёт в корневом detailed-запросе как объект
    # {"title": ..., "url": /pubseries/...}; ключ detail.series не заполнен
    detailed = modern_state.get("detailed")
    if not isinstance(detailed, dict):
        detailed = {}
    detail_series = (
        detailed.get("series")
        or detailed.get("pubseries")
        or detail.get("series")
        or detail.get("pubseries")
        or []
    )
    if isinstance(detail_series, dict):
        detail_series = [detail_series]
    series_names = []
    if isinstance(detail_series, list):
        for s_item in detail_series:
            if isinstance(s_item, dict):
                s_name = (s_item.get("title") or s_item.get("name") or "").strip()
            else:
                s_name = str(s_item).strip()
            if s_name:
                series_names.append(s_name)
    elif isinstance(detail_series, str) and detail_series.strip():
        series_names.append(detail_series.strip())
    if series_names:
        series = ", ".join(dict.fromkeys(series_names))
    if not series:
        # классическая разметка: <span class="bc-edition__heading">Серия:</span>
        # затем ссылки a.bc-edition__link (подтверждено реальным dump'ом)
        for heading in soup.find_all("span", class_="bc-edition__heading"):
            if "серия" not in heading.get_text(strip=True).lower():
                continue
            item_li = heading.find_parent("li")
            if not item_li:
                continue
            links = item_li.find_all("a", class_="bc-edition__link")
            names = [a.get_text(strip=True) for a in links if a.get_text(strip=True)]
            if names:
                series = ", ".join(dict.fromkeys(names))
                break

    cover = ""
    if detail.get("cover_url"):
        cover = str(detail["cover_url"]).strip()
    if not cover:
        cover_match = RE_COVER_URL.search(html)
        if cover_match:
            cover = cover_match.group(1)

    contents = []
    modern_rows = modern_state.get("contents")
    if isinstance(modern_rows, list):
        for row in modern_rows:
            if not isinstance(row, dict) or not row.get("url"):
                continue
            if not RE_WORK_LINK.match(row["url"]):
                continue
            text = (row.get("title") or "").strip()
            if text and len(text) > 1:
                contents.append(text)

    if not contents:
        for info_item in soup.find_all("li", class_="bc-info__item_with_sections"):
            info_content = info_item.find("div", class_="bc-info__content")
            if not info_content:
                continue
            work_links = info_content.find_all("a", href=RE_WORK_LINK)
            if len(work_links) >= 1:
                for wl in info_content.find_all("a", href=RE_WORK_LINK):
                    text = wl.get_text(strip=True)
                    if text and len(text) > 1:
                        contents.append(text)
                if contents:
                    break

    seen = set()
    unique_contents = []
    for item in contents:
        normalized = item.strip().lower()
        if any(normalized.startswith(g) for g in GARBAGE_WORDS):
            continue
        if RE_GARBAGE_LOOK.match(normalized):
            continue
        if normalized not in seen and len(normalized) > 1:
            seen.add(normalized)
            unique_contents.append(item.strip())

    label = title
    if year:
        label += f" ({year})"

    return {
        "url": edition_url,
        "title": title,
        "year": year,
        "isbn": isbn,
        "publisher": publisher,
        "series": series,
        "label": label,
        "contents": unique_contents,
        "cover": cover,
    }

def _error_edition(url):
    """Return a stub edition dict for failed fetches."""
    return {
        "url": url,
        "title": "Ошибка загрузки",
        "year": "",
        "isbn": "",
        "publisher": "",
        "series": "",
        "label": "Ошибка",
        "contents": [],
        "cover": "",
    }
