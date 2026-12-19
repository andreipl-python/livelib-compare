/*
 * Series feature: индекс издательской серии и аудит самосогласованности.
 *
 * Эпик упорядочивания серий, MVP-инкремент 1:
 * - сбор индекса серии фоновой задачей (SSE-прогресс в терминале);
 * - экран результата: панель аудита + таблица изданий;
 * - список сохранённых индексов на панели ввода, повторное открытие.
 */

let seriesCards=[];
let seriesMeta={};
let seriesAudit=null;
let seriesSourceUrl='';
let seriesId='';

function startSeriesIndex(){
    const url=document.getElementById('series-url-input').value.trim();
    const err=document.getElementById('error-msg');err.textContent='';
    if(!url||!url.includes('livelib.ru/pubseries/')){err.textContent='Введите корректную ссылку на серию LiveLib (/pubseries/...)';return}
    currentMode='series';
    disableInputs(true);
    resetTerminal();
    LLC.api.seriesIndex({url:url})
    .then(data=>{
        if(data.error){err.textContent=data.error;disableInputs(false);return}
        currentTaskId=data.task_id;showScreen('screen-terminal');startStream(data.task_id);
    }).catch(()=>{err.textContent='Ошибка подключения';disableInputs(false)});
}

function loadSeriesResults(taskId){
    LLC.api.taskResults(taskId).then(data=>{
        disableInputs(false);
        if(!data.cards){showScreen('screen-input');return}
        applySeriesData(data);
        showScreen('screen-series');
    });
}

/* Наполнение экрана серии данными — из свежего сбора или сохранённого индекса */
function applySeriesData(data){
    seriesCards=data.cards||[];
    seriesMeta=data.series||{};
    seriesAudit=data.audit||null;
    if(seriesAudit)seriesAudit.audit_lines=data.audit_lines||[];
    seriesSourceUrl=data.source_url||'';
    seriesId=data.series_id||'';
    const title=seriesMeta.title||'Серия';
    document.getElementById('series-title').textContent=title;
    const badge=document.getElementById('series-owner-badge');
    if(badge){
        if(seriesMeta.owner){
            badge.style.display='';
            badge.textContent='владелец: '+seriesMeta.owner;
        }else badge.style.display='none';
    }
    const link=document.getElementById('series-open-link');
    if(link&&seriesId)link.href='https://www.livelib.ru/pubseries/'+seriesId;
    renderSeriesAudit();
    renderSeriesTable();
    const flt=document.getElementById('series-filter');
    if(flt)flt.value='';
}

function renderSeriesAudit(){
    const panel=document.getElementById('series-audit-panel');
    if(!panel)return;
    if(!seriesAudit){panel.innerHTML='';return}
    const lines=(seriesAudit.audit_lines)||[];
    let html='<div style="padding:14px 18px;background:var(--surface2);border:1px solid var(--border);border-radius:12px">';
    html+='<div style="font-size:13px;font-weight:600;margin-bottom:8px">Аудит самосогласованности</div>';
    const src=lines.length?lines:buildAuditLinesLocal(seriesAudit);
    src.forEach(l=>{
        const cls=l.startsWith('[!]')?'color:#f59e0b':(l.startsWith('[ok]')?'color:#22c55e':'color:var(--text-dim)');
        html+=`<div style="font-size:12px;${cls};padding:1px 0">${escHtml(l)}</div>`;
    });
    html+='</div>';
    panel.innerHTML=html;
}

/* Локальная сборка строк аудита из структуры отчёта (для сохранённых индексов) */
function buildAuditLinesLocal(a){
    const out=[];
    if(a.declared_count!=null){
        if(a.counter_diff)out.push(`[!] Счётчик серии: заявлено ${a.declared_count}, фактически собрано ${a.actual_count} (расхождение ${a.counter_diff>0?'+':''}${a.counter_diff})`);
        else out.push(`[ok] Счётчик серии сходится: ${a.actual_count} книг`);
    }
    const n=a.numbering||{};
    if(n.gaps&&n.gaps.length)out.push(`[!] Пропущенные номера (${n.gaps.length}): ${n.gaps.slice(0,15).join(', ')}${n.gaps.length>15?', …':''}`);
    if(n.duplicate_numbers&&Object.keys(n.duplicate_numbers).length)Object.keys(n.duplicate_numbers).forEach(k=>out.push(`[!] Номер №${k} встречается несколько раз`));
    if(n.without_number)out.push(`[!] Карточек без номера в серии: ${n.without_number}`);
    if(!(n.gaps&&n.gaps.length)&&!(n.duplicate_numbers&&Object.keys(n.duplicate_numbers).length)&&n.with_number)out.push(`[ok] Нумерация непрерывна: 1..${n.max_number}`);
    const p=a.publishers||{};
    const dist=p.distribution||{};
    if(Object.keys(dist).length>1)out.push('[!] В серии несколько издательств — '+Object.entries(dist).map(([k,v])=>`${k}: ${v}`).join(', '));
    if(p.duplicate_editions&&Object.keys(p.duplicate_editions).length)out.push('[!] Издания-дубликаты в серии: '+Object.keys(p.duplicate_editions).join(', '));
    if(p.duplicate_isbns&&Object.keys(p.duplicate_isbns).length)out.push('[!] ISBN встречаются повторно: '+Object.keys(p.duplicate_isbns).join(', '));
    const m=a.missing||{};
    if(m.no_isbn&&m.no_isbn.length)out.push(`Без ISBN: ${m.no_isbn.length} карточек`);
    if(m.no_year&&m.no_year.length)out.push(`Без года издания: ${m.no_year.length} карточек`);
    return out;
}

