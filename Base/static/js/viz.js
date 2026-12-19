/*
 * Visualization feature: author bibliography и visualization UI (LLC-069).
 *
 * Механически перенесено из legacy bundle app.js:
 * - viz state (master list/filters/undo/drag) и author parsing start;
 * - results loading, filters, cards render, view modes (grid/list);
 * - card delete/undo с undo bar;
 * - drag&drop переупорядочивание;
 * - viz save/load/delete integration.
 *
 * Function declarations остаются глобальными — поведение не изменено.
 * DoD: формат сохранённых визуализаций не затронут — save/load payloads
 * перенесены verbatim, старые записи открываются.
 */

/* ===== VISUALIZATION ===== */
let vizBooks=[];          // master list (mutable — delete/reorder changes it)
let vizFiltered=[];       // after filters
let vizAuthorName='';
let vizSourceUrl='';
let vizSaveId=null;
let vizViewMode='grid';
let vizUndoStack=[];      // {book, index}
let vizUndoTimer=null;
let _vizDrag=null;
let vizWithSeries=true;   // собраны ли результаты с догрузкой серий

/* Определение признака «с сериями»: явный ключ результатов/сохранения
   в приоритете; для старых записей без ключа — эвристика по наличию
   непустых серий хотя бы у одной книги */
function resolveWithSeries(data,books){
    if(typeof data.with_series==='boolean')return data.with_series;
    return (books||[]).some(b=>b.series&&b.series.trim());
}

/* Видимость серийных контролов и бейджа в зависимости от vizWithSeries */
function applyVizSeriesVisibility(){
    const selS=document.getElementById('viz-filter-series');
    if(selS){
        selS.style.display=vizWithSeries?'':'none';
        if(!vizWithSeries)selS.value='';
    }
    const sort=document.getElementById('viz-sort');
    if(sort){
        const opt=[...sort.options].find(o=>o.value==='series');
        if(opt)opt.hidden=!vizWithSeries;
        if(!vizWithSeries&&sort.value==='series')sort.value='default';
    }
    const badge=document.getElementById('viz-series-badge');
    if(badge){
        badge.style.display='';
        badge.textContent=vizWithSeries?'с сериями':'без серий';
        badge.classList.toggle('viz-badge-off',!vizWithSeries);
    }
    const search=document.getElementById('viz-filter-title');
    if(search){
        search.placeholder=vizWithSeries
            ?'Поиск по названию, году, автору или серии...'
            :'Поиск по названию, году или автору...';
    }
}

function startAuthorParsing(){
    const url=document.getElementById('viz-url-input').value.trim();
    const err=document.getElementById('error-msg');err.textContent='';
    if(!url||!url.includes('livelib.ru/author/')){err.textContent='Введите корректную ссылку на страницу автора LiveLib';return}
    const seriesCb=document.getElementById('viz-with-series');
    const withSeries=!seriesCb||seriesCb.checked;
    try{localStorage.setItem('llc-viz-with-series',withSeries?'1':'0')}catch(e){}
    currentMode='viz';vizSaveId=null;
    disableInputs(true);
    resetTerminal();
    LLC.api.parseAuthor({url,with_series:withSeries})
    .then(data=>{
        if(data.error){err.textContent=data.error;disableInputs(false);return}
        currentTaskId=data.task_id;showScreen('screen-terminal');startStream(data.task_id);
    }).catch(()=>{err.textContent='Ошибка подключения';disableInputs(false)});
}

/* Восстановление запомненного выбора «собирать серии» при загрузке */
(function(){
    try{
        const saved=localStorage.getItem('llc-viz-with-series');
        if(saved!==null){
            const cb=document.getElementById('viz-with-series');
            if(cb)cb.checked=saved==='1';
        }
    }catch(e){}
})();

