# -*- coding: utf-8 -*-
"""Конвертация структурированного содержания fantlab в item-схему программы.

Расширение Chrome извлекает пункты из DOM fantlab уже структурированными
(автор/название/тип/переводчики/страницы по своим элементам), поэтому здесь
нет регулярной разметки текста — только прямой перенос полей и нормализация
мелочей вроде «стр.»/«с.» у страниц.
"""
import re

from config import RE_ROMAN_PREFIX
from .normalization import FORM_WORD_TO_ID, apply_content_defaults, fold_homoglyph_words

_PAGE_RE = re.compile(r"(\d+)\s*[-–—]\s*(\d+)")
# страницы из строки-оригинала: диапазон «стр. 7-14» ИЛИ одна страница
# «стр. 138» — расширение до 1.1.3 понимало только диапазон, и короткие
# произведения в одну страницу уходили на сайт без страниц (23.12.2026)
# оборванный диапазон «стр. 52-» (опечатка fantlab, edition263279) НЕ даёт
# страниц: одиночное число там — начало диапазона, а не страница
_LINE_PAGES_RE = re.compile(r"(?:стр|с)\.\s*(\d+(?:\s*[-–—]\s*\d+)?)(?![-–—\d])")
# язык издания fantlab (meta inLanguage) → alias языка произведения LiveLib
_EDITION_LANG = {"русский": "ru", "белорусский": "be", "английский": "en"}
_WS_RE = re.compile(r"\s+")


def _clean(text):
    # складирование омоглифов раскладки прямо здесь: fantlab местами хранит
    # имена/названия с латинскими буквами-двойниками (инцидент 23.12.2026 —
    # «Баравiкова» с латинской i), и опечатка ломала строгий author-фильтр
    return fold_homoglyph_words(_WS_RE.sub(" ", (text or "").strip()))


def _parse_linkless_work(line):
    """Строка fantlab без ссылки на произведение → пункт-произведение или None.

    У произведения без своей страницы на fantlab название — простой текст,
    и расширение помечает строку как служебную (инцидент 24.12.2026,
    edition154228: «Вадим Кожевников. Необыкновенный день (рассказ),
    стр. 86-92» уходила в «Текст — без поиска»). Признак произведения —
    автор ИЛИ страницы ИЛИ помета формы: «И. Курамжина. О наших авторах,
    стр. 359-361» — статья без пометы, помета лишь позволяет подставить
    жанр. Строка без всех трёх признаков («Иллюстрации») остаётся текстом.
    Разбор — тем же текстовым разборщиком, что у вставленного содержания.
    """
    from .normalization import normalize_content_list

    if not line:
        return None
    parsed = [it for it in normalize_content_list(line) if not it.get("is_separator")]
    if len(parsed) != 1:
        return None
    item = parsed[0]
    if not item.get("search_title"):
        return None
    if not (item.get("author") or item.get("pages") or item.get("work_form")):
        return None
    item["original"] = line
    item["is_new_work"] = False
    return item


_TOME_PREFIX_RE = re.compile(r"^Том\s+[IVXLC\d]+[.,]?\s+", re.I)
# порядковый номер произведения внутри сборника после автора:
# «Н.С. Гумилев. 1», «Николай Гумилев. 113-а» (24.12.2026, edition263279 —
# академическое собрание сочинений нумерует произведения сквозной
# нумерацией томов). Номер — не часть имени: с ним строгий author-фильтр
# поиска не находил бы ничего
_INDEX_TAIL_RE = re.compile(r"\s+\d+(?:[-–—][\dа-яa-zё]+)?\.?$")


# начало стихотворения в скобках после названия: «Императору («Призрак
# какой-то неведомой силы...»)» (24.12.2026, edition263719). На LiveLib
# стихотворение называется «Императору» — с началом в названии скоринг
# давал «название не совпало» и отвергал верный вариант. Тот же разбор,
# что у вставленного текста (RE_INCIPIT_PAREN): поиск по основному
# названию, полное — запасным запросом
_INCIPIT_TAIL_RE = re.compile(r"^(.+?)\s*\(«[^»]+»\)\s*$")
# любой хвост в скобках — не только инципит в кавычках (29.12.2026,
# edition199176): «Портрет мужчины (Картина в Лувре работы неизвестного
# художника)» — скобки с АЛЬТЕРНАТИВНЫМ названием. AND-матчинг LiveLib
# требует все слова запроса, поэтому полное название не находило даже
# точную карточку «Портрет мужчины» — ни варианта, ни похожего. Поиск по
# основному названию, полное (слово в слово как у вставленного текста) —
# запасной первый запрос: если карточка на сайте полная, она точнее
_PAREN_TAIL_RE = re.compile(r"^(.+?)\s*\(([^()]+)\)\s*$")


