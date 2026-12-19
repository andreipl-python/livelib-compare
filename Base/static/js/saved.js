/*
 * Saved feature: saved comparisons CRUD/dialogs и unified history (LLC-070).
 *
 * localStorage ключ `llc-history` читается/пишется тем же форматом —
 * существующие записи пользователей не теряются (DoD).
 */

function goToSaved(){showScreen('screen-input');selectedSet.clear();updateFab();switchMode('saved');window.scrollTo({top:0,behavior:'smooth'})}
/* ===== SAVED RESULTS ===== */
let savedItemsCache={};
function loadSavedList(){
    Promise.all([
        LLC.api.listSaved().catch(()=>[]),
        LLC.api.listViz().catch(()=>[])
    ]).then(([items,vizItems])=>{
        const list=document.getElementById('saved-list');
        if(!items.length&&!vizItems.length){list.innerHTML='<div class="saved-empty">Пока нет сохранённых результатов.<br>Выполните парсинг и нажмите «Сохранить».</div>';return}
        savedItemsCache={};
        items.forEach(s=>savedItemsCache[s.id]=s);
        let html='';
        if(items.length){
            html+='<div class="saved-section-label">Сравнения</div>';
            html+=items.map(s=>{
                const icon=s.mode==='books'?'\u{1F4DA}':'\u{1F4D6}';
                const name=s.name||'Без названия';
                const date=s.updated_at||s.created_at||'';
                const modeLabel=s.mode==='books'?'Книги':'Издания';
                return `<div class="saved-card" data-action="load-saved" data-arg="${s.id}">
                    <div class="saved-card-icon">${icon}</div>
                    <div class="saved-card-body">
                        <div class="saved-card-name" id="sname-${s.id}">${escHtml(name)}</div>
                        <div class="saved-card-meta">
                            <span>${modeLabel} &middot; ${s.edition_count} шт.</span>
                            <span>${date}</span>
                        </div>
                    </div>
                    <div class="saved-card-actions" data-action="noop">
                        <button title="Переименовать" data-action="rename-saved" data-arg="${s.id}">&#9998;</button>
                        <button title="Обновить результаты" data-action="refresh-saved" data-arg="${s.id}">&#8635;</button>
                        <button class="btn-del" title="Удалить" data-action="delete-saved" data-arg="${s.id}">&#10005;</button>
                    </div>
                </div>`;
            }).join('');
        }
        if(vizItems.length){
            html+='<div class="saved-section-label">Авторы</div>';
            html+=vizItems.map(s=>{
                const name=s.name||s.author_name||'Без названия';
                return `<div class="saved-card" data-action="load-viz-saved" data-arg="${s.id}">
                    <div class="saved-card-icon">\u{1F5C2}\u{FE0F}</div>
                    <div class="saved-card-body">
                        <div class="saved-card-name">${escHtml(name)}</div>
                        <div class="saved-card-meta"><span>Автор &middot; ${s.book_count} книг</span><span>${s.updated_at||''}</span></div>
                    </div>
                    <div class="saved-card-actions" data-action="noop">
                        <button class="btn-del" title="Удалить" data-action="delete-viz-saved" data-arg="${s.id}">&#10005;</button>
                    </div>
                </div>`;
            }).join('');
        }
        list.innerHTML=html;
    });
}
function loadSaved(id){
    LLC.api.loadSaved(id).then(data=>{
        if(data.error)return;
        allEditions=data.editions||[];
        currentParseUrl=data.url||'';
        currentMode=data.mode||'editions';
        currentSaveId=data.id;
        populateFilters();renderResults();showScreen('screen-results');
        updateSaveButton(true);
        const dt=data.updated_at||data.created_at||'';
        document.getElementById('results-date').textContent=dt?('— '+dt):'';
    });
}
function deleteSaved(id){
    if(!confirm('Удалить сохранённый результат?'))return;
    LLC.api.deleteSaved(id).then(()=>loadSavedList());
}
function refreshSaved(id){
    const s=savedItemsCache[id];
    if(!s||!s.url){showToastError('URL не сохранён');return}
    parseSaveId=id;currentSaveId=null;
    if(s.mode==='books'){
        let urls;try{urls=typeof s.url==='string'?JSON.parse(s.url):s.url}catch(e){urls=[]}
        if(!urls.length){showToastError('URL не сохранены');return}
        currentParseUrl=typeof s.url==='string'?s.url:JSON.stringify(urls);currentMode='books';
        resetTerminal();showScreen('screen-terminal');
        LLC.api.parseBooks(urls)
        .then(data=>{
            if(data.error){showToastError(data.error);showScreen('screen-input');return}
            currentTaskId=data.task_id;startStream(data.task_id);
        });
    }else{
        const url=s.url;
        currentParseUrl=url;currentMode='editions';
        resetTerminal();showScreen('screen-terminal');
        LLC.api.parseEditions(url)
        .then(data=>{
            if(data.error){showToastError(data.error);showScreen('screen-input');return}
            currentTaskId=data.task_id;startStream(data.task_id);
        });
    }
}
function refreshResults(){
    if(!currentParseUrl)return;
    parseSaveId=currentSaveId;currentSaveId=null;
    if(currentMode==='books'){
        let urls;try{urls=JSON.parse(currentParseUrl)}catch(e){urls=[]}
        if(!urls.length)return;
        resetTerminal();showScreen('screen-terminal');
        LLC.api.parseBooks(urls)
        .then(data=>{
            if(data.error){showToastError(data.error);showScreen('screen-input');return}
            currentTaskId=data.task_id;startStream(data.task_id);
        });
    }else{
        resetTerminal();showScreen('screen-terminal');
        LLC.api.parseEditions(currentParseUrl)
        .then(data=>{
            if(data.error){showToastError(data.error);showScreen('screen-input');return}
            currentTaskId=data.task_id;startStream(data.task_id);
        });
    }
}
function autoGenerateName(){
    try{
        if(!allEditions.length)return '';
        if(currentMode==='books'){
            const titles=allEditions.slice(0,2).map(e=>(e.title||'').split(/[:.,(]/)[0].trim()).filter(Boolean);
            return titles.length?titles.join(', '):'';
        }else{
            const t=(allEditions[0].title||'').split(/[:.,(]/)[0].trim();
            return t?(t+' — издания'):'';
        }
    }catch(e){return ''}
}
function openSaveDialog(){
    const inp=document.getElementById('save-name-input');
    const auto=autoGenerateName();
    inp.value=auto;
    inp.placeholder='Например: Чехов — издания';
    document.getElementById('save-dialog').classList.add('active');
    setTimeout(()=>{inp.focus();if(auto)inp.select()},100);
}
function confirmSave(){
    if(window._vizSaveMode){window._vizSaveMode=false;vizConfirmSave();return}
    const name=document.getElementById('save-name-input').value.trim();
    if(!name){document.getElementById('save-name-input').style.borderColor='var(--red)';return}
    document.getElementById('save-name-input').style.borderColor='';
    const body={
        name,
        url:currentParseUrl,
        mode:currentMode,
        editions:allEditions
    };
    if(currentSaveId)body.id=currentSaveId;
    LLC.api.saveComparison(body)
    .then(data=>{
        if(data.error){showToastError(data.error);return}
        currentSaveId=data.id;
        document.getElementById('save-dialog').classList.remove('active');
        updateSaveButton(true);
    });
}
function renameSaved(id){
    const el=document.getElementById('sname-'+id);
    if(!el)return;
    const oldName=el.textContent;
    el.innerHTML=`<input class="rename-input" value="${escHtml(oldName)}" onblur="submitRename('${id}',this)" onkeydown="if(event.key==='Enter')this.blur();if(event.key==='Escape'){this.dataset.cancel='1';this.blur()}">`;
    const inp=el.querySelector('input');
    inp.focus();inp.select();
}
function submitRename(id,inp){
    if(inp.dataset.cancel==='1'){loadSavedList();return}
    const newName=inp.value.trim();
    if(!newName){loadSavedList();return}
    LLC.api.renameSaved(id,newName)
    .then(()=>loadSavedList());
}
/* ===== HISTORY (unified list on all tabs) ===== */
let _historyCache=[];
function addToHistory(url,mode,count,label){
    try{
        let h=JSON.parse(localStorage.getItem('llc-history')||'[]');
        if(!Array.isArray(h))h=[];
        h=h.filter(x=>x&&x.url!==url);
        h.unshift({
            url:url,
            mode:mode||'editions',
            count:count||0,
            label:label||'',
            date:new Date().toLocaleString('ru-RU',{day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit'})
        });
        if(h.length>20)h=h.slice(0,20);
        localStorage.setItem('llc-history',JSON.stringify(h));
    }catch(e){console.warn('addToHistory:',e)}
    renderHistory();
}
function getHistory(){
    try{
        let h=JSON.parse(localStorage.getItem('llc-history')||'[]');
        if(!Array.isArray(h))return[];
        return h.filter(x=>x&&typeof x.url==='string'&&x.url.length>0);
    }catch(e){return[]}
}
function renderHistory(){
    try{
        _historyCache=getHistory();
        const targets=['history-editions','history-books','history-viz'];
        targets.forEach(id=>{
            const el=document.getElementById(id);
            if(!el)return;
            if(!_historyCache.length){el.innerHTML='';return}
            const rows=_historyCache.map((x,i)=>{
                const name=x.label||'Без названия';
                const short=name.length>60?name.slice(0,57)+'...':name;
                const modeTag=x.mode==='books'?'Книги':x.mode==='viz'?'Автор':'Издания';
                const cnt=x.count||0;
                return `<div class="history-item" data-hidx="${i}">
                    <span class="history-item-mode">${modeTag}</span>
                    <span class="history-item-url" title="${escHtml(name)}">${escHtml(short)}</span>
                    <span class="history-item-meta">${cnt} шт. · ${x.date||''}</span>
                </div>`;
            }).join('');
            el.innerHTML=`<div class="history-label">Последние запросы</div><div class="history-list open">${rows}</div>`;
            el.querySelectorAll('.history-item').forEach(div=>{
                div.addEventListener('click',()=>{
                    const idx=+div.dataset.hidx;
                    const item=_historyCache[idx];
                    if(item)useHistory(item.url,item.mode);
                });
            });
        });
    }catch(e){console.warn('renderHistory:',e)}
}
function useHistory(url,mode){
    if(mode==='viz'){
        switchMode('viz');
        document.getElementById('viz-url-input').value=url||'';
    }else if(mode==='books'){
        switchMode('books');
        try{
            const urls=JSON.parse(url);
            if(!Array.isArray(urls))return;
            const list=document.getElementById('urls-list');
            list.innerHTML='';
            urls.forEach((u,i)=>{
                const row=document.createElement('div');row.className='url-row';
                row.innerHTML=`<span class="url-row-num">${i+1}</span><input type="text" class="book-url-input" value="${escHtml(u)}" placeholder="https://www.livelib.ru/book/..."><button class="btn-icon" data-action="remove-url-row" title="Удалить">&times;</button>`;
                list.appendChild(row);
            });
        }catch(e){console.warn('useHistory:',e)}
    }else{
        switchMode('editions');
        document.getElementById('url-input').value=url||'';
    }
}

// LLC-075 bindings: делегированные обработчики динамической разметки
LLC.bindings.register('load-saved',(e,el)=>loadSaved(el.dataset.arg));
LLC.bindings.register('load-viz-saved',(e,el)=>loadVizSaved(el.dataset.arg));
LLC.bindings.register('rename-saved',(e,el)=>renameSaved(el.dataset.arg));
LLC.bindings.register('refresh-saved',(e,el)=>refreshSaved(el.dataset.arg));
LLC.bindings.register('delete-saved',(e,el)=>deleteSaved(el.dataset.arg));
LLC.bindings.register('delete-viz-saved',(e,el)=>deleteVizSaved(el.dataset.arg));