function loadVizResults(taskId){
    LLC.api.taskResults(taskId).then(data=>{
        vizBooks=data.books||[];
        vizAuthorName=data.author_name||'';
        vizSourceUrl=data.source_url||'';
        vizSaveId=null;
        vizWithSeries=resolveWithSeries(data,vizBooks);
        disableInputs(false);
        document.getElementById('viz-title').textContent=vizAuthorName?('Автор: '+vizAuthorName):'Автор';
        applyVizSeriesVisibility();
        updateVizSaveButton(false);
        populateVizFilters();
        applyVizFilters();
        showScreen('screen-viz');
        // Save to history
        try{
            const h=getHistory();
            h.unshift({url:vizSourceUrl,mode:'viz',label:vizAuthorName||'Автор',count:vizBooks.length,date:new Date().toLocaleDateString('ru')});
            while(h.length>10)h.pop();
            localStorage.setItem('llc-history',JSON.stringify(h));
        }catch(e){}
    });
}

function populateVizFilters(){
    const ps=new Set();
    vizBooks.forEach(b=>{if(b.publisher)ps.add(b.publisher)});
    const sel=document.getElementById('viz-filter-publisher');
    sel.innerHTML='<option value="">Все издательства</option>';
    [...ps].sort().forEach(p=>{sel.innerHTML+=`<option value="${escHtml(p)}">${escHtml(p)}</option>`});
    // серии: книга может входить в несколько серий через запятую —
    // фильтр предлагает каждую отдельно
    const ss=new Set();
    vizBooks.forEach(b=>{
        if(!b.series)return;
        b.series.split(',').forEach(s=>{const v=s.trim();if(v)ss.add(v)});
    });
    const selS=document.getElementById('viz-filter-series');
    if(selS){
        selS.innerHTML='<option value="">Все серии</option>';
        [...ss].sort((a,b)=>a.localeCompare(b,'ru')).forEach(s=>{selS.innerHTML+=`<option value="${escHtml(s)}">${escHtml(s)}</option>`});
    }
    document.getElementById('viz-sort').value='default';
    document.getElementById('viz-filter-title').value='';
    document.getElementById('viz-filter-vol').checked=false;
    document.getElementById('viz-filter-anth-hide').checked=true;
    document.getElementById('viz-filter-anth').checked=false;
    document.getElementById('viz-filter-coll').checked=false;
}

/* Взаимоисключающие фильтры: «скрыть антологии» и «антологии сверху»
   не имеют смысла одновременно — включение одного снимает другой */
function syncAnthologyFilters(changedId){
    const hide=document.getElementById('viz-filter-anth-hide');
    const top=document.getElementById('viz-filter-anth');
    if(!hide||!top)return;
    if(changedId==='viz-filter-anth-hide'&&hide.checked)top.checked=false;
    if(changedId==='viz-filter-anth'&&top.checked)hide.checked=false;
}

