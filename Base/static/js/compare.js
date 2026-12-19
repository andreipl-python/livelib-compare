/*
 * Compare feature: режимы сравнения изданий и книг (LLC-068).
 *
 * Сюда механически перенесены из legacy bundle app.js:
 * - multi-URL input и parsing start (editions/books);
 * - results loading/render, filters/sorting, grouping;
 * - compare overlay (render, diff-only, column drag&drop);
 * - selection/fab и saved integration точки входа.
 *
 * Function declarations остаются глобальными (plain script) — inline handlers
 * и неперенесённые features разрешают их в runtime, поведение не изменено.
 * Shared state (allEditions/selectedSet/currentMode/…) пока принадлежит
 * app.js и используется здесь как глобальные переменные — ownership
 * уточняется по мере миграции остальных feature modules.
 */

/* ===== MULTI-URL INPUT ===== */
function addUrlRow(){
    const list=document.getElementById('urls-list');
    const count=list.children.length;
    if(count>=20)return;
    const row=document.createElement('div');
    row.className='url-row';
    row.innerHTML=`<span class="url-row-num">${count+1}</span><input type="text" class="book-url-input" placeholder="https://www.livelib.ru/book/..."><button class="btn-icon" data-action="remove-url-row" title="Удалить">&times;</button>`;
    list.appendChild(row);
    renumberUrls();
}
function removeUrlRow(btn){
    const list=document.getElementById('urls-list');
    if(list.children.length<=2)return;
    btn.closest('.url-row').remove();
    renumberUrls();
}
function renumberUrls(){
    document.querySelectorAll('#urls-list .url-row').forEach((r,i)=>{r.querySelector('.url-row-num').textContent=i+1});
}

/* ===== PARSING (editions) ===== */
function startParsing(){
    const url=document.getElementById('url-input').value.trim();
    const err=document.getElementById('error-msg');err.textContent='';
    if(!url||!url.includes('livelib.ru')){err.textContent='Введите корректную ссылку на LiveLib';return}
    if(!url.includes('/editions/')){err.textContent='Нужна ссылка на страницу изданий (содержит /editions/ в URL)';return}
    currentParseUrl=url;currentMode='editions';
    parseSaveId=null;currentSaveId=null;
    disableInputs(true);
    resetTerminal();
    LLC.api.parseEditions(url)
    .then(data=>{
        if(data.error){err.textContent=data.error;disableInputs(false);return}
        currentTaskId=data.task_id;showScreen('screen-terminal');startStream(data.task_id);
    }).catch(()=>{err.textContent='Ошибка подключения';disableInputs(false)});
}

/* ===== PARSING (books) ===== */
const RE_BOOK_URL=/^https?:\/\/(www\.)?livelib\.ru\/book\/\d+[\w-]*$/;
function startBooksParsing(){
    const err=document.getElementById('error-msg');err.textContent='';
    const inputs=document.querySelectorAll('.book-url-input');
    const urls=[];const bad=[];
    inputs.forEach((inp,i)=>{
        const v=inp.value.trim().split('?')[0].split('#')[0];
        if(!v)return;
        if(RE_BOOK_URL.test(v)){urls.push(v);inp.style.borderColor=''}
        else{bad.push(i+1);inp.style.borderColor='var(--red)'}
    });
    if(bad.length){err.textContent=`Некорректные ссылки (строки ${bad.join(', ')}). Формат: https://www.livelib.ru/book/1234567890-название`;return}
    if(urls.length<2){err.textContent='Введите минимум 2 ссылки на книги';return}
    currentParseUrl=JSON.stringify(urls);currentMode='books';
    parseSaveId=null;currentSaveId=null;
    disableInputs(true);
    resetTerminal();
    LLC.api.parseBooks(urls)
    .then(data=>{
        if(data.error){err.textContent=data.error;disableInputs(false);return}
        currentTaskId=data.task_id;showScreen('screen-terminal');startStream(data.task_id);
    }).catch(()=>{err.textContent='Ошибка подключения';disableInputs(false)});
}

