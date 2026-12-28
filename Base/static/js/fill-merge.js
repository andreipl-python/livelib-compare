/*
 * Fill-merge preview: осознанное решение Архивариуса перед заполнением
 * непустого содержания.
 *
 * Поток: startFillMergePreview → POST /fill_content_preview (browser task
 * читает existing rows и строит план) → overlay с таблицей изменений →
 * пользователь корректирует решения → POST /fill_content с merge_payload
 * (state_fingerprint + decisions). Execution проверяет fingerprint — если
 * состояние сайта изменилось после preview, заполнение останавливается.
 */

var fillMergeCtx = null; // {url, items, premodResults, preview}

function startFillMergePreview(url, items, premodResults) {
    const err = document.getElementById('error-msg');
    err.textContent = '';
    disableInputs(true);
    showToastError('Сравниваю список с содержанием на сайте...');
    const body = {url: url, items: items};
    if (premodResults) body.premod_results = premodResults;
    // книга создана программой минуту назад — содержание заведомо пустое,
    // backend строит предпросмотр без браузерной сессии (экономия ~полминуты)
    if (window.__llcFreshBookUrl && window.__llcFreshBookUrl === url) body.fresh_book = true;
    LLC.api.fillContentPreview(body)
    .then(data => {
        if (data.error) { disableInputs(false); showToastError(data.error); return; }
        pollTaskResultKey(data.task_id, 'fill_preview', preview => {
            disableInputs(false);
            if (preview.error) { showToastError('Ошибка построения плана: ' + preview.error); return; }
            const ctx = {url: url, items: items, premodResults: premodResults, preview: preview};
            if ((preview.existing_count || 0) === 0) {
                // получатель пуст — план заведомо сводится к «все строки новые»,
                // предпросмотр нечего решать: заполняем сразу
                executeFillWithMerge(ctx, {delete_cids: [], skip_convert_cids: [], skip_pages_cids: []});
                return;
            }
            document.getElementById('toast').classList.remove('active');
            fillMergeCtx = ctx;
            showFillMergeOverlay();
        }, errMsg => {
            disableInputs(false);
            showToastError(errMsg);
        });
    }).catch(() => { disableInputs(false); showToastError('Ошибка построения предпросмотра'); });
}

function _fmEsc(s) { return escHtml(s || ''); }

// Что произойдёт со строкой: подпись, цвет (.fr-r-* в app.css) и пояснение.
// Порядок — порядок плашек сверху. same — строка на сайте не изменится.
var FILL_MERGE_OUTCOMES = {
    add_link:       {label: 'Добавится ссылкой',        cls: 'add',       text: r => 'Произведение: ' + r.match_text},
    add_search:     {label: 'Добавится',                cls: 'add',       text: () => 'Произведение будет найдено при заполнении, иначе запишется текстом'},
    add_new:        {label: 'Создастся произведение',   cls: 'created',   text: r => _fmNewWork(r)},
    add_text:       {label: 'Добавится текстом',        cls: 'text',      text: () => ''},
    add_separator:  {label: 'Добавится раздел',         cls: 'separator', text: () => ''},
    pages:          {label: 'Изменятся страницы',       cls: 'pages',     text: r => 'стр. ' + (r.row_pages || 'не указаны') + ' → ' + r.source_pages},
    convert:        {label: 'Текст станет ссылкой',     cls: 'linked',    text: r => r.match_text ? 'Произведение: ' + r.match_text : ''},
    convert_new:    {label: 'Текст заменится новым произведением', cls: 'replace', text: r => _fmNewWork(r)},
    similar:        {label: 'Похоже, но не точно',      cls: 'check', same: true, text: () => 'Название похоже, но это может быть не то же самое. Строка на сайте не изменится, новая не добавится'},
    other_work:     {label: 'На сайте другая ссылка',   cls: 'check', same: true, text: r => 'Название то же, но на сайте привязано другое произведение. Вы выбрали: ' + r.match_text + '. Строка на сайте не изменится'},
    type_mismatch:  {label: 'На сайте уже ссылка',      cls: 'check', same: true, text: () => 'У вас это текст, на сайте — произведение. Строка на сайте не изменится'},
    already_exists: {label: 'Уже есть на сайте',        cls: 'check', same: true, text: () => 'У вас отмечено «новое», но произведение уже привязано. Дубликат не создастся'},
    extra:          {label: 'Нет в вашем списке',       cls: 'extra',     text: () => ''},
    keep:           {label: 'Без изменений',            cls: 'kept', same: true, text: r => r.title_differs ? 'Название на сайте записано иначе, произведение то же' : ''}
};
// решение по строке: подпись галочки и стоит ли она сразу
var FILL_MERGE_DECISIONS = {
    pages:       {kind: 'pages',   label: 'обновить страницы',    checked: true},
    convert:     {kind: 'convert', label: 'заменить на ссылку',   checked: true},
    convert_new: {kind: 'convert', label: 'создать и заменить',   checked: true},
    extra:       {kind: 'extra',   label: 'удалить с сайта',      checked: false}
};

