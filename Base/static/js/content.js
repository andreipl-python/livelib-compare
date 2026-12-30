/*
 * Content feature: input/normalization/preview (LLC-071).
 *
 * Механически перенесено из legacy bundle app.js:
 * - выбор content widget (autofill/edit/copy) и copy url helpers;
 * - normalization input flow: paste → preview списка;
 * - inline editing items (title/translator/type), insertion/removal;
 * - drag&drop reorder списка;
 * - submission actions fill/copy.
 *
 * ВАЖНО: индексы строк `contentNormalizedItems` связаны с premod result
 * indices (LLC-072) — mapping перенесён verbatim, не изменять без
 * синхронизации premod модуля. Shared state остаётся в app.js.
 */

/* ===== CONTENT WIDGETS ===== */
let activeContentWidget=null;
function selectContentWidget(name){
    const widgets=['autofill','edit','copy'];
    if(activeContentWidget===name){
        activeContentWidget=null;
        widgets.forEach(n=>{
            document.getElementById('cw-card-'+n).classList.remove('active');
            document.getElementById('cw-form-'+n).style.display='none';
        });
        return;
    }
    activeContentWidget=name;
    widgets.forEach(n=>{
        const isActive=(n===name);
        document.getElementById('cw-card-'+n).classList.toggle('active',isActive);
        document.getElementById('cw-form-'+n).style.display=isActive?'':'none';
    });
}
function setCopyUrl(role,url){
    const field=role==='source'?'copy-source-url':'copy-target-url';
    document.getElementById(field).value=url;
    const label=role==='source'?'Источник':'Получатель';
    showToast(label+' подставлен: '+url.replace(/^https?:\/\/(www\.)?/,'').substring(0,40));
}
function goToCopyContent(sourceUrl,targetUrl){
    showScreen('screen-input');
    switchMode('content');
    selectContentWidget('copy');
    if(sourceUrl)document.getElementById('copy-source-url').value=sourceUrl;
    if(targetUrl)document.getElementById('copy-target-url').value=targetUrl;
}
/* ===== CONTENT FILL ===== */
let contentNormalizedItems=[];
let contentBookInfo=null;
let showTranslatorColPreview=false;
function normalizeContent(){
    const url=document.getElementById('content-url-input').value.trim();
    const worksText=document.getElementById('content-works-input').value.trim();
    const err=document.getElementById('error-msg');err.textContent='';
    if(!url||!url.includes('livelib.ru/book/')){err.textContent='Введите корректную ссылку на книгу LiveLib';return}
    if(!worksText){err.textContent='Введите список произведений';return}
    document.getElementById('btn-normalize-content').disabled=true;
    document.getElementById('btn-normalize-content').textContent='Обработка...';
    LLC.api.normalizeContent({text:worksText,url:url})
    .then(data=>{
        document.getElementById('btn-normalize-content').disabled=false;
        document.getElementById('btn-normalize-content').textContent='Подготовить список';
        if(data.error){err.textContent=data.error;return}
        contentNormalizedItems=data.items||[];
        contentBookInfo=data.book||null;
        if(!contentNormalizedItems.length){err.textContent='Список пуст после обработки';return}
        renderContentPreview();
        document.getElementById('content-widgets').style.display='none';
        document.getElementById('content-step-preview').style.display='';
    }).catch(()=>{
        document.getElementById('btn-normalize-content').disabled=false;
        document.getElementById('btn-normalize-content').textContent='Подготовить список';
        err.textContent='Ошибка подключения';
    });
}
// кнопка «Найти совпадения» активна только при выбранной книге:
// без ссылки поиск бессмыслен, а ошибка уходила в невидимый на этом шаге
// #error-msg — казалось, что кнопка «не работает» (замечание 28.12.2026)
/* повторное чтение после сбоя «сведения не прочитались» (2.1.2027):
   перечитывает и книгу, и список — правки таблицы пропадают, о чём честно
   спрашиваем; сбой почти всегда ситуативный (защита сайта, сеть) */
function contentRetryNormalize(){
    if(confirm('Перечитать книгу и список заново? Правки строк в таблице пропадут.'))normalizeContent();
}

function updateSearchBtnState(){
    const btn=document.getElementById('btn-start-search');
    if(!btn)return;
    const url=(document.getElementById('content-url-input')||{}).value||'';
    const ok=url.trim().includes('livelib.ru/book/');
    btn.disabled=!ok;
    btn.title=ok?'':'Сначала укажите ссылку на книгу LiveLib — над списком или на шаге «← К списку»';
}