# ведущая римская нумерация цикла в самом названии ссылки: «IV. «Я не буду
# тебя проклинать...»» (29.12.2026, edition280303 «Беатриче») — номер не
# часть произведения, и поиск с ним ничего не находил. Тот же шаблон, что
# в текстовом разборе содержания (config.RE_ROMAN_PREFIX)


def _search_fields(title):
    """(search_title, score_title, search_alt) для названия произведения."""
    stripped = RE_ROMAN_PREFIX.sub("", (title or "").strip())
    title = stripped or (title or "")
    m = _INCIPIT_TAIL_RE.match(title or "")
    if m:
        main = m.group(1).strip().rstrip(",;.").strip()
        if len(main) >= 2:
            return main, main, title
    m = _PAREN_TAIL_RE.match(title or "")
    if m:
        main = m.group(1).strip().rstrip(",;.").strip()
        sub = m.group(2).strip()
        if len(main) >= 2 and len(sub) >= 3:
            return main, main, (main + " " + sub).strip()
    return title, title, ""


# скобочная атрибуция соавтора: «(Джордж Алек Эффинджер, литературная
# обработка)» — по решению В3 (31.12.2026) выносится в соавторы через запятую
_ROLE_WORDS_RE = re.compile(
    r"^(литературн\w+\s+)?(обработка|переработка|адаптация|пересказ|запись|редакция)\b",
    re.I,
)
# годы в скобках при мемуаристах: «(1988—1991 гг.)» — аннотация, не имя
_YEAR_PAREN_RE = re.compile(
    r"\s*\(\s*(?:1[5-9]\d\d|20\d\d)\s*[—–-]\s*(?:(?:1[5-9]\d\d|20\d\d)\s*)?г?г?\.?\s*\)"
)
# отчество в скобках — часть псевдонима: «Михаил (Ларионович) Михайлов»
_PATRONYMIC_RE = re.compile(r"(ович|евич|ич|овна|евна|ична)$", re.I)
_PAREN_INNER_RE = re.compile(r"\(([^()]+)\)")
# хвостовая роль после запятой со строчной: «, председатель КГБ СССР» —
# не имя; соавторы после запятой пишутся с заглавной и не задеваются
_ROLE_TAIL_RE = re.compile(r",\s+[a-zа-яё][^,()]*$")


def _clean_author(author):
    """Имя автора без номера произведения, префикса «Том N.» и аннотаций.

    Политика скобок — решение В3 (31.12.2026): соавторская атрибуция
    «(X, литературная обработка)» выносится в соавторы; годы и должности
    мемуаристов отрезаются; вариант имени «(Шарль)» отрезается; отчество
    в скобках «(Ларионович)» — часть псевдонима, сохраняется.
    """
    a = _TOME_PREFIX_RE.sub("", (author or "").strip())
    a = _INDEX_TAIL_RE.sub("", a).strip().rstrip(".").strip()

    def _coauthor_out(m):
        parts = m.group(1).split(",")
        if len(parts) >= 2 and _ROLE_WORDS_RE.match(parts[-1].strip()):
            name = parts[0].strip()
            if re.match(r"^[A-ZА-ЯЁÀ-Þ]", name):
                return ", " + name
        return m.group(0)

    a = _PAREN_INNER_RE.sub(_coauthor_out, a)
    a = _YEAR_PAREN_RE.sub("", a)

    def _paren_out(m):
        inner = m.group(1).strip()
        if _PATRONYMIC_RE.search(inner):
            return " (" + inner + ")"
        return ""

    a = _PAREN_INNER_RE.sub(_paren_out, a)
    a = _ROLE_TAIL_RE.sub("", a)
    a = re.sub(r"\s+,", ",", a)
    a = _WS_RE.sub(" ", a).strip().strip(",").strip()
    return a or (author or "").strip()


