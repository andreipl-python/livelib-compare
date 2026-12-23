/*
 * Fill-merge preview: осознанное решение Архивариуса перед заполнением
 * непустого содержания.
 *
 * Поток: startFillMergePreview → POST /fill_content_preview (browser task
 * читает existing rows и строит план) → overlay с таблицей бейджей →
 * пользователь корректирует решения → POST /fill_content с merge_payload
 * (state_fingerprint + decisions). Execution проверяет fingerprint — если
 * состояние сайта изменилось после preview, заполнение останавливается.
 */

var fillMergeCtx = null; // {url, items, premodResults, preview}

var FILL_MERGE_BADGES = {
    keep:          {label: 'без изменений',        color: 'var(--text-dim)',  bg: 'rgba(128,128,128,.12)'},
    add:           {label: 'новая строка',          color: '#22c55e',          bg: 'rgba(34,197,94,.12)'},
    pages:         {label: 'страницы изменятся',    color: '#3b82f6',          bg: 'rgba(59,130,246,.12)'},
    convert:       {label: 'текст → произведение',  color: '#a855f7',          bg: 'rgba(168,85,247,.12)'},
    convert_new:   {label: 'СОЗДАНИЕ + удаление строки', color: '#dc2626',       bg: 'rgba(220,38,38,.14)'},
    type_mismatch: {label: 'несовпадение типа',     color: '#eab308',          bg: 'rgba(234,179,8,.12)'},
    uncertain:     {label: 'неуверенное совпадение', color: '#eab308',          bg: 'rgba(234,179,8,.12)'},
    extra:         {label: 'лишняя строка',         color: '#ef4444',          bg: 'rgba(239,68,68,.12)'}
};

function startFillMergePreview(url, items, premodResults) {
    const err = document.getElementById('error-msg');
    err.textContent = '';
    disableInputs(true);
    showToastError('Строю предпросмотр слияния — читаю содержание на сайте...');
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
            fillMergeCtx = ctx;
            showFillMergeOverlay();
        }, errMsg => {
            disableInputs(false);
            showToastError(errMsg);
        });
    }).catch(() => { disableInputs(false); showToastError('Ошибка построения предпросмотра'); });
}

function _fmEsc(s) { return escHtml(s || ''); }

function _fmBadgeHtml(badge) {
    const st = FILL_MERGE_BADGES[badge] || FILL_MERGE_BADGES.keep;
    return '<span style="display:inline-block;padding:2px 9px;border-radius:6px;font-size:11px;font-weight:600;white-space:nowrap;' +
        'background:' + st.bg + ';color:' + st.color + '">' + st.label + '</span>';
}