/* шапка книги над таблицей предпросмотра: как в потоке fantlab —
   ссылка с переходом, название и авторы книги, кнопка смены.
   Без сведений от сервера рисуем минимум: та же ссылка из поля ввода
   (ручной ввод, сеть недоступна — работаем по ссылке архивариуса) */
function renderContentBookHeader(){
    const host=document.getElementById('content-book-header');
    if(!host)return;
    const url=(document.getElementById('content-url-input')||{}).value||'';
    if(!url.trim().includes('livelib.ru/book/')){host.innerHTML='';return}
    const b=contentBookInfo||{};
    const short=url.replace(/^https?:\/\/(www\.)?/,'').substring(0,60);
    const title=(b.title||'').trim();
    const authors=(b.authors||[]).filter(Boolean).join(', ');
    const meta=title
        ?'<span class="cbh-title">'+escHtml(title)+'</span>'
           +(authors?'<span class="cbh-authors"> · '+escHtml(authors)+'</span>':'')
        :'<span class="cbh-title c-dim">сведения о книге не прочитались — проверьте ссылку</span>'
           +((b.error||'').trim()?'<span class="cbh-err c-dim"> — '+escHtml(b.error)+'</span>':'')
           +' <button class="link-btn" data-action="content-retry-normalize" title="Перечитать страницу книги и список — правки строк в таблице пропадут">повторить</button>';
    // пины характеристик издания — как у книги, разрешённой по ISBN
    // в потоке fantlab-импорта (замечание пользователя 1.1.2027)
    const pins=(b.year?' <span class="cbh-pin">'+escHtml(b.year)+'</span>':'')
        +(b.publisher?' <span class="cbh-pin">'+escHtml(b.publisher)+'</span>':'')
        +(b.isbn?' <span class="cbh-pin cbh-isbn">ISBN '+escHtml(b.isbn)+'</span>':'');
    const swap='<button class="link-btn" data-action="content-back-to-input" title="Вернуться к вводу: вставить ссылку на другую книгу">сменить книгу</button>';
    host.innerHTML='<div class="content-book-header"><a href="'+escHtml(url)+'" target="_blank" class="cbh-link" title="Открыть книгу на LiveLib">'+escHtml(short)+' ↗</a> '+meta+pins+' '+swap+'</div>';
}