function applyVizFilters(){
    const sort=document.getElementById('viz-sort').value;
    const pub=document.getElementById('viz-filter-publisher').value;
    const q=document.getElementById('viz-filter-title').value.trim().toLowerCase();
    const volTop=document.getElementById('viz-filter-vol').checked;
    const anthHide=document.getElementById('viz-filter-anth-hide').checked;
    const anthTop=document.getElementById('viz-filter-anth').checked;
    const collTop=document.getElementById('viz-filter-coll').checked;
    const favOnly=document.getElementById('viz-filter-fav')?.checked||false;
    let eds=vizBooks.map((b,i)=>({...b,_vizIdx:i}));
    if(anthHide)eds=eds.filter(b=>!b.is_anthology);
    if(pub)eds=eds.filter(b=>b.publisher===pub);
    const ser=document.getElementById('viz-filter-series')?.value||'';
    // серия книги — список через запятую: точное совпадение одного из значений
    if(ser)eds=eds.filter(b=>(b.series||'').split(',').map(s=>s.trim()).includes(ser));
    if(q)eds=eds.filter(b=>(b.title||'').toLowerCase().includes(q)||(b.year&&String(b.year).includes(q))
        ||(b.authors||[]).some(a=>a.toLowerCase().includes(q))
        ||(b.series||'').toLowerCase().includes(q));
    if(favOnly)eds=eds.filter(b=>isFavorite(b.url));
    const sortFn=sort==='year-asc'?(a,b)=>(+(a.year)||9999)-(+(b.year)||9999)
        :sort==='year-desc'?(a,b)=>(+(b.year)||0)-(+(a.year)||0)
        :sort==='title'?(a,b)=>(a.title||'').localeCompare(b.title||'','ru',{numeric:true})
        :sort==='publisher'?(a,b)=>(a.publisher||'').localeCompare(b.publisher||'','ru',{numeric:true})
        // книги без серии — в конец при сортировке по серии
        :sort==='series'?(a,b)=>{
            const sa=a.series||'',sb=b.series||'';
            if(sa&&!sb)return -1;
            if(!sa&&sb)return 1;
            return sa.localeCompare(sb,'ru',{numeric:true});
        }
        :null;
    if(sortFn)eds.sort(sortFn);
    /* Group pinned categories on top (order: volumes, anthologies, collections, rest) */
    if(volTop||anthTop||collTop){
        const pinned=[];
        const rest=[];
        eds.forEach(b=>{
            if((volTop&&b.is_volume)||(anthTop&&b.is_anthology)||(collTop&&b.is_collection))pinned.push(b);
            else rest.push(b);
        });
        eds=[...pinned,...rest];
    }
    vizFiltered=eds;
    renderVizCards();
}

function renderVizCards(){
    const body=document.getElementById('viz-body');
    body.innerHTML='';
    const volCount=vizBooks.filter(b=>b.is_volume).length;
    const anthCount=vizBooks.filter(b=>b.is_anthology).length;
    const collCount=vizBooks.filter(b=>b.is_collection).length;
    const pubCount=new Set(vizBooks.filter(b=>b.publisher).map(b=>b.publisher)).size;
    let statsHtml=`Всего: <b>${vizBooks.length}</b> книг &middot; Издательств: <b>${pubCount}</b>`;
    if(volCount)statsHtml+=` &middot; Многотомников: <b>${volCount}</b>`;
    if(anthCount)statsHtml+=` &middot; Антологий: <b>${anthCount}</b>`;
    if(collCount)statsHtml+=` &middot; Сборников: <b>${collCount}</b>`;
    if(vizFiltered.length!==vizBooks.length)statsHtml+=` &middot; Показано: <b>${vizFiltered.length}</b>`;
    document.getElementById('viz-stats').innerHTML=statsHtml;

    if(!vizFiltered.length){body.innerHTML='<p class="u-dim">Ничего не найдено</p>';return}
    vizFiltered.forEach((b,fi)=>{
        const cover=b.cover?`<img src="${escHtml(b.cover)}" alt="" loading="lazy">`:LLC.ui.dt.noCover('no-cover-viz','');
        let badges='';
        if(b.is_volume)badges+='<span class="vol-badge">\u{1F4DA} Многотомник?</span>';
        if(b.is_anthology)badges+='<span class="vol-badge" style="background:#e8d5f5;color:#6b21a8">\u{1F465} Антология</span>';
        if(b.is_collection)badges+='<span class="vol-badge" style="background:#d5eef5;color:#0e7490">\u{1F4D6} Сборник</span>';
        const fav=isFavorite(b.url);
        const starCls=fav?'viz-fav-btn active':'viz-fav-btn';
        body.insertAdjacentHTML('beforeend',`<div class="viz-card" data-fi="${fi}" data-vi="${b._vizIdx}">
            <div class="viz-card-actions"><button class="${starCls}" data-action="toggle-favorite" data-arg="${escHtml(b.url)}" title="${fav?'Убрать из избранного':'В избранное'}">&#9733;</button><button class="viz-card-del" data-action="viz-delete-card" data-arg="${b._vizIdx}" title="Удалить">&times;</button></div>
            <div class="viz-card-cover">${cover}</div>
            <div class="viz-card-body">
                <div class="viz-card-title">${escHtml(stripAuthor(b.title))}</div>
                ${vizAuthorsHtml(b.authors,vizAuthorName)}
                <div class="viz-card-meta">${b.year||''}${b.publisher?' · '+escHtml(b.publisher):''}</div>
                ${b.series?`<div class="viz-card-series" title="${escHtml(b.series)}">Серия: ${escHtml(b.series)}</div>`:''}
                ${badges}
                <div class="viz-card-links"><a class="viz-card-link" href="${escHtml(b.url)}" target="_blank" data-action="noop">LiveLib &#8599;</a><a class="viz-card-link" href="#" data-action="goto-content-url" data-arg="${escHtml(b.url)}" style="color:#e67e22" title="Заполнить содержание этой книги">Содержание &#9998;</a></div>
            </div>
        </div>`);
    });
    initVizDragDrop();
}

