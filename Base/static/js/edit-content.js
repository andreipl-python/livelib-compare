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
    const D=LLC.ui.dt;
    const changedCount=Array.from(editChangedRows).filter(i=>!editSearchResults[i]?.is_separator&&!editDeletedRows.has(i)).length;
    const batchBtn=document.getElementById('edit-batch-btn');
    if(batchBtn){
        batchBtn.style.display=changedCount>0?'inline-flex':'none';
        batchBtn.textContent=`Перепоиск изменённых (${changedCount})`;
    }
    const activeCount=editItems.filter((_,i)=>!editDeletedRows.has(i)).length;
    document.getElementById('edit-content-count').textContent=activeCount;
    // необязательные колонки показываются, только если в них есть данные
    const hasAnyTranslator=editSearchResults.some(r=>r&&r.translator);
    const hasAnySearched=editSearchResults.some(r=>r&&r.searched);
    const hasAnyFullText=editSearchResults.some(r=>r&&r.full_text&&r.full_text!==r.search_title);
    let html='<table class="dt"><colgroup><col style="width:26px"><col style="width:46px">'
        +(hasAnyFullText?'<col style="width:28%">':'')+'<col>'
        +(hasAnyTranslator?'<col style="width:130px">':'')
        +'<col style="width:180px">'+(hasAnySearched?'<col style="width:26%">':'')+'<col style="width:88px"></colgroup>'
        +'<thead><tr><th></th><th class="c-num">#</th>'+(hasAnyFullText?'<th>С сайта</th>':'')+'<th>Поиск</th>'
        +(hasAnyTranslator?'<th>Переводчик</th>':'')+'<th class="c-center">Тип</th>'
        +(hasAnySearched?'<th>Результат поиска</th>':'')+'<th></th></tr></thead><tbody>';
    editItems.forEach((it,i)=>{
        const isDel=editDeletedRows.has(i);
        const isChanged=editChangedRows.has(i);
        const r=editSearchResults[i];
        const type=D.typeOf(r);
        const isSep=type==='sep';
        const isNew=!it._original;
        const raw=escHtml(r?.search_title||it.search_title||'');
        const shown=!raw?'':isSep?D.sep(raw):type==='text'?`<span class="c-dim">${raw}</span>`:`<span class="fw5">${raw}</span>`;
        let result='';
        if(hasAnySearched){
            if(isSep||isDel)result='<span class="c-dim">—</span>';
            else if(r?.best_match&&r.options&&r.options.length){
                result=`<div id="edit-best-${i}">${editBestHtml(i)}</div>`
                    +`<select id="edit-sel-${i}" class="pm-select" onchange="editChangeOption(${i},this.value)" style="display:none">`
                    +r.options.map((o,oi)=>`<option value="${oi}"${o.value===r.best_match.value?' selected':''}>${escHtml(o.text.substring(0,120))}</option>`).join('')
                    +'</select>';
            }
            else if(isNew||isChanged)result='<span class="pm-state pm-need">Нужен перепоиск</span>';
            else if(r?.searched)result='<span class="pm-state pm-none">Не найдено — будет как текст</span>';
            else result='<span class="c-dim">—</span>';
        }
        let btns;
        if(isDel)btns=D.ib('edit-toggle-delete',i,'restore','Восстановить','ib-green');
        else btns=(type==='work'?D.ib('edit-research-row',i,'search','Повторный поиск','ib-accent'):'')
            +D.ib('edit-insert-row',i,'plus','Вставить строку ниже','ib-accent')
            +D.ib('edit-toggle-delete',i,'x','Удалить','ib-red');
        const ft=r?.full_text||it.full_text||it.title||'';
        const rowCls=`t-${type}`+(isDel?' row-del':isChanged?' row-changed':isNew?' row-new':type!=='work'?' row-service':'');
        const editCell=(id,action,content,label,suffix)=>isDel
            ?`<td id="${id}">${content}</td>`
            :`<td id="${id}" class="cell-edit" data-action="${action}" data-arg="${i}">${D.editable(content,label)}${suffix||''}</td>`;
        html+=`<tr class="${rowCls}" data-ei="${i}">`
            +D.grip('pmod-drag-handle','ei',i,isDel)
            +`<td class="c-num">${isChanged&&!isDel?'<span class="dot-changed" title="Изменено, нужен перепоиск"></span>':''}${i+1}</td>`
            +(hasAnyFullText?`<td class="c-dim pre-line">${isSep?'—':escHtml(ft)}</td>`:'')
            +editCell(`edit-title-${i}`,'edit-edit-title',shown,'ввести название',type==='new'?D.newWorkFields(it,i,'edit-'):'')
            +(hasAnyTranslator?(isSep?'<td></td>':editCell(`edit-trans-${i}`,'edit-edit-translator',escHtml(r?.translator||''))):'')
            +`<td class="c-center">${D.seg('edit-set-type',i,type,isDel)}</td>`
            +(hasAnySearched?`<td>${result}</td>`:'')
            +`<td class="c-actions">${btns}</td></tr>`;
    });
    html+='</tbody></table>';
    tbl.innerHTML=html;
    initEditDragDrop();
}
/* лучшее совпадение строки редактирования (тот же вид, что в проверке совпадений) */
function editBestHtml(i){
    const r=editSearchResults[i];
    const best=r&&r.best_match;
    if(!best)return '';
    let h=`<div class="pm-best">${escHtml(best.text)}</div><div class="pm-meta">${LLC.ui.dt.confidence(best.score||0,typeof premodFmtBreakdown==='function'?premodFmtBreakdown(best):'')}`;
    if(r.options&&r.options.length>1)h+=`<button class="link-btn" data-action="edit-toggle-options" data-arg="${i}">Другие варианты (${r.options.length-1})</button>`;
    return h+'</div>';
}
function editChangeOption(idx,optIdx){
    const r=editSearchResults[idx];
    if(r&&r.options&&r.options[parseInt(optIdx)]){
        r.best_match=r.options[parseInt(optIdx)];
        const box=document.getElementById('edit-best-'+idx);
        if(box)box.innerHTML=editBestHtml(idx);
    }
}
function editEditTitle(idx){
    const cell=document.getElementById('edit-title-'+idx);
    // клик внутри уже открытого поля всплывает до ячейки — не пересоздаём его
    if(!cell||cell.querySelector('input'))return;
    const cur=editSearchResults[idx]?.search_title||editItems[idx]?.search_title||'';
    cell.innerHTML=`<input type="text" value="${escHtml(cur)}" style="width:100%;font-size:12px;padding:3px 6px;border:1px solid var(--accent);border-radius:4px;background:var(--surface);color:var(--text)" onkeydown="if(event.key==='Enter')this.blur()" onblur="editSaveTitle(${idx},this.value)">`;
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
    if(!cell||cell.querySelector('input'))return;
    const cur=editSearchResults[idx]?.translator||'';
    cell.innerHTML=`<input type="text" value="${escHtml(cur)}" style="width:100%;font-size:11px;padding:3px 6px;border:1px solid var(--accent);border-radius:4px;background:var(--surface);color:var(--text)" onkeydown="if(event.key==='Enter')this.blur()" onblur="editSaveTranslator(${idx},this.value)">`;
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
    editSearchResults[idx].is_new_work=(type==='new');
    editItems[idx].is_new_work=(type==='new');
    editSearchResults[idx].is_work=(type==='work');
    editItems[idx].is_work=(type==='work');
    if(type!=='work'){editChangedRows.delete(idx)}
    renderEditContent();
}
function editSetWorkForm(idx,val){editItems[idx].work_form=val;llcBumpFormFreq(val);}
function editSetWorkLang(idx,val){editItems[idx].work_lang=val;editItems[idx].work_lang_auto=false;}
function editApplyFormAll(idx){
    const val=editItems[idx].work_form||'';
    editItems.forEach((it,j)=>{if(j>=idx&&it.is_new_work)it.work_form=val});
    llcBumpFormFreq(val);
    renderEditContent();
}
function editApplyLangAll(idx){
    const val=editItems[idx].work_lang||'ru';
    editItems.forEach((it,j)=>{if(j>=idx&&it.is_new_work){it.work_lang=val;it.work_lang_auto=false}});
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
        if(btn){btn.classList.add('ib-busy');btn.disabled=true}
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
    const tbody=document.querySelector('#edit-content-table tbody');
    if(!tbody||!window.LLC||!LLC.ui)return;
    LLC.ui.rowDrag(tbody,{
        handle:'.pmod-drag-handle',attr:'ei',
        enabled:i=>!editDeletedRows.has(i),
        label:i=>(i+1)+'. '+(editSearchResults[i]?.search_title||'(пусто)'),
        onDrop:(from,target)=>{
            LLC.ui.moveIndex(editItems,from,target);
            const at=LLC.ui.moveIndex(editSearchResults,from,target);
            editChangedRows=LLC.ui.remapIndexSet(editChangedRows,from,at);
            editDeletedRows=LLC.ui.remapIndexSet(editDeletedRows,from,at);
            renderEditContent();
        }
    });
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
LLC.bindings.register('edit-set-work-form',(e,el)=>editSetWorkForm(parseInt(el.dataset.arg,10),el.value));
LLC.bindings.register('edit-set-work-lang',(e,el)=>editSetWorkLang(parseInt(el.dataset.arg,10),el.value));
LLC.bindings.register('edit-apply-form-all',(e,el)=>editApplyFormAll(parseInt(el.dataset.arg,10)));
LLC.bindings.register('edit-apply-lang-all',(e,el)=>editApplyLangAll(parseInt(el.dataset.arg,10)));
LLC.bindings.register('edit-toggle-options',(e,el)=>{const sel=document.getElementById('edit-sel-'+el.dataset.arg);if(sel)sel.style.display=sel.style.display==='none'?'':'none';});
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
