/*
 * Series feature: индекс издательской серии и аудит самосогласованности.
 *
 * Эпик упорядочивания серий, MVP-инкремент 1:
 * - сбор индекса серии фоновой задачей (SSE-прогресс в терминале);
 * - экран результата: находки аудита + таблица изданий;
 * - список сохранённых индексов на панели ввода, повторное открытие.
 *
 * Принцип экрана: каждая находка аудита отвечает на три вопроса —
 * что не так, почему это важно, куда смотреть. Списки книг не раздувают
 * панель: кнопка «Показать» фильтрует таблицу до проблемных строк.
 */

let seriesCards=[];
let seriesMeta={};
let seriesAudit=null;
let seriesSourceUrl='';
let seriesId='';
let seriesHistory=null;
/* Активный фильтр находки: {kind, label, ids:Set} или null */
let seriesFindingFilter=null;
/* Сортировка таблицы: ключ и направление; по умолчанию — порядковый номер */
let seriesSort={key:'number',dir:1};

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
    seriesHistory=data.history||null;
    seriesFindingFilter=null;
    seriesSort={key:'number',dir:1};
    document.getElementById('series-title').textContent=seriesMeta.title||'Серия';
    const badge=document.getElementById('series-owner-badge');
    if(badge){
        if(seriesMeta.owner){
            badge.style.display='';
            badge.textContent='курирует '+seriesMeta.owner;
        }else badge.style.display='none';
    }
    const link=document.getElementById('series-open-link');
    if(link&&seriesId)link.href='https://www.livelib.ru/pubseries/'+seriesId;
    renderSeriesAudit();
    renderSeriesTable();
    const flt=document.getElementById('series-filter');
    if(flt)flt.value='';
}

/* ── Находки аудита ──
   Каждая находка: severity (ok/warn/info), title — что обнаружено,
   hint — почему это важно и что с этим делать, опционально action —
   кнопка фильтрации таблицы до проблемных строк или внешняя ссылка. */