/* Авторы книги на карточке отдельным списком в порядке LiveLib.
   Собираемый автор (страница которого разбирается) из списка исключается —
   он и так общий для всех карточек; остаются другие авторы сборника.
   В списке книг автора LiveLib отдаёт всех авторов сборника в том же
   порядке, что и на странице книги, — дозагрузка страниц книг не нужна. */
function vizAuthorsHtml(authors,mainName){
    const list=(authors||[]).filter(Boolean);
    if(!list.length)return '';
    const norm=s=>String(s||'').toLowerCase().replace(/ё/g,'е').replace(/\s+/g,' ').trim();
    const main=norm(mainName);
    const others=main?list.filter(a=>norm(a)!==main):list;
    if(!others.length)return '';
    const label=others.length<list.length?'Другие авторы':(list.length>1?'Авторы':'Автор');
    const count=others.length>2?` (${others.length})`:'';
    return `<div class="viz-card-authors"><span class="viz-authors-label">${label}${count}:</span> ${others.map(a=>escHtml(a)).join(', ')}</div>`;
}

function setVizView(mode){
    vizViewMode=mode;
    const body=document.getElementById('viz-body');
    body.classList.remove('view-grid','view-large','view-list');
    body.classList.add('view-'+mode);
    document.querySelectorAll('.viz-view-btn').forEach(b=>b.classList.toggle('active',b.dataset.view===mode));
}

/* Viz delete + undo */
function vizDeleteCard(vizIdx){
    const idx=vizBooks.findIndex((_,i)=>i===vizIdx);
    if(idx<0)return;
    const removed=vizBooks.splice(idx,1)[0];
    vizUndoStack.push({book:removed,index:idx});
    applyVizFilters();
    showUndoBar(`«${(removed.title||'').slice(0,30)}» удалена`);
}
function vizUndo(){
    if(!vizUndoStack.length)return;
    const{book,index}=vizUndoStack.pop();
    vizBooks.splice(index,0,book);
    applyVizFilters();
    hideUndoBar();
}
function showUndoBar(text){
    document.getElementById('undo-text').textContent=text;
    const bar=document.getElementById('undo-bar');bar.classList.remove('hidden');
    if(vizUndoTimer)clearTimeout(vizUndoTimer);
    vizUndoTimer=setTimeout(()=>{hideUndoBar()},6000);
}
function hideUndoBar(){
    document.getElementById('undo-bar').classList.add('hidden');
    if(vizUndoTimer){clearTimeout(vizUndoTimer);vizUndoTimer=null}
}

/* Viz drag & drop: сортировка карточек через общий LLC.ui.sortable
   (placeholder + FLIP, учёт zoom, автопрокрутка экрана) */
