/*
 * Edit existing content + Update preview UI (LLC-073).
 *
 * Механически перенесено из legacy bundle app.js:
 * - edit state (items/search/changed/deleted/bookUrl/searching);
 * - edit table render, deletion toggle/mark-all, insertion, reorder;
 * - per-row research integration;
 * - Update plan preview/confirmation flow (LLC-052/053/056).
 *
 * КЛЮЧЕВОЙ destructive UX contract: authoritative update нельзя запустить
 * без preview confirmation — `/update_content` вызывается ТОЛЬКО из
 * executeUpdateWithPlan с `confirmed_plan` (structural test фиксирует).
 * Пользователь видит группированный план (keep/add/change/move/delete)
 * и предупреждение о необратимости удаления до подтверждения.
 */

/* ===== EDIT EXISTING CONTENT ===== */
let editItems=[];
let editSearchResults=[];
let editChangedRows=new Set();
let editDeletedRows=new Set();
let editBookUrl='';
let editSearching=false;
function loadActiveContent(){
    const url=document.getElementById('edit-content-url').value.trim();
    const err=document.getElementById('error-msg');err.textContent='';
    if(!url){err.textContent='Укажите URL книги';return}
    editBookUrl=url;
    currentMode='edit_load';
    resetTerminal();
    LLC.api.loadActiveContent({url})
    .then(data=>{
        if(data.error){err.textContent=data.error;disableInputs(false);return}
        currentTaskId=data.task_id;showScreen('screen-terminal');startStream(data.task_id);
    }).catch(()=>{err.textContent='Ошибка подключения';disableInputs(false)});
}
function loadEditContentResults(taskId){
    LLC.api.taskResults(taskId).then(data=>{
        const items=data.items||[];
        editItems=items.map(it=>({...it,_original:true}));
        editSearchResults=editItems.map((it,i)=>({idx:i,search_title:it.search_title||it.title,is_separator:!!it.is_separator,is_work:!!it.is_work,is_text:!!it.is_text,translator:it.translator||'',work_id:it.work_id||'',full_text:it.full_text||it.title||'',options:[],best_match:null,searched:false}));
        editChangedRows.clear();
        editDeletedRows.clear();
        showScreen('screen-input');
        switchMode('content');
        // switchMode('content') resets to content-step-input, override to show edit step
        document.getElementById('content-widgets').style.display='none';
        document.getElementById('content-step-preview').style.display='none';
        document.getElementById('content-step-premod').style.display='none';
        document.getElementById('content-step-edit').style.display='';
        renderEditContent();
        disableInputs(false);
    }).catch(()=>{showToastError('Ошибка загрузки результатов');showScreen('screen-input');switchMode('content');disableInputs(false)});
}
function editContentBack(){
    document.getElementById('content-step-edit').style.display='none';
    document.getElementById('content-widgets').style.display='';
}
function renderEditContent(){
    const tbl=document.getElementById('edit-content-table');
    const changedCount=Array.from(editChangedRows).filter(i=>!editSearchResults[i]?.is_separator&&!editDeletedRows.has(i)).length;
    const batchBtn=document.getElementById('edit-batch-btn');
    if(batchBtn){
        batchBtn.style.display=changedCount>0?'inline-flex':'none';
        batchBtn.textContent=`Перепоиск изменённых (${changedCount})`;
    }
    const activeCount=editItems.filter((_,i)=>!editDeletedRows.has(i)).length;
    document.getElementById('edit-content-count').textContent=activeCount;
    // Check if translator column needed (any item has translator)
    const hasAnyTranslator=editSearchResults.some(r=>r&&r.translator);
    // Check if result column needed (any item has been searched)
    const hasAnySearched=editSearchResults.some(r=>r&&r.searched);
    // Check if full_text column needed (any item loaded from site with metadata)
    const hasAnyFullText=editSearchResults.some(r=>r&&r.full_text&&r.full_text!==r.search_title);
    let html='<table style="width:100%;border-collapse:collapse;font-size:12px">';
    const thBase='padding:8px 8px;text-align:center;border-bottom:1px solid var(--border);border-right:1px solid var(--border);position:sticky;top:0;z-index:2;background:var(--surface3)';
    html+='<thead><tr>'
        +'<th style="padding:8px 2px;width:20px;border-bottom:1px solid var(--border);border-right:1px solid var(--border);position:sticky;top:0;z-index:2;background:var(--surface3)"></th>'
        +'<th style="width:28px;'+thBase+'">#</th>'
        +(hasAnyFullText?'<th style="width:30%;'+thBase+'">С сайта</th>':'')
        +'<th style="'+thBase+'">Поиск</th>'
        +(hasAnyTranslator?'<th style="width:14%;'+thBase+'">Переводчик</th>':'')
        +'<th style="width:130px;'+thBase+'">Тип</th>'
        +(hasAnySearched?'<th style="width:22%;'+thBase+'">Результат поиска</th>':'')
        +'<th style="width:70px;border-bottom:1px solid var(--border);position:sticky;top:0;z-index:2;background:var(--surface3)"></th>'
        +'</tr></thead><tbody>';
    editItems.forEach((it,i)=>{
        const bdr='border-bottom:1px solid var(--border);border-right:1px solid var(--border)';
        const isDel=editDeletedRows.has(i);
        const isChanged=editChangedRows.has(i);
        const r=editSearchResults[i];
        const isSep=!!r?.is_separator;
        const isTxt=!!r?.is_text;
        const isWork=!!r?.is_work;
        const isNew=!it._original;
        let rowBg=isDel?'background:rgba(239,68,68,.08)':isChanged?'background:rgba(251,191,36,.12)':isNew?'background:rgba(34,197,94,.08)':isSep?'background:rgba(100,100,100,.06)':i%2===0?'':'background:var(--surface3)';
        const searchDisp=escHtml(r?.search_title||it.search_title||'');
        const pencil=isDel?'':`<span data-action="edit-edit-title" data-arg="${i}" style="cursor:pointer;color:var(--text-dim);font-size:11px;margin-left:3px;opacity:.5" title="Редактировать">&#9998;</span>`;
        // Translator cell
        const transDisp=escHtml(r?.translator||'');
        const transPencil=isDel?'':`<span data-action="edit-edit-translator" data-arg="${i}" style="cursor:pointer;color:var(--text-dim);font-size:11px;margin-left:3px;opacity:.5" title="Редактировать">&#9998;</span>`;
        // Type display as dropdown with color coding
        let typeVal=isSep?'sep':isTxt?'text':'work';
        const _seg=(v,l,c,title,sel)=>{
            const dis=isDel?'disabled style2="opacity:.4"':'';
            return `<button data-action="edit-set-type" data-arg="${i}" data-arg2="${v}" title="${title}" aria-label="${title}" aria-pressed="${sel}" ${isDel?'disabled':''} style="font-size:10px;padding:3px 7px;border:1px solid ${sel?c:'var(--border)'};background:${sel?c:'var(--surface)'};color:${sel?'#fff':'var(--text-dim)'};border-radius:5px;cursor:pointer;font-weight:600;${isDel?'opacity:.4;cursor:default':''}">${l}</button>`;
        };
        let typeHtml=`<div style="display:flex;gap:3px;justify-content:center" role="group" aria-label="Тип пункта">`
            +_seg('work','Произв.','var(--accent)','Произведение — ищется на LiveLib',typeVal==='work')
            +_seg('sep','Раздел','#e67e22','Разделитель — заголовок раздела',typeVal==='sep')
            +_seg('text','Текст','#888','Текст — вставляется как есть',typeVal==='text')
            +`</div>`;
        // Result column content
        let resultHtml='';
        if(hasAnySearched){
            const best=r?.best_match;
            const hasMatch=!!best;
            const wasSearched=!!r?.searched;
            if(isSep){
                resultHtml='<span class="u-dim-11">—</span>';
            }else if(hasMatch&&r?.options&&r.options.length>0){
                resultHtml+=`<select id="edit-sel-${i}" onchange="editChangeOption(${i},this.value)" style="font-size:11px;width:100%;padding:3px 4px;background:var(--surface);color:var(--text);border:1px solid var(--border);border-radius:4px"${isDel?' disabled':''}>`;
                r.options.forEach((o,oi)=>{
                    const sel=best&&o.value===best.value?'selected':'';
                    resultHtml+=`<option value="${oi}" ${sel}>${escHtml(o.text.substring(0,120))} (${o.score})</option>`;
                });
                resultHtml+='</select>';
            }else if(isNew||isChanged){
                resultHtml='<span class="u-dim-11">Нужен перепоиск</span>';
            }else if(wasSearched){
                resultHtml='<span class="u-dim-11">Не найдено — будет как текст</span>';
            }else{
                resultHtml='<span class="u-dim-11">—</span>';
            }
        }
        // Title display
        let titleHtml='';
        if(isSep){
            titleHtml=`<span class="u-dim">\u2014\u2014\u2014${searchDisp}\u2014\u2014\u2014</span>${pencil}`;
        }else if(isTxt){
            titleHtml=`<span class="u-dim">${searchDisp}</span>${pencil}`;
        }else{
            titleHtml=`<span style="font-weight:500">${searchDisp}</span>${pencil}`;
        }
        // Buttons
        let btnsHtml='';
        if(isDel){
            btnsHtml=`<button data-action="edit-toggle-delete" data-arg="${i}" style="background:none;border:none;color:#22c55e;cursor:pointer;font-size:12px;padding:2px 3px" title="Восстановить">&#8634;</button>`;
        }else{
            if(!isSep&&!isTxt)btnsHtml+=`<button data-action="edit-research-row" data-arg="${i}" style="background:none;border:none;color:var(--accent);cursor:pointer;font-size:13px;padding:2px 3px" title="Повторный поиск">&#128269;</button>`;
            btnsHtml+=`<button data-action="edit-insert-row" data-arg="${i}" style="background:none;border:none;color:var(--accent);cursor:pointer;font-size:15px;padding:2px 3px;font-weight:700" title="Вставить строку ниже">+</button>`
            +`<button data-action="edit-toggle-delete" data-arg="${i}" style="background:none;border:none;color:var(--red);cursor:pointer;font-size:14px;padding:2px 3px" title="Удалить">&times;</button>`;
        }
        // Full text from site (multi-line with <br>)
        let fullTextHtml='';
        if(hasAnyFullText){
            const ft=r?.full_text||it.full_text||it.title||'';
            fullTextHtml=isSep?'<span class="u-dim">—</span>':escHtml(ft).replace(/\n/g,'<br>');
        }
        const typeBorderColor=isSep?'#e67e22':isTxt?'#888':'var(--accent)';
        html+=`<tr style="${rowBg};${isDel?'opacity:0.4;text-decoration:line-through':''}" data-ei="${i}">`
            +`<td class="pmod-drag-handle" data-pi="${i}" title="Перетащить" aria-label="Перетащить строку" style="color:var(--text-dim)">${isDel?'':'<svg width="10" height="14" viewBox="0 0 10 14" fill="currentColor"><circle cx="3" cy="2" r="1.3"/><circle cx="7" cy="2" r="1.3"/><circle cx="3" cy="7" r="1.3"/><circle cx="7" cy="7" r="1.3"/><circle cx="3" cy="12" r="1.3"/><circle cx="7" cy="12" r="1.3"/></svg>'}</td>`
            +`<td style="padding:6px 6px;${bdr};color:var(--text-dim);border-left:3px solid ${typeBorderColor}">${i+1}</td>`
            +(hasAnyFullText?`<td style="padding:6px 8px;${bdr};font-size:11px;color:var(--text-dim);word-break:break-word;line-height:1.4">${fullTextHtml}</td>`:'')
            +`<td id="edit-title-${i}" style="padding:6px 8px;${bdr};font-size:12px;word-break:break-word">${titleHtml}</td>`
            +(hasAnyTranslator?`<td id="edit-trans-${i}" style="padding:6px 8px;${bdr};font-size:11px;color:var(--text-dim)">${isSep?'':(transDisp||'<span style="opacity:.3">—</span>')+(isDel?'':transPencil)}</td>`:'')
            +`<td style="padding:6px 4px;${bdr};text-align:center">${typeHtml}</td>`
            +(hasAnySearched?`<td style="padding:6px 8px;${bdr};font-size:11px">${isDel?'':resultHtml}</td>`:'')
            +`<td style="padding:6px 4px;${bdr};text-align:center;white-space:nowrap">${btnsHtml}</td></tr>`;
    });
    html+='</tbody></table>';
    tbl.innerHTML=html;
    initEditDragDrop();
}
function editChangeOption(idx,optIdx){
    const r=editSearchResults[idx];
    if(r&&r.options&&r.options[parseInt(optIdx)]){r.best_match=r.options[parseInt(optIdx)]}
}
function editEditTitle(idx){
    const cell=document.getElementById('edit-title-'+idx);
    const cur=editSearchResults[idx]?.search_title||editItems[idx]?.search_title||'';
    cell.innerHTML=`<input type="text" value="${escHtml(cur)}" style="width:100%;font-size:12px;padding:3px 6px;border:1px solid var(--accent);border-radius:4px;background:var(--surface);color:var(--text)" onkeydown="if(event.key==='Enter'){editSaveTitle(${idx},this.value)}" onblur="editSaveTitle(${idx},this.value)">`;
    cell.querySelector('input').focus();
}
function editSaveTitle(idx,val){
    val=val.trim();
    if(val&&val!==editSearchResults[idx].search_title){
        editSearchResults[idx].search_title=val;
        editItems[idx].search_title=val;
        editItems[idx].title=val;
        editItems[idx].score_title=val;
        editChangedRows.add(idx);
    }
    renderEditContent();
}
function editEditTranslator(idx){
    const cell=document.getElementById('edit-trans-'+idx);
    if(!cell)return;
    const cur=editSearchResults[idx]?.translator||'';
    cell.innerHTML=`<input type="text" value="${escHtml(cur)}" style="width:100%;font-size:11px;padding:3px 6px;border:1px solid var(--accent);border-radius:4px;background:var(--surface);color:var(--text)" onkeydown="if(event.key==='Enter'){editSaveTranslator(${idx},this.value)}" onblur="editSaveTranslator(${idx},this.value)">`;
    cell.querySelector('input').focus();
}
function editSaveTranslator(idx,val){
    val=val.trim();
    if(val!==editSearchResults[idx].translator){
        editSearchResults[idx].translator=val;
        editItems[idx].translator=val;
        if(!editSearchResults[idx].is_separator)editChangedRows.add(idx);
    }
    renderEditContent();
}
function editChangeType(idx,type){
    editSearchResults[idx].is_separator=(type==='sep');
    editItems[idx].is_separator=(type==='sep');
    editSearchResults[idx].is_text=(type==='text');
    editItems[idx].is_text=(type==='text');
    editSearchResults[idx].is_work=(type==='work');
    editItems[idx].is_work=(type==='work');
    if(type!=='work'){editChangedRows.delete(idx)}
    renderEditContent();
}
function editToggleDelete(idx){
    if(editDeletedRows.has(idx)){editDeletedRows.delete(idx);renderEditContent();return}
    // If it's a new row (not from site), remove it entirely
    if(!editItems[idx]?._original){
        editItems.splice(idx,1);
        editSearchResults.splice(idx,1);
        const nc=new Set();editChangedRows.forEach(r=>{if(r<idx)nc.add(r);else if(r>idx)nc.add(r-1)});editChangedRows=nc;
        const nd=new Set();editDeletedRows.forEach(r=>{if(r<idx)nd.add(r);else if(r>idx)nd.add(r-1)});editDeletedRows=nd;
        renderEditContent();return;
    }
    editDeletedRows.add(idx);
    renderEditContent();
}
function editMarkAllDelete(){
    const allDel=editDeletedRows.size===editItems.filter(it=>it._original).length;
    if(allDel){editDeletedRows.clear();renderEditContent();return}
    for(let i=0;i<editItems.length;i++){if(editItems[i]._original)editDeletedRows.add(i)}
    renderEditContent();
}
function editInsertRow(idx){
    const newItem={original:'',title:'',search_title:'',author:'',translator:'',score_title:'',is_separator:false,is_work:false,work_id:'',full_text:''};
    const newResult={idx:idx+1,search_title:'',is_separator:false,is_work:false,translator:'',work_id:'',full_text:'',options:[],best_match:null,searched:false};
    editItems.splice(idx+1,0,newItem);
    editSearchResults.splice(idx+1,0,newResult);
    const nc=new Set();editChangedRows.forEach(r=>{nc.add(r>idx?r+1:r)});nc.add(idx+1);editChangedRows=nc;
    const nd=new Set();editDeletedRows.forEach(r=>{nd.add(r>idx?r+1:r)});editDeletedRows=nd;
    renderEditContent();
    setTimeout(()=>editEditTitle(idx+1),50);
}
function editInsertNewRow(){
    const last=editItems.length-1;
    editInsertRow(last>=0?last:0);
}
function _doEditResearch(indices){
    if(editSearching||!indices.length)return;
    editSearching=true;
    const items=indices.map(i=>({
        idx:i,
        search_title:editSearchResults[i].search_title,
        score_title:editItems[i]?.score_title||editSearchResults[i].search_title,
        author:editItems[i]?.author||'',
        translator:editItems[i]?.translator||''
    }));
    indices.forEach(i=>{
        const btn=document.querySelector(`tr[data-ei="${i}"] button[title="Повторный поиск"]`);
        if(btn){btn.innerHTML='⏳';btn.disabled=true}
    });
    const batchBtn=document.getElementById('edit-batch-btn');
    if(batchBtn&&indices.length>1){batchBtn.disabled=true;batchBtn.textContent='Поиск...'}
    LLC.api.researchItems({book_url:editBookUrl,items:items})
    .then(data=>{
        if(data.error){editSearching=false;showToastError(data.error);renderEditContent();return}
        pollResearchResults(data.task_id,results=>{
        editSearching=false;
        for(const [key,val] of Object.entries(results)){
            const idx=parseInt(key);
            if(isNaN(idx))continue;
            editSearchResults[idx].options=val.options||[];
            editSearchResults[idx].best_match=val.best_match||null;
            editSearchResults[idx].searched=true;
            // Update is_work flag and work_id based on search result
            if(val.best_match){
                editSearchResults[idx].is_work=true;
                editSearchResults[idx].work_id=val.best_match.value||'';
                editItems[idx].work_id=val.best_match.value||'';
                editItems[idx].is_work=true;
            }else{
                editSearchResults[idx].is_work=false;
                editSearchResults[idx].work_id='';
                editItems[idx].work_id='';
                editItems[idx].is_work=false;
            }
            editChangedRows.delete(idx);
        }
        renderEditContent();
        },err=>{editSearching=false;showToastError(err);renderEditContent()});
    }).catch(()=>{editSearching=false;showToastError('Ошибка повторного поиска');renderEditContent()});
}
function editResearchRow(idx){_doEditResearch([idx])}
function editResearchChanged(){
    const indices=Array.from(editChangedRows).filter(i=>!editSearchResults[i]?.is_separator&&!editDeletedRows.has(i)).sort((a,b)=>a-b);
    if(!indices.length){showToastError('Нет изменённых строк');return}
    _doEditResearch(indices);
}
function initEditDragDrop(){
    const tbl=document.querySelector('#edit-content-table table');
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
        if(editDeletedRows.has(dragIdx)){dragIdx=-1;return}
        startY=e.clientY;
        document.addEventListener('mousemove',onMove);
        document.addEventListener('mouseup',onUp);
    });
    function onMove(e){
        if(dragIdx<0)return;
        if(!cloneEl){
            if(Math.abs(e.clientY-startY)<4)return;
            const text=editSearchResults[dragIdx]?.search_title||'(пусто)';
            cloneEl=document.createElement('div');
            cloneEl.className='cnt-clone';
            cloneEl.textContent=(dragIdx+1)+'. '+text;
            cloneEl.style.left=(e.clientX+12)+'px';
            cloneEl.style.top=(e.clientY-14)+'px';
            document.body.appendChild(cloneEl);
            const rows=getRows();
            const row=rows.find(r=>+r.dataset.ei===dragIdx);
            if(row)row.classList.add('cnt-row-dragging');
            document.body.classList.add('cnt-dragging');
        }
        cloneEl.style.left=(e.clientX+12)+'px';
        cloneEl.style.top=(e.clientY-14)+'px';
        const rows=getRows();
        rows.forEach(r=>{r.classList.remove('cnt-drop-above','cnt-drop-below')});
        for(let i=0;i<rows.length;i++){
            const ei=+rows[i].dataset.ei;
            if(ei===dragIdx)continue;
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
            const ei=+rows[i].dataset.ei;
            if(rows[i].classList.contains('cnt-drop-above')){targetIdx=ei;break}
            if(rows[i].classList.contains('cnt-drop-below')){targetIdx=ei+1;break}
        }
        rows.forEach(r=>{r.classList.remove('cnt-row-dragging','cnt-drop-above','cnt-drop-below')});
        if(dragIdx>=0&&targetIdx>=0&&targetIdx!==dragIdx&&targetIdx!==dragIdx+1){
            const [item]=editItems.splice(dragIdx,1);
            const [result]=editSearchResults.splice(dragIdx,1);
            const insertAt=targetIdx>dragIdx?targetIdx-1:targetIdx;
            editItems.splice(insertAt,0,item);
            editSearchResults.splice(insertAt,0,result);
            // Remap changed/deleted indices
            function remap(s){const n=new Set();s.forEach(idx=>{let ni=idx;if(idx===dragIdx){n.add(insertAt);return}if(idx>dragIdx)ni--;if(ni>=insertAt)ni++;n.add(ni)});return n}
            editChangedRows=remap(editChangedRows);
            editDeletedRows=remap(editDeletedRows);
            renderEditContent();
        }
        dragIdx=-1;
    }
}
function confirmEditContent(){
    const err=document.getElementById('error-msg');err.textContent='';
    // Build final items excluding deleted
    const finalItems=[];
    const finalResults=[];
    editItems.forEach((it,i)=>{
        if(editDeletedRows.has(i))return;
        finalItems.push(it);
        finalResults.push(editSearchResults[i]);
    });
    if(!finalItems.length&&!confirm('Все строки удалены. Удалить всё содержание на сайте?'))return;
    // LLC-053: preview plan перед destructive execution
    err.textContent='';
    disableInputs(true);
    showToastError('Строю план обновления...');
    LLC.api.updateContentPreview({url:editBookUrl,items:finalItems})
    .then(data=>{
        if(data.error){disableInputs(false);showToastError(data.error);return}
        pollTaskResultKey(data.task_id,'update_preview',preview=>{
            disableInputs(false);
            if(preview.error){showToastError('Ошибка построения плана: '+preview.error);return}
            showUpdatePlanConfirmation(preview,finalItems,finalResults);
        },errMsg=>{
            disableInputs(false);
            showToastError(errMsg);
        });
    }).catch(()=>{disableInputs(false);showToastError('Ошибка построения плана')});
}
function showUpdatePlanConfirmation(preview,finalItems,finalResults){
    // Модальное подтверждение плана: destructive actions явны до исполнения
    const old=document.getElementById('update-plan-overlay');
    if(old)old.remove();
    const overlay=document.createElement('div');
    overlay.id='update-plan-overlay';
    overlay.className='u-overlay-flex';
    const card=document.createElement('div');
    card.className='u-dialog';
    const dc=preview.destructive_counts||{};
    let html='<div style="font-size:16px;font-weight:600;margin-bottom:10px">План обновления содержания</div>';
    if(preview.warnings&&preview.warnings.length){
        html+='<div style="padding:10px 12px;border-radius:8px;background:rgba(239,68,68,.1);color:#ef4444;font-size:13px;margin-bottom:10px">';
        preview.warnings.forEach(w=>{html+='<div>⚠ '+escHtml(w)+'</div>'});
        html+='</div>';
    }
    html+='<div style="display:flex;gap:8px;font-size:12px;margin-bottom:10px;flex-wrap:wrap">';
    if(dc.delete)html+='<span style="padding:3px 10px;border-radius:6px;background:rgba(239,68,68,.15);color:#ef4444">Удалений: '+dc.delete+'</span>';
    if(dc.replace)html+='<span style="padding:3px 10px;border-radius:6px;background:rgba(59,130,246,.15);color:#3b82f6">Замен: '+dc.replace+'</span>';
    if(dc.uncertain)html+='<span style="padding:3px 10px;border-radius:6px;background:rgba(234,179,8,.15);color:#eab308">Требуют review: '+dc.uncertain+'</span>';
    html+='</div>';
    html+='<div style="flex:1;overflow-y:auto;border:1px solid var(--border);border-radius:8px;padding:8px;font-size:12px;line-height:1.7;margin-bottom:14px">';
    const groupStyles={
        keep:{color:'var(--text-dim)',icon:'✓'},
        add:{color:'#22c55e',icon:'+'},
        change:{color:'#3b82f6',icon:'~'},
        move:{color:'#a855f7',icon:'⇅'},
        delete:{color:'#ef4444',icon:'✕'}
    };
    const groups=preview.groups||[];
    if(groups.length){
        groups.forEach(g=>{
            const st=groupStyles[g.key]||{color:'var(--text)',icon:'•'};
            html+='<div style="margin:6px 0 2px;font-weight:600;color:'+st.color+'">'+st.icon+' '+escHtml(g.title)+' ('+g.entries.length+')</div>';
            g.entries.forEach(e=>{
                const uncertainMark=e.uncertain?' <span style="color:#eab308">[требует review]</span>':'';
                html+='<div style="padding:2px 0 2px 14px;border-bottom:1px solid var(--border)">'+escHtml(e.subject)+uncertainMark+(e.reason?'<div style="color:var(--text-dim);font-size:11px;padding-left:0">'+escHtml(e.reason)+'</div>':'')+'</div>';
            });
        });
    }else{
        (preview.lines||[]).forEach(line=>{html+='<div style="border-bottom:1px solid var(--border);padding:3px 0">'+escHtml(line)+'</div>'});
    }
    html+='</div>';
    html+='<div style="display:flex;gap:10px;justify-content:flex-end">';
    html+='<button id="update-plan-cancel" style="padding:8px 18px;border-radius:8px;border:1px solid var(--border);background:var(--surface2);color:var(--text);cursor:pointer">Отмена</button>';
    html+='<button id="update-plan-confirm" style="padding:8px 18px;border-radius:8px;border:none;background:var(--accent,#3b82f6);color:#fff;cursor:pointer;font-weight:600">Подтвердить и выполнить</button>';
    html+='</div>';
    card.innerHTML=html;
    overlay.appendChild(card);
    document.body.appendChild(overlay);
    document.getElementById('update-plan-cancel').onclick=()=>overlay.remove();
    document.getElementById('update-plan-confirm').onclick=()=>{
        overlay.remove();
        executeUpdateWithPlan(finalItems,finalResults,preview);
    };
}
function executeUpdateWithPlan(finalItems,finalResults,confirmedPlan){
    const err=document.getElementById('error-msg');err.textContent='';
    currentMode='content';
    disableInputs(true);
    resetTerminal();
    LLC.api.updateContent({url:editBookUrl,items:finalItems,premod_results:finalResults,confirmed_plan:confirmedPlan})
    .then(data=>{
        if(data.error){err.textContent=data.error;disableInputs(false);return}
        currentTaskId=data.task_id;showScreen('screen-terminal');startStream(data.task_id);
    }).catch(()=>{err.textContent='Ошибка подключения';disableInputs(false)});
}

