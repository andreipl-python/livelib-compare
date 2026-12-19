/*
 * Premoderation feature: premod table и repeated research UI (LLC-072).
 *
 * Механически перенесено из legacy bundle app.js:
 * - premod state (explicit: results/bookUrl/changedRows/searching);
 * - premod table render, option selection per row;
 * - edit search query/translator/type per row;
 * - insertion/removal/reorder rows;
 * - batch repeated research (`_doResearch`) и changed rows tracking.
 *
 * Contract LLC-055: выбранные варианты передаются в fill как `premod_results`
 * через confirmPremodFill — sync с backend сохранён verbatim.
 *
 * ВАЖНО: индексы строк связаны с backend search results indices и
 * content.js item indices — insertion/removal/reorder сдвигают их;
 * mapping перенесён без изменений, не менять без анализа обоих модулей.
 */

let premodSearchResults=[];
let premodBookUrl='';
let premodChangedRows=new Set();
let premodSearching=false;
function startContentSearch(){
    const url=document.getElementById('content-url-input').value.trim();
    const err=document.getElementById('error-msg');err.textContent='';
    if(!contentNormalizedItems.length){err.textContent='Список пуст';return}
    if(!url){err.textContent='Укажите URL книги';return}
    premodBookUrl=url;
    premodChangedRows.clear();
    currentMode='content_search';
    disableInputs(true);
    resetTerminal();
    LLC.api.searchContent({url,items:contentNormalizedItems})
    .then(data=>{
        if(data.error){err.textContent=data.error;disableInputs(false);return}
        currentTaskId=data.task_id;showScreen('screen-terminal');startStream(data.task_id);
    }).catch(()=>{err.textContent='Ошибка подключения';disableInputs(false)});
}
function loadSearchResults(taskId){
    LLC.api.taskResults(taskId).then(data=>{
        premodSearchResults=data.search_results||[];
        // Снапшот оригинальных поисковых данных для отката редактирования:
        // если пользователь вернул название обратно, строка должна перестать
        // считаться изменённой, а не навсегда оставаться в «Нужен перепоиск»
        premodSearchResults.forEach(r=>{
            r._origSearch={
                search_title:r.search_title||'',
                options:r.options||[],
                best_match:r.best_match||null,
                searched:!!r.searched,
            };
        });
        premodChangedRows.clear();
        showScreen('screen-input');
        switchMode('content');
        document.getElementById('content-widgets').style.display='none';
        document.getElementById('content-step-preview').style.display='none';
        document.getElementById('content-step-premod').style.display='';
        renderPremodResults();
    });
}
function renderPremodResults(){
    const tbl=document.getElementById('premod-table');
    // сводка: пользователь должен видеть состояние всего списка без прокрутки
    const sumBox=document.getElementById('premod-summary');
    if(sumBox){
        let nFound=0,nWeak=0,nNone=0,nSep=0,nTxt=0;
        premodSearchResults.forEach(r=>{
            if(r.is_separator){nSep++;return}
            if(r.is_text){nTxt++;return}
            if(!r.best_match){nNone++;return}
            if(r.best_match.score>=400)nFound++;else nWeak++;
        });
        const chip=(color,count,label)=>count?`<span style="display:inline-flex;align-items:center;gap:4px;padding:3px 10px;border-radius:8px;font-size:11px;font-weight:600;background:${color.bg};color:${color.fg};border:1px solid ${color.bd}">${count} ${label}</span>`:'';
        sumBox.innerHTML='<div style="display:flex;gap:6px;flex-wrap:wrap">'
            +chip({bg:'rgba(34,197,94,.12)',fg:'#22c55e',bd:'rgba(34,197,94,.35)'},nFound,'найдено')
            +chip({bg:'rgba(251,191,36,.12)',fg:'#fbbf24',bd:'rgba(251,191,36,.35)'},nWeak,'сомнительно')
            +chip({bg:'rgba(239,68,68,.12)',fg:'#ef4444',bd:'rgba(239,68,68,.35)'},nNone,'не найдено')
            +chip({bg:'rgba(100,100,100,.12)',fg:'var(--text-dim)',bd:'var(--border)'},nSep+nTxt,'служебных')
            +'</div>';
    }
    const changedCount=premodChangedRows.size;
    const batchBtn=document.getElementById('premod-batch-btn');
    if(batchBtn){
        batchBtn.style.display=changedCount>0?'inline-flex':'none';
        batchBtn.textContent=`Перепоиск изменённых (${changedCount})`;
    }
    let html='<table style="width:100%;border-collapse:collapse;font-size:12px">';
    const thBase='padding:8px 8px;text-align:center;border-bottom:1px solid var(--border);border-right:1px solid var(--border);position:sticky;top:0;z-index:2;background:var(--surface3)';
    html+='<thead><tr>'
        +'<th style="padding:8px 2px;width:20px;border-bottom:1px solid var(--border);border-right:1px solid var(--border);position:sticky;top:0;z-index:2;background:var(--surface3)"></th>'
        +'<th style="padding:8px 6px;width:30px;'+thBase+'">#</th>'
        +'<th style="width:20%;'+thBase+'">Оригинал</th>'
        +'<th style="width:14%;'+thBase+'">Поиск</th>'
        +'<th style="width:80px;'+thBase+'">Переводчик</th>'
        +'<th style="'+thBase+'">Результат</th>'
        +'<th style="width:130px;'+thBase+'">Тип</th>'
        +'<th style="width:70px;border-bottom:1px solid var(--border);position:sticky;top:0;z-index:2;background:var(--surface3)"></th>'
        +'</tr></thead><tbody>';
    premodSearchResults.forEach((r,i)=>{
        const bdr='border-bottom:1px solid var(--border);border-right:1px solid var(--border)';
        const isChanged=premodChangedRows.has(i);
        const ci=contentNormalizedItems[i]||{};
        const origDisp=escHtml(ci.original||'');
        const transDisp=escHtml(ci.translator||'');
        const searchDisp=escHtml(r.search_title||'');
        const isSep=!!r.is_separator;
        const isTxt=!!r.is_text;
        const changedMark=isChanged?'<span style="color:#f59e0b;font-size:9px;margin-right:2px" title="Изменено, нужен перепоиск">●</span>':'';
        let typeVal=isSep?'sep':isTxt?'text':'work';
        const typeColor=isSep?'#e67e22':isTxt?'#888':'var(--accent)';
        // сегмент-контрол: все три состояния видны сразу, без раскрытия селекта
        const seg=(val,label,title)=>{
            const active=typeVal===val;
            return `<button data-action="premod-set-type" data-arg="${i}" data-arg2="${val}" title="${title}" aria-label="${title}" aria-pressed="${active}" style="font-size:10px;padding:3px 7px;border:1px solid ${active?typeColor:'var(--border)'};background:${active?typeColor:'var(--surface)'};color:${active?'#fff':'var(--text-dim)'};border-radius:5px;cursor:pointer;font-weight:600">${label}</button>`;
        };
        const typeHtml=`<div style="display:flex;gap:3px;justify-content:center" role="group" aria-label="Тип пункта">`
            +seg('work','Произв.','Произведение — ищется на LiveLib')
            +seg('sep','Раздел','Разделитель — заголовок раздела')
            +seg('text','Текст','Текст — вставляется как есть')
            +'</div>';
        const rowBg=isChanged?'background:rgba(251,191,36,.12)':isSep?'background:rgba(100,100,100,.06)':isTxt?'background:rgba(100,100,100,.04)':i%2===0?'':'background:var(--surface3)';
        if(isSep||isTxt){
            const sepPencil='<span data-action="premod-edit-search" data-arg="'+i+'" style="cursor:pointer;color:var(--text-dim);font-size:11px;margin-left:3px;opacity:.5" title="Редактировать">&#9998;</span>';
            let searchShow=isSep?'<span class="u-dim">\u2014\u2014\u2014'+searchDisp+'\u2014\u2014\u2014</span>':'<span class="u-dim">'+searchDisp+'</span>';
            const statusLabel=isSep?'Разделитель':'Текст (без поиска)';
            html+=`<tr style="${rowBg}" data-pi="${i}">`
                +`<td class="pmod-drag-handle" data-pi="${i}" title="Перетащить" aria-label="Перетащить строку" style="color:var(--text-dim)"><svg width="10" height="14" viewBox="0 0 10 14" fill="currentColor"><circle cx="3" cy="2" r="1.3"/><circle cx="7" cy="2" r="1.3"/><circle cx="3" cy="7" r="1.3"/><circle cx="7" cy="7" r="1.3"/><circle cx="3" cy="12" r="1.3"/><circle cx="7" cy="12" r="1.3"/></svg></td>`
                +`<td style="padding:6px 6px;${bdr};color:var(--text-dim);border-left:3px solid ${typeColor}">${i+1}</td>`
                +`<td style="padding:6px 8px;${bdr};color:var(--text-dim);font-size:11px;word-break:break-word">${origDisp}</td>`
                +`<td id="premod-search-${i}" style="padding:6px 8px;${bdr}">${searchShow}${sepPencil}</td>`
                +`<td style="padding:6px 8px;${bdr}"></td>`
                +`<td style="padding:6px 8px;${bdr};color:var(--text-dim);font-size:11px">${statusLabel}</td>`
                +`<td style="padding:6px 4px;${bdr};text-align:center">${typeHtml}</td>`
                +`<td style="padding:6px 4px;${bdr};text-align:center;white-space:nowrap">`
                +`<button data-action="premod-insert-row" data-arg="${i}" class="u-icon-btn-accent" title="Вставить строку ниже" aria-label="Вставить строку ниже">+</button>`
                +`<button data-action="premod-remove-row" data-arg="${i}" class="u-icon-btn-red" title="Удалить строку" aria-label="Удалить строку">&times;</button>`
                +`</td></tr>`;
            return;
        }
        const best=r.best_match;
        const hasMatch=!!best;
        const statusIcon=hasMatch?'':'<span style="color:var(--red);font-weight:700">✗</span> ';
        let resultHtml='';
        if(hasMatch&&r.options&&r.options.length>0){
            // компактная строка лучшего совпадения + бейдж уверенности;
            // список альтернатив скрыт и раскрывается кнопкой «Изменить»
            const sc=best.score||0;
            const conf=sc>=1000?{label:'Высокая',fg:'#22c55e',bg:'rgba(34,197,94,.12)',bd:'rgba(34,197,94,.35)'}
                :sc>=400?{label:'Средняя',fg:'#fbbf24',bg:'rgba(251,191,36,.12)',bd:'rgba(251,191,36,.35)'}
                :{label:'Низкая',fg:'#ef4444',bg:'rgba(239,68,68,.12)',bd:'rgba(239,68,68,.35)'};
            const bdText=premodFmtBreakdown(best);
            resultHtml+=`<div style="font-size:12px;line-height:1.3;word-break:break-word">${escHtml(best.text)}</div>`;
            resultHtml+=`<div id="premod-bd-${i}" style="margin-top:3px;display:flex;align-items:center;gap:6px;flex-wrap:wrap"><span style="display:inline-block;padding:1px 8px;border-radius:6px;font-size:10px;font-weight:600;background:${conf.bg};color:${conf.fg};border:1px solid ${conf.bd}" title="Уверенность совпадения. Score ${sc}${bdText?': '+bdText:''}">${conf.label}</span>`;
            if(r.options.length>1){
                resultHtml+=`<button data-action="premod-toggle-options" data-arg="${i}" style="background:none;border:none;color:var(--accent);cursor:pointer;font-size:11px;padding:0" aria-label="Показать другие варианты">Другие варианты (${r.options.length-1})</button>`;
            }
            resultHtml+='</div>';
            resultHtml+=`<select id="premod-sel-${i}" onchange="premodChangeOption(${i},this.value)" style="display:none;font-size:11px;width:100%;padding:3px 4px;margin-top:4px;background:var(--surface);color:var(--text);border:1px solid var(--accent);border-radius:4px">`;
            r.options.forEach((o,oi)=>{
                const sel=best&&o.value===best.value?'selected':'';
                resultHtml+=`<option value="${oi}" ${sel}>${escHtml(o.text.substring(0,120))}</option>`;
            });
            resultHtml+='</select>';
        }else if(isChanged||(!r.options||!r.options.length)&&!r.search_title){
            resultHtml='<span class="u-dim-11">Нужен перепоиск</span>';
        }else{
            resultHtml='<span class="u-dim-11">Не найдено — будет как текст</span>';
        }
        const pencil='<span data-action="premod-edit-search" data-arg="'+i+'" style="cursor:pointer;color:var(--text-dim);font-size:11px;margin-left:3px;opacity:.5" title="Редактировать">&#9998;</span>';
        const trPencil='<span data-action="premod-edit-translator" data-arg="'+i+'" style="cursor:pointer;color:var(--text-dim);font-size:11px;margin-left:3px;opacity:.5" title="'+(transDisp?'Редактировать':'Добавить переводчика')+'">&#9998;</span>';
        html+=`<tr style="${rowBg}" data-pi="${i}">`
            +`<td class="pmod-drag-handle" data-pi="${i}" title="Перетащить" aria-label="Перетащить строку" style="color:var(--text-dim)"><svg width="10" height="14" viewBox="0 0 10 14" fill="currentColor"><circle cx="3" cy="2" r="1.3"/><circle cx="7" cy="2" r="1.3"/><circle cx="3" cy="7" r="1.3"/><circle cx="7" cy="7" r="1.3"/><circle cx="3" cy="12" r="1.3"/><circle cx="7" cy="12" r="1.3"/></svg></td>`
            +`<td style="padding:6px 6px;${bdr};color:var(--text-dim);border-left:3px solid ${hasMatch?'var(--accent)':'#888'}">${changedMark}${i+1}</td>`
            +`<td style="padding:6px 8px;${bdr};color:var(--text-dim);font-size:11px;word-break:break-word">${origDisp}</td>`
            +`<td id="premod-search-${i}" style="padding:6px 8px;${bdr};font-weight:500;font-size:12px">${searchDisp}${pencil}</td>`
            +`<td style="padding:6px 8px;${bdr};color:var(--text-dim);font-size:11px">${transDisp}${trPencil}</td>`
            +`<td style="padding:6px 8px;${bdr};font-size:11px">${statusIcon} ${resultHtml}</td>`
            +`<td style="padding:6px 4px;${bdr};text-align:center">${typeHtml}</td>`
            +`<td style="padding:6px 4px;${bdr};text-align:center;white-space:nowrap">`
            +`<button data-action="premod-research-row" data-arg="${i}" style="background:none;border:none;color:var(--accent);cursor:pointer;font-size:13px;padding:2px 3px" title="Повторный поиск" aria-label="Повторный поиск">&#128269;</button>`
            +`<button data-action="premod-insert-row" data-arg="${i}" class="u-icon-btn-accent" title="Вставить строку ниже" aria-label="Вставить строку ниже">+</button>`
            +`<button data-action="premod-remove-row" data-arg="${i}" class="u-icon-btn-red" title="Удалить строку" aria-label="Удалить строку">&times;</button>`
            +`</td></tr>`;
    });
    html+='</tbody></table>';
    tbl.innerHTML=html;
    document.getElementById('premod-count').textContent=premodSearchResults.length;
    initPremodDragDrop();
}
function initPremodDragDrop(){
    const tbl=document.querySelector('#premod-table table');
    if(!tbl)return;
    const tbody=tbl.querySelector('tbody');
    if(!tbody)return;
    let dragIdx=-1,cloneEl=null,startY=0;
    function getRows(){return [...tbody.querySelectorAll('tr')];}
    tbody.addEventListener('mousedown',function(e){
        const handle=e.target.closest('.pmod-drag-handle');
        if(!handle||e.button!==0)return;
        e.preventDefault();
        dragIdx=+handle.dataset.pi;
        startY=e.clientY;
        document.addEventListener('mousemove',onMove);
        document.addEventListener('mouseup',onUp);
    });
    function onMove(e){
        if(dragIdx<0)return;
        if(!cloneEl){
            if(Math.abs(e.clientY-startY)<4)return;
            const rows=getRows();
            const row=rows.find(r=>+r.dataset.pi===dragIdx);
            if(!row)return;
            const text=premodSearchResults[dragIdx]?.search_title||'(пусто)';
            cloneEl=document.createElement('div');
            cloneEl.className='cnt-clone';
            cloneEl.textContent=(dragIdx+1)+'. '+text;
            cloneEl.style.left=(e.clientX+12)+'px';
            cloneEl.style.top=(e.clientY-14)+'px';
            document.body.appendChild(cloneEl);
            if(row)row.classList.add('cnt-row-dragging');
            document.body.classList.add('cnt-dragging');
        }
        cloneEl.style.left=(e.clientX+12)+'px';
        cloneEl.style.top=(e.clientY-14)+'px';
        const rows=getRows();
        rows.forEach(r=>{r.classList.remove('cnt-drop-above','cnt-drop-below')});
        for(let i=0;i<rows.length;i++){
            const pi=+rows[i].dataset.pi;
            if(pi===dragIdx)continue;
            const rect=rows[i].getBoundingClientRect();
            if(e.clientY>=rect.top&&e.clientY<rect.bottom){
                const mid=rect.top+rect.height/2;
                if(e.clientY<mid)rows[i].classList.add('cnt-drop-above');
                else rows[i].classList.add('cnt-drop-below');
                break;
            }
        }
    }
    function onUp(){
        document.removeEventListener('mousemove',onMove);
        document.removeEventListener('mouseup',onUp);
        document.body.classList.remove('cnt-dragging');
        if(cloneEl){cloneEl.remove();cloneEl=null}
        const rows=getRows();
        let targetIdx=-1;
        for(let i=0;i<rows.length;i++){
            const pi=+rows[i].dataset.pi;
            if(rows[i].classList.contains('cnt-drop-above')){targetIdx=pi;break}
            if(rows[i].classList.contains('cnt-drop-below')){targetIdx=pi+1;break}
        }
        rows.forEach(r=>{r.classList.remove('cnt-row-dragging','cnt-drop-above','cnt-drop-below')});
        if(dragIdx>=0&&targetIdx>=0&&targetIdx!==dragIdx&&targetIdx!==dragIdx+1){
            const [item]=contentNormalizedItems.splice(dragIdx,1);
            const [result]=premodSearchResults.splice(dragIdx,1);
            const insertAt=targetIdx>dragIdx?targetIdx-1:targetIdx;
            contentNormalizedItems.splice(insertAt,0,item);
            premodSearchResults.splice(insertAt,0,result);
            // Update changed rows indices
            const newChanged=new Set();
            premodChangedRows.forEach(idx=>{
                if(idx===dragIdx){newChanged.add(insertAt)}
                else{
                    let ni=idx;
                    if(idx>dragIdx)ni--;
                    if(ni>=insertAt)ni++;
                    newChanged.add(ni);
                }
            });
            premodChangedRows=newChanged;
            renderPremodResults();
        }
        dragIdx=-1;
    }
}
function premodFmtBreakdown(o){
    if(!o||!o.breakdown||!o.breakdown.length)return '';
    const names={author:'автор',title:'название',translator:'переводчик',length:'длина'};
    return o.breakdown.map(b=>{
        const nm=names[b[0]]||b[0];
        const pts=b[1];
        return pts>0?nm+' +'+pts:(pts<0?nm+' '+pts:nm+' ±0');
    }).join(', ');
}
function premodToggleOptions(idx){
    const sel=document.getElementById('premod-sel-'+idx);
    if(sel)sel.style.display=sel.style.display==='none'?'':'none';
}
function premodChangeOption(idx,optIdx){
    const r=premodSearchResults[idx];
    if(r&&r.options&&r.options[parseInt(optIdx)]){
        r.best_match=r.options[parseInt(optIdx)];
        const bd=document.getElementById('premod-bd-'+idx);
        if(bd)bd.textContent=premodFmtBreakdown(r.best_match);
    }
}
function premodEditSearch(idx){
    const cell=document.getElementById('premod-search-'+idx);
    const r=premodSearchResults[idx];
    const cur=r.search_title||'';
    cell.innerHTML=`<input type="text" value="${escHtml(cur)}" style="width:100%;font-size:12px;padding:3px 6px;border:1px solid var(--accent);border-radius:4px;background:var(--surface);color:var(--text)" onkeydown="if(event.key==='Enter'){premodSaveSearch(${idx},this.value)}" onblur="premodSaveSearch(${idx},this.value)">`;
    cell.querySelector('input').focus();
}
function premodSaveSearch(idx,val){
    val=val.trim();
    const r=premodSearchResults[idx];
    if(val && val!==r.search_title){
        r.search_title=val;
        contentNormalizedItems[idx].search_title=val;
        contentNormalizedItems[idx].title=val;
        contentNormalizedItems[idx].score_title=val;
        // Откат к оригиналу: восстанавливаем результаты первоначального поиска
        // и снимаем пометку «изменено» — перепоиск не нужен, данные уже есть
        const orig=r._origSearch;
        if(orig && val===orig.search_title){
            r.options=orig.options;
            r.best_match=orig.best_match;
            r.searched=orig.searched;
            premodChangedRows.delete(idx);
        }else{
            r.searched=false;
            r.best_match=null;
            r.options=[];
            premodChangedRows.add(idx);
        }
    }
    renderPremodResults();
}
function premodEditTranslator(idx){
    const ci=contentNormalizedItems[idx];
    const cur=ci.translator||'';
    const row=document.querySelector(`tr[data-pi="${idx}"]`);
    if(!row)return;
    const cell=row.querySelectorAll('td')[4];
    if(!cell)return;
    cell.innerHTML=`<input type="text" value="${escHtml(cur)}" style="width:100%;font-size:11px;padding:3px 6px;border:1px solid var(--accent);border-radius:4px;background:var(--surface);color:var(--text)" onkeydown="if(event.key==='Enter'){premodSaveTranslator(${idx},this.value)}" onblur="premodSaveTranslator(${idx},this.value)">`;
    cell.querySelector('input').focus();
}
function premodSaveTranslator(idx,val){
    val=val.trim();
    const ci=contentNormalizedItems[idx];
    if(val!==(ci.translator||'')){
        ci.translator=val;
        premodChangedRows.add(idx);
    }
    renderPremodResults();
}
function premodChangeType(idx,type){
    const isSep=(type==='sep');
    const isTxt=(type==='text');
    const isWork=(type==='work');
    premodSearchResults[idx].is_separator=isSep;
    premodSearchResults[idx].is_text=isTxt;
    premodSearchResults[idx].is_work=isWork;
    contentNormalizedItems[idx].is_separator=isSep;
    contentNormalizedItems[idx].is_text=isTxt;
    contentNormalizedItems[idx].is_work=isWork;
    if(isSep||isTxt){premodChangedRows.delete(idx);premodSearchResults[idx].best_match=null;}
    else{premodChangedRows.add(idx);}
    renderPremodResults();
}
function premodInsertRow(idx){
    const newItem={original:'',title:'',search_title:'',author:'',translator:'',is_separator:false};
    const newResult={idx:idx+1,search_title:'',is_separator:false,options:[],best_match:null};
    contentNormalizedItems.splice(idx+1,0,newItem);
    premodSearchResults.splice(idx+1,0,newResult);
    const newChanged=new Set();
    premodChangedRows.forEach(r=>{newChanged.add(r>idx?r+1:r)});
    newChanged.add(idx+1);
    premodChangedRows=newChanged;
    renderPremodResults();
    // Auto-focus inline edit on the new row's search field
    setTimeout(()=>premodEditSearch(idx+1),50);
}
function premodRemoveRow(idx){
    contentNormalizedItems.splice(idx,1);
    premodSearchResults.splice(idx,1);
    const newChanged=new Set();
    premodChangedRows.forEach(r=>{if(r<idx)newChanged.add(r);else if(r>idx)newChanged.add(r-1)});
    premodChangedRows=newChanged;
    renderPremodResults();
}
function _doResearch(indices){
    if(premodSearching||!indices.length)return;
    premodSearching=true;
    const items=indices.map(i=>{
        const ci=contentNormalizedItems[i]||{};
        return {
            idx:i,
            search_title:premodSearchResults[i].search_title,
            score_title:ci.score_title||premodSearchResults[i].search_title,
            author:ci.author||'',
            translator:ci.translator||''
        };
    });
    // Mark rows as searching
    indices.forEach(i=>{
        const btn=document.querySelector(`tr[data-pi="${i}"] button[title="Повторный поиск"]`);
        if(btn){btn.innerHTML='⏳';btn.disabled=true;}
    });
    const batchBtn=document.getElementById('premod-batch-btn');
    if(batchBtn&&indices.length>1){batchBtn.disabled=true;batchBtn.textContent='Поиск...';}
    LLC.api.researchItems({
        book_url:premodBookUrl,
        items:items
    }).then(data=>{
        if(data.error){premodSearching=false;showToastError(data.error);renderPremodResults();return}
        pollResearchResults(data.task_id,results=>{
        premodSearching=false;
        for(const [key,val] of Object.entries(results)){
            const idx=parseInt(key);
            if(isNaN(idx))continue;
            premodSearchResults[idx].options=val.options||[];
            premodSearchResults[idx].best_match=val.best_match||null;
            premodChangedRows.delete(idx);
        }
        renderPremodResults();
        },err=>{
        premodSearching=false;
        showToastError(err);
        renderPremodResults();
        });
    }).catch(()=>{
        premodSearching=false;
        showToastError('Ошибка повторного поиска');
        renderPremodResults();
    });
}
function premodResearchRow(idx){
    _doResearch([idx]);
}
function premodResearchChanged(){
    const indices=Array.from(premodChangedRows).filter(i=>!premodSearchResults[i]?.is_separator).sort((a,b)=>a-b);
    if(!indices.length){showToastError('Нет изменённых строк');return}
    _doResearch(indices);
}
function premodBackToPreview(){
    document.getElementById('content-step-premod').style.display='none';
    document.getElementById('content-step-preview').style.display='';
}
function confirmPremodFill(){
    const err=document.getElementById('error-msg');err.textContent='';
    if(!premodSearchResults.length){err.textContent='Нет результатов';return}
    const unmatched=premodSearchResults.filter(r=>!r.is_separator&&!r.is_text&&!r.best_match).length;
    const realChanged=Array.from(premodChangedRows).filter(i=>!premodSearchResults[i]?.is_separator);
    let text=`Заполнить содержание книги на сайте?\n\nПунктов: ${premodSearchResults.length}`;
    if(unmatched)text+=`, без совпадения: ${unmatched} (будут как текст)`;
    if(realChanged.length)text+=`\nВнимание: ${realChanged.length} изменённых строк без перепоиска.`;
    llcConfirm(text,'Заполнить',()=>doPremodFill());
}
function doPremodFill(){
    const err=document.getElementById('error-msg');
    currentMode='content';
    disableInputs(true);
    resetTerminal();
    LLC.api.fillContent({url:premodBookUrl,items:contentNormalizedItems,premod_results:premodSearchResults})
    .then(data=>{
        if(data.error){err.textContent=data.error;disableInputs(false);return}
        currentTaskId=data.task_id;showScreen('screen-terminal');startStream(data.task_id);
    }).catch(()=>{err.textContent='Ошибка подключения';disableInputs(false)});
}

// LLC-075 bindings: делегированные обработчики динамической разметки
LLC.bindings.register('premod-edit-search',(e,el)=>premodEditSearch(parseInt(el.dataset.arg,10)));
LLC.bindings.register('premod-edit-translator',(e,el)=>premodEditTranslator(parseInt(el.dataset.arg,10)));
LLC.bindings.register('premod-insert-row',(e,el)=>premodInsertRow(parseInt(el.dataset.arg,10)));
LLC.bindings.register('premod-remove-row',(e,el)=>premodRemoveRow(parseInt(el.dataset.arg,10)));
LLC.bindings.register('premod-research-row',(e,el)=>premodResearchRow(parseInt(el.dataset.arg,10)));
LLC.bindings.register('premod-toggle-options',(e,el)=>premodToggleOptions(parseInt(el.dataset.arg,10)));
LLC.bindings.register('premod-set-type',(e,el)=>premodChangeType(parseInt(el.dataset.arg,10),el.dataset.arg2));