function renderContentPreview(){
    const tbl=document.getElementById('content-preview-table');
    const D=LLC.ui.dt;
    renderContentBookHeader();
    // колонка переводчика автоскрывается, когда пуста у всех строк — в многоавторских
    // сборниках переводчиков нет вовсе, а пустая колонка съедает ширину
    const anyTr=contentNormalizedItems.some(it=>(it.translator||'').trim());
    const showTr=anyTr||showTranslatorColPreview;
    let html=(!showTr?'<div class="tr-toggle"><button class="link-btn" data-action="toggle-translator-col-preview">переводчиков нет — показать колонку</button></div>':'')
        +'<table class="dt"><colgroup><col style="width:26px"><col style="width:46px"><col style="width:30%"><col>'
        +(showTr?'<col style="width:130px">':'')
        +'<col style="width:74px"><col style="width:200px"><col style="width:64px"></colgroup>'
        +'<thead><tr><th></th><th class="c-num">#</th><th>Оригинал</th><th>Поиск</th>'
        +(showTr?'<th>Переводчик</th>':'')
        +'<th>Страницы</th><th class="c-center">Тип</th><th></th></tr></thead><tbody>';
    contentNormalizedItems.forEach((it,i)=>{
        const type=D.typeOf(it);
        const raw=escHtml(it.search_title||it.title||'');
        const shown=!raw?'':type==='sep'?D.sep(raw):type==='text'?`<span class="c-dim">${raw}</span>`:`<span class="fw5">${raw}</span>`;
        const orig=escHtml(it.original||'');
        const warns=(it.warnings||[]).filter(Boolean);
        const warnHtml=warns.length?`<span class="warn-ico" title="${escHtml(warns.join('\n'))}">!</span>`:'';
        html+=`<tr class="t-${type}${type==='sep'||type==='text'?' row-service':''}${warns.length?' row-warn':''}" data-ci="${i}">`
            +D.grip('cnt-drag-handle','ci',i)
            +`<td class="c-num">${warnHtml}${i+1}</td>`
            +`<td class="c-dim c-clip" title="${orig}">${orig}</td>`
            +`<td id="cnt-cell-${i}" class="cell-edit" data-action="edit-content-item" data-arg="${i}" title="Изменить название для поиска">${D.editable(shown,'ввести название')}${type==='work'||type==='new'?contentAuthorLine(it,i):''}${type==='new'?D.newWorkFields(it,i):''}</td>`
            +(showTr?`<td id="cnt-tr-${i}" class="cell-edit c-dim" data-action="edit-translator" data-arg="${i}">${D.editable(escHtml(it.translator||''),null,it.translator?`<button class="tr-down" data-action="apply-translator-down" data-arg="${i}" title="Применить этого переводчика всем произведениям ниже включая эту строку" aria-label="Применить этого переводчика всем произведениям ниже">${LLC.ui.dt.icons.applyAll}</button>`:'')}</td>`:'')
            +`<td id="cnt-pg-${i}" class="cell-edit c-dim" data-action="edit-pages" data-arg="${i}" title="Страницы в сборнике, например 9-10">${D.editable(escHtml(it.pages||''))}</td>`
            +`<td class="c-center">${D.seg('content-set-type',i,type)}</td>`
            +`<td class="c-actions">${D.ib('insert-content-item',i,'plus','Вставить строку ниже','ib-accent')}${D.ib('remove-content-item',i,'x','Удалить строку','ib-red')}</td>`
            +'</tr>';
    });
    html+='</tbody></table>';
    tbl.innerHTML=html;
    document.getElementById('content-preview-count').textContent=contentNormalizedItems.length;
    initContentDragDrop();
    updateSearchBtnState();
}
function changeContentType(idx,type){
    contentNormalizedItems[idx].is_separator=(type==='sep');
    contentNormalizedItems[idx].is_text=(type==='text');
    contentNormalizedItems[idx].is_new_work=(type==='new');
    contentNormalizedItems[idx].is_work=(type==='work');
    renderContentPreview();
}
function setWorkForm(idx,val){
    contentNormalizedItems[idx].work_form=val;
    llcBumpFormFreq(val);
}
function setWorkLang(idx,val){
    contentNormalizedItems[idx].work_lang=val;
    // ручной выбор архивариуса нерушим — голос названия книги перебивает
    // только машинные auto-значения (22.12.2026)
    contentNormalizedItems[idx].work_lang_auto=false;
}
/* размножение формы/языка строки на все новые произведения списка (22.12.2026);
   ручные правки других строк перезаписываются — кнопка именно про массовое
   выравнивание, архивариус жмёт её осознанно перед точечными правками */
/* после размножения перерисовывается тот экран, который реально открыт:
   премодерация рисуется renderPremodResults и живёт на своих строках
   data-pi — renderContentPreview перестраивал бы скрытый экран ввода,
   и клик выглядел «без эффекта» (инцидент 22.12.2026) */
function refreshAfterApplyAll(){
    const premodRow=document.querySelector('tr[data-pi]');
    if(premodRow&&premodRow.offsetParent!==null&&typeof renderPremodResults==='function'){
        renderPremodResults();
    }else{
        renderContentPreview();
    }
}
/* премодерация работает на зеркальной копии premodSearchResults — оба
   массива индексно-параллельны, и каждое редактирование в premod.js пишет
   в оба; «всем» обязан делать так же, иначе значения в таблице совпадений
   не меняются (инцидент 22.12.2026: клик «без эффекта») */