function loadResults(taskId){
    // Close any open overlays before loading new results
    document.getElementById('compare-overlay').classList.remove('active');
    document.getElementById('modal-overlay').classList.remove('active');
    document.getElementById('save-dialog').classList.remove('active');
    LLC.api.taskResults(taskId).then(data=>{
        allEditions=data.editions||[];
        selectedSet.clear();updateFab();
        populateFilters();renderResults();showScreen('screen-results');
        document.getElementById('results-date').textContent='';
        disableInputs(false);
        const label=data.page_title||buildHistoryLabel(allEditions,currentMode);
        addToHistory(currentParseUrl,currentMode,allEditions.length,label);
        // Use parseSaveId (captured at parse start) to avoid race condition
        const sid=parseSaveId;parseSaveId=null;
        if(sid){
            currentSaveId=sid;
            LLC.api.saveComparison({id:sid,name:'',url:currentParseUrl,mode:currentMode,editions:allEditions})
            .then(d=>{if(!d.error)updateSaveButton(true)});
        }else{currentSaveId=null;updateSaveButton(false)}
    });
}
function buildHistoryLabel(editions,mode){
    if(!editions.length)return '';
    if(mode==='books'){
        return editions.slice(0,3).map(e=>(e.title||'').split(/[:.,(]/)[0].trim()).filter(Boolean).join(', ');
    }else{
        const t=(editions[0]?.title||'').split(/[:.,(]/)[0].trim();
        return t?(t+' — издания'):'';
    }
}
function updateSaveButton(isSaved){
    const btn=document.getElementById('btn-save');
    if(isSaved){btn.classList.add('saved');btn.innerHTML='&#10003; Сохранено'}
    else{btn.classList.remove('saved');btn.innerHTML='Сохранить'}
}

/* ===== FILTERS & SORTING ===== */
function populateFilters(){
    document.getElementById('sort-select').value='default';
    document.getElementById('filter-work').value='';
    const ps=new Set();
    allEditions.forEach(ed=>{if(ed.publisher)ps.add(ed.publisher)});
    const sel=document.getElementById('filter-publisher');
    sel.innerHTML='<option value="">Все издательства</option>';
    [...ps].sort().forEach(p=>{sel.innerHTML+=`<option value="${escHtml(p)}">${escHtml(p)}</option>`});
}
function applyFilters(){
    const sort=document.getElementById('sort-select').value;
    const pub=document.getElementById('filter-publisher').value;
    const work=document.getElementById('filter-work').value.trim().toLowerCase();
    if(sort==='default'&&!pub&&!work){renderResults();return}
    let eds=allEditions.map((ed,i)=>({...ed,_idx:i}));
    if(pub)eds=eds.filter(e=>e.publisher===pub);
    if(work)eds=eds.filter(e=>(e.contents||[]).some(c=>c.toLowerCase().includes(work)));
    if(sort==='year-asc')eds.sort((a,b)=>(+(a.year)||9999)-(+(b.year)||9999));
    else if(sort==='year-desc')eds.sort((a,b)=>(+(b.year)||0)-(+(a.year)||0));
    else if(sort==='contents-desc')eds.sort((a,b)=>(b.contents?.length||0)-(a.contents?.length||0));
    else if(sort==='contents-asc')eds.sort((a,b)=>(a.contents?.length||0)-(b.contents?.length||0));
    else if(sort==='publisher')eds.sort((a,b)=>(a.publisher||'').localeCompare(b.publisher||''));
    renderFlat(eds,work);
}
function renderFlat(eds,highlight){
    const body=document.getElementById('results-body');body.innerHTML='';
    if(!eds.length){body.innerHTML='<p class="u-dim">Ничего не найдено</p>';return}
    eds.forEach(ed=>{
        const cover=ed.cover?`<img src="${ed.cover}" alt="">`:`<span style="color:var(--text-dim);font-size:16px">\u{1F4DA}</span>`;
        const cnt=ed.contents?.length||0;
        const badge=cnt?`<span class="book-badge badge-green">${cnt} произв.</span>`:`<span class="book-badge badge-red">Нет данных</span>`;
        let hl='';
        if(highlight&&cnt){
            const found=(ed.contents||[]).filter(c=>c.toLowerCase().includes(highlight));
            if(found.length)hl=`<div style="font-size:11px;color:var(--accent);margin-top:2px">Найдено: ${found.slice(0,3).join(', ')}${found.length>3?' ...':''}</div>`;
        }
        const sel=selectedSet.has(ed._idx)?'selected-for-compare':'';
        body.insertAdjacentHTML('beforeend',`<div class="flat-card ${sel}" data-idx="${ed._idx}" data-action="flat-card-click" data-arg="${ed._idx}">
            <div class="card-checkbox" data-action="toggle-select" data-arg="${ed._idx}"><svg viewBox="0 0 24 24"><polyline points="20 6 9 17 4 12"/></svg></div>
            <div class="flat-card-cover">${cover}</div>
            <div class="flat-card-info"><div class="flat-card-title">${escHtml(stripAuthor(ed.title))}</div><div class="flat-card-meta">${ed.year||''}${ed.publisher?' · '+escHtml(ed.publisher):''}${ed.isbn?' · '+ed.isbn:''}</div>${hl}<a class="viz-card-link" href="${escHtml(ed.url)}" target="_blank" data-action="noop">LiveLib &#8599;</a></div>
            ${badge}
        </div>`);
    });
}

/* ===== RESULTS RENDERING ===== */
function renderResults(){
    const body=document.getElementById('results-body');body.innerHTML='';
    if(!allEditions.length){body.innerHTML='<p class="u-dim">Нет данных</p>';return}

    const groups={};const empty=[];
    allEditions.forEach((ed,i)=>{
        ed._idx=i;
        if(!ed.contents||!ed.contents.length){empty.push(ed)}
        else{const k=[...ed.contents].map(c=>c.toLowerCase()).sort().join('|||');if(!groups[k])groups[k]=[];groups[k].push(ed)}
    });

    const sorted=Object.entries(groups).sort((a,b)=>{
        if(b[1].length!==a[1].length)return b[1].length-a[1].length;
        return (b[1][0].contents?.length||0)-(a[1][0].contents?.length||0);
    });
    const largestKey=sorted.length?sorted[0][0]:null;
    let gn=0;

    // многоизданные группы идут по одной, а все одиночные уникальные
    // сливаются в общую секцию — иначе экран превращается в ленту
    // заголовков «Уникальное содержание · 1 издание»
    const multiGroups=[];
    const singles=[];
    sorted.forEach(([key,eds])=>{
        if(eds.length>1)multiGroups.push([key,eds]);
        else singles.push(eds[0]);
    });

    // хинт один раз на экран, а не в каждой группе
    body.insertAdjacentHTML('beforeend','<div class="u-dim" style="font-size:11px;margin-bottom:10px">Нажмите на карточку — подробности. Чекбокс — выбрать для сравнения.</div>');

    let firstMulti=true;
    multiGroups.forEach(([key,eds])=>{
        gn++;
        const isMajor=(key===largestKey&&eds.length>1);
        const type=isMajor?'same':'diff';
        const icon=isMajor?'&#10003;':'!';
        const title=isMajor?'Одинаковое содержание':'Группа — одинаковое';
        const sub=`${eds.length} ${ew(eds.length)} · ${eds[0].contents.length} произведений`;
        // раскрыта только главная группа — остальные свёрнуты для компактности
        body.insertAdjacentHTML('beforeend',groupHTML(gn,type,icon,title,sub,eds,firstMulti));
        firstMulti=false;
    });
    if(singles.length){
        gn++;
        const sub=`${singles.length} ${ew(singles.length)} — каждое со своим набором произведений`;
        // секция одиночных раскрыта, если это единственный содержательный блок
        body.insertAdjacentHTML('beforeend',groupHTML(gn,'diff','!','Различающееся содержание',sub,singles,!multiGroups.length));
    }
    if(empty.length){gn++;body.insertAdjacentHTML('beforeend',groupHTML(gn,'empty','&#10007;','Содержание не указано',`${empty.length} ${ew(empty.length)}`,empty,!multiGroups.length&&!singles.length))}

    document.querySelectorAll('.group-header').forEach(h=>h.addEventListener('click',()=>h.closest('.group-section').classList.toggle('open')));
}

function groupHTML(num,type,icon,title,subtitle,editions,openDefault=false){
    const cardsHTML=editions.map(ed=>{
        const cover=ed.cover?`<img src="${ed.cover}" alt="${ed.title}" loading="lazy">`:`<div class="no-cover">\u{1F4DA}</div>`;
        const cnt=ed.contents&&ed.contents.length;
        const badgeCls=type==='same'?'badge-green':type==='diff'?'badge-yellow':'badge-red';
        const badgeTxt=cnt?cnt+' произв.':'Нет данных';
        const selCls=selectedSet.has(ed._idx)?' selected-for-compare':'';
        return `<div class="book-card${selCls}" data-idx="${ed._idx}" data-action="card-click" data-arg="${ed._idx}">
            <div class="card-checkbox" data-action="toggle-select" data-arg="${ed._idx}"><svg viewBox="0 0 24 24"><polyline points="20 6 9 17 4 12"/></svg></div>
            <div class="book-cover">${cover}</div>
            <div class="book-info">
                <div class="book-title">${stripAuthor(ed.title)}</div>
                <div class="book-meta">${ed.year||''}${ed.publisher?' · '+ed.publisher:''}</div>
                <span class="book-badge ${badgeCls}">${badgeTxt}</span>
                <a class="viz-card-link" href="${escHtml(ed.url)}" target="_blank" data-action="noop">LiveLib &#8599;</a>
            </div>
        </div>`;
    }).join('');

    return `<div class="group-section group-${type}${openDefault?' open':''}">
        <div class="group-header">
            <div class="group-icon">${icon}</div>
            <div class="group-info"><div class="group-title">${title}</div><div class="group-subtitle">${subtitle}</div></div>
            <div class="group-chevron">&#9654;</div>
        </div>
        <div class="group-body">
            <div class="books-grid">${cardsHTML}</div>
        </div>
    </div>`;
}

function ew(n){if(n%10===1&&n%100!==11)return'издание';if([2,3,4].includes(n%10)&&![12,13,14].includes(n%100))return'издания';return'изданий'}

/* ===== SELECT / COMPARE ===== */
function toggleSelect(idx,cardEl){
    if(selectedSet.has(idx)){selectedSet.delete(idx);cardEl.classList.remove('selected-for-compare')}
    else{selectedSet.add(idx);cardEl.classList.add('selected-for-compare')}
    updateFab();
}
function cardClick(e,idx){if(e.target.closest('.card-checkbox'))return;showDetail(allEditions[idx])}
function flatCardClick(e,idx){if(e.target.closest('.card-checkbox'))return;showDetail(allEditions[idx])}
function updateFab(){
    const fg=document.getElementById('fab-group');const n=selectedSet.size;
    document.getElementById('fab-count').textContent=n;
    fg.classList.toggle('visible',n>=2);
}
function resetSelection(){
    selectedSet.clear();
    document.querySelectorAll('.selected-for-compare').forEach(el=>el.classList.remove('selected-for-compare'));
    updateFab();
}

/* ===== DETAIL MODAL ===== */
function showDetail(ed){
    const m=document.getElementById('modal-content');
    const cl=ed.contents&&ed.contents.length?`<ul class="contents-list">${ed.contents.map(c=>`<li>${c}</li>`).join('')}</ul>`:'<p class="no-contents">Содержание не указано на LiveLib</p>';
    m.innerHTML=`
        <h3>${ed.title}</h3>
        <div class="modal-meta">${ed.year||''}${ed.publisher?' · '+ed.publisher:''}${ed.isbn?' · ISBN: '+ed.isbn:''}</div>
        <h4 style="font-size:13px;margin-bottom:8px">Содержание:</h4>
        ${cl}
        <div style="display:flex;gap:8px;margin-top:14px;flex-wrap:wrap">
            <a href="${ed.url}" target="_blank" style="text-decoration:none;font-size:13px;padding:7px 16px;background:var(--accent);border-radius:8px;color:#fff;display:inline-flex;align-items:center">LiveLib &#8599;</a>
            <button data-action="set-copy-url" data-arg="source" data-arg2="${ed.url}" style="font-size:12px;padding:7px 12px;background:var(--surface3);border:1px solid var(--border);border-radius:8px;color:var(--text);cursor:pointer" title="Использовать как источник для копирования содержания">&#128203; Источник</button>
            <button data-action="set-copy-url" data-arg="target" data-arg2="${ed.url}" style="font-size:12px;padding:7px 12px;background:var(--surface3);border:1px solid var(--border);border-radius:8px;color:var(--text);cursor:pointer" title="Использовать как получатель для копирования содержания">&#128203; Получатель</button>
            <button class="modal-close" data-action="dismiss" data-target="modal-overlay">Закрыть</button>
        </div>`;
    document.getElementById('modal-overlay').classList.add('active');
}

/* ===== COMPARE MODAL ===== */
let compareData=null;
function freqClass(count,total){
    if(count>=total)return 'c-all';
    if(count===1)return 'c-one';
    if(count/total>0.5)return 'c-most';
    return 'c-some';
}
function openCompare(){
    if(selectedSet.size<2)return;
    const sel=[...selectedSet].map(i=>allEditions[i]);
    const total=sel.length;
    const union=new Set();
    sel.forEach(ed=>(ed.contents||[]).forEach(w=>union.add(w.toLowerCase())));
    const allWorks=[...union].sort();
    const sets=sel.map(ed=>new Set((ed.contents||[]).map(c=>c.toLowerCase())));
    // Подсчёт частоты каждого произведения
    const freq={};
    allWorks.forEach(w=>{freq[w]=sets.filter(s=>s.has(w)).length});
    const common=allWorks.filter(w=>freq[w]===total);
    compareData={sel,allWorks,sets,freq,total,common};
    document.getElementById('diff-only').checked=false;
    renderCompare(false);
    document.getElementById('compare-title').textContent=`Сравнение ${sel.length} изданий`;
    document.getElementById('compare-overlay').classList.add('active');
}
function renderCompare(diffOnly){
    const{sel,allWorks,sets,freq,total,common}=compareData;
    const works=diffOnly?allWorks.filter(w=>freq[w]<total):allWorks;
    const bd=document.getElementById('compare-body');
    bd.style.gridTemplateColumns=`repeat(${sel.length},1fr)`;
    let html='';
    sel.forEach((ed,i)=>{
        const s=sets[i];
        const coverImg=ed.cover?`<img src="${ed.cover}" alt="">`:''
        let items='';
        works.forEach((w,wi)=>{
            if(s.has(w)){
                const cls=freqClass(freq[w],total);
                const orig=(ed.contents||[]).find(c=>c.toLowerCase()===w)||w;
                const tag=total>2?` [${freq[w]}/${total}]`:'';
                // частота видна сразу, а не только в tooltip: для частичных
                // совпадений это ключевая информация сравнения
                const badge=(total>2&&freq[w]<total)?`<span class="c-freq">${freq[w]}/${total}</span>`:'';
                items+=`<div class="c-item ${cls}" data-row="${wi}" title="${orig}${tag}">${badge}${orig}</div>`;
            }else{
                items+=`<div class="c-item c-missing" data-row="${wi}">&mdash;</div>`;
            }
        });
        html+=`<div class="compare-col">
            <div class="compare-col-head">${coverImg}<div class="col-title">${ed.title}</div><div class="col-year">${ed.year||''}</div><a href="${ed.url}" target="_blank" style="display:inline-block;margin-top:3px;font-size:10px;color:var(--accent);text-decoration:none">LiveLib &#8599;</a></div>
            <div class="compare-col-body">${items}</div>
        </div>`;
    });
    bd.innerHTML=html;

    bd.querySelectorAll('.c-item').forEach(el=>{
        el.addEventListener('mouseenter',()=>{const r=el.dataset.row;bd.querySelectorAll(`.c-item[data-row="${r}"]`).forEach(c=>c.style.filter='brightness(1.4)')});
        el.addEventListener('mouseleave',()=>{const r=el.dataset.row;bd.querySelectorAll(`.c-item[data-row="${r}"]`).forEach(c=>c.style.filter='')});
    });
    initDragDrop();

    // Статистика по частотам
    const cAll=allWorks.filter(w=>freq[w]===total).length;
    const cOne=allWorks.filter(w=>freq[w]===1).length;
    const cPartial=allWorks.length-cAll-cOne;
    let footerHtml=`<div>Всего: <b>${allWorks.length}</b></div>
        <div>Во всех: <b>${cAll}</b></div>`;
    if(total>2) footerHtml+=`<div>В нескольких: <b style="color:#a287f2">${cPartial}</b></div>`;
    footerHtml+=`<div>Уникальных: <b style="color:var(--yellow)">${cOne}</b></div>`;
    document.getElementById('compare-footer').innerHTML=footerHtml;

    // Легенда (показываем при 3+ книгах)
    const leg=document.getElementById('compare-legend');
    if(total>2){
        leg.innerHTML=`
            <span class="legend-item"><span class="legend-dot legend-dot-all"></span>Во всех ${total}</span>
            <span class="legend-item"><span class="legend-dot legend-dot-most"></span>Больше половины</span>
            <span class="legend-item"><span class="legend-dot legend-dot-some"></span>Меньше половины</span>
            <span class="legend-item"><span class="legend-dot legend-dot-one"></span>Только в 1</span>
            <span class="legend-item"><span class="legend-dot legend-dot-miss"></span>Отсутствует</span>`;
        leg.style.display='flex';
    }else{
        leg.innerHTML='';leg.style.display='none';
    }
}

function goBack(){showScreen('screen-input');selectedSet.clear();updateFab();renderHistory();window.scrollTo({top:0,behavior:'smooth'})}

/* ===== DRAG & DROP (compare columns — pointer events) ===== */
let _colDrag=null;
function initDragDrop(){
    const body=document.getElementById('compare-body');
    body.querySelectorAll('.compare-col-head').forEach((head,idx)=>{
        head.onmousedown=function(e){
            if(e.button!==0)return;
            e.preventDefault();
            const col=head.closest('.compare-col');
            col.classList.add('dragging');
            document.body.classList.add('col-dragging');
            _colDrag={srcIdx:idx,tgtIdx:idx};
            document.addEventListener('mousemove',onColDragMove);
            document.addEventListener('mouseup',onColDragEnd);
        };
    });
}
function onColDragMove(e){
    if(!_colDrag)return;
    const body=document.getElementById('compare-body');
    const cols=[...body.querySelectorAll('.compare-col')];
    cols.forEach(c=>c.classList.remove('drag-over'));
    let tgt=_colDrag.srcIdx;
    for(let i=0;i<cols.length;i++){
        const r=cols[i].getBoundingClientRect();
        if(e.clientX>=r.left&&e.clientX<r.right){tgt=i;break}
    }
    _colDrag.tgtIdx=tgt;
    if(tgt!==_colDrag.srcIdx)cols[tgt].classList.add('drag-over');
}
function onColDragEnd(){
    document.removeEventListener('mousemove',onColDragMove);
    document.removeEventListener('mouseup',onColDragEnd);
    document.body.classList.remove('col-dragging');
    const body=document.getElementById('compare-body');
    if(body)body.querySelectorAll('.compare-col').forEach(c=>{c.classList.remove('dragging');c.classList.remove('drag-over')});
    if(!_colDrag)return;
    const{srcIdx,tgtIdx}=_colDrag;
    _colDrag=null;
    if(srcIdx===tgtIdx)return;
    const arr=compareData.sel;
    const[moved]=arr.splice(srcIdx,1);
    arr.splice(tgtIdx,0,moved);
    const setsArr=compareData.sets;
    const[movedSet]=setsArr.splice(srcIdx,1);
    setsArr.splice(tgtIdx,0,movedSet);
    renderCompare(document.getElementById('diff-only').checked);
}

// LLC-075 bindings: делегированные обработчики динамической разметки
LLC.bindings.register('flat-card-click',(e,el)=>flatCardClick(e,parseInt(el.dataset.arg,10)));
LLC.bindings.register('card-click',(e,el)=>cardClick(e,parseInt(el.dataset.arg,10)));
LLC.bindings.register('toggle-select',(e,el)=>toggleSelect(parseInt(el.dataset.arg,10),el.parentElement));
LLC.bindings.register('set-copy-url',(e,el)=>setCopyUrl(el.dataset.arg,el.dataset.arg2));
