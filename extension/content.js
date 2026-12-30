// Content script fantlab.ru/edition*: кнопка «→ LiveLib Compare» и извлечение
// структурированного содержания из DOM (без текстовых регулярок — у fantlab
// всё размечено: span.fantlab[data-fantlab_type=work] + ссылки переводчиков).
(() => {
  if (window.__llcInjected) return;
  window.__llcInjected = true;

  const clean = (t) => (t || "").replace(/\s+/g, " ").trim();

  // текст узла без всплывающих карточек fantlab: скрипт сайта вставляет
  // div#popup (автор, тип, год, рейтинг, издания) ВНУТРЬ span.fantlab ещё
  // до наведения, и textContent склеивал его с названием (24.12.2026,
  // edition263276: «Письма Н.С. ГумилеваНиколай ГумилёвПисьмапроизведение
  // (прочее), 2007 г.Рейтинг: 5.00 (1)…»). От span.fantlab берётся только
  // сама ссылка
  const visibleText = (node) => {
    if (!node) return "";
    if (node.nodeType !== Node.ELEMENT_NODE) return node.textContent || "";
    const copy = node.cloneNode(true);
    copy.querySelectorAll("span.fantlab > :not(a), #popup").forEach((el) => el.remove());
    return copy.textContent || "";
  };

  // --- метаданные издания ---
  function bookMeta() {
    const title = clean(document.querySelector('#name')?.textContent);
    const authors = [...document.querySelectorAll('#autors a[itemprop="author"]')]
      .map((a) => clean(a.textContent));
    // ISBN/серия/год — из og:description «…, Серия: X, ISBN: Y, Год издания: Z»
    const ogDesc = document.querySelector('meta[property="og:description"]')?.content || '';
    // ISBN бывает несколько через запятую: первый — комплект, второй с
    // пометой «(Т. 6)» — сам том (24.12.2026, edition263279). Берём все:
    // поиск на LiveLib идёт по помеченному тому в приоритете. Источник —
    // span#isbn (чище), fallback — og:description
    const isbnRaw = clean(document.querySelector('span#isbn')?.textContent)
      || (ogDesc.match(/ISBN:\s*([^,;]+(?:,\s*[\dXx][^,;)]*)*)/) || [])[1]?.trim() || '';
    const isbns = isbnRaw.split(/[,;]/).map((part) => {
      const m = part.trim().match(/^([\dXx][\dXx\-– ]*?)(\s*\(([^)]*)\))?$/);
      if (!m) return null;
      const isbn = m[1].trim();
      if (!isbn || isbn.replace(/[\-– ]/g, '').length < 9) return null;
      return { isbn, note: (m[3] || '').trim() };
    }).filter(Boolean);
    const isbn = isbns[0]?.isbn || '';
    const series = (ogDesc.match(/Серия:\s*([^,]+)/) || [])[1]?.trim() || '';
    const year = clean(document.querySelector('#year')?.textContent)
      || (ogDesc.match(/Год издания:\s*(\d{4})/) || [])[1] || '';
    // издательство: «М.: <a>АСТ</a>» — берём текст ссылки, город отдельно не нужен
    const publisher = clean(document.querySelector('#publisher a')?.textContent);
    // biblio-детали из структурированных span'ов — для «Доп. информации об издании»
    const spanText = (id) => clean(document.getElementById(id)?.textContent);
    const copies = spanText('count');           // «5000 экз. + 5000 экз. (доп.тираж)»
    const coverType = spanText('covertype');    // «мягкая»
    const format = clean(
      (document.getElementById('format')?.parentElement?.textContent || '')
        .replace(/^\s*Формат:\s*/, ''));      // «70x90/32 (107x165 мм)»
    const pagesCount = spanText('pages');       // «256»
    const lang = document.querySelector('meta[itemprop="inLanguage"]')?.content || '';
    // обложка — прямая ссылка для LiveLib «внешняя картинка».
    // Предпочтителен полноразмерный оригинал: превью на странице кликабельно
    // в /images/editions/orig/<id> (23.12.2026 — по запросу Архивариуса)
    let cover = document.querySelector('a[href*="/images/editions/orig/"]')?.getAttribute('href') || '';
    if (!cover) cover = document.querySelector('meta[property="og:image"]')?.content || '';
    // og:image у fantlab битый — «https:/images/…» с одним слэшем; хост — fantlab.ru
    if (cover.startsWith('https:/') && !cover.startsWith('https://'))
      cover = 'https://fantlab.ru' + cover.slice(6);
    if (cover.startsWith('/')) cover = 'https://fantlab.ru' + cover;
    // «Доп. информация об издании» — в том виде, как заполняет Архивариус
    const details = [
      copies ? 'Тираж: ' + copies : '',
      coverType ? 'Тип обложки: ' + coverType : '',
      format ? 'Формат: ' + format : '',
      pagesCount ? 'Страниц: ' + pagesCount : '',
    ].filter(Boolean).join('\n');
    return { title, authors, isbn, isbns, series, year, publisher, cover, details, lang };
  }

  // разбиение авторской строки на сегменты по точкам-границам: точка после
  // инициала («Дж. Р. Р. Толкин», «В.С. Высоцкий», «Борис Н. Стругацкий»)
  // границей не считается — иначе «А. Валентинов» ломается на «А» + хвост.
  // Точки внутри скобок — тоже не границы: «П.Я. (П. Якубович-Мельшин)» —
  // расшифровка псевдонима едина с ним (31.12.2026, корпусной аудит, ed85119)
  function nameSegments(s) {
    // последний слово-токен — инициал? «Р» (1-2 буквы с заглавной),
    // «Дж» (кириллический диграф со строчной второй), «В.С» (точечный кластер)
    const endsWithInitial = (x) => {
      const tok = x.slice(x.lastIndexOf(" ") + 1);
      if (!/^[\p{Lu}]/u.test(tok)) return false;
      if (tok.length <= 2) return true;
      return tok.length <= 3 && tok.includes(".");
    };
    const segments = [];
    let cur = "";
    let depth = 0;
    for (let i = 0; i < s.length; i++) {
      const ch = s[i];
      if (ch === "." && s[i + 1] === " " && depth === 0 && !endsWithInitial(cur)) {
        segments.push(cur);
        cur = "";
        i++;
        continue;
      }
      if (ch === "(") depth++;
      else if (ch === ")") depth = Math.max(0, depth - 1);
      cur += ch;
    }
    if (cur) segments.push(cur);
    return segments;
  }

  // --- один пункт содержания <li class="element-of-list"> ---
  function parseItem(li) {
    const workSpan = li.querySelector(':scope > span.fantlab[data-fantlab_type="work"]');
    // вложенный список — это раздел с собственными пунктами
    const nested = li.querySelector(':scope > ol');

    // автор — текстовый префикс до первого work-span, вида «Дэн Симмонс.»
    let author = "";
    for (const node of li.childNodes) {
      if (node.nodeType === Node.ELEMENT_NODE && node.matches('span.fantlab')) break;
      if (node.nodeType === Node.TEXT_NODE) {
        const t = clean(node.textContent);
        if (t) author = (author + " " + t).replace(/\.\s*$/, "").trim();
      }
    }

    if (!workSpan) {
      // служебная строка либо заголовок раздела
      const title = clean(visibleText(li.childNodes[0]) || visibleText(li));
      const lineClean = title;
      return {
        kind: nested ? "section" : "text",
        title: title.replace(/\.\s*$/, ""),
        line: lineClean,
        children: nested ? parseList(nested) : [],
      };
    }

    // ссылка-произведение ВНУТРИ скобочного пояснения (30.12.2026, корпусной
    // аудит, edition431): «Г. Мейринк. День (глава романа «Голем»), c. 131-136»
    // — произведение строки «День», ссылок не имеющее, а span стоит на названии
    // родительского романа внутри скобок. Если принять такую ссылку за
    // произведение, в автора утечёт «День (глава романа», а названием станет
    // чужой «Голем». Признак: в тексте перед span скобка не закрылась.
    // Разбираем как безссылочное произведение: автор — до первой точки,
    // название — до открывающей скобки, fantlab_id НЕ берём — он чужой
    {
      let preText = "";
      for (const node of li.childNodes) {
        if (node === workSpan) break;
        preText += visibleText(node);
      }
      const opens = (preText.match(/\(/g) || []).length;
      const closes = (preText.match(/\)/g) || []).length;
      if (opens > closes) {
        const fullLine = clean(visibleText(li));
        // автор — всё до последней «. » перед открывающей скобкой: покрывает
        // и инициалы («Г. Мейринк. День»), и многоавторские списки через
        // запятую («Олди, Валентинов, Дяченко. Панская орхидея» — edition276)
        const parenPos = fullLine.indexOf('(');
        const cutAt = parenPos > 0 ? parenPos : fullLine.length;
        let pAuthor = '', rest = fullLine;
        const dotAt = fullLine.lastIndexOf('. ', cutAt);
        if (dotAt > 0) {
          const candidate = fullLine.slice(0, dotAt);
          // кандидат в авторов: буквы/запятые/инициалы, не слишком длинный
          if (candidate.length < 120 && /[\p{Lu}]/u.test(candidate)) {
            pAuthor = candidate;
            rest = fullLine.slice(dotAt + 2);
          }
        }
        const pm2 = rest.indexOf("(");
        let pTitle = clean(pm2 > 0 ? rest.slice(0, pm2) : rest);
        pTitle = pTitle.replace(/[.,\s]+$/, "");
        // страницы из хвоста после span — там «), c. 131-136»
        let pTail = "";
        let pSeen = false;
        for (const node of li.childNodes) {
          if (node === workSpan) { pSeen = true; continue; }
          if (!pSeen) continue;
          if (node.nodeType === Node.ELEMENT_NODE && node.tagName === "OL") break;
          pTail += visibleText(node);
        }
        let pPages = "";
        const ppm = pTail.match(/(?:стр|с)\.\s*([\d]+(?:\s*[-–—]\s*[\d]+)?)/);
        if (ppm) pPages = ppm[1].replace(/\s+/g, "");
        if (pTitle) {
          return {
            kind: "work", author: pAuthor, title: pTitle, work_type: "",
            translators: [], pages: pPages, fantlab_work_id: "", line: fullLine,
          };
        }
      }
    }

    // нумерация пунктов внутри цикла — не автор: «1. <ссылка>» (29.12.2026,
    // edition280303 «Капитаны» — автором становились «1», «2», «3», «4»).
    // Двойная нумерация академических изданий (31.12.2026, корпусной аудит,
    // edition471146): «167. 1. <ссылка>» — номер в книге и номер внутри
    // цикла. Сначала убираем ведущую цепочку «N. », потом чистая цифра (Б3)
    author = author.replace(/^(\d{1,3}\.\s+)+/, "");
    if (/^\d{1,3}$/.test(author)) author = "";

    // обозначение части между автором и ссылкой — не автор (30.12.2026,
    // корпусной аудит, edition854): «Дж. Р. Р. Толкин. Книга I. <Товарищество
    // Кольца>» — «Книга I» относится к структуре издания, а не к имени.
    // Отрезается вместе с точкой автора перед ним
    author = author
      .replace(/\.\s*(?:Книга|Часть|Том|Раздел)\s+[IVXLCDM\d]+$/i, "")
      .replace(/\s*(?:Книга|Часть|Том|Раздел)\s+[IVXLCDM\d]+$/i, "");

    // журнальный заголовок между автором и ссылкой — не часть имени
    // (31.12.2026, корпусной аудит, edition3225): «Вячеслав Рыбаков. На излете
    // перестроечных надежд. <Письмо живым людям>» — «На излете…» заголовок
    // публикации. Автор — первый сегмент до точки-границы; точка после
    // однобуквенного инициала («Дж. Р. Р. Толкин», «В.С. Высоцкий») границей
    // не считается. Заголовок публикации не теряется — уходит в pub_title
    // (что с ним делать библиографически — редакционный вопрос В2)
    let pubTitle = "";
    if (author && author.includes(". ")) {
      const segments = nameSegments(author);
      if (segments.length > 1) {
        author = segments[0];
        pubTitle = segments.slice(1).join(". ").replace(/\.\s*$/, "").trim();
      }
    }

    const a = workSpan.querySelector("a");
    const title = clean(a?.textContent);
    const workId = workSpan.getAttribute("data-fantlab_id") || "";

    // пустая ссылка fantlab — гниль данных (31.12.2026, корпусной аудит,
    // edition439392): «<a href="/work63475"></a>» — название физически
    // отсутствует в разметке. Строка не становится произведением с пустым
    // названием — уходит в текстовые, fantlab_id не берём
    if (!title) {
      const fullLine = clean(visibleText(li));
      return {
        kind: "text", title: fullLine, line: fullLine,
        children: nested ? parseList(nested) : [],
      };
    }

    // хвост в скобках после work-span: «(роман, перевод Н. Науменко), стр. 7-450»
    let tail = "";
    let seen = false;
    for (const node of li.childNodes) {
      if (node === workSpan) { seen = true; continue; }
      if (!seen) continue;
      if (node.nodeType === Node.ELEMENT_NODE && node.tagName === "OL") break;
      tail += visibleText(node);
    }
    tail = clean(tail);

    // тип произведения — первое слово-фраза в скобках до запятой/перевода
    let workType = "";
    const tm = tail.match(/\(([^,()]+?)(?:,\s*перевод|\))/);
    if (tm) workType = clean(tm[1]);
    // скобки только с переводом — тип в квадратных скобках следом
    // (30.12.2026, корпусной аудит, edition396): «(перевод Р. Грищенкова)
    // [микрорассказ], стр. 26-27» — «перевод X» не форма, а настоящий тип
    // остаётся невидимым. 151 случай на 1457 изданиях первого прогона
    if (/^перевод/i.test(workType)) workType = "";
    if (!workType) {
      const bm = tail.match(/\[([^,\[\]]{2,40})\]/);
      if (bm) workType = clean(bm[1]);
    }

    // переводчики — ссылки после слова «перевод», полное имя в title
    const translators = [];
    for (const link of li.querySelectorAll(":scope > a[title]")) {
      const full = clean(link.getAttribute("title"));
      if (full) translators.push(full);
    }

    // страницы «стр. 7-450» / «с.4/36»
    let pages = "";
    const pm = tail.match(/(?:стр|с)\.\s*([\d]+(?:\s*[-–—]\s*[\d]+)?)/);
    if (pm) pages = pm[1].replace(/\s+/g, "");

    // строка-оригинал как в содержании fantlab — для колонки «Оригинал»
    // в предпросмотре (сверка глазами со страницей): автор + название + хвост
    const line = clean((author ? author + ". " : "") + title + " " + tail);

    const item = {
      kind: "work", author, title, work_type: workType,
      translators, pages, fantlab_work_id: workId, line,
    };
    if (pubTitle) item.pub_title = pubTitle;
    if (nested) item.children = parseList(nested);
    return item;
  }

  function parseList(ol) {
    return [...ol.querySelectorAll(":scope > li.element-of-list")].map(parseItem);
  }

  // --- разворачивание разделов в плоский список для программы ---
  // наследование авторов от авторских разделов (31.12.2026, решение В1):
  // в поэтических антологиях раздел «Виктор Буренин. Из цикла X» или просто
  // «Фёдор Абрамов» озаглавливает блок стихов без авторов в строках — 4406
  // произведений на корпусе. Одноавторский раздел наследуется вглубь (в том
  // числе сквозь структурные подразделы), многоавторский — блокирует
  // наследование («Пентакль»: главы писали разные сочетания соавторов)
  function sectionAuthor(title) {
    // 'multi' — список соавторов; имя — один автор; null — не авторский раздел
    let seg = nameSegments(title)[0].trim();
    // годы жизни в заголовках хрестоматий — биографическая аннотация,
    // а не часть имени: «Николай Гумилев 1886—1921», «Аделаида Герцык
    // (1874—1925)» (1.1.2027, корпусной разбор edition482625: 594 стиха
    // хрестоматии оставались без авторов из-за цифр в проверке персоны)
    seg = seg.replace(/\s*\(?\s*\d{4}\s*[-–—]\s*\d{0,4}\s*\)?(\s*гг?\.)?\s*$/, "").trim();
    if (!seg) return null;
    if (seg.includes(",") || /\sи\s/.test(seg)) return "multi";
    // персональное имя: 1-5 слов с заглавной/инициалов, без цифр и
    // структурных слов; частицы де/ван/фон/аль- допустимы строчными
    if (/\d/.test(seg)) return null;
    const words = seg.split(/\s+/);
    if (words.length > 5) return null;
    const particles = /^(де|ван|фон|дер|ла|дю|аль-|ибн|абу)/i;
    let capWords = 0;
    for (const w of words) {
      if (/^[\p{Lu}]/u.test(w) || /^[\p{Lu}]\.?$/.test(w)) capWords++;
      else if (!particles.test(w) && !/^[«"(\[]/.test(w)) return null;
    }
    if (!capWords) return null;
    // структурные слова — не имя, даже если с заглавной
    if (/^(Книга|Часть|Том|Раздел|Круг|Год|Цикл|Из|От|Про|О|Об|Послесловие|Предисловие|Приложение|Переводы|Статьи|Рецензии|Хроника|Библиография)\b/.test(seg)) return null;
    return seg;
  }

  function flatten(items, inheritedAuthor) {
    const out = [];
    for (const it of items) {
      if (it.kind === "section") {
        out.push({ kind: "section", title: it.title });
        const probe = sectionAuthor(it.title);
        // унаследованный автор сильнее вложенного раздела (1.1.2027): цикл
        // «Подвальные» внутри секции «Аделаида Герцык» — название цикла,
        // а не персона, но одно слово с заглавной неотличимо от фамилии.
        // Персона внутри персоны на fantlab практически не встречается,
        // а вот циклы внутри авторских секций — массовое устройство
        // хрестоматий; смежные авторские секции — соседи, а не вложения,
        // и пересчитываются каждая своим probe
        const childAuthor = probe === "multi" ? null : (inheritedAuthor || probe || null);
        out.push(...flatten(it.children || [], childAuthor));
      } else {
        const children = it.children || [];
        // заголовок цикла («Беатриче», «Капитаны» — 29.12.2026, edition280303):
        // на fantlab это ссылка-произведение, но по факту разделитель — своих
        // страниц и пометы формы у строки нет, а внутри самостоятельные
        // произведения. У настоящего произведения с примечаниями («Не
        // оставляющий следа» + послесловие) страницы и форма на месте —
        // оно остаётся произведением
        const isCycleHeader = children.length && !it.pages && !it.work_type;
        if (isCycleHeader) {
          out.push({ kind: "section", title: it.title });
        } else {
          delete it.children;
          if (it.kind === "work" && !it.author && inheritedAuthor) {
            it.author = inheritedAuthor;
            it.author_inherited = true;
          } else if (it.kind === "text" && inheritedAuthor) {
            // безссылочные стихи внутри авторского раздела («Красногвардеец
            // (стихотворение), стр. 63» — ed12586): текстовая строка, но в
            // python-конвертере может стать произведением — отдаём автора
            // раздела отдельным полем, решение за конвертером
            it.inherited_author = inheritedAuthor;
          }
          out.push(it);
        }
        // вложенный сборник внутри сборника: его пункты — тоже содержание.
        // Автор родителя («Н. Гумилев. Канцоны») наследуется детям
        const childAuthor = it.author || inheritedAuthor || null;
        out.push(...flatten(children, childAuthor));
      }
    }
    return out;
  }

  function extract() {
    const anchor = document.querySelector("span#content");
    if (!anchor) return null;
    const block = anchor.closest("div") || anchor.parentElement;
    const ol = block.querySelector(":scope > ol") || block.querySelector("ol");
    if (!ol) return null;
    // строки, целиком завёрнутые в оформительские теги (31.12.2026, корпусной
    // аудит, edition7163 — радиоспектакли Брэдбери): «<strong>Рэй Брэдбери.
    // <span class="fantlab">…</span></strong>» — span не прямой потомок li,
    // и вся строка невидима для разбора. Разворачиваем оформление в месте
    // только внутри пунктов содержания — вложенные списки не трогаем
    for (const fmt of ol.querySelectorAll("li.element-of-list > strong, li.element-of-list > b, li.element-of-list > i, li.element-of-list > em")) {
      while (fmt.firstChild) fmt.parentNode.insertBefore(fmt.firstChild, fmt);
      fmt.remove();
    }
    return flatten(parseList(ol));
  }

  // --- кнопка ---
  function injectButton() {
    const anchor = document.querySelector("span#content");
    if (!anchor || document.getElementById("llc-send")) return;
    const btn = document.createElement("button");
    btn.id = "llc-send";
    btn.textContent = "→ LiveLib Compare";
    btn.style.cssText =
      "margin:8px 0;padding:6px 14px;background:#4a76b8;color:#fff;border:none;" +
      "border-radius:4px;cursor:pointer;font-size:14px";
    btn.onclick = () => {
      // весь обработчик в try/catch: исключение в разборе страницы
      // (непредвиденная вёрстка fantlab) раньше убивало клик молча —
      // кнопка не менялась вообще, и понять причину было невозможно
      try {
        // после перезагрузки расширения в chrome://extensions старые вкладки
        // остаются с мёртвым контекстом — ловим заранее и объясняем честно
        if (!chrome.runtime?.id) {
          btn.textContent = "расширение обновлено — обновите страницу (F5)";
          return;
        }
        const meta = bookMeta();
        const items = extract();
        if (!items || !items.length) {
          btn.textContent = "содержание не распознано";
          return;
        }
        btn.disabled = true;
        btn.textContent = "отправляю…";
        let answered = false;
        chrome.runtime.sendMessage({
          type: "llc-import",
          payload: {
            source: "fantlab",
            source_url: location.href,
            book_title: meta.title,
            book_authors: meta.authors,
            isbn: meta.isbn,
            isbns: meta.isbns,
            edition: {
              year: meta.year, publisher: meta.publisher,
              series: meta.series, cover: meta.cover,
              details: meta.details, lang: meta.lang,
            },
            items,
          },
        }, (resp) => {
          answered = true;
          btn.disabled = false;
          const lastErr = chrome.runtime?.lastError;
          if (resp && resp.ok) {
            btn.textContent = "✓ в поиске";
          } else if (lastErr) {
            btn.textContent = "ошибка: " + (lastErr.message || "нет связи").slice(0, 60);
          } else {
            btn.textContent = resp?.error || "ошибка — программа запущена?";
          }
          // успех короткий — возвращаем исходный текст; ошибку оставляем
          // висеть до следующего клика: «запустите приложение» должно дочитаться
          if (resp && resp.ok) setTimeout(() => (btn.textContent = "→ LiveLib Compare"), 5000);
        });
        // страховка от «callback никогда не приходит»: в MV3 service worker
        // иногда не просыпается — кнопка не должна зависать в «отправляю…»
        setTimeout(() => {
          if (!answered && btn.textContent === "отправляю…") {
            btn.disabled = false;
            btn.textContent = "нет ответа — обновите страницу (F5)";
          }
        }, 8000);
      } catch (e) {
        btn.disabled = false;
        const msg = String((e && e.message) || e);
        btn.textContent = msg.includes("invalidated")
          ? "обновите страницу (F5)"
          : "ошибка разбора: " + msg.slice(0, 60);
      }
    };
    (anchor.closest("div") || anchor.parentElement).prepend(btn);
  }

  injectButton();
})();
