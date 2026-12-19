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

function startAuthorParsing(){
    const url=document.getElementById('viz-url-input').value.trim();
    const err=document.getElementById('error-msg');err.textContent='';
    if(!url||!url.includes('livelib.ru/author/')){err.textContent='Введите корректную ссылку на страницу автора LiveLib';return}
    currentMode='viz';vizSaveId=null;
    disableInputs(true);
    resetTerminal();
    LLC.api.parseAuthor({url})
    .then(data=>{
        if(data.error){err.textContent=data.error;disableInputs(false);return}
        currentTaskId=data.task_id;showScreen('screen-terminal');startStream(data.task_id);
    }).catch(()=>{err.textContent='Ошибка подключения';disableInputs(false)});
}

function loadVizResults(taskId){
    LLC.api.taskResults(taskId).then(data=>{
        vizBooks=data.books||[];
        vizAuthorName=data.author_name||'';
        vizSourceUrl=data.source_url||'';
        vizSaveId=null;
        disableInputs(false);
        document.getElementById('viz-title').textContent=vizAuthorName?('Автор: '+vizAuthorName):'Автор';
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
    if(q)eds=eds.filter(b=>(b.title||'').toLowerCase().includes(q)||(b.year&&String(b.year).includes(q)));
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
        const cover=b.cover?`<img src="${escHtml(b.cover)}" alt="${escHtml(b.title)}" loading="lazy">`:`<span class="no-cover-viz">\u{1F4DA}</span>`;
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
                ${(b.authors&&b.authors.length)?`<div class="viz-card-authors">${b.authors.map(a=>escHtml(a)).join(', ')}</div>`:''}
                <div class="viz-card-meta">${b.year||''}${b.publisher?' · '+escHtml(b.publisher):''}</div>
                ${badges}
                <div class="viz-card-links"><a class="viz-card-link" href="${escHtml(b.url)}" target="_blank" data-action="noop">LiveLib &#8599;</a><a class="viz-card-link" href="#" data-action="goto-content-url" data-arg="${escHtml(b.url)}" style="color:#e67e22" title="Заполнить содержание этой книги">Содержание &#9998;</a></div>
            </div>
        </div>`);
    });
    initVizDragDrop();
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

/* Viz drag & drop — placeholder-based with FLIP animation */
function initVizDragDrop(){
    const grid=document.getElementById('viz-body');
    let dragEl=null,cloneEl=null,placeholder=null,offX=0,offY=0,didMove=false;

    function getCards(){return [...grid.querySelectorAll('.viz-card:not(.viz-clone)')];}

    grid.addEventListener('mousedown',function(e){
        const card=e.target.closest('.viz-card');
        if(!card||e.target.closest('a,button,.viz-card-del,.viz-fav-btn')||e.button!==0)return;
        e.preventDefault();
        dragEl=card;
        const r=card.getBoundingClientRect();
        offX=e.clientX-r.left;offY=e.clientY-r.top;
        didMove=false;
        document.addEventListener('mousemove',onMove);
        document.addEventListener('mouseup',onUp);
    });

    function onMove(e){
        if(!dragEl)return;
        if(!cloneEl){
            const dx=Math.abs(e.clientX-(offX+dragEl.getBoundingClientRect().left));
            const dy=Math.abs(e.clientY-(offY+dragEl.getBoundingClientRect().top));
            if(dx<4&&dy<4)return;
            const r=dragEl.getBoundingClientRect();
            // Create floating clone
            cloneEl=dragEl.cloneNode(true);
            cloneEl.classList.add('viz-clone');
            Object.assign(cloneEl.style,{position:'fixed',zIndex:'999',pointerEvents:'none',
                width:r.width+'px',height:r.height+'px',left:r.left+'px',top:r.top+'px',
                opacity:'.9',transition:'none',margin:'0'});
            document.body.appendChild(cloneEl);
            // Create placeholder (takes the original card's place)
            placeholder=document.createElement('div');
            placeholder.classList.add('viz-drop-placeholder');
            placeholder.style.width=r.width+'px';
            placeholder.style.height=r.height+'px';
            dragEl.parentNode.insertBefore(placeholder,dragEl);
            dragEl.classList.add('dragging-viz');
            dragEl.style.display='none';
            document.body.classList.add('viz-dragging');
        }
        cloneEl.style.left=(e.clientX-offX)+'px';
        cloneEl.style.top=(e.clientY-offY)+'px';

        // Find which card we're hovering over
        const allCards=getCards().filter(c=>c!==dragEl);
        let insertBefore=null;
        for(let i=0;i<allCards.length;i++){
            const r=allCards[i].getBoundingClientRect();
            const cx=r.left+r.width/2,cy=r.top+r.height/2;
            if(e.clientX>=r.left&&e.clientX<r.right&&e.clientY>=r.top&&e.clientY<r.bottom){
                insertBefore=(e.clientX<cx||e.clientY<cy)?allCards[i]:allCards[i].nextElementSibling;
                break;
            }
        }
        if(!insertBefore)insertBefore=null;

        // Move placeholder with FLIP
        const currentNext=placeholder.nextElementSibling;
        if(insertBefore===currentNext&&insertBefore!==placeholder)return;
        if(insertBefore===placeholder)return;

        didMove=true;
        // FLIP: save old positions
        const rects=new Map();
        allCards.forEach(c=>rects.set(c,c.getBoundingClientRect()));
        const pRect=placeholder.getBoundingClientRect();
        rects.set(placeholder,pRect);

        // Move placeholder in DOM
        if(insertBefore)grid.insertBefore(placeholder,insertBefore);
        else grid.appendChild(placeholder);

        // FLIP: animate
        const allEls=[...allCards,placeholder];
        allEls.forEach(c=>{
            if(!rects.has(c))return;
            const oldR=rects.get(c),newR=c.getBoundingClientRect();
            const ddx=oldR.left-newR.left,ddy=oldR.top-newR.top;
            if(Math.abs(ddx)>0.5||Math.abs(ddy)>0.5){
                c.style.transform=`translate(${ddx}px,${ddy}px)`;
                c.style.transition='none';
                requestAnimationFrame(()=>{requestAnimationFrame(()=>{
                    c.style.transition='transform .15s ease';
                    c.style.transform='';
                })});
            }
        });
    }

    function onUp(){
        document.removeEventListener('mousemove',onMove);
        document.removeEventListener('mouseup',onUp);
        document.body.classList.remove('viz-dragging');
        if(cloneEl){cloneEl.remove();cloneEl=null}
        if(!dragEl)return;
        if(placeholder&&didMove){
            // Put the real card where the placeholder is
            placeholder.parentNode.insertBefore(dragEl,placeholder);
        }
        dragEl.classList.remove('dragging-viz');
        dragEl.style.display='';
        if(placeholder){placeholder.remove();placeholder=null}
        if(didMove){
            // Read new order from DOM, commit to master array (NO full re-render)
            const finalVis=[...grid.querySelectorAll('.viz-card:not(.viz-clone)')].map(c=>+c.dataset.vi);
            const origVis=vizFiltered.map(b=>b._vizIdx);
            if(JSON.stringify(finalVis)!==JSON.stringify(origVis)){
                const filteredSlots=origVis.slice().sort((a,b)=>a-b);
                const bookMap=new Map();vizBooks.forEach((b,i)=>bookMap.set(i,b));
                const newBooks=[...vizBooks];
                for(let i=0;i<finalVis.length;i++){newBooks[filteredSlots[i]]=bookMap.get(finalVis[i])}
                vizBooks=newBooks;
                // Update vizFiltered in-place to match new DOM order
                vizFiltered=finalVis.map(vi=>{
                    const b=vizBooks[vi]||vizBooks.find((_,j)=>j===vi);
                    return b?{...b,_vizIdx:vi}:null;
                }).filter(Boolean);
                updateVizSaveButton(false);
            }
        }
        dragEl=null;didMove=false;
    }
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
    const body={name,author_name:vizAuthorName,source_url:vizSourceUrl,books:vizBooks};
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
        document.getElementById('viz-title').textContent=vizAuthorName?('Автор: '+vizAuthorName):'Автор';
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