function _fmNewWork(r) {
    const name = (list, id) => (list.find(x => x[0] && x[0] === String(id || '')) || [])[1] || '';
    return [
        r.source_author ? 'автор ' + r.source_author : 'автор книги',
        name(WORK_FORMS, r.work_form) || 'форма не указана',
        'язык произведения: ' + (name(WORK_LANGS, r.work_lang) || 'не указан'),
        r.orig_lang && 'язык оригинала: ' + r.orig_lang
    ].filter(Boolean).join(' · ');
}

function _fmChanges(r) {
    return !(FILL_MERGE_OUTCOMES[r.outcome] || {}).same || !!r.add_form || !!r.author_check || _fmRenames(r) > 0
        || ['update', 'unknown'].includes(_fmTranslator(r).status);
}

function _fmTranslator(r) {
    return r.translator_check || {};
}

// строка требует взгляда: сомнительное сопоставление или другой переводчик на сайте
function _fmNeedsCheck(r) {
    return (FILL_MERGE_OUTCOMES[r.outcome] || {}).cls === 'check' || ['conflict', 'multi'].includes(_fmTranslator(r).status)
        || !!(r.check_cards || []).length;
}

function _fmTranslatorHtml(r) {
    const t = _fmTranslator(r);
    if (!t.status) return '';
    if (t.status === 'conflict' || t.status === 'multi') {
        const text = t.status === 'multi' ? 'на сайте несколько переводчиков: ' : 'на сайте другой переводчик: ';
        return ' <span class="fr-badge fr-r-check" title="Переводчик в карточке не изменится. Проверьте, то ли произведение выбрано: у вас указан ' + _fmEsc(t.want) + '">' + text + _fmEsc(t.site) + '</span>';
    }
    return ' <span class="fr-badge fr-r-translator_changed" title="Переводчик сверится с карточкой произведения на LiveLib. Изменится только написание имени того же человека">переводчик: '
        + (t.site ? _fmEsc(t.site) + ' → ' : '') + _fmEsc(t.want) + '</span>';
}

// сколько карточек строки получат полное название, считая отдельные
function _fmRenames(r) {
    return (r.rename ? 1 : 0) + (r.check_cards || []).filter(c => c.to).length;
}

// дополнение названия стихотворения и другие его карточки на LiveLib
function _fmPoemHtml(r) {
    return (r.rename ? '<div class="fr-sub"><span class="fr-badge fr-r-title_changed" title="Название изменится в карточке произведения на LiveLib — во всех книгах, где оно есть">название</span> ' + _fmEsc(r.rename.from) + ' → ' + _fmEsc(r.rename.to) + '</div>' : '')
        + (r.check_cards || []).map(c => '<div class="fr-sub"><span class="fr-badge fr-r-check">проверить карточку</span> ' + _fmEsc(LLC.poemCardKinds[c.kind]) + ': <a href="https://www.livelib.ru/work/' + encodeURIComponent(c.value) + '" target="_blank">' + _fmEsc(c.title) + ' ↗</a>' + (c.to ? ' → ' + _fmEsc(c.to) : '') + '</div>').join('');
}

