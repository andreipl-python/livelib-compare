"""Copy content use case (LLC-054).

Application-level оркестрация copy workflow разделена на независимые порты:

- чтение содержания книги-источника (`SourceContentReader`);
- заполнение содержания книги-получателя (`TargetContentFiller`).

Браузерная реализация портов остаётся в legacy/infrastructure слое; сама
последовательность фаз, обогащение items и обработка отмены/пустого источника
описаны здесь и тестируются с fakes без браузера и сети.

DESTRUCTIVE SEMANTICS (явно задокументировано):
заполнение target выполняется с `clear_existing=True` — существующее
содержание книги-получателя полностью удаляется перед добавлением пунктов
источника. Это исторический контракт endpoint `/copy_content`; пересмотр
semantics (preview/подтверждение) — отдельная задача.
"""


class CopyContentOrchestrator:
    """Последовательность фаз copy workflow поверх инъецированных портов."""

    def __init__(self, read_source, fill_target):
        """`read_source`/`fill_target` — callables портов.

        `read_source(source_url, log, cancel) -> list[dict]`
        `fill_target(target_url, items, log, result, cancel, clear_existing)`
        """
        self._read_source = read_source
        self._fill_target = fill_target

    @staticmethod
    def enrich_items(items):
        """Применяет enrichment defaults copy workflow.

        Defaults из legacy контракта: author/score_title/translator/original.
        Исходные items не мутируются — возвращается новый список копий;
        work_id/pages и прочие ключи источника сохраняются без изменений.
        """
        enriched = []
        for item in items:
            copy_item = dict(item)
            copy_item.setdefault("author", "")
            copy_item.setdefault("score_title", copy_item.get("search_title", ""))
            copy_item.setdefault("translator", "")
            copy_item.setdefault("original", copy_item.get("title", ""))
            enriched.append(copy_item)
        return enriched

    @staticmethod
    def describe_items(items, log):
        """Логирует нумерованный список пунктов — legacy формат сообщений."""
        log.put(f"[+] Найдено {len(items)} пунктов содержания")
        for i, it in enumerate(items, 1):
            if it.get("is_separator"):
                prefix = "[Р]"
            elif it.get("is_work") and it.get("work_id"):
                prefix = f"[П:work/{it['work_id']}]"
            elif it.get("is_work"):
                prefix = "[П]"
            else:
                prefix = "[Т]"
            pages_s = f" стр.{it['pages']}" if it.get("pages") else ""
            log.put(f"  {i}. {prefix} {it['title']}{pages_s}")

    def execute(self, source_url, target_url, log, result, cancel):
        """Выполняет copy: чтение источника → заполнение получателя.

        Возвращает items источника либо None, если чтение завершилось
        отменой/пустым содержанием (заполнение не запускается).
        """
        log.put("[*] Читаю содержание книги-источника...")
        items = self._read_source(source_url, log, cancel)

        if cancel.is_set():
            log.put("__DONE__")
            return None

        if not items:
            log.put("[!] Содержание в книге-источнике не найдено")
            log.put("__DONE__")
            return None

        self.describe_items(items, log)
        log.put("\n[*] Заполняю содержание книги-получателя...")

        final_items = self.enrich_items(items)
        # DESTRUCTIVE: clear_existing=True — см. docstring модуля
        self._fill_target(target_url, final_items, log, result, cancel, clear_existing=True)
        return final_items