def convert_items(raw_items, edition_lang=""):
    """Пункты fantlab → схема normalize_content.

    Входной пункт: {kind, author, title, work_type, translators[], pages,
    fantlab_work_id}. kind: work | section | text.

    edition_lang — язык издания с fantlab («белорусский»): язык по умолчанию
    для непереводных произведений без собственных языковых маркеров.
    """
    out = []
    for raw in raw_items:
        kind = raw.get("kind", "work")
        author = _clean_author(_clean(raw.get("author", ""))) if kind == "work"             else _clean(raw.get("author", ""))
        title = _clean(raw.get("title", ""))
        work_type = _clean(raw.get("work_type", ""))
        translators = [_clean(t) for t in (raw.get("translators") or []) if _clean(t)]
        pages = _clean(raw.get("pages", ""))

        line = _clean(raw.get("line", ""))
        if kind == "text":
            parsed = _parse_linkless_work(line or title)
            if parsed is not None:
                # безссылочное произведение внутри авторского раздела —
                # наследуем авторство раздела (решение В1, 31.12.2026)
                if not parsed.get("author") and raw.get("inherited_author"):
                    parsed["author"] = _clean_author(_clean(raw["inherited_author"]))
                out.append(parsed)
                continue
        if not pages and kind == "work":
            m_pages = _LINE_PAGES_RE.search(line)
            if m_pages:
                pages = re.sub(r"\s+", "", m_pages.group(1))
        if kind == "section":
            # текст раздела живёт в search_title: запись разделителя на сайт
            # читает именно его — пустое значение писало голое «——————»
            # (инцидент 23.12.2026, fantlab edition111455)
            item = {
                "original": line or title, "author": "", "title": title,
                "search_title": title, "score_title": "", "search_alt": "",
                "translator": "", "pages": "", "warnings": [],
                "is_separator": True, "is_new_work": False,
                "work_form": "", "work_lang": "ru", "work_lang_auto": False,
            }
        elif kind == "text":
            item = {
                "original": line or title, "author": author, "title": title,
                "search_title": "", "score_title": "", "search_alt": "",
                "translator": "", "pages": "", "warnings": [],
                "is_separator": False, "is_text": True, "is_new_work": False,
                "work_form": "", "work_lang": "ru", "work_lang_auto": False,
            }
        else:
            # тип произведения НЕ дописывается в название (инцидент 23.12.2026:
            # «Маміна казка (рассказ)» в каталоге) — он идёт только в work_form,
            # причём в формате genre_id списка форм LiveLib: дальше по
            # контуру форма передаётся в селект создания числовым value, и
            # слово там молча не выбиралось бы. Исходная строка fantlab
            # целиком остаётся в original — для глаз архивариуса.
            search_title, score_title, search_alt = _search_fields(title)
            item = {
                "original": line or title, "author": author, "title": title,
                "search_title": search_title, "score_title": score_title,
                "search_alt": search_alt,
                "translator": ", ".join(translators), "pages": pages,
                "warnings": [], "is_separator": False, "is_new_work": False,
                "work_form": FORM_WORD_TO_ID.get(work_type.lower(), ""),
                "work_lang": "ru", "work_lang_auto": False,
                "fantlab_id": str(raw.get("fantlab_work_id") or ""),
                # журнальный заголовок публикации (А9): для предложения
                # дополнения названия «(в журнале выходило как …)» — В2
                "pub_title": _clean(raw.get("pub_title", "")),
            }
        out.append(item)
    # язык (инцидент 23.12.2026): всем строкам стоял жёсткий 'ru', и
    # белорусские произведения создавались русскими. Голосование маркерами
    # строк — то же, что у текстового разбора; язык издания fantlab сильнее
    # угаданного большинства. У перевода язык произведения — тоже язык
    # издания, а язык оригинала хранится отдельно в orig_lang (27.12.2026)
    apply_content_defaults(out)
    ed = _EDITION_LANG.get((edition_lang or "").strip().lower(), "")
    if ed:
        for item in out:
            if item.get("is_separator"):
                continue
            if item.get("work_lang_auto") or item.get("translator"):
                item["work_lang"] = ed
    return out


def fill_original_langs(items, lookup):
    """Предлагает язык оригинала (`orig_lang`) по данным fantlab.

    `lookup(ids) -> {id: код}`. Запрашиваются все переводы и по одному
    непереводному произведению каждого автора: если оно оказалось на другом
    языке, переводчик у автора просто не указан — проверяются остальные.
    """
    works = [it for it in items if it.get("fantlab_id")]
    translated = [it for it in works if it.get("translator")]
    samples = {}
    for it in works:
        if not it.get("translator"):
            samples.setdefault(it.get("author", ""), it)
    found = lookup([it["fantlab_id"] for it in translated + list(samples.values())])
    foreign = {
        author for author, it in samples.items()
        if found.get(it["fantlab_id"], it["work_lang"]) != it["work_lang"]
    }
    rest = [
        it["fantlab_id"] for it in works
        if not it.get("translator") and it.get("author", "") in foreign
    ]
    if rest:
        found = {**found, **lookup(rest)}
    for it in works:
        code = found.get(it["fantlab_id"], "")
        if code and (it.get("translator") or code != it["work_lang"]):
            it["orig_lang"] = code
    return items