function buildSeriesFindings(){
    const a=seriesAudit;
    if(!a)return[];
    const out=[];
    const num=a.numbering||{};
    const pub=a.publishers||{};
    const miss=a.missing||{};

    // Счётчик серии
    if(a.declared_count!=null){
        if(a.counter_diff){
            const cf={
                severity:'warn',
                title:`В оглавлении заявлено ${a.declared_count} книг, в списке — ${a.actual_count}`,
                hint:`${Math.abs(a.counter_diff)} книг числятся в серии, но отсутствуют на всех её страницах — в таблице их показать нельзя, потому что их нет в списке. Обычно это удалённые или слитые с дубликатами издания.`,
                link:{href:`https://www.livelib.ru/selection/${seriesId}/history`,label:'История серии ↗'}
            };
            // форензика истории: что стало с книгами вне списка
            if(seriesHistory&&seriesHistory.fetched){
                const absent=seriesHistory.absent_events||[];
                if(absent.length){
                    cf.details='<b>События истории о книгах вне списка ('+absent.length+')</b> — самое свежее на каждую книгу:<br>'
                        +absent.map(ev=>{
                            const d=ev.date_text?(', '+escHtml(ev.date_text)):'';
                            const auth=ev.author?escHtml(ev.author)+' — ':'';
                            const num=ev.number!=null?(' №'+ev.number):'';
                            return `• ${auth}«${escHtml(ev.title||('издание '+ev.edition_id))}» — ${escHtml(ev.operation)}${num}${d}`;
                        }).join('<br>');
                    cf.hint+=' В истории серии найдены события об этих книгах — разверните, чтобы увидеть, что с ними стало.';
                }else{
                    cf.hint+=' История серии разобрана ('+seriesHistory.total_events+' событий), но событий о книгах вне списка не найдено — вероятно, фантомы старше видимой истории.';
                }
            }else if(seriesHistory&&seriesHistory.note){
                cf.hint+=' История не разобрана: '+seriesHistory.note+'.';
            }
            out.push(cf);
        }else{
            out.push({severity:'ok',title:`Счётчик серии сходится: ${a.actual_count} книг в оглавлении и в списке`});
        }
    }

    // Нумерация
    const dupNums=num.duplicate_numbers||{};
    const dupNumCount=Object.keys(dupNums).length;
    if(num.gaps&&num.gaps.length){
        out.push({
            severity:'warn',
            title:`В нумерации пропуски (${num.gaps.length}): ${num.gaps.slice(0,20).join(', ')}${num.gaps.length>20?', …':''}`,
            hint:'Номера пропущены — либо книги с этими номерами не добавлены в серию, либо нумерация сбита при исключении изданий. В таблице этих книг нет: проверять по эталонному составу серии.'
        });
    }
    if(dupNumCount){
        const ids=new Set();
        Object.values(dupNums).flat().forEach(e=>ids.add(e));
        out.push({
            severity:'warn',
            title:`Номера-дубликаты (${dupNumCount}): ${Object.keys(dupNums).map(n=>'№'+n).join(', ')}`,
            hint:'Один и тот же порядковый номер записан у нескольких изданий — нумерацию нужно поправить вручную на LiveLib.',
            action:{kind:'dup-numbers',label:'номера-дубликаты',ids:ids}
        });
    }
    if(num.without_number){
        out.push({
            severity:'warn',
            title:`Без порядкового номера: ${num.without_number} ${_plural(num.without_number,'книга','книги','книг')}`,
            hint:'Книги включены в серию, но номер им не присвоен — в оглавлении они висят в конце без позиции.',
            action:{kind:'unnumbered',label:'без номера',ids:new Set(num.without_number_editions||[])}
        });
    }
    if(!(num.gaps&&num.gaps.length)&&!dupNumCount&&!(num.without_number)&&num.with_number){
        out.push({severity:'ok',title:`Нумерация непрерывна: все ${num.with_number} книг пронумерованы подряд 1…${num.max_number}`});
    }

    // Дубликаты изданий и ISBN
    const dupEds=(pub.duplicate_editions)||{};
    if(Object.keys(dupEds).length){
        out.push({
            severity:'warn',
            title:`Одно и то же издание включено в серию несколько раз: ${Object.keys(dupEds).length}`,
            hint:'Точный дубликат привязки — лишние включения нужно снять на LiveLib.',
            action:{kind:'dup-editions',label:'дубли изданий',ids:new Set(Object.keys(dupEds))}
        });
    }
    const dupIsbns=(pub.duplicate_isbns)||{};
    if(Object.keys(dupIsbns).length){
        const isbnSet=new Set(Object.keys(dupIsbns));
        const ids=new Set(seriesCards.filter(c=>isbnSet.has(c.isbn)).map(c=>c.edition_id));
        out.push({
            severity:'warn',
            title:`Один ISBN у нескольких изданий: ${Object.keys(dupIsbns).join(', ')}`,
            hint:'У двух разных карточек один и тот же ISBN — скорее всего на LiveLib заведён дубликат издания, одна из карточек лишняя (или ISBN ошибочен).',
            action:{kind:'dup-isbn',label:'дубликаты ISBN',ids:ids}
        });
    }

    // Варианты написания одного издательства — actionable грязь данных
    for(const v of (pub.variants||[])){
        const spellList=Object.entries(v.spellings||{}).map(([raw,cnt])=>`«${raw}» (${cnt})`).join(', ');
        out.push({
            severity:'warn',
            title:`Издательство «${v.canonical}» записано ${Object.keys(v.spellings||{}).length} способами`,
            hint:`Варианты: ${spellList}. Это одно издательство, набранное по-разному (опечатки, латинские буквы вместо кириллицы, лишняя пунктуация) — правится в карточках изданий на LiveLib.`,
            action:{kind:'pub-variant-'+v.canonical,label:'варианты написания «'+v.canonical+'»',ids:new Set(v.noncanonical_editions||[])}
        });
    }

    // Издательства — факт, а не аларм: кросс-издательскость не обязательно ошибка
    const dist=pub.distribution||{};
    const distKeys=Object.keys(dist);
    if(distKeys.length>1){
        const majority=pub.majority;
        const majorityCount=dist[majority]||0;
        const rest=a.actual_count-majorityCount;
        const top=distKeys.slice(0,4).map(k=>`${k} (${dist[k]})`).join(', ');
        const foreignIds=new Set((pub.foreign||[]).map(f=>f.edition_id));
        out.push({
            severity:'info',
            title:`Серия кросс-издательская: ${_plural(distKeys.length,'издательство','издательства','издательств')} (${distKeys.length})`,
            hint:`Чаще всего: ${top}${distKeys.length>4?', …':''}. Книги не основного издательства — не обязательно ошибка, но для издательской серии стоит проверить: иногда в серию привязывают одноимённые издания других издательств по ошибке.`,
            action:{kind:'foreign',label:'не основного издательства',ids:foreignIds,count:rest}
        });
    }else if(distKeys.length===1){
        out.push({severity:'ok',title:`Все книги одного издательства: ${distKeys[0]}`});
    }

    // Неполные карточки
    if(miss.no_isbn&&miss.no_isbn.length){
        out.push({
            severity:'info',
            title:`Без ISBN: ${miss.no_isbn.length} ${_plural(miss.no_isbn.length,'карточка','карточки','карточек')}`,
            hint:'ISBN не заполнен в карточке издания на LiveLib — без него сопоставление с эталонным составом серии менее надёжно.',
            action:{kind:'no-isbn',label:'без ISBN',ids:new Set(miss.no_isbn)}
        });
    }
    if(miss.no_year&&miss.no_year.length){
        out.push({
            severity:'info',
            title:`Без года издания: ${miss.no_year.length} ${_plural(miss.no_year.length,'карточка','карточки','карточек')}`,
            hint:'Год не заполнен в карточке издания на LiveLib.',
            action:{kind:'no-year',label:'без года',ids:new Set(miss.no_year)}
        });
    }
    return out;
}