// LLC-075 bindings: делегированные обработчики динамической разметки
LLC.bindings.register('edit-edit-title',(e,el)=>editEditTitle(parseInt(el.dataset.arg,10)));
LLC.bindings.register('edit-edit-translator',(e,el)=>editEditTranslator(parseInt(el.dataset.arg,10)));
LLC.bindings.register('edit-toggle-delete',(e,el)=>editToggleDelete(parseInt(el.dataset.arg,10)));
LLC.bindings.register('edit-research-row',(e,el)=>editResearchRow(parseInt(el.dataset.arg,10)));
LLC.bindings.register('edit-set-type',(e,el)=>{if(!el.disabled)editChangeType(parseInt(el.dataset.arg,10),el.dataset.arg2);});
LLC.bindings.register('edit-insert-row',(e,el)=>editInsertRow(parseInt(el.dataset.arg,10)));

/* ── Restore from snapshot (LLC-093) ── */
function showSnapshotRestore(){
    const url=document.getElementById('edit-content-url').value.trim();
    const overlay=document.getElementById('snapshot-restore-overlay');
    const list=document.getElementById('snapshot-restore-list');
    overlay.style.display='block';
    list.innerHTML='<div style="font-size:12px;color:var(--text-dim);text-align:center;padding:16px">Загрузка…</div>';
    LLC.api.contentSnapshots({url:url})
    .then(data=>{
        const snaps=(data&&data.snapshots)||[];
        if(!snaps.length){
            list.innerHTML='<div style="font-size:12px;color:var(--text-dim);text-align:center;padding:16px">Snapshots не найдены.<br>Они создаются автоматически перед destructive операциями.</div>';
            return;
        }
        list.innerHTML='';
        snaps.forEach((s,i)=>{
            const dt=(s.created_at||'').replace('T',' ').substring(0,19);
            const btn=document.createElement('button');
            btn.setAttribute('data-action','apply-snapshot-restore');
            btn.setAttribute('data-arg',s.path);
            btn.className='u-snap-btn';
            btn.innerHTML='<div style="font-weight:600">'+escHtml(dt)+' — '+s.row_count+' пунктов</div>'
                +'<div style="font-size:10px;color:var(--text-dim);margin-top:2px">'+escHtml(s.task_type||'')+'</div>';
            list.appendChild(btn);
        });
    }).catch(()=>{
        list.innerHTML='<div style="font-size:12px;color:var(--red);text-align:center;padding:16px">Ошибка загрузки snapshots</div>';
    });
}
function closeSnapshotRestore(){
    document.getElementById('snapshot-restore-overlay').style.display='none';
}
function applySnapshotRestore(path){
    closeSnapshotRestore();
    LLC.api.snapshotItems({path:path})
    .then(data=>{
        if(data.error){showToastError(data.error);return}
        const items=data.items||[];
        if(!items.length){showToastError('Snapshot пуст');return}
        // populate edit UI тем же контрактом, что и load active content:
        // пользователь проверяет восстановленное состояние перед update
        editBookUrl=document.getElementById('edit-content-url').value.trim();
        editItems=items.map(it=>({...it,_original:true}));
        editSearchResults=editItems.map((it,i)=>({idx:i,search_title:it.search_title||it.title,is_separator:!!it.is_separator,is_work:!!it.is_work,is_text:!!it.is_text,translator:it.translator||'',work_id:it.work_id||'',full_text:it.full_text||it.title||'',options:[],best_match:null,searched:false}));
        editChangedRows.clear();
        editDeletedRows.clear();
        showScreen('screen-input');
        switchMode('content');
        document.getElementById('content-widgets').style.display='none';
        document.getElementById('content-step-preview').style.display='none';
        document.getElementById('content-step-premod').style.display='none';
        document.getElementById('content-step-edit').style.display='';
        renderEditContent();
    }).catch(()=>showToastError('Ошибка загрузки snapshot'));
}