function mirrorPremodNewWorks(fn,fromIdx){
    if(typeof premodSearchResults!=='undefined'&&premodSearchResults.length===contentNormalizedItems.length){
        premodSearchResults.forEach((it,j)=>{if(j>=(fromIdx||0)&&it&&it.is_new_work)fn(it)});
    }
}
function applyWorkFormAll(idx){
    const val=contentNormalizedItems[idx].work_form||'';
    // вниз от текущей строки включительно, как у переводчика (решение
    // 23.12.2026): в сборнике формы идут смежными участками, и «всем»
    // затирало форму верхних строк
    contentNormalizedItems.forEach((it,j)=>{if(j>=idx&&it.is_new_work)it.work_form=val});
    mirrorPremodNewWorks(it=>{it.work_form=val},idx);
    llcBumpFormFreq(val);
    refreshAfterApplyAll();
}
function applyWorkLangAll(idx){
    const val=contentNormalizedItems[idx].work_lang||'ru';
    contentNormalizedItems.forEach((it,j)=>{if(j>=idx&&it.is_new_work){it.work_lang=val;it.work_lang_auto=false}});
    mirrorPremodNewWorks(it=>{it.work_lang=val;it.work_lang_auto=false},idx);
    refreshAfterApplyAll();
}
function editContentItem(idx){
    const cell=document.getElementById('cnt-cell-'+idx);
    // клик внутри уже открытого поля всплывает до ячейки — не пересоздаём его
    if(!cell||cell.querySelector('input'))return;
    const cur=contentNormalizedItems[idx].search_title||contentNormalizedItems[idx].title;
    cell.innerHTML=`<input type="text" value="${escHtml(cur)}" style="width:100%;padding:3px 6px;font-size:12px;border:1px solid var(--accent);border-radius:4px;background:var(--surface);color:var(--text);outline:none" onkeydown="if(event.key==='Enter')this.blur()" onblur="saveContentEdit(${idx},this.value)" autofocus>`;
    cell.querySelector('input').focus();
}
function saveContentEdit(idx,val){
    val=val.trim();
    if(val){
        contentNormalizedItems[idx].search_title=val;
        contentNormalizedItems[idx].title=val;
        contentNormalizedItems[idx].score_title=val;
    }
    renderContentPreview();
}
function contentAuthorLine(it,i){
    // редактируемая строка автора в предпросмотре (21.12.2026): вложенный
    // data-action перекрывает редактирование названия ячейки. Пустое
    // значение при сохранении — «это не автор, а часть названия».
    // Кнопка «вниз» здесь не инвалидирует ничего: поиск ещё не выполнялся
    const down=(it.author||'').trim()
        ?`<button class="tr-down" data-action="apply-author-down" data-arg="${i}" title="Применить этого автора всем произведениям ниже включая эту строку" aria-label="Применить этого автора всем произведениям ниже">${LLC.ui.dt.icons.applyAll}</button>`
        :'';
    const inner=it.author
        ?LLC.ui.dt.authorLine(it,down)
        :'<div class="pm-author" style="opacity:.45">автор: —<span class="pen" aria-hidden="true">&#9998;</span></div>';
    return `<span id="cnt-author-${i}" data-action="edit-author-item" data-arg="${i}" title="Изменить автора; пустое значение — это не автор, а часть названия" style="cursor:pointer;display:block">${inner}</span>`;
}
function applyAuthorDown(idx){
    // размножение автора вниз в предпросмотре — до поиска, поэтому никакой
    // инвалидации: просто массовая правка, как у переводчика. Идёт вниз,
    // пока фамилия совпадает: первое произведение с чужой фамилией
    // останавливает размножение, даже без разделителя (27.12.2026)
    const val=(contentNormalizedItems[idx]&&contentNormalizedItems[idx].author||'').trim();
    if(!val)return;
    const key=authorSurnameKey(val);
    for(let j=idx;j<contentNormalizedItems.length;j++){
        const it=contentNormalizedItems[j];
        const t=LLC.ui.dt.typeOf(it);
        if(t!=='work'&&t!=='new')continue;
        const cur=(it.author||'').trim();
        if(cur&&authorSurnameKey(cur)!==key)break;
        if(cur===val)continue;
        it.author=val;
        it._author_touched=true;
        delete it.author_inherited;
    }
    renderContentPreview();
}
function editAuthorItem(idx){
    const span=document.getElementById('cnt-author-'+idx);
    if(!span||span.querySelector('input'))return;
    const cur=contentNormalizedItems[idx].author||'';
    span.innerHTML=`<input type="text" value="${escHtml(cur)}" placeholder="пусто — это не автор" style="width:100%;padding:2px 6px;font-size:11px;border:1px solid var(--accent);border-radius:4px;background:var(--surface);color:var(--text);outline:none" onkeydown="if(event.key==='Enter')this.blur()" onblur="saveAuthorEdit(${idx},this.value)" autofocus>`;
    span.querySelector('input').focus();
}
function saveAuthorEdit(idx,val){
    val=val.trim();
    const it=contentNormalizedItems[idx];
    if(val!==(it.author||'')){
        it.author=val;
        it._author_touched=true;
        delete it.author_inherited;
    }
    renderContentPreview();
}
function editTranslator(idx){
    const cell=document.getElementById('cnt-tr-'+idx);
    if(!cell||cell.querySelector('input'))return;
    const cur=contentNormalizedItems[idx].translator||'';
    cell.innerHTML=`<input type="text" value="${escHtml(cur)}" style="width:100%;padding:3px 6px;font-size:12px;border:1px solid #e67e22;border-radius:4px;background:var(--surface);color:var(--text);outline:none" onkeydown="if(event.key==='Enter')this.blur()" onblur="saveTranslatorEdit(${idx},this.value)" autofocus>`;
    cell.querySelector('input').focus();
}
function editPages(idx){
    const cell=document.getElementById('cnt-pg-'+idx);
    if(!cell||cell.querySelector('input'))return;
    const cur=contentNormalizedItems[idx].pages||'';
    cell.innerHTML=`<input type="text" value="${escHtml(cur)}" style="width:100%;padding:3px 6px;font-size:12px;border:1px solid var(--accent);border-radius:4px;background:var(--surface);color:var(--text);outline:none" onkeydown="if(event.key==='Enter')this.blur()" onblur="savePagesEdit(${idx},this.value)" autofocus>`;
    cell.querySelector('input').focus();
}
function savePagesEdit(idx,val){
    contentNormalizedItems[idx].pages=val.trim();
    renderContentPreview();
}
function saveTranslatorEdit(idx,val){
    const it=contentNormalizedItems[idx];
    val=val.trim();
    if(val!==(it.translator||'')){
        it.translator=val;
        it._translator_touched=true;
    }
    renderContentPreview();
}
function removeContentItem(idx){
    contentNormalizedItems.splice(idx,1);
    renderContentPreview();
}
function insertContentItem(afterIdx){
    const newItem={original:'',author:'',title:'',search_title:'',score_title:'',translator:'',is_separator:false};
    const pos=Math.max(0,afterIdx+1);
    contentNormalizedItems.splice(pos,0,newItem);
    renderContentPreview();
    editContentItem(pos);
}
function initContentDragDrop(){
    const tbody=document.querySelector('#content-preview-table tbody');
    if(!tbody||!window.LLC||!LLC.ui)return;
    LLC.ui.rowDrag(tbody,{
        handle:'.cnt-drag-handle',attr:'ci',
        label:i=>(i+1)+'. '+(contentNormalizedItems[i].search_title||contentNormalizedItems[i].title||'(пусто)'),
        onDrop:(from,target)=>{LLC.ui.moveIndex(contentNormalizedItems,from,target);renderContentPreview()}
    });
}
function goToContentWithUrl(bookUrl){
    showScreen('screen-input');
    switchMode('content');
    document.getElementById('content-url-input').value=bookUrl;
    document.getElementById('content-url-input').focus();
}
function contentBackToInput(){
    document.getElementById('content-step-preview').style.display='none';
    document.getElementById('content-step-premod').style.display='none';
    document.getElementById('content-step-edit').style.display='none';
    document.getElementById('content-widgets').style.display='';
}
function startCopyContent(){
    const src=document.getElementById('copy-source-url').value.trim();
    const tgt=document.getElementById('copy-target-url').value.trim();
    const err=document.getElementById('error-msg');err.textContent='';
    if(!src||!tgt){err.textContent='Укажите оба URL — источник и получатель';return}
    llcConfirm(
        'Содержание книги-получателя будет заменено содержанием источника.\n\nСуществующее содержание получателя на сайте будет перезаписано.',
        'Копировать',
        ()=>doCopyContent(src,tgt)
    );
}
function doCopyContent(src,tgt){
    const err=document.getElementById('error-msg');
    currentMode='content';
    disableInputs(true);
    resetTerminal();
    LLC.api.copyContent({source_url:src,target_url:tgt})
    .then(data=>{
        if(data.error){err.textContent=data.error;disableInputs(false);return}
        currentTaskId=data.task_id;showScreen('screen-terminal');startStream(data.task_id);
    }).catch(()=>{err.textContent='Ошибка подключения';disableInputs(false)});
}
function confirmContentFill(){
    const url=document.getElementById('content-url-input').value.trim();
    const err=document.getElementById('error-msg');err.textContent='';
    if(!contentNormalizedItems.length){err.textContent='Список пуст';return}
    llcConfirm(
        `Заполнить содержание без проверки совпадений?\n\nПунктов: ${contentNormalizedItems.length}. Совпадения подбираются автоматически и могут быть неточными — рекомендуется предварительно проверить через поиск.`,
        'Заполнить',
        ()=>doContentFill(url)
    );
}
function doContentFill(url){
    // заполнение всегда идёт через merge preview: чтение содержания сайта,
    // таблица бейджей, осознанное решение Архивариуса — потом execution
    startFillMergePreview(url,contentNormalizedItems,null);
}