function _plural(n,one,few,many){
    const n10=n%10,n100=n%100;
    if(n10===1&&n100!==11)return one;
    if(n10>=2&&n10<=4&&(n100<12||n100>14))return few;
    return many;
}

function renderSeriesAudit(){
    const panel=document.getElementById('series-audit-panel');
    if(!panel)return;
    const findings=buildSeriesFindings();
    if(!findings.length){panel.innerHTML='';return}
    const icons={ok:'✓',warn:'!',info:'i'};
    let html='';
    findings.forEach((f,i)=>{
        html+=`<div class="series-finding series-finding-${f.severity}">`;
        html+=`<span class="series-finding-icon">${icons[f.severity]}</span>`;
        html+='<div class="series-finding-body">';
        html+=`<div class="series-finding-title">${escHtml(f.title)}</div>`;
        if(f.hint)html+=`<div class="series-finding-hint">${escHtml(f.hint)}</div>`;
        if(f.details)html+=`<details class="series-finding-details"><summary>Показать разбор</summary><div class="series-finding-hint" style="margin-top:6px">${f.details}</div></details>`;
        html+='</div>';
        html+='<div class="series-finding-action">';
        if(f.action){
            const n=f.action.count!=null?f.action.count:f.action.ids.size;
            const active=seriesFindingFilter&&seriesFindingFilter.kind===f.action.kind;
            html+=`<button class="series-show-btn${active?' active':''}" data-action="series-toggle-finding" data-arg="${f.action.kind}" data-arg2="${i}">Показать ${n}</button>`;
        }
        if(f.link)html+=`<a class="series-show-btn" style="text-decoration:none;display:inline-block" href="${f.link.href}">${escHtml(f.link.label)}</a>`;
        html+='</div></div>';
    });
    panel.innerHTML=html;
}

/* Клик по «Показать N»: фильтруем таблицу до строк находки, повторный клик — сброс */
function toggleSeriesFinding(kind,findIndex){
    const findings=buildSeriesFindings();
    const f=findings[findIndex];
    if(!f||!f.action||f.action.kind!==kind)return;
    if(seriesFindingFilter&&seriesFindingFilter.kind===kind){
        seriesFindingFilter=null;
    }else{
        seriesFindingFilter={kind:kind,label:f.action.label,ids:f.action.ids};
    }
    renderSeriesAudit();
    renderSeriesTable();
}