function _fmRowHtml(r) {
    const o = FILL_MERGE_OUTCOMES[r.outcome] || FILL_MERGE_OUTCOMES.keep;
    const pages = p => p ? '<div class="fr-sub">стр. ' + _fmEsc(p) + '</div>' : '';
    const siteTitle = /^\d+$/.test(r.row_work_id || '')
        ? '<a href="https://www.livelib.ru/work/' + r.row_work_id + '" target="_blank" title="Открыть произведение на LiveLib">' + _fmEsc(r.row_title) + '</a>'
        : _fmEsc(r.row_title);
    const site = r.row_title
        ? siteTitle + '<div class="fr-sub">' + (r.row_is_work ? 'произведение' : 'текст') + (r.row_pages ? ' · стр. ' + _fmEsc(r.row_pages) : '') + '</div>'
        : '<span class="fr-sub">нет</span>';
    const note = o.text(r);
    const d = FILL_MERGE_DECISIONS[r.outcome];
    const tags = r.outcome + (_fmChanges(r) ? ' changes' : '') + (_fmNeedsCheck(r) ? ' check' : '') + (r.add_form ? ' form' : '') + (r.author_check ? ' author' : '') + (_fmTranslator(r).status ? ' translator' : '') + (_fmRenames(r) ? ' title' : '') + ((r.check_cards || []).length ? ' cards' : '');
    return '<tr data-tags="' + tags + '"><td class="fr-num">' + (r.src_index !== null ? r.src_index + 1 : '') + '</td>'
        + '<td>' + (r.kind === 'extra' ? '<span class="fr-sub">нет</span>' : _fmEsc(r.source_title) + pages(r.source_pages)) + '</td>'
        + '<td>' + site + '</td>'
        + '<td><span class="fr-badge fr-r-' + o.cls + '">' + (r.add_form && r.outcome === 'keep' ? 'Строка без изменений' : o.label) + '</span>'
        + (r.add_form ? ' <span class="fr-badge fr-r-form_added" title="Форма будет записана в карточку произведения на LiveLib">+ форма: ' + _fmEsc(r.add_form) + '</span>' : '')
        + (r.author_check ? ' <span class="fr-badge fr-r-form_added" title="Написание автора сверится с карточкой произведения на LiveLib; при расхождении лишние строки авторов будут удалены, а заданная запись останется одна «для всей связки»">автор: ' + _fmEsc(r.author_check) + '</span>' : '')
        + _fmTranslatorHtml(r)
        + _fmPoemHtml(r)
        + (note ? '<div class="fr-sub">' + _fmEsc(note) + '</div>' : '')
        + (d ? '<label class="fm-check"><input type="checkbox" class="fm-dec" data-outcome="' + r.outcome + '" data-kind="' + d.kind + '" data-cid="' + _fmEsc(r.content_id) + '"' + (d.checked ? ' checked' : '') + '> ' + d.label + '</label>' : '')
        + '</td></tr>';
}