// LLC-075 bindings: делегированные обработчики динамической разметки
LLC.bindings.register('edit-content-item',(e,el)=>editContentItem(parseInt(el.dataset.arg,10)));
LLC.bindings.register('edit-translator',(e,el)=>editTranslator(parseInt(el.dataset.arg,10)));
LLC.bindings.register('apply-translator-down',(e,el)=>{
    e.stopPropagation();
    applyTranslatorDown(contentNormalizedItems,null,parseInt(el.dataset.arg,10),renderContentPreview);
});
LLC.bindings.register('edit-pages',(e,el)=>editPages(parseInt(el.dataset.arg,10)));
LLC.bindings.register('edit-author-item',(e,el)=>editAuthorItem(parseInt(el.dataset.arg,10)));
LLC.bindings.register('apply-author-down',(e,el)=>{
    e.stopPropagation();
    applyAuthorDown(parseInt(el.dataset.arg,10));
});
LLC.bindings.register('toggle-translator-col-preview',()=>{showTranslatorColPreview=!showTranslatorColPreview;renderContentPreview()});
LLC.bindings.register('insert-content-item',(e,el)=>insertContentItem(parseInt(el.dataset.arg,10)));
LLC.bindings.register('content-set-type',(e,el)=>changeContentType(parseInt(el.dataset.arg,10),el.dataset.arg2));
LLC.bindings.register('set-work-form',(e,el)=>setWorkForm(parseInt(el.dataset.arg,10),el.value));
LLC.bindings.register('set-work-lang',(e,el)=>setWorkLang(parseInt(el.dataset.arg,10),el.value));
LLC.bindings.register('apply-form-all',(e,el)=>applyWorkFormAll(parseInt(el.dataset.arg,10)));
LLC.bindings.register('apply-lang-all',(e,el)=>applyWorkLangAll(parseInt(el.dataset.arg,10)));
LLC.bindings.register('remove-content-item',(e,el)=>removeContentItem(parseInt(el.dataset.arg,10)));