function showFillMergeOverlay() {
    const preview = fillMergeCtx.preview;
    const old = document.getElementById('fill-merge-overlay');
    if (old) old.remove();
    const overlay = document.createElement('div');
    overlay.id = 'fill-merge-overlay';
    overlay.className = 'u-overlay-flex';
    const card = document.createElement('div');
    card.className = 'u-dialog';
    card.style.maxWidth = '1100px';
    card.style.width = '95vw';

    const rows = preview.badge_rows || [];
    const counts = {keep: 0, add: 0, pages: 0, convert: 0, convert_new: 0, extra: 0, uncertain: 0, type_mismatch: 0};
    rows.forEach(r => { counts[r.badge] = (counts[r.badge] || 0) + 1; });

    let html = '<div style="font-size:16px;font-weight:600;margin-bottom:4px">Предпросмотр слияния содержания</div>';
    html += '<div style="font-size:12px;color:var(--text-dim);margin-bottom:10px">На сайте уже есть содержание (' +
        (preview.existing_count || 0) + ' пунктов). Проверьте план — после подтверждения он будет выполнен как есть.</div>';

    // инцидент 23.12.2026: 9 конвертаций прошли незамеченными в таблице
    // на 65 строк — деструктивный состав плана обязан быть непроглядным
    if (counts.convert_new) {
        html += '<div style="padding:10px 14px;border-radius:8px;background:rgba(220,38,38,.14);border:1px solid rgba(220,38,38,.45);color:#dc2626;font-size:13px;font-weight:600;margin-bottom:10px">' +
            '⚠ В плане ' + counts.convert_new + ' шт. СОЗДАНИЯ произведений в каталоге с УДАЛЕНИЕМ совпавших строк. ' +
            'Каждая такая строка создаёт новое произведение даже если сходное уже есть — проверьте их по таблице ниже перед подтверждением.</div>';
    }

    if (preview.warnings && preview.warnings.length) {
        html += '<div style="padding:8px 12px;border-radius:8px;background:rgba(239,68,68,.1);color:#ef4444;font-size:12px;margin-bottom:10px">';
        preview.warnings.forEach(w => { html += '<div>⚠ ' + _fmEsc(w) + '</div>'; });
        html += '</div>';
    }

    // сводка-счётчики
    html += '<div style="display:flex;gap:8px;font-size:12px;margin-bottom:10px;flex-wrap:wrap">';
    ['keep', 'add', 'pages', 'convert', 'convert_new', 'type_mismatch', 'uncertain', 'extra'].forEach(k => {
        if (counts[k]) html += _fmBadgeHtml(k) + '<span style="align-self:center;margin-left:-4px;margin-right:4px">' + counts[k] + '</span>';
    });
    html += '</div>';

    // глобальный переключатель лишних строк
    if (counts.extra) {
        html += '<div style="display:flex;align-items:center;gap:10px;padding:8px 12px;border:1px solid var(--border);border-radius:8px;margin-bottom:10px;font-size:13px">';
        html += '<span style="font-weight:600">Лишние строки получателя:</span>';
        html += '<label style="cursor:pointer"><input type="radio" name="fm-extras-mode" value="keep" checked> сохранить все</label>';
        html += '<label style="cursor:pointer"><input type="radio" name="fm-extras-mode" value="delete"> удалить все</label>';
        html += '<span style="color:var(--text-dim);font-size:11px">можно переопределить точечно в таблице</span>';
        html += '</div>';
    }

    // таблица бейджей
    html += '<div style="flex:1;overflow-y:auto;border:1px solid var(--border);border-radius:8px;margin-bottom:12px">';
    html += '<table style="width:100%;border-collapse:collapse;font-size:12px">';
    html += '<thead><tr style="position:sticky;top:0;background:var(--surface2);text-align:left">' +
        '<th style="padding:6px 8px">#</th>' +
        '<th style="padding:6px 8px">Решение</th>' +
        '<th style="padding:6px 8px">В вашем списке</th>' +
        '<th style="padding:6px 8px">На сайте сейчас</th>' +
        '<th style="padding:6px 8px">Действие</th></tr></thead><tbody>';

    rows.forEach((r, i) => {
        let actionCell = '';
        if (r.decision_key === 'pages') {
            actionCell = '<label style="cursor:pointer;white-space:nowrap"><input type="checkbox" class="fm-dec" data-kind="pages" data-cid="' + r.content_id + '" checked> обновить страницы</label>';
        } else if (r.decision_key === 'convert') {
            const convLabel = r.badge === 'convert_new' ? 'создать и заменить' : 'конвертировать';
            actionCell = '<label style="cursor:pointer;white-space:nowrap"><input type="checkbox" class="fm-dec" data-kind="convert" data-cid="' + r.content_id + '" checked> ' + convLabel + '</label>';
        } else if (r.decision_key === 'extra') {
            actionCell = '<label style="cursor:pointer;white-space:nowrap"><input type="checkbox" class="fm-dec fm-extra" data-kind="extra" data-cid="' + r.content_id + '"> удалить</label>';
        } else if (r.badge === 'type_mismatch') {
            actionCell = '<span style="color:var(--text-dim);font-size:11px">ручное решение</span>';
        } else {
            actionCell = '<span style="color:var(--text-dim)">—</span>';
        }

        let srcCell = r.kind === 'extra'
            ? '<span style="color:var(--text-dim)">—</span>'
            : (_fmEsc(r.source_title) + (r.source_pages ? '<div style="color:var(--text-dim);font-size:11px">стр. ' + _fmEsc(r.source_pages) + '</div>' : ''));
        if (r.badge === 'convert_new' && r.kind !== 'extra') {
            // поля будущего произведения — без них подтверждение вслепую
            const formLabel = (typeof WORK_FORMS !== 'undefined'
                ? (WORK_FORMS.find(f => f[0] === String(r.work_form || '')) || [])[1] : '') || '';
            const langLabel = (typeof WORK_LANGS !== 'undefined'
                ? (WORK_LANGS.find(l => l[0] === String(r.work_lang || '')) || [])[1] : '') || '';
            const bits = [];
            if (r.source_author) bits.push('автор: ' + r.source_author);
            if (formLabel && formLabel !== '— форма —') bits.push('форма: ' + formLabel);
            if (langLabel) bits.push('язык: ' + langLabel);
            if (bits.length) {
                srcCell += '<div style="color:var(--text-dim);font-size:11px">' + _fmEsc(bits.join(' · ')) + '</div>';
            }
        }
        const curTypeTag = r.row_is_work
            ? '<span style="color:#3b82f6;font-size:10px">произведение</span> '
            : '<span style="color:var(--text-dim);font-size:10px">текст</span> ';
        // конвертация: показываем переход типа — после выполнения строка
        // станет произведением, а не останется тем, что сейчас
        const rowTypeTag = !r.row_title ? ''
            : (r.badge === 'convert' || r.badge === 'convert_new')
                ? (curTypeTag + '<span style="color:var(--text-dim);font-size:10px">→ </span><span style="color:#3b82f6;font-size:10px">произведение</span> ')
                : curTypeTag;
        const rowCell = r.row_title
            ? (rowTypeTag + _fmEsc(r.row_title) + (r.row_pages ? '<div style="color:var(--text-dim);font-size:11px">стр. ' + _fmEsc(r.row_pages) + '</div>' : ''))
            : '<span style="color:var(--text-dim)">—</span>';

        const rowStyle = r.uncertain ? ' style="background:rgba(234,179,8,.05)"' : '';
        html += '<tr' + rowStyle + '>' +
            '<td style="padding:5px 8px;border-top:1px solid var(--border);color:var(--text-dim)">' + (r.src_index !== null ? r.src_index + 1 : '') + '</td>' +
            '<td style="padding:5px 8px;border-top:1px solid var(--border)">' + _fmBadgeHtml(r.badge) + '</td>' +
            '<td style="padding:5px 8px;border-top:1px solid var(--border)">' + srcCell + '</td>' +
            '<td style="padding:5px 8px;border-top:1px solid var(--border)">' + rowCell + '</td>' +
            '<td style="padding:5px 8px;border-top:1px solid var(--border)">' + actionCell + '</td></tr>';
        if (r.reason && (r.uncertain || r.badge === 'type_mismatch' || r.badge === 'convert_new')) {
            html += '<tr><td></td><td colspan="4" style="padding:0 8px 5px;color:var(--text-dim);font-size:11px">' + _fmEsc(r.reason) + '</td></tr>';
        }
    });
    html += '</tbody></table></div>';

    html += '<div style="display:flex;gap:10px;justify-content:flex-end">';
    html += '<button id="fill-merge-cancel" style="padding:8px 18px;border-radius:8px;border:1px solid var(--border);background:var(--surface2);color:var(--text);cursor:pointer">Отмена</button>';
    html += '<button id="fill-merge-confirm" style="padding:8px 18px;border-radius:8px;border:none;background:var(--accent,#3b82f6);color:#fff;cursor:pointer;font-weight:600">Подтвердить и заполнить</button>';
    html += '</div>';

    card.innerHTML = html;
    overlay.appendChild(card);
    document.body.appendChild(overlay);

    // глобальный переключатель лишних → массовая установка чекбоксов
    overlay.querySelectorAll('input[name="fm-extras-mode"]').forEach(radio => {
        radio.onchange = () => {
            const del = radio.value === 'delete';
            overlay.querySelectorAll('input.fm-extra').forEach(cb => { cb.checked = del; });
        };
    });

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