function renderSeriesTable(){
    const body=document.getElementById('series-body');
    const stats=document.getElementById('series-stats');
    const filter=(document.getElementById('series-filter')||{}).value||'';
    const q=filter.trim().toLowerCase();
    let cards=seriesCards;
    if(q)cards=cards.filter(c=>
        (c.title||'').toLowerCase().includes(q)||
        (c.author||'').toLowerCase().includes(q)||
        (c.isbn||'').toLowerCase().includes(q)||
        (c.year||'').includes(q)||
        (c.publisher||'').toLowerCase().includes(q)
    );
    if(stats)stats.textContent=`Изданий: ${cards.length} из ${seriesCards.length}`;
    const problem={};
    if(seriesAudit){
        const n=seriesAudit.numbering||{};
        (n.without_number_editions||[]).forEach(e=>problem[e]='без номера');
        Object.values(n.duplicate_numbers||{}).flat().forEach(e=>problem[e]='дубликат номера');
        (seriesAudit.publishers&&seriesAudit.publishers.foreign||[]).forEach(f=>problem[f.edition_id]='не основного издательства');
    }
    let html='<table style="width:100%;border-collapse:collapse;font-size:12px;margin-top:10px">';
    html+='<thead><tr style="background:var(--surface3);position:sticky;top:0;z-index:1">';
    const heads=['№','Название','Автор','Год','ISBN','Издательство',''];
    const widths=['40px','','','60px','130px','','30px'];
    heads.forEach((h,i)=>{
        html+=`<th style="padding:7px 8px;text-align:left;border-bottom:1px solid var(--border);width:${widths[i]}">${h}</th>`;
    });
    html+='</tr></thead><tbody>';
    const bdr='border-bottom:1px solid var(--border)';
    cards.forEach(c=>{
        const warn=problem[c.edition_id];
        const rowStyle=warn?'background:rgba(245,158,11,.07)':'';
        const num=c.number!=null?('№'+c.number):'<span style="color:#f59e0b">—</span>';
        const url='https://www.livelib.ru/book/'+c.edition_id;
        html+=`<tr style="${rowStyle}" title="${warn?escHtml(warn):''}">`;
        html+=`<td style="padding:5px 8px;${bdr};color:var(--text-dim)">${num}</td>`;
        html+=`<td style="padding:5px 8px;${bdr}"><a href="${url}" style="color:var(--text);text-decoration:none">${escHtml(c.title||'')}</a></td>`;
        html+=`<td style="padding:5px 8px;${bdr};color:var(--text-dim)">${escHtml(c.author||'')}</td>`;
        html+=`<td style="padding:5px 8px;${bdr}">${escHtml(c.year||'')}</td>`;
        html+=`<td style="padding:5px 8px;${bdr};color:var(--text-dim);font-size:11px">${escHtml(c.isbn||'')}</td>`;
        html+=`<td style="padding:5px 8px;${bdr};color:var(--text-dim)">${escHtml(c.publisher||'')}</td>`;
        html+=`<td style="padding:5px 8px;${bdr}">${warn?'<span style="color:#f59e0b" title="'+escHtml(warn)+'">⚠</span>':''}</td>`;
        html+='</tr>';
    });
    html+='</tbody></table>';
    if(!cards.length)html+='<div style="padding:30px;text-align:center;color:var(--text-dim)">Ничего не найдено</div>';
    body.innerHTML=html;
}

function applySeriesFilter(){renderSeriesTable()}

/* Список сохранённых индексов на панели ввода */
function refreshSeriesIndexesList(){
    const host=document.getElementById('series-indexes-list');
    if(!host)return;
    LLC.api.seriesIndexes().then(data=>{
        const items=(data&&data.indexes)||[];
        if(!items.length){host.innerHTML='';return}
        let html='<div class="history-title">Сохранённые индексы</div>';
        items.forEach(it=>{
            const cnt=it.cards_count!=null?it.cards_count:'?';
            const decl=it.declared_count!=null?(' / заявлено '+it.declared_count):'';
            html+=`<div class="history-item" data-action="open-series-index" data-arg="${escHtml(it.series_id)}">`;
            html+=`<span class="history-item-label">${escHtml(it.title||('Серия '+it.series_id))}</span>`;
            html+=`<span class="history-item-meta">${cnt} книг${decl} · ${escHtml(it.collected_at||'')}</span>`;
            html+='</div>';
        });
        host.innerHTML=html;
    }).catch(()=>{});
}

function openSeriesIndex(seriesIdArg){
    LLC.api.seriesIndexLoad(seriesIdArg).then(data=>{
        if(data.error)return;
        applySeriesData(data);
        showScreen('screen-series');
    }).catch(()=>{});
}

/* Обновление списка при загрузке приложения */
document.addEventListener('DOMContentLoaded',()=>{refreshSeriesIndexesList()});