/* счётчик непустых строк в поле списка произведений */
(function(){
    document.addEventListener('input',function(e){
        if(e.target.id!=='content-works-input')return;
        const n=e.target.value.split('\n').filter(l=>l.trim()).length;
        const c=document.getElementById('content-works-count');
        if(c)c.textContent=n?n+' строк':'';
    });
})();

/* ===== Stepper мастера автозаполнения (P1.5) =====
   Показывает текущий шаг сценария: Список → Предпросмотр → Проверка → Заполнение.
   Обновляется через MutationObserver — точки переключения шагов разнесены
   по модулям content/premod/edit-content, централизовать их дороже. */
(function(){
    const STEPS=['Список','Предпросмотр','Проверка совпадений','Заполнение'];
    function currentStep(){
        const vis=id=>{const el=document.getElementById(id);return el&&el.style.display!=='none'};
        if(vis('content-step-premod'))return 2;
        if(vis('content-step-preview'))return 1;
        return 0;
    }
    function renderStepper(){
        if(typeof syncWizardMode==='function')syncWizardMode();
        const box=document.getElementById('content-stepper');
        if(!box)return;
        const inWizard=document.getElementById('content-step-preview')?.style.display!=='none'
            ||document.getElementById('content-step-premod')?.style.display!=='none';
        if(!inWizard){box.style.display='none';return}
        box.style.display='';
        const cur=currentStep();
        let html='<div class="stepper">';
        STEPS.forEach((name,i)=>{
            const cls=i<cur?'done':i===cur?'active':'';
            const mark=i<cur?'&#10003;':(i+1);
            html+=`<div class="stepper-step ${cls}"><div class="stepper-num">${mark}</div><span>${name}</span></div>`;
            if(i<STEPS.length-1)html+='<div class="stepper-sep"></div>';
        });
        html+='</div>';
        box.innerHTML=html;
    }
    document.addEventListener('DOMContentLoaded',function(){
        const targets=['content-step-preview','content-step-premod','content-step-edit']
            .map(id=>document.getElementById(id)).filter(Boolean);
        if(!targets.length)return;
        const obs=new MutationObserver(renderStepper);
        targets.forEach(t=>obs.observe(t,{attributes:true,attributeFilter:['style']}));
    });
})();

// состояние кнопки следит за правками ссылки: пользователь может вернуться
// «← К списку», очистить или вставить другую ссылку и снова пройти вперёд
document.addEventListener('input',e=>{
    if(e.target&&e.target.id==='content-url-input')updateSearchBtnState();
});
