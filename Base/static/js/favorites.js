/*
 * Favorites feature: localStorage-based favorites UI (LLC-070).
 *
 * Ключ `llc-favs` и формат записей не изменены — существующие favorites
 * пользователей полностью совместимы (DoD).
 */

/* ===== FAVORITES ===== */
let favBooks=[];
let favFiltered=[];
function getFavorites(){
    try{return JSON.parse(localStorage.getItem('llc-favs')||'[]')}catch(e){return[]}
}
function saveFavorites(arr){
    try{localStorage.setItem('llc-favs',JSON.stringify(arr))}catch(e){}
}
function isFavorite(url){
    return getFavorites().some(b=>b.url===url);
}
function toggleFavorite(url){
    let favs=getFavorites();
    const idx=favs.findIndex(b=>b.url===url);
    if(idx>=0){
        favs.splice(idx,1);
    }else{
        // Find book in current vizBooks
        const book=vizBooks.find(b=>b.url===url);
        if(book){
            const clean={url:book.url,title:book.title,year:book.year||'',publisher:book.publisher||'',cover:book.cover||'',authors:book.authors||[],is_volume:!!book.is_volume,is_anthology:!!book.is_anthology,is_collection:!!book.is_collection};
            favs.push(clean);
        }
    }
    saveFavorites(favs);
    if(document.getElementById('screen-viz').classList.contains('active'))renderVizCards();
    if(document.getElementById('screen-favs').classList.contains('active')){favBooks=getFavorites();populateFavFilters();applyFavFilters()}
}
function removeFavorite(url){
    let favs=getFavorites();
    const idx=favs.findIndex(b=>b.url===url);
    if(idx>=0)favs.splice(idx,1);
    saveFavorites(favs);
    favBooks=getFavorites();
    populateFavFilters();
    applyFavFilters();
}
function showFavsScreen(){
    favBooks=getFavorites();
    populateFavFilters();
    applyFavFilters();
    showScreen('screen-favs');
}
function populateFavFilters(){
    const ps=new Set();
    favBooks.forEach(b=>{if(b.publisher)ps.add(b.publisher)});
    const sel=document.getElementById('fav-filter-publisher');
    const cur=sel.value;
    sel.innerHTML='<option value="">Все издательства</option>';
    [...ps].sort().forEach(p=>{sel.insertAdjacentHTML('beforeend',`<option value="${escHtml(p)}">${escHtml(p)}</option>`)});
    sel.value=cur;
}
function applyFavFilters(){
    let eds=favBooks.map((b,i)=>({...b,_favIdx:i}));
    const pub=document.getElementById('fav-filter-publisher').value;
    const q=(document.getElementById('fav-filter-title').value||'').toLowerCase().replace('ё','е');
    if(pub)eds=eds.filter(b=>b.publisher===pub);
    if(q)eds=eds.filter(b=>{
        const t=((b.title||'')+(b.year||'')).toLowerCase().replace('ё','е');
        return t.includes(q);
    });
    const sort=document.getElementById('fav-sort').value;
    if(sort==='year-asc')eds.sort((a,b)=>(parseInt(a.year)||0)-(parseInt(b.year)||0));
    else if(sort==='year-desc')eds.sort((a,b)=>(parseInt(b.year)||0)-(parseInt(a.year)||0));
    else if(sort==='title')eds.sort((a,b)=>(a.title||'').localeCompare(b.title||'','ru'));
    else if(sort==='publisher')eds.sort((a,b)=>(a.publisher||'').localeCompare(b.publisher||'','ru'));
    favFiltered=eds;
    renderFavCards();
}
function renderFavCards(){
    const body=document.getElementById('fav-body');
    body.innerHTML='';
    const pubCount=new Set(favBooks.filter(b=>b.publisher).map(b=>b.publisher)).size;
    let statsHtml=`Всего: <b>${favBooks.length}</b> книг &middot; Издательств: <b>${pubCount}</b>`;
    if(favFiltered.length!==favBooks.length)statsHtml+=` &middot; Показано: <b>${favFiltered.length}</b>`;
    document.getElementById('fav-stats').innerHTML=statsHtml;
    if(!favFiltered.length){body.innerHTML='<p style="color:var(--text-dim)">Нет избранных книг. Добавьте из результатов &laquo;Автор&raquo; нажатием &#11088;</p>';return}
    favFiltered.forEach((b,fi)=>{
        const cover=b.cover?`<img src="${escHtml(b.cover)}" alt="${escHtml(b.title)}" loading="lazy">`:`<span class="no-cover-viz">\u{1F4DA}</span>`;
        body.insertAdjacentHTML('beforeend',`<div class="viz-card" data-fi="${fi}">
            <div class="viz-card-actions"><button class="viz-fav-btn active" data-action="remove-favorite" data-arg="${escHtml(b.url)}" title="Убрать из избранного">&#9733;</button></div>
            <div class="viz-card-cover">${cover}</div>
            <div class="viz-card-body">
                <div class="viz-card-title">${escHtml(stripAuthor(b.title))}</div>
                ${(b.authors&&b.authors.length)?`<div class="viz-card-authors">${b.authors.map(a=>escHtml(a)).join(', ')}</div>`:''}
                <div class="viz-card-meta">${b.year||''}${b.publisher?' · '+escHtml(b.publisher):''}</div>
                <div class="viz-card-links"><a class="viz-card-link" href="${escHtml(b.url)}" target="_blank" data-action="noop">LiveLib &#8599;</a><a class="viz-card-link" href="#" data-action="goto-content-url" data-arg="${escHtml(b.url)}" style="color:#e67e22">Содержание &#9998;</a></div>
            </div>
        </div>`);
    });
}

// LLC-075 bindings: делегированные обработчики динамической разметки
LLC.bindings.register('remove-favorite',(e,el)=>removeFavorite(el.dataset.arg));