function initVizDragDrop(){
    const grid=document.getElementById('viz-body');
    if(!grid||!window.LLC||!LLC.ui)return;
    LLC.ui.sortable(grid,{
        item:'.viz-card',
        ignore:'a,button,input,select',
        onDrop:function(cardEls){
            // порядок из DOM фиксируется в master-массиве без полного перерендера
            const finalVis=cardEls.map(c=>+c.dataset.vi);
            const origVis=vizFiltered.map(b=>b._vizIdx);
            if(JSON.stringify(finalVis)===JSON.stringify(origVis))return;
            const filteredSlots=origVis.slice().sort((a,b)=>a-b);
            const bookMap=new Map();vizBooks.forEach((b,i)=>bookMap.set(i,b));
            const newBooks=[...vizBooks];
            for(let i=0;i<finalVis.length;i++){newBooks[filteredSlots[i]]=bookMap.get(finalVis[i])}
            vizBooks=newBooks;
            // индексы карточек после перестановки соответствуют слотам master-массива
            cardEls.forEach((c,i)=>{c.dataset.vi=filteredSlots[i];c.dataset.fi=i});
            vizFiltered=filteredSlots.map(vi=>({...vizBooks[vi],_vizIdx:vi}));
            cardEls.forEach((c,i)=>{const del=c.querySelector('.viz-card-del');if(del)del.dataset.arg=filteredSlots[i]});
            updateVizSaveButton(false);
        }
    });
}

/* Viz save/load */
function updateVizSaveButton(saved){
    const btn=document.getElementById('btn-viz-save');
    if(saved){btn.classList.add('saved');btn.innerHTML='&#10003; Сохранено'}
    else{btn.classList.remove('saved');btn.innerHTML='Сохранить'}
}
function openVizSaveDialog(){
    const inp=document.getElementById('save-name-input');
    inp.value=vizAuthorName?(vizAuthorName+' — автор'):'';
    inp.placeholder='Например: Некрасов — бумажные книги';
    document.getElementById('save-dialog').classList.add('active');
    // Override confirmSave temporarily for viz
    window._vizSaveMode=true;
    setTimeout(()=>{inp.focus();if(inp.value)inp.select()},100);
}
function vizConfirmSave(){
    const name=document.getElementById('save-name-input').value.trim();
    if(!name){document.getElementById('save-name-input').style.borderColor='var(--red)';return}
    document.getElementById('save-name-input').style.borderColor='';
    const body={name,author_name:vizAuthorName,source_url:vizSourceUrl,books:vizBooks,with_series:vizWithSeries};
    if(vizSaveId)body.id=vizSaveId;
    LLC.api.saveViz(body)
    .then(data=>{
        if(data.error){showToastError(data.error);return}
        vizSaveId=data.id;
        document.getElementById('save-dialog').classList.remove('active');
        updateVizSaveButton(true);
    });
}

function loadVizSaved(id){
    LLC.api.loadViz(id).then(data=>{
        if(data.error)return;
        vizBooks=data.books||[];
        vizAuthorName=data.author_name||'';
        vizSourceUrl=data.source_url||'';
        vizSaveId=data.id;
        vizWithSeries=resolveWithSeries(data,vizBooks);
        document.getElementById('viz-title').textContent=vizAuthorName?('Автор: '+vizAuthorName):'Автор';
        applyVizSeriesVisibility();
        updateVizSaveButton(true);
        populateVizFilters();
        applyVizFilters();
        showScreen('screen-viz');
    });
}
function deleteVizSaved(id){
    if(!confirm('Удалить сохранённый результат?'))return;
    LLC.api.deleteViz(id).then(()=>loadSavedList());
}

// LLC-075 bindings: делегированные обработчики динамической разметки
LLC.bindings.register('toggle-favorite',(e,el)=>toggleFavorite(el.dataset.arg));
LLC.bindings.register('viz-delete-card',(e,el)=>vizDeleteCard(parseInt(el.dataset.arg,10)));
LLC.bindings.register('goto-content-url',(e,el)=>{e.preventDefault();goToContentWithUrl(el.dataset.arg);});
