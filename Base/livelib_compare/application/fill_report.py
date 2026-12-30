"""Итоговый отчёт заполнения содержания — по факту, а не по плану.

`merge_report` описывает решения планировщика: строка, на которой случился
сбой или которая ушла текстом вместо привязки, выглядит в нём «добавленной».
Здесь собираются фактические результаты каждой строки, а в конце они
сверяются с контрольным чтением страницы: оттуда же берутся номера только
что созданных произведений для ссылок.

Модуль не обращается к браузеру: строки сайта передаются снаружи.
"""

import re
import time

from livelib_compare.domain.matching import normalize_author_exact
from livelib_compare.domain.normalization import WORK_FORM_LABELS, guess_work_lang
from livelib_compare.domain.scoring import option_translator, translator_decision
from livelib_compare.infrastructure.content_editor_live import (
    _normalize_title_for_match,
)

WORK_URL = "https://www.livelib.ru/work/%s"

# результаты, после которых строка обязана быть на сайте
_ON_SITE = {"kept", "pages", "linked", "created", "text", "text_fallback", "separator"}
# результаты, требующие внимания архивариуса сами по себе
_ATTENTION = {"text_fallback", "failed", "not_done", "delete_failed"}


def _norm_pages(value):
    return re.sub(r"[–—]", "-", re.sub(r"\s+", "", str(value or "")))


def _site_form(type_info):
    """Форма из колонки сайта «стр. 7-23, пьеса»; пусто — не указана."""
    parts = [p.strip().lower() for p in str(type_info or "").split(",")]
    return next((p for p in parts if p in WORK_FORM_LABELS.values()), "")


def _cid_order(row):
    cid = str(row.get("content_id", ""))
    return int(cid) if cid.isdigit() else 0