/* ── Таблица изданий ── */

function seriesSortValue(c,key){
    if(key==='number')return c.number!=null?c.number:null;
    if(key==='year'){const m=(c.year||'').match(/\d{4}/);return m?parseInt(m[0],10):null}
    if(key==='title')return (c.title||'').toLowerCase();
    if(key==='author')return (c.author||'').toLowerCase();
    if(key==='isbn')return c.isbn||'';
    if(key==='publisher')return (c.publisher||'').toLowerCase();
    return '';
}

function sortSeriesCards(cards){
    const key=seriesSort.key;
    const dir=seriesSort.dir;
    const numeric=(key==='number'||key==='year');
    return cards.slice().sort((a,b)=>{
        const va=seriesSortValue(a,key),vb=seriesSortValue(b,key);
        // пустые значения всегда в конец, независимо от направления
        const ea=(va===null||va===''),eb=(vb===null||vb==='');
        if(ea&&eb)return 0;
        if(ea)return 1;
        if(eb)return -1;
        let cmp;
        if(numeric)cmp=va-vb;
        else cmp=String(va).localeCompare(String(vb),'ru');
        return cmp*dir;
    });
}

function toggleSeriesSort(key){
    if(seriesSort.key===key){
        seriesSort.dir=-seriesSort.dir;
    }else{
        seriesSort={key:key,dir:1};
    }
    renderSeriesTable();
}

function renderSeriesTable(){
    const body=document.getElementById('series-body');
    const stats=document.getElementById('series-stats');
    const banner=document.getElementById('series-filter-banner');
    const q=((document.getElementById('series-filter')||{}).value||'').trim().toLowerCase();

    // 1. фильтр находки (если активен)
    let cards=seriesCards;
    if(seriesFindingFilter){
        cards=cards.filter(c=>seriesFindingFilter.ids.has(c.edition_id));
        if(banner){
            banner.innerHTML=`<div class="series-banner">Показаны только: <b>${escHtml(seriesFindingFilter.label)}</b> (${cards.length})<button class="series-banner-clear" data-action="series-clear-finding">Сбросить</button></div>`;
        }
    }else if(banner){
        banner.innerHTML='';
    }

    // 2. текстовый фильтр поверх
    if(q)cards=cards.filter(c=>
        (c.title||'').toLowerCase().includes(q)||
        (c.author||'').toLowerCase().includes(q)||
        (c.isbn||'').toLowerCase().includes(q)||
        (c.year||'').includes(q)||
        (c.publisher||'').toLowerCase().includes(q)
    );

    // 3. сортировка
    cards=sortSeriesCards(cards);

    if(stats)stats.textContent=`Изданий: ${cards.length} из ${seriesCards.length}`;

    // проблемные строки — постоянная подсветка из аудита
    const problem={};
    if(seriesAudit){
        const n=seriesAudit.numbering||{};
        (n.without_number_editions||[]).forEach(e=>problem[e]='нет порядкового номера');
        Object.keys(n.duplicate_numbers||{}).forEach(num=>{
            (n.duplicate_numbers[num]||[]).forEach(e=>problem[e]='номер №'+num+' встречается несколько раз');
        });
        const dupIsbns=(seriesAudit.publishers||{}).duplicate_isbns||{};
        if(Object.keys(dupIsbns).length){
            const isbnSet=new Set(Object.keys(dupIsbns));
            seriesCards.forEach(c=>{if(isbnSet.has(c.isbn))problem[c.edition_id]='ISBN повторяется у другой карточки'});
        }
    }

    const heads=[
        ['number','№','44px'],
        ['title','Название',''],
        ['author','Автор',''],
        ['year','Год','60px'],
        ['isbn','ISBN','130px'],
        ['publisher','Издательство',''],
    ];
    let html='<table style="width:100%;border-collapse:collapse;font-size:12px;margin-top:6px">';
    html+='<thead><tr style="background:var(--surface3)">';
    heads.forEach(([key,label,w])=>{
        const arrow=seriesSort.key===key?`<span class="sort-arrow">${seriesSort.dir>0?'▲':'▼'}</span>`:'';
        html+=`<th class="series-th" data-action="series-sort" data-arg="${key}" style="padding:7px 8px;text-align:left;border-bottom:1px solid var(--border);${w?'width:'+w:''}">${label}${arrow}</th>`;
    });
    html+='<th style="padding:7px 8px;border-bottom:1px solid var(--border);width:30px"></th></tr></thead><tbody>';
    const bdr='border-bottom:1px solid var(--border)';
    cards.forEach(c=>{
        const warn=problem[c.edition_id];
        const rowStyle=warn?'background:rgba(245,158,11,.07)':'';
        const num=c.number!=null?c.number:'<span style="color:#f59e0b">—</span>';
        const url='https://www.livelib.ru/book/'+c.edition_id;
        html+=`<tr style="${rowStyle}"${warn?` title="${escHtml(warn)}"`:''}>`;
        html+=`<td style="padding:5px 8px;${bdr};color:var(--text-dim)">${num}</td>`;
        html+=`<td style="padding:5px 8px;${bdr}"><a href="${url}" style="color:var(--text);text-decoration:none">${escHtml(c.title||'')}</a></td>`;
        html+=`<td style="padding:5px 8px;${bdr};color:var(--text-dim)">${escHtml(c.author||'')}</td>`;
        html+=`<td style="padding:5px 8px;${bdr}">${escHtml(c.year||'')}</td>`;
        html+=`<td style="padding:5px 8px;${bdr};color:var(--text-dim);font-size:11px">${escHtml(c.isbn||'')}</td>`;
        html+=`<td style="padding:5px 8px;${bdr};color:var(--text-dim)">${escHtml(c.publisher||'')}</td>`;
        html+=`<td style="padding:5px 8px;${bdr}">${warn?`<span style="color:#f59e0b" title="${escHtml(warn)}">⚠</span>`:''}</td>`;
        html+='</tr>';
    });
    html+='</tbody></table>';
    if(!cards.length)html+='<div style="padding:30px;text-align:center;color:var(--text-dim)">Ничего не найдено</div>';
    body.innerHTML=html;
}