function showFillMergeOverlay() {
    const preview = fillMergeCtx.preview;
    const old = document.getElementById('fill-merge-overlay');
    if (old) old.remove();
    const overlay = document.createElement('div');
    overlay.id = 'fill-merge-overlay';
    overlay.className = 'u-overlay-flex';
    const card = document.createElement('div');
    card.className = 'u-dialog fm-card';

    const rows = preview.badge_rows || [];
    const count = f => rows.filter(f).length;
    const existing = preview.existing_count || 0;
    const changes = count(_fmChanges), checks = count(_fmNeedsCheck);
    const forms = count(r => r.add_form), authors = count(r => r.author_check), translators = count(r => _fmTranslator(r).status), extra = count(r => r.outcome === 'extra'), replaced = count(r => r.outcome === 'convert_new');
    const added = count(r => r.outcome.startsWith('add_'));
    const toggles = k => '<button class="link-btn" data-fm-all="' + k + '" data-on="1">отметить все</button><button class="link-btn" data-fm-all="' + k + '" data-on="">снять все</button>';

    let html = '<div class="fm-title">Что изменится в книге</div>'
        + '<div class="fm-sub">В книге на сайте уже есть содержание, пунктов: ' + existing + '. В вашем списке: ' + (rows.length - extra) + '. Ничего не меняется, пока вы не нажмёте кнопку внизу.</div>';
    if (!changes) html += '<div class="fm-box">Строки на сайте совпадают с вашим списком — добавлять и удалять нечего. Программа проверит порядок строк и пересохранит язык в карточках произведений, а где вы правили написание автора или переводчика — сверит его с карточкой и поправит.</div>';
    // инцидент 23.12.2026: 9 замен прошли незамеченными в таблице на 65 строк
    if (replaced) html += '<div class="fm-box warn">Текстовых строк, которые заменятся новыми произведениями: <b>' + replaced + '</b>. На LiveLib появятся новые карточки. Если это комментарии, указатели или примечания, снимите галочки — строки останутся текстом.' + toggles('convert_new') + '</div>';
    if (extra) html += '<div class="fm-box">Есть на сайте, но нет в вашем списке: <b>' + extra + '</b>. Они останутся, если не отметить их для удаления.' + toggles('extra') + '</div>';

    const chip = (key, cls, label, n) => n ? '<button class="fr-chip fr-r-' + cls + '" data-fm-filter="' + key + '">' + label + ': ' + n + '</button>' : '';
    html += '<div class="fr-chips">' + chip('changes', 'all', 'Изменения', changes) + chip('all', 'all', 'Все строки', rows.length);
    if (checks) html += chip('check', 'check', 'Обратите внимание', checks);
    Object.keys(FILL_MERGE_OUTCOMES).forEach(k => {
        const o = FILL_MERGE_OUTCOMES[k];
        if (o.cls !== 'check') html += chip(k, o.cls, o.label, count(r => r.outcome === k));
    });
    html += chip('form', 'form_added', 'Добавится форма', forms) + chip('author', 'form_added', 'Сверка автора', authors) + chip('translator', 'translator_changed', 'Сверка переводчика', translators)
        + chip('title', 'title_changed', 'Дополнится название', count(_fmRenames)) + chip('cards', 'check', 'Проверить карточки', count(r => (r.check_cards || []).length)) + '</div>';

    html += '<div class="fm-scroll"><table class="fr-table"><thead><tr><th>№</th><th>В вашем списке</th><th>Сейчас на сайте</th><th>Что произойдёт</th></tr></thead><tbody>'
        + rows.map(_fmRowHtml).join('') + '</tbody></table></div>'
        + '<div class="fm-foot"><span class="fm-total"></span>'
        + '<button class="btn fm-cancel" id="fill-merge-cancel" style="background:var(--surface3);color:var(--text)">Отмена</button>'
        + '<button class="btn" id="fill-merge-confirm">' + (changes ? 'Заполнить книгу' : 'Выполнить') + '</button></div>';

    card.innerHTML = html;
    overlay.appendChild(card);
    document.body.appendChild(overlay);

    const setFilter = key => {
        card.querySelectorAll('[data-fm-filter]').forEach(b => b.setAttribute('aria-pressed', b.dataset.fmFilter === key ? 'true' : 'false'));
        card.querySelectorAll('tbody tr').forEach(tr => { tr.style.display = key === 'all' || tr.dataset.tags.split(' ').includes(key) ? '' : 'none'; });
    };
    const updateTotal = () => {
        const removed = card.querySelectorAll('input.fm-dec[data-kind="extra"]:checked').length;
        card.querySelector('.fm-total').textContent = 'После заполнения на сайте будет пунктов: ' + (existing + added - removed);
    };
    // открываем на том, что требует взгляда: изменения вместе с замечаниями
    card.querySelectorAll('tbody tr').forEach(tr => { if (/\bcheck\b/.test(tr.dataset.tags)) tr.dataset.tags += ' changes'; });
    const first = card.querySelector('[data-fm-filter="changes"]');
    if (first) first.textContent = 'Изменения и замечания: ' + card.querySelectorAll('tbody tr[data-tags~="changes"]').length;
    setFilter(first ? 'changes' : checks ? 'check' : 'all');
    updateTotal();

    card.onclick = e => {
        const f = e.target.closest('[data-fm-filter]'), all = e.target.closest('[data-fm-all]');
        if (f) setFilter(f.dataset.fmFilter);
        if (all) {
            card.querySelectorAll('input.fm-dec[data-outcome="' + all.dataset.fmAll + '"]').forEach(cb => { cb.checked = !!all.dataset.on; });
            updateTotal();
        }
    };
    card.onchange = updateTotal;
    document.getElementById('fill-merge-cancel').onclick = () => {
        overlay.remove();
        fillMergeCtx = null;
    };
    document.getElementById('fill-merge-confirm').onclick = () => {
        const decisions = {delete_cids: [], skip_convert_cids: [], skip_pages_cids: []};
        overlay.querySelectorAll('input.fm-dec').forEach(cb => {
            const cid = cb.dataset.cid, kind = cb.dataset.kind;
            if (kind === 'extra' && cb.checked) decisions.delete_cids.push(cid);
            if (kind === 'convert' && !cb.checked) decisions.skip_convert_cids.push(cid);
            if (kind === 'pages' && !cb.checked) decisions.skip_pages_cids.push(cid);
        });
        const ctx = fillMergeCtx;
        overlay.remove();
        fillMergeCtx = null;
        executeFillWithMerge(ctx, decisions);
    };
}

function executeFillWithMerge(ctx, decisions) {
    const err = document.getElementById('error-msg');
    err.textContent = '';
    currentMode = 'content';
    disableInputs(true);
    resetTerminal();
    const body = {
        url: ctx.url,
        items: ctx.items,
        merge_payload: {
            state_fingerprint: ctx.preview.state_fingerprint,
            decisions: decisions
        }
    };
    if (ctx.premodResults) body.premod_results = ctx.premodResults;
    LLC.api.fillContent(body)
    .then(data => {
        if (data.error) { err.textContent = data.error; disableInputs(false); return; }
        currentTaskId = data.task_id;
        showScreen('screen-terminal');
        startStream(data.task_id);
    }).catch(() => { err.textContent = 'Ошибка подключения'; disableInputs(false); });
}
