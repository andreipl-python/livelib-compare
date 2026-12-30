/**
 * Итоговый отчёт заполнения содержания (LLC.fillReport).
 *
 * Показывается после любого прогона: пустая книга, слияние, обновление,
 * копирование. Данные — `fill_report` из результатов задачи: фактический
 * итог каждой строки, сверенный с сайтом. Ссылки на LiveLib открываются в
 * основном браузере общим перехватчиком из bindings.js.
 */
(function () {
    'use strict';

    // порядок — порядок плашек в сводке; цвет каждого — .fr-r-* в app.css
    const RESULTS = {
        linked: {label: 'Привязано'},
        created: {label: 'Создано новое'},
        pages: {label: 'Обновлены страницы'},
        text: {label: 'Текстом'},
        separator: {label: 'Разделитель'},
        kept: {label: 'Без изменений'},
        text_fallback: {label: 'Текстом вместо привязки'},
        skipped: {label: 'Пропущено'},
        dry_run: {label: 'Тест, не сохранено'},
        extra: {label: 'Нет в источнике, осталось'},
        deleted: {label: 'Удалено'},
        delete_failed: {label: 'Не удалилось'},
        not_done: {label: 'Не выполнено'},
        failed: {label: 'Ошибка'},
    };
    const TITLES = {
        ok: 'Содержание заполнено',
        attention: 'Содержание заполнено, есть что проверить',
        cancelled: 'Заполнение остановлено',
        failed: 'Заполнение прервано ошибкой',
        stale: 'Заполнение не выполнялось',
        not_started: 'Заполнение не началось',
        unknown: 'Итоговый отчёт недоступен',
    };
    const HINTS = {
        stale: 'Содержание на сайте изменилось после построения плана. Постройте предпросмотр заново.',
        not_started: 'Содержание не менялось. Причина — в журнале выше.',
        unknown: 'Что успело выполниться, видно в журнале выше.',
    };

    function duration(sec) {
        if (sec < 60) return sec + ' с';
        const h = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60);
        return h ? h + ' ч ' + m + ' мин' : m + ' мин ' + sec % 60 + ' с';
    }

    function link(url, text, title) {
        return /^https?:\/\//i.test(url || '')
            ? `<a href="${escHtml(url)}" target="_blank" title="${escHtml(title || url)}">${escHtml(text)}</a>`
            : escHtml(text);
    }

    function chip(key, text) {
        return `<button class="fr-chip fr-r-${key}" data-action="fill-report-filter" data-arg="${key}" aria-pressed="false" title="Показать только эти строки">${escHtml(text)}</button>`;
    }

    function factsHtml(rep) {
        const f = [];
        if (rep.was_empty) f.push('книга была пустой');
        if (rep.cleared) f.push('удалено прежних пунктов: ' + rep.cleared);
        if (rep.moved) f.push('переставлено строк: ' + rep.moved);
        if (rep.move_failed) f.push('не удалось переставить: ' + rep.move_failed);
        if (rep.cards_total) f.push('язык сохранён: ' + rep.cards_saved + ' из ' + rep.cards_total);
        if (rep.originals_missing) f.push('переводов без языка оригинала: ' + rep.originals_missing);
        if (rep.content_check === 'restored') f.push('отметка «Содержание проверено» возвращена');
        if (rep.site_total != null) f.push('сейчас на сайте пунктов: ' + rep.site_total);
        f.push('время: ' + duration(rep.duration_sec || 0));
        return `<div class="fr-facts">${escHtml(f.join(' · '))}</div>`;
    }

    function rowHtml(r, n) {
        const st = RESULTS[r.result] || {label: r.result};
        const name = r.title || '—';
        const about = [r.author, r.form_status === 'added' ? '' : r.form].filter(Boolean).join(' · ');
        const author = (about ? `<div class="fr-sub">${escHtml(about)}</div>` : '')
            + (r.form_status === 'added' ? `<span class="fr-badge fr-r-form_added">форма добавлена: ${escHtml(r.form)}</span>` : '')
            + (r.author_changed ? '<span class="fr-badge fr-r-form_added">автор изменён</span>' : '')
            + (r.translator_changed ? '<span class="fr-badge fr-r-form_added">переводчик изменён</span>' : '')
            + (r.title_changed ? '<span class="fr-badge fr-r-title_changed">название дополнено</span>' : '')
            + ((r.check_cards || []).length ? `<div class="fr-sub"><span class="fr-badge fr-r-check_cards">есть ещё карточки</span>${LLC.poemCardsHtml(r.check_cards)}</div>` : '')
            + (r.form_missing ? '<span class="fr-badge fr-r-form_missing">форма не указана</span>' : '');
        const prev = r.previous ? `<div class="fr-sub">было текстом: ${escHtml(r.previous)}</div>` : '';
        const absent = ['failed', 'not_done', 'dry_run', 'skipped'].includes(r.result);
        const site = absent ? '<span class="fr-sub">—</span>'
            : link(r.url, name, r.url && 'Открыть произведение на LiveLib') + author + prev;
        const pages = r.old_pages && r.old_pages !== r.pages
            ? `<s>${escHtml(r.old_pages)}</s> ${escHtml(r.pages)}` : escHtml(r.pages);
        return `<tr class="${r.attention ? 'fr-attention' : ''}" data-result="${escHtml(r.result)}" data-tags="${r.attention ? 'attention ' : ''}${r.form_status === 'added' ? 'form_added ' : ''}${r.form_missing ? 'form_missing ' : ''}${r.author_changed ? 'author_changed ' : ''}${r.translator_changed ? 'translator_changed ' : ''}${r.title_changed ? 'title_changed ' : ''}${(r.check_cards || []).length ? 'check_cards ' : ''}">`
            + `<td class="fr-num">${n}</td>`
            + `<td>${r.source ? escHtml(r.source) : '<span class="fr-sub">нет в источнике</span>'}</td>`
            + `<td class="${r.result === 'deleted' ? 'fr-gone' : ''}">${site}</td>`
            + `<td class="fr-pages">${pages}</td>`
            + `<td><span class="fr-badge fr-r-${escHtml(r.result)}">${escHtml(st.label)}</span>`
            + (r.note ? `<div class="fr-note">${escHtml(r.note)}</div>` : '') + '</td></tr>';
    }

    function html(rep) {
        rep = rep || {status: 'unknown'};
        const rows = rep.rows || [], counts = rep.counts || {};
        let h = `<div class="fr-title fr-status-${escHtml(rep.status)}">${escHtml(TITLES[rep.status] || TITLES.ok)}</div>`;
        if (rep.book_url) {
            h += `<div class="fr-book">${link(rep.book_url, rep.book_title || rep.book_url, 'Открыть книгу на LiveLib')}`
                + ` · ${link(rep.contents_url, 'редактировать содержание', 'Открыть редактирование содержания на LiveLib')}</div>`;
        }
        if (HINTS[rep.status]) h += `<div class="fr-hint">${escHtml(HINTS[rep.status])}</div>`;
        if (rep.error) h += `<div class="fr-hint fr-error">${escHtml(rep.error)}</div>`;
        if (rep.content_check === 'failed') h += '<div class="fr-hint fr-error">Отметку «Содержание проверено» вернуть не удалось — поставьте её на LiveLib вручную.</div>';
        if (rows.length) {
            h += factsHtml(rep);
            if (!rep.verified) h += '<div class="fr-hint">Сверить результат с сайтом не удалось: у созданных произведений нет ссылок, проверьте книгу вручную.</div>';
            h += '<div class="fr-chips">' + chip('all', 'Все: ' + rows.length);
            if (rep.attention) h += chip('attention', 'Требуют внимания: ' + rep.attention);
            Object.keys(RESULTS).forEach(k => {
                if (counts[k]) h += chip(k, RESULTS[k].label + ': ' + counts[k]);
            });
            if (rep.forms_added) h += chip('form_added', 'Форма добавлена: ' + rep.forms_added);
            if (rep.authors_changed) h += chip('author_changed', 'Автор изменён: ' + rep.authors_changed);
            if (rep.translators_changed) h += chip('translator_changed', 'Переводчик изменён: ' + rep.translators_changed);
            if (rep.titles_changed) h += chip('title_changed', 'Название дополнено: ' + rep.titles_changed);
            if (rep.check_cards) h += chip('check_cards', 'Проверить карточки: ' + rep.check_cards);
            if (rep.forms_missing) h += chip('form_missing', 'Без формы: ' + rep.forms_missing);
            h += '</div>';
        }
        h += '<div class="fr-actions">'
            + '<button class="btn" data-action="done-new-content">Новый запрос</button>'
            + '<button class="btn fr-btn2" data-action="done-new-editions">Издания</button>'
            + '<button class="btn fr-btn2" data-action="done-new-viz">Автор</button></div>';
        if (rep.check_cards) {
            // общий список — чтобы пройти по карточкам, не листая строки
            h += `<details class="fr-cards"><summary>Карточки для проверки: ${rep.check_cards} — только название или только первая строка</summary><div class="poem-list">`
                + LLC.poemCardsListHtml(rows.filter(r => (r.check_cards || []).length).map(r => ({title: r.title, url: r.url || '', cards: r.check_cards})))
                + '</div></details>';
        }
        if (rows.length) {
            h += '<table class="fr-table"><thead><tr><th>№</th><th>Источник</th><th>На LiveLib</th><th>Стр.</th><th>Итог</th></tr></thead><tbody>'
                + rows.map((r, i) => rowHtml(r, i + 1)).join('') + '</tbody></table>';
        }
        return h;
    }

    function filter(root, key) {
        root.querySelectorAll('.fr-chip').forEach(b => {
            b.setAttribute('aria-pressed', b.dataset.arg === key ? 'true' : 'false');
        });
        root.querySelectorAll('.fr-table tbody tr').forEach(tr => {
            const show = key === 'all' || tr.dataset.result === key || tr.dataset.tags.split(' ').includes(key);
            tr.style.display = show ? '' : 'none';
        });
    }

    /** Добавляет отчёт в конец журнала и прокручивает к его началу. */
    function show(terminal, rep) {
        const box = document.createElement('div');
        box.className = 'fill-report';
        box.innerHTML = html(rep);
        terminal.appendChild(box);
        filter(box, 'all');
        box.scrollIntoView({block: 'start'});
    }

    LLC.bindings.register('fill-report-filter', (e, el) => filter(el.closest('.fill-report'), el.dataset.arg));
    LLC.fillReport = {html: html, show: show};
})();