class FillReport:
    """Сборщик фактических результатов одного прогона."""

    def __init__(self, workflow, items, book_url=""):
        self.workflow = workflow
        self.book_url = book_url
        self.book_title = ""
        self.contents_url = ""
        self.stale_plan = False
        self.error = ""
        # пересохранение карточек произведений (язык, форма)
        self.authors_changed = 0
        self.translators_changed = 0
        self.titles_changed = 0
        self.cards_saved = 0
        self.cards_total = 0
        # «Содержание проверено»: "" — не стояла, restored — возвращена, failed
        self.content_check = ""
        self.originals_missing = 0
        self.moved = 0
        self.move_failed = 0
        self.cleared = 0
        self._started_at = time.time()
        self._existing = []
        # content_id → "" (удалена) либо текст ошибки удаления
        self._removed = {}
        self._rows = [self._make_row(it) for it in items or []]

    @staticmethod
    def _make_row(item):
        if not isinstance(item, dict):
            item = {"title": str(item), "search_title": str(item)}
        search_title = (item.get("search_title") or "").strip()
        title = (item.get("title") or "").strip() or search_title
        if item.get("is_separator"):
            kind = "separator"
        elif item.get("is_text"):
            kind = "text"
        else:
            kind = "work"
        return {
            "kind": kind,
            "result": "",
            "source": (item.get("original") or "").strip() or title,
            "title": title,
            "author": (item.get("author") or "").strip(),
            "work_id": "",
            "pages": item.get("pages", "") or "",
            "old_pages": "",
            "previous": "",
            "form": "",
            "form_status": "",
            "notes": [],
            "attention": False,
            "confirmed": None,
            "_search_title": search_title,
            "_unsure": bool(item.get("_premod_unsure")),
            "_matched": None,
            "_started": False,
            "_add_form": item.get("_add_form", ""),
            "_form_work_id": str(item.get("_premod_value") or ""),
            # полное название стихотворения для карточки, где его не хватает
            "_rename": item.get("_rename") or "",
            "check_cards": [
                {**c, "url": WORK_URL % c["value"]}
                for c in item.get("_check_cards") or []
            ],
            "_lang": item.get("work_lang") or guess_work_lang(item.get("author"), title),
            "_translated": bool((item.get("translator") or "").strip()),
            "_original": item.get("orig_lang") or "",
            # выбранное архивариусом сильнее того, что уже стоит на сайте
            "_lang_manual": bool(item.get("_lang_touched")),
            "_original_manual": bool(item.get("_orig_touched")),
            "_author": (item.get("author") or "").strip(),
            "_author_manual": bool(item.get("_author_touched")),
            "_translator": (item.get("translator") or "").strip(),
            "_translator_manual": bool(item.get("_translator_touched")),
            # написание в карточке, каким его показал поиск: None — неизвестно
            "_translator_site": option_translator(item.get("_premod_text")),
        }

    # ── ход выполнения ──

    def set_existing(self, rows):
        self._existing = list(rows or [])

    def match(self, idx, existing_row):
        """Строка источника соответствует уже существующей строке сайта."""
        self._rows[idx]["_matched"] = existing_row

    def start(self, idx):
        self._rows[idx]["_started"] = True

    def done(self, idx, result, note="", work_id="", title="", attention=False):
        row = self._rows[idx]
        row["_started"] = True
        row["result"] = result
        if work_id:
            row["work_id"] = str(work_id)
        if title:
            row["title"] = title
        self.note(idx, note, attention)

    def text_done(self, idx, added, fallback_reason=""):
        """Итог `add_as_text`: False — сайт ответил «уже в содержании»."""
        if not added:
            self.done(
                idx, "skipped", "сайт ответил, что такой пункт уже есть в содержании",
                attention=True,
            )
        elif fallback_reason:
            self.done(idx, "text_fallback", fallback_reason)
        else:
            self.done(idx, "text")

    def note(self, idx, text, attention=False):
        row = self._rows[idx]
        if text:
            row["notes"].append(text)
        row["attention"] = row["attention"] or attention

    def removed(self, existing_row, error=""):
        """Строка сайта удалена (или не удалилась, если передан error)."""
        self._removed[str(existing_row["content_id"])] = error

    def card_targets(self, site_rows, saved_before=()):
        """Карточки, которые нужно пересохранить: [{idx, work_id, lang, ...}].

        Все привязанные и созданные в этом прогоне; стоявшие в книге раньше —
        если для этой книги их ещё не пересохраняли или у них дополняется
        форма. Форма уходит только тому произведению, у которого архивариус
        видел её пустой. Выбранный вручную язык тоже повод сохранить заново.
        """
        matches = self._match_site(site_rows or [])
        targets, seen = [], set()
        for i, row in enumerate(self._rows):
            result = row["result"]
            if result not in ("linked", "created", "kept", "pages"):
                continue
            work_id = row["work_id"] or str((row["_matched"] or {}).get("work_id") or "")
            if result == "created":
                work_id = str((matches.get(i) or {}).get("work_id") or "")
            elif not work_id:
                continue  # на сайте это текст
            genre_id = row["_add_form"] if work_id == row["_form_work_id"] else ""
            if work_id in seen:
                continue
            # сверка автора пропускается, когда отображаемое на сайте
            # написание ПОСИМВОЛЬНО совпадает с заданным. е/ё различаем
            # (решение 28.12.2026): е/ё-эквивалентность пропускала мусор —
            # сервер при создании/привязке с не-каноническим написанием
            # порождает edition-строку с точной буквой пользователя, и
            # без захода на страницу авторов этот мусор не виден и не
            # чистится. Цена — лишний заход, когда канон с ё, а ввод без:
            # зашли, подтвердили чистоту, вышли
            site_author = str((matches.get(i) or row["_matched"] or {}).get("author") or "")
            need_author = bool(row["_author_manual"]) and (
                not site_author
                or normalize_author_exact(site_author) != normalize_author_exact(row["_author"])
            )
            # свежесозданное произведение — сверка всегда: сервер создаёт
            # edition-переопределение с точным написанием ввода, поэтому
            # посимвольное совпадение здесь ложное — оно как раз и есть
            # мусор, который надо вычистить в том же прогоне
            if result == "created" and row["_author_manual"]:
                need_author = True
            # сверка переводчика (28.12.2026): окончательное решение — в форме
            # правки, где видно значение сайта. Здесь — повод зайти в карточку
            # снова: написание задано вручную или полнее того, что на сайте
            need_translator = bool(row["_translator"]) and (
                row["_translator_manual"] or (
                    row["_translator_site"] is not None and work_id == row["_form_work_id"]
                    and translator_decision(row["_translator_site"], row["_translator"], False) == "update"
                )
            )
            # название дополняется только тому произведению, чью карточку
            # архивариус видел при проверке
            rename = row["_rename"] if work_id == row["_form_work_id"] else ""
            # Ф4 (29.12.2026): язык и язык оригинала уже записаны программой
            # в эту карточку раньше — возможно, при заполнении другой книги.
            # Кэш хранит СИГНАТУРУ ЗАПРОСА (1.1.2027): первый заход оставляет
            # карточку ровно в том состоянии, которое диктует политика для
            # этой пары языков, поэтому повторный заход с тем же запросом —
            # гарантированный холостой. Оригинал сравнивается эффективно:
            # у непереводного произведения без явного языка оригинала он
            # равен языку произведения (инцидент 30.12.2026: кэш писал
            # эффективное значение, а сравнивал сырым — «10» против пустого,
            # промах навсегда, каждая карточка входила вечно)
            sig_original = row["_original"] or (
                "" if row["_translated"] else (row["_lang"] or "")
            )
            lang_cached = False
            try:
                from livelib_compare.infrastructure.work_lang_cache import (
                    get_work_lang_cache,
                )
                cached = get_work_lang_cache().get(work_id)
                lang_cached = bool(
                    cached
                    and cached.get("lang") == (row["_lang"] or "")
                    and cached.get("original") == sig_original
                )
            except Exception:
                lang_cached = False
            manual = (
                row["_lang_manual"] or row["_original_manual"]
                or need_author or need_translator or bool(rename)
            )
            if (
                result in ("kept", "pages") and work_id in saved_before
                and not genre_id and not manual
            ):
                continue
            # кэш языков покрывает единственную причину захода: пропускаем
            # карточку вовсе, когда нет своих поводов — формы, сверок автора
            # и переводчика, переименования. Свежесозданные — всегда заходим.
            # Ручной выбор языка сам по себе поводом не является: кэш
            # подтверждает, что именно эти значения уже записаны (1.1.2027)
            if (
                lang_cached and result in ("kept", "pages", "linked")
                and not genre_id and not need_author and not need_translator
                and not rename
            ):
                self._cache_skips = getattr(self, "_cache_skips", 0) + 1
                continue
            if work_id:
                seen.add(work_id)
            # причины захода — в журнал: архивариус спрашивал, зачем программа
            # открывает каждую карточку (30.12.2026)
            reasons = []
            if result == "created":
                reasons.append("создано в этом прогоне")
            if genre_id:
                reasons.append("дописать форму")
            if need_author:
                reasons.append("сверка записей автора")
            if need_translator:
                reasons.append("сверка переводчика")
            if rename:
                reasons.append("дополнение названия")
            if not lang_cached:
                reasons.append("языки ещё не записывались программой")
            elif row["_lang_manual"] or row["_original_manual"]:
                reasons.append("язык выбран вручную")
            targets.append({
                "idx": i, "work_id": work_id, "title": row["title"], "lang": row["_lang"],
                "translated": row["_translated"], "genre_id": genre_id,
                "original": row["_original"],
                "force_lang": row["_lang_manual"], "force_original": row["_original_manual"],
                "author": row["_author"], "force_author": need_author,
                "translator": row["_translator"], "check_translator": bool(row["_translator"]),
                "translator_manual": row["_translator_manual"], "rename": rename,
                "reasons": reasons,
            })
        self.cards_total = len(targets)
        self.cards_cached = getattr(self, "_cache_skips", 0)
        return targets

    def card_done(self, idx, outcome):
        """Итог пересохранения. Успех строку не помечает — виден общий счёт."""
        row = self._rows[idx]
        if outcome["form_status"]:
            row["form_status"], row["form"] = outcome["form_status"], outcome["form"]
        author_status = outcome.get("author_status", "")
        if author_status == "replaced":
            self.authors_changed += 1
            row["author_changed"] = True
        elif author_status in ("not_found", "multi", "failed"):
            detail = outcome.get("author_detail") or "причина — в журнале"
            self.note(idx, f"автор не изменён: {detail}", attention=True)
        tr_status = outcome.get("translator_status", "")
        if tr_status == "replaced":
            self.translators_changed += 1
            row["translator_changed"] = True
        elif tr_status == "conflict":
            self.note(
                idx,
                f"переводчик на сайте другой: {outcome.get('translator_old') or '—'}"
                " — не изменён, проверьте привязку",
                attention=True,
            )
        elif tr_status == "multi":
            self.note(
                idx,
                "переводчик не изменён: на сайте указано несколько переводчиков — "
                f"{outcome.get('translator_old') or '—'}",
                attention=True,
            )
        title_status = outcome.get("title_status", "")
        if title_status == "replaced":
            self.titles_changed += 1
            row["title_changed"] = True
        elif title_status == "conflict":
            self.note(
                idx, f"название не изменено: на сайте уже другое — {outcome.get('title_old') or '—'}",
                attention=True,
            )
        if outcome["status"] == "saved":
            self.cards_saved += 1
            if not outcome["original"]:
                self.originals_missing += 1
                self.note(idx, "перевод: язык оригинала не указан")
        elif outcome["status"] == "dry_run":
            self.cards_total -= 1  # тестовый режим: сохранять и не собирались
        elif outcome["status"] == "failed":
            what = ["язык"] + ["форма"] * bool(row["_add_form"])
            what += ["переводчик"] * (tr_status == "failed")
            what += ["название"] * (title_status == "failed")
            verb = "не сохранены" if len(what) > 1 else "не сохранён"
            self.note(idx, f"{', '.join(what)} {verb}: {outcome['detail']}", attention=True)
        # автор правится на отдельной странице и меняется даже при сбое карточки
        for text in outcome.get("changes", ()):
            self.note(idx, text)

    def check_cards(self):
        """[(строка источника, карточка)] — другие карточки тех же стихотворений."""
        return [(row["source"], card) for row in self._rows for card in row["check_cards"]]

    def has_activity(self):
        """Дошло ли дело до строк: иначе сверять с сайтом нечего."""
        return not self.stale_plan and (
            bool(self._removed) or bool(self.cleared)
            or any(row["_started"] for row in self._rows)
        )

    # ── итог ──

    def _finish_rows(self, cancelled):
        for row in self._rows:
            if not row["result"] and row["_started"]:
                row["result"] = "failed"
            elif not row["result"]:
                row["result"] = "not_done"
                row["notes"].append(
                    "остановлено раньше, чем дошла очередь" if cancelled
                    else "до этой строки дело не дошло"
                )
            if row["result"] == "failed" and not row["notes"]:
                row["notes"].append("причина — в журнале выше")
            if row["_matched"]:
                self._describe_matched(row)
            if row["result"] == "linked" and row["_unsure"]:
                row["notes"].append("среднее совпадение, при проверке не подтверждено")
                row["attention"] = True
            if row["result"] in _ATTENTION:
                row["attention"] = True

    def _describe_matched(self, row):
        """Что стало со строкой, которая была на сайте до заполнения."""
        old, result = row["_matched"], row["result"]
        if result in ("kept", "pages"):
            row["title"] = old.get("title") or row["title"]
            row["author"] = old.get("author") or row["author"]
            row["work_id"] = str(old.get("work_id") or "")
            if result == "pages":
                row["old_pages"] = _norm_pages(old.get("pages"))
            elif row["kind"] == "work" and not row["work_id"]:
                row["notes"].append("на сайте записано текстом, без ссылки на произведение")
            return
        removal = self._removed.get(str(old["content_id"]))
        if result in ("failed", "not_done"):
            row["notes"].append(
                f"прежняя строка «{old.get('title', '')}» "
                + ("уже удалена с сайта" if removal == "" else "осталась на сайте")
            )
        elif result in ("linked", "created") and not old.get("work_id"):
            row["previous"] = old.get("title", "")
        if removal:
            row["notes"].append(f"прежняя строка не удалена: {removal}")
            row["attention"] = True

    def _find_site_row(self, row, by_cid, fresh, used):
        """Строка сайта для результата. Нестрогого сопоставления нет намеренно:
        ссылка на чужое произведение хуже, чем отсутствие ссылки."""
        if row["_matched"] and row["result"] in ("kept", "pages"):
            return by_cid.get(str(row["_matched"]["content_id"]))
        candidates = [site for site in fresh if site["content_id"] not in used]
        if row["result"] == "linked" and row["work_id"]:
            return next(
                (s for s in candidates if str(s.get("work_id") or "") == row["work_id"]), None
            )
        wanted = {
            _normalize_title_for_match(t) for t in (row["title"], row["_search_title"])
        } - {""}
        wants_work = row["result"] in ("created", "linked")
        return next(
            (
                s for s in candidates
                if bool(s.get("work_id")) == wants_work
                and _normalize_title_for_match(s.get("title") or "") in wanted
            ),
            None,
        )

    def _match_site(self, site_rows):
        """{индекс строки: строка сайта} для всего, что обязано быть на сайте."""
        by_cid = {str(r["content_id"]): r for r in site_rows}
        old_cids = {str(r["content_id"]) for r in self._existing}
        # новые строки в порядке создания: одноимённые разбираются по очереди
        fresh = sorted(
            (r for r in site_rows if str(r["content_id"]) not in old_cids), key=_cid_order
        )
        used, matches = set(), {}
        for i, row in enumerate(self._rows):
            if row["result"] not in _ON_SITE:
                continue
            site = self._find_site_row(row, by_cid, fresh, used)
            if site is not None:
                used.add(site["content_id"])
                matches[i] = site
        return matches

    def _verify(self, site_rows):
        matches = self._match_site(site_rows)
        for i, row in enumerate(self._rows):
            if row["result"] not in _ON_SITE:
                continue
            site = matches.get(i)
            row["confirmed"] = site is not None
            if site is None:
                row["notes"].append("при контрольном чтении на сайте не найдено — проверьте")
                row["attention"] = True
                continue
            row["title"] = site.get("title") or row["title"]
            row["author"] = site.get("author") or row["author"]
            row["work_id"] = str(site.get("work_id") or "")
            row["form"] = _site_form(site.get("type_info")) or row["form"]
            want, have = _norm_pages(row["pages"]), _norm_pages(site.get("pages"))
            if want and want != have:
                row["notes"].append(
                    f"страницы на сайте: {have or 'не указаны'}, в источнике: {want}"
                )
                # у нетронутой строки расхождение — решение архивариуса в плане
                row["attention"] = row["attention"] or row["result"] != "kept"
            row["pages"] = have

    def _extra_row(self, existing_row):
        error = self._removed.get(str(existing_row["content_id"]))
        result = "extra" if error is None else ("delete_failed" if error else "deleted")
        return {
            "kind": "work" if existing_row.get("work_id") else "text",
            "result": result,
            "source": "",
            "title": existing_row.get("title", ""),
            "author": existing_row.get("author", "") or "",
            "work_id": str(existing_row.get("work_id") or ""),
            "pages": _norm_pages(existing_row.get("pages")),
            "old_pages": "",
            "previous": "",
            "form": _site_form(existing_row.get("type_info")),
            "form_status": "",
            "notes": [error] if error else [],
            "attention": result in _ATTENTION,
            "confirmed": None,
        }

    def _with_extras(self):
        """Строки не из источника встают туда, где они стояли на сайте."""
        index_by_cid = {
            str(row["_matched"]["content_id"]): i
            for i, row in enumerate(self._rows) if row["_matched"]
        }
        extras, last = {}, -1
        for existing_row in self._existing:
            cid = str(existing_row["content_id"])
            if cid in index_by_cid:
                last = index_by_cid[cid]
            else:
                extras.setdefault(last, []).append(self._extra_row(existing_row))
        result = list(extras.get(-1, []))
        for i, row in enumerate(self._rows):
            result.append({k: v for k, v in row.items() if not k.startswith("_")})
            result.extend(extras.get(i, []))
        return result

    def _status(self, cancelled, attention):
        if self.stale_plan:
            return "stale"
        if cancelled:
            return "cancelled"
        if self.error:
            return "failed"
        if not self.has_activity():
            return "not_started"
        return "attention" if attention or self.move_failed else "ok"

    def build(self, site_rows=None, cancelled=False):
        """Готовый отчёт. Пустой site_rows — контрольное чтение не удалось."""
        verified = bool(site_rows)
        for site in site_rows or []:
            # переход по ссылке удаления без ошибки ещё не значит, что удалено
            if self._removed.get(str(site["content_id"])) == "":
                self.removed(site, "после удаления строка всё ещё на сайте")
        self._finish_rows(cancelled)
        if verified:
            self._verify(site_rows)
        rows = self._with_extras()
        counts = {}
        for row in rows:
            row["url"] = WORK_URL % row["work_id"] if row["work_id"].isdigit() else ""
            row["note"] = "; ".join(row.pop("notes"))
            counts[row["result"]] = counts.get(row["result"], 0) + 1
            row["form_missing"] = bool(
                verified and row["work_id"] and not row["form"] and row["result"] != "deleted"
            )
        attention = sum(1 for row in rows if row["attention"])
        active = self.has_activity()
        return {
            "status": self._status(cancelled, attention),
            "workflow": self.workflow,
            "book_url": self.book_url,
            "book_title": self.book_title,
            "contents_url": self.contents_url,
            "was_empty": not self._existing and not self.cleared,
            "error": self.error,
            "duration_sec": int(time.time() - self._started_at),
            "counts": counts if active else {},
            "attention": attention if active else 0,
            "forms_added": sum(1 for row in rows if row["form_status"] == "added") if active else 0,
            "forms_missing": sum(1 for row in rows if row["form_missing"]) if active else 0,
            "authors_changed": self.authors_changed,
            "translators_changed": self.translators_changed,
            "titles_changed": self.titles_changed,
            "check_cards": len(self.check_cards()),
            "content_check": self.content_check,
            "cards_saved": self.cards_saved,
            "cards_total": self.cards_total,
            "originals_missing": self.originals_missing,
            "cleared": self.cleared,
            "moved": self.moved,
            "move_failed": self.move_failed,
            "verified": verified,
            "site_total": len(site_rows) if verified else None,
            "rows": rows if active else [],
        }