function applySeriesFilter(){renderSeriesTable()}

function clearSeriesFinding(){
    seriesFindingFilter=null;
    renderSeriesAudit();
    renderSeriesTable();
}

/* Экспорт индекса текстом для сверки с внешними источниками:
   человекочитаемые строки «№N. Автор — Название (год)» в порядке нумерации. */
function exportSeriesList(btn){
    if(!seriesCards.length)return;
    const sorted=seriesCards.slice().sort((a,b)=>(a.number==null?1e9:a.number)-(b.number==null?1e9:b.number));
    const lines=sorted.map(c=>{
        const num=c.number!=null?('№'+c.number+'. '):'';
        const auth=c.author?c.author+' — ':'';
        const year=c.year?(' ('+c.year+')'):'';
        const isbn=c.isbn?(' [ISBN '+c.isbn+']'):'';
        return num+auth+(c.title||'')+year+isbn;
    });
    const head='Серия «'+(seriesMeta.title||'')+'» — '+seriesCards.length+' изданий, выгрузка LiveLib Compare';
    const text=head+'\n'+'='.repeat(Math.min(head.length,60))+'\n\n'+lines.join('\n');
    const done=()=>{
        if(!btn)return;
        const orig=btn.textContent;
        btn.textContent='Скопировано ✓';
        setTimeout(()=>{btn.textContent=orig},1500);
    };
    if(navigator.clipboard&&navigator.clipboard.writeText){
        navigator.clipboard.writeText(text).then(done).catch(()=>fallbackCopy(text,done));
    }else fallbackCopy(text,done);
}
function fallbackCopy(text,done){
    const ta=document.createElement('textarea');
    ta.value=text;ta.style.position='fixed';ta.style.opacity='0';
    document.body.appendChild(ta);ta.select();
    try{document.execCommand('copy');done()}catch(e){}
    document.body.removeChild(ta);
}

/* ── Список сохранённых индексов на панели ввода ── */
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
