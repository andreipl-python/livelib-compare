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
// авторы книги с её страницы: при ровно одном авторе безавторные строки
// ищутся с ним (наследование single-author книги, 21.12.2026) — показываем
// это в таблице, чтобы связка автор+название была прозрачной
let premodBookAuthors=[];
let premodChangedRows=new Set();
let premodSearching=false;
let showTranslatorColPremod=false;
function startContentSearch(){
    const url=document.getElementById('content-url-input').value.trim();
    // импортный контекст жив, только пока ищем по книге ИЗ ИМПОРТА
    // (24.12.2026): поиск больше не стартует сам — архивариус запускает
    // его из предпросмотра по разрешённой contour'ом книге, и кнопка «не
    // та книга» должна остаться. Ручной поиск по ДРУГОЙ ссылке контекст
    // сбрасывает — иначе устаревшие данные чужого импорта показывали бы
    // кнопку там, где машина ничего не выбирала
    if(window.__llcLastImport&&(window.__llcLastImport.book_url||'')!==url)
        window.__llcLastImport=null;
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
        premodBookAuthors=data.book_authors||[];
        // кликабельная ссылка на книгу-получателя в шапке (23.12.2026):
        // архивариус может убедиться, что нашлась правильная книга,
        // и перейти на неё в любой момент проверки
        const bookLink=document.getElementById('premod-book-link');
        if(bookLink){
            if(premodBookUrl){
                bookLink.href=premodBookUrl;
                bookLink.textContent=(data.book_title||'').trim()||'книга на LiveLib ↗';
                bookLink.style.display='';
            }else{
                bookLink.style.display='none';
            }
        }
        // «не та книга — создать новую» (24.12.2026, edition263279): ISBN
        // тома на LiveLib пришит к комплекту, машинное совпадение формально
        // верно, но архивариусу нужен конкретный том — отмена выбора одним
        // кликом. Показывается только для книг, выбранных контуром импорта.
        const unlinkBtn=document.getElementById('premod-unlink-book');
        if(unlinkBtn){
            unlinkBtn.style.display=(window.__llcLastImport&&premodBookUrl)?'':'none';
        }
        // Снапшот оригинальных поисковых данных для отката редактирования:
        // если пользователь вернул название обратно, строка должна перестать
        // считаться изменённой, а не навсегда оставаться в «Нужен перепоиск»
        premodSearchResults.forEach((r,i)=>{
            r._origSearch={
                search_title:r.search_title||'',
                options:r.options||[],
                best_match:r.best_match||null,
                searched:!!r.searched,
            };
            // не найдено → «новое произведение» по умолчанию (22.12.2026):
            // архивариус чаще создаёт, чем пишет текстом; ручной переключатель
            // типа доступен как раньше. Сепараторы/текст не трогаем
            const ci=contentNormalizedItems[i];
            if(!r.best_match&&!r.is_separator&&!r.is_text&&ci){
                // комментарии, указатели и примечания — не произведения
                const key=premodIsServiceTitle(ci)?'is_text':'is_new_work';
                r[key]=true;r.is_work=false;
                ci[key]=true;ci.is_work=false;
            }
        });
        premodChangedRows.clear();
        showScreen('screen-input');
        switchMode('content');
        document.getElementById('content-widgets').style.display='none';
        document.getElementById('content-step-preview').style.display='none';
        document.getElementById('content-step-premod').style.display='';
        // плашка книги из предпросмотра дублирует ссылку в шапке проверки
        if(window.__llcShowImportArtifacts)window.__llcShowImportArtifacts(false);
        renderPremodResults();
    });
}
/* Служебная строка аппарата книги (27.12.2026): без своего автора и с
   названием вроде «Комментарии», «Алфавитный указатель», «К иллюстрациям».
   По умолчанию текст — иначе каждая такая строка создавала бы произведение */
const SERVICE_TITLE_RE=/(^|[.:]\s*)(комментари[ий]|примечани[ея]|(алфавитный |именной |предметный |хронологический )?указатель|список|(к )?иллюстраци|другие редакции|от (редакции|редактора|издательства|составител)|библиографи|словарь|(условные )?сокращения|приложени[ея]|содержание|оглавление|выходные данные)/i;
function premodIsServiceTitle(ci){
    return !(ci.author||'').trim()&&SERVICE_TITLE_RE.test((ci.title||ci.search_title||'').trim());
}
function premodAuthorLine(ci,idx){
    // строка автора редактируема (21.12.2026): клик открывает поле ввода,
    // вложенный data-action перекрывает редактирование названия ячейки.
    // Пустое значение при сохранении — сценарий «это не автор, а часть
    // названия»: каскад перепоискует без авторского фильтра.
    // кнопка «вниз» размножает автора на произведения ниже — типовая
    // правка инициалов fantlab «Н. С. Гумилев» → «Николай Гумилёв»
    // (27.12.2026); вложенный data-action перекрывает редактирование
    const down=(author)=>(author||'').trim()
        ?`<button class="tr-down" data-action="premod-apply-author-down" data-arg="${idx}" title="Применить этого автора всем произведениям ниже, включая эту строку" aria-label="Применить этого автора всем произведениям ниже">${LLC.ui.dt.icons.applyAll}</button>`
        :'';
    const wrap=(inner)=>`<span id="premod-author-${idx}" data-action="premod-edit-author" data-arg="${idx}" title="Изменить автора; пустое значение — это не автор, а часть названия" style="cursor:pointer;display:block">${inner}</span>`;
    if(ci&&ci.author)return wrap(LLC.ui.dt.authorLine(ci,down(ci.author)));
    if(premodBookAuthors.length===1){
        const book=premodBookAuthors[0];
        return wrap(LLC.ui.dt.authorLine({author:book,author_inherited:'book'},down(book)));
    }
    return wrap('<div class="pm-author" style="opacity:.45">автор: —</div>');
}

/* размножение автора вниз: ручное значение важнее унаследованного,
   поэтому флаги наследования снимаются, а у строк с другим автором поиск
   инвалидируется — каскад запросов опирается на автора. Идёт вниз, пока
   фамилия совпадает: первое произведение с чужой фамилией останавливает
   размножение, даже если перед ним нет разделителя (27.12.2026) */
function premodApplyAuthorDown(idx){
    const val=(contentNormalizedItems[idx]&&contentNormalizedItems[idx].author||'').trim();
    if(!val)return;
    const key=authorSurnameKey(val);
    for(let j=idx;j<contentNormalizedItems.length;j++){
        const ci=contentNormalizedItems[j],r=premodSearchResults[j];
        if(!ci||!r)continue;
        if(r.is_separator||r.is_text)continue;
        const cur=(ci.author||'').trim();
        if(cur&&authorSurnameKey(cur)!==key)break;
        if(_premodNormCmp(cur)===_premodNormCmp(val))continue;
        ci.author=val;
        ci._author_touched=true;
        delete ci.author_inherited;
        r.searched=false;
        r.best_match=null;
        r.options=[];
        r._manualPick=false;
        premodChangedRows.add(j);
    }
    renderPremodResults();
}
function renderPremodResults(){
    const tbl=document.getElementById('premod-table');
    const D=LLC.ui.dt;
    premodSearchResults.forEach((r,i)=>{if(premodFormMissing(r))premodSuggestForm(i)});
    // сводка: состояние всего списка видно без прокрутки (в панели действий)
    const sumBox=document.getElementById('premod-summary');
    if(sumBox){
        let nFound=0,nWeak=0,nNone=0,nSvc=0;
        const nNoForm=premodSearchResults.filter(premodFormMissing).length;
        premodSearchResults.forEach(r=>{
            if(r.is_separator||r.is_text){nSvc++;return}
            if(!r.best_match){nNone++;return}
            if(premodIsDoubtful(r))nWeak++;else nFound++;
        });
        const chip=(cls,count,label)=>count?`<span class="chip chip-${cls}">${count} ${label}</span>`:'';
        const weakChip=nWeak?`<button type="button" class="chip chip-warn" data-action="premod-jump-doubtful" title="К следующей строке, требующей проверки" style="cursor:pointer">${nWeak} сомнительно ↓</button>`:'';
        const nCards=premodSearchResults.reduce((n,r,i)=>n+premodCheckCards(i).length,0);
        const cardsChip=nCards?`<button type="button" class="chip chip-warn" data-action="premod-show-cards" title="Все неполные карточки стихотворений одним списком" style="cursor:pointer">${nCards} проверить карточки ↗</button>`:'';
        sumBox.innerHTML='<div class="chips">'+chip('ok',nFound,'найдено')+weakChip
            +chip('bad',nNone,'не найдено')+chip('warn',nNoForm,'без формы')+chip('warn',premodSearchResults.filter((r,i)=>premodNoOriginal(i)).length,'без языка оригинала')+chip('ok',premodSearchResults.filter((r,i)=>premodRename(i)).length,'дополнить название')+cardsChip+chip('muted',nSvc,'служебных')+'</div>';
    }
    const changedCount=Array.from(premodChangedRows).filter(i=>{
        const r=premodSearchResults[i];
        return r&&!r.is_separator&&!r.is_text;
    }).length;
    const batchBtn=document.getElementById('premod-batch-btn');
    if(batchBtn){
        batchBtn.style.display=changedCount>0?'inline-flex':'none';
        batchBtn.textContent=`Перепоиск изменённых (${changedCount})`;
        // disabled ставится на время пакетного перепоиска ниже — и должен
        // сниматься перерендером по его завершении, иначе кнопка навсегда
        // оставалась заблокированной (29.12.2026, жалобы Архивариуса)
        if(!premodSearching)batchBtn.disabled=false;
    }
    const anyTr=contentNormalizedItems.some(it=>(it.translator||'').trim());
    const showTr=anyTr||showTranslatorColPremod;
    let html=(!showTr?'<div class="tr-toggle"><button class="link-btn" data-action="toggle-translator-col-premod">переводчиков нет — показать колонку</button></div>':'')
        +'<table class="dt"><colgroup><col style="width:26px"><col style="width:46px"><col style="width:20%"><col style="width:16%">'
        +(showTr?'<col style="width:110px">':'')
        +'<col style="width:70px"><col><col style="width:200px"><col style="width:88px"></colgroup>'
        +'<thead><tr><th></th><th class="c-num">#</th><th>Оригинал</th><th>Поиск</th>'
        +(showTr?'<th>Переводчик</th>':'')
        +'<th>Страницы</th><th>Результат</th><th class="c-center">Тип</th><th></th></tr></thead><tbody>';
    premodSearchResults.forEach((r,i)=>{
        const ci=contentNormalizedItems[i]||{};
        const type=D.typeOf(r);
        const isChanged=premodChangedRows.has(i);
        const orig=escHtml(ci.original||'');
        const raw=escHtml(r.search_title||'');
        const svc=(type==='sep'||type==='text');
        const shown=!raw?'':type==='sep'?D.sep(raw):type==='text'?`<span class="c-dim">${raw}</span>`:`<span class="fw5">${raw}</span>`;
        let result;
        if(type==='new'&&r.best_match){
            // решение архивариуса создать произведение при найденном совпадении —
            // осознанный риск дубля: предупреждаем, но не блокируем (выбор пользователя)
            result=`<div class="pm-best"><span class="pm-state pm-none">Создастся новое — но похожее есть на сайте:</span></div>`
                +`<div class="pm-meta c-dim">${escHtml(fmtOptText((r.best_match.text||'').substring(0,120)))} ${premodWorkLink(r.best_match.value)}</div>`+premodPoemHtml(i);
        }
        else if(svc)result=`<span class="c-dim">${type==='sep'?'Разделитель':'Текст — без поиска'}</span>`;
        else if(r.best_match&&r.options&&r.options.length){
            result=`<div id="premod-best-${i}">${premodBestHtml(i)}</div>`+premodOptionsHtml(r,i);
        }else if(r.options&&r.options.length){
            // совпадения по автору нет, но кандидаты есть: показываем отвергнутые
            // варианты — Архивариус решает, прав фильтр или произведение существует
            result=`<div id="premod-best-${i}"><div class="pm-best"><span class="pm-state pm-none">${type==='new'?'Не найдено — будет создано новое произведение':'Не найдено — будет как текст'}</span></div>`
                +`<div class="pm-meta"><button class="link-btn" data-action="premod-toggle-options" data-arg="${i}">Отвергнутые варианты (${r.options.length})</button></div></div>`
                +premodOptionsHtml(r,i);
        }else if(isChanged||!r.search_title){
            result='<span class="pm-state pm-need">Нужен перепоиск</span>';
        }else{
            result=type==='new'?'<span class="pm-state pm-none">Не найдено — будет создано новое произведение</span>':'<span class="pm-state pm-none">Не найдено — будет как текст</span>';
        }
        const warns=[...(ci.warnings||[]),...(r.warnings||[])].filter(Boolean);
        const warnHtml=warns.length?`<span class="warn-ico" title="${escHtml(warns.join('\n'))}">!</span>`:'';
        const rowCls=`t-${type}${isChanged?' row-changed':svc?' row-service':''}${warns.length?' row-warn':''}`;
        html+=`<tr class="${rowCls}" data-pi="${i}">`
            +D.grip('pmod-drag-handle','pi',i)
            +`<td class="c-num">${isChanged?'<span class="dot-changed" title="Изменено, нужен перепоиск"></span>':''}${warnHtml}${i+1}</td>`
            +`<td class="c-dim c-clip" title="${orig}">${orig}</td>`
            +`<td id="premod-search-${i}" class="cell-edit" data-action="premod-edit-search" data-arg="${i}" title="Изменить название для поиска">${D.editable(shown,'ввести название')}${svc?'':premodAuthorLine(ci,i)}${type==='new'?D.newWorkFields(ci,i):''}${premodLangsHtml(i)}</td>`
            +(showTr?`<td id="premod-tr-${i}" class="c-dim${svc?'':' cell-edit'}"${svc?'':` data-action="premod-edit-translator" data-arg="${i}"`}>${svc?'':D.editable(escHtml(ci.translator||''),null,ci.translator?`<button class="tr-down" data-action="premod-apply-translator-down" data-arg="${i}" title="Применить этого переводчика всем произведениям ниже включая эту строку" aria-label="Применить этого переводчика всем произведениям ниже">${LLC.ui.dt.icons.applyAll}</button>`:'')}</td>`:'')
            +`<td id="premod-pg-${i}" class="c-dim${type==='sep'?'':' cell-edit'}"${type==='sep'?'':` data-action="premod-edit-pages" data-arg="${i}"`} title="Страницы в сборнике, например 9-10">${type==='sep'?'':D.editable(escHtml(ci.pages||''))}</td>`
            +`<td>${result}</td>`
            +`<td class="c-center">${D.seg('premod-set-type',i,type)}</td>`
            +`<td class="c-actions">${svc?'':D.ib('premod-research-row',i,'search','Повторный поиск','ib-accent')}`
            +D.ib('premod-insert-row',i,'plus','Вставить строку ниже','ib-accent')
            +D.ib('premod-remove-row',i,'x','Удалить строку','ib-red')
            +'</td></tr>';
    });
    html+='</tbody></table>';
    tbl.innerHTML=html;
    document.getElementById('premod-count').textContent=premodSearchResults.length;
    initPremodDragDrop();
}
/* Произведение есть на LiveLib, но без формы (27.12.2026). Выдача сайта —
   «Автор. «Название», Переводчик , форма»: форма — одна из частей после
   последней кавычки. */
function premodFormMissing(r){
    if(!r||!r.best_match||r.is_separator||r.is_text||r.is_new_work)return false;
    const text=r.best_match.text||'',at=text.lastIndexOf('»');
    if(at<0)return false;
    const parts=text.slice(at+1).toLowerCase().split(',').map(s=>s.trim());
    return !WORK_FORMS.some(([v,l])=>v&&parts.includes(l));
}
/* автоподстановка: форма уже определена разбором (помета, раздел, fantlab),
   иначе — драматические пометы в скобках вроде «(драматическая сцена)» */
function premodSuggestForm(i){
    const ci=contentNormalizedItems[i],r=premodSearchResults[i];
    if(!ci||ci.work_form||ci._form_touched)return;
    const notes=((ci.original||'')+' '+(r.best_match.text||'')).match(/\([^()]*\)/g)||[];
    if(notes.some(n=>/пьес|драм|трагеди|комеди/i.test(n)))ci.work_form='7';
}
function premodFormHtml(i){
    if(!premodFormMissing(premodSearchResults[i]))return '';
    premodSuggestForm(i);
    const cur=String((contentNormalizedItems[i]||{}).work_form||'');
    const opts=llcWorkFormsSorted().map(([v,l])=>`<option value="${v}"${cur===v?' selected':''}>${v?l:'— не добавлять —'}</option>`).join('');
    return `<div class="nw-fields pm-form" data-action="noop"><span class="pm-form-label" title="Произведение есть на LiveLib, но форма у него не указана. Выбранная форма будет добавлена в карточку произведения при заполнении">На LiveLib без формы:</span>`
        +`<select class="nw-select" aria-label="Форма для произведения на LiveLib" data-action-change="premod-set-form" data-arg="${i}">${opts}</select>`
        +`<button class="nw-all" data-action="premod-apply-form" data-arg="${i}" title="Применить эту форму ко всем произведениям без формы ниже, включая эту строку" aria-label="Применить эту форму ко всем произведениям без формы ниже">${LLC.ui.dt.icons.applyAll}</button></div>`;
}
/* Перевод (27.12.2026): у карточки LiveLib два языка — произведения и
   оригинала. Язык оригинала предлагается с fantlab или из пометы «пер. с …»,
   архивариус может его сменить */
function premodIsTranslated(i){
    const ci=contentNormalizedItems[i],r=premodSearchResults[i];
    if(!ci||!r||r.is_separator||r.is_text||!(r.is_new_work||r.best_match))return false;
    return !!(ci.translator||'').trim()||!!(ci.orig_lang&&ci.orig_lang!==ci.work_lang);
}
function premodNoOriginal(i){
    return premodIsTranslated(i)&&!contentNormalizedItems[i].orig_lang;
}
function premodOrigOptions(cur,all){
    const opt=([v,l])=>`<option value="${v}"${v===cur?' selected':''}>${escHtml(l)}</option>`;
    const common=WORK_ORIGINAL_LANGS_COMMON.map(c=>WORK_ORIGINAL_LANGS.find(x=>x[0]===c));
    const rest=WORK_ORIGINAL_LANGS.filter(x=>!WORK_ORIGINAL_LANGS_COMMON.includes(x[0]));
    return `<option value=""${cur?'':' selected'}>— выберите —</option>`+common.map(opt).join('')
        +(all?rest.map(opt).join(''):rest.filter(x=>x[0]===cur).map(opt).join('')+'<option value="*">все языки…</option>');
}
function premodLangsHtml(i){
    if(!premodIsTranslated(i))return '';
    const ci=contentNormalizedItems[i];
    const langs=WORK_LANGS.map(([v,l])=>`<option value="${v}"${v===(ci.work_lang||'ru')?' selected':''}>${l}</option>`).join('');
    return `<div class="nw-fields pm-langs" data-action="noop" title="Язык произведения и язык оригинала запишутся в карточку произведения на LiveLib">`
        // у нового произведения его язык выбирается строкой выше, рядом с формой
        +(premodSearchResults[i].is_new_work?'':`<span>Язык произведения</span><select class="nw-select" aria-label="Язык произведения" data-action-change="premod-set-lang" data-arg="${i}">${langs}</select>`)
        +`<span class="${ci.orig_lang?'':'pm-form-label'}">Язык оригинала</span>`
        +`<select class="nw-select" aria-label="Язык оригинала" data-action-change="premod-set-orig" data-arg="${i}">${premodOrigOptions(ci.orig_lang||'')}</select>`
        +`<button class="nw-all" data-action="premod-apply-langs" data-arg="${i}" title="Применить эти языки ко всем переводам ниже, включая эту строку" aria-label="Применить эти языки ко всем переводам ниже">${LLC.ui.dt.icons.applyAll}</button></div>`;
}
function premodSetOrig(i,el){
    if(el.value==='*'){
        el.innerHTML=premodOrigOptions(contentNormalizedItems[i].orig_lang||'',true);
        return;
    }
    contentNormalizedItems[i].orig_lang=el.value;
    contentNormalizedItems[i]._orig_touched=!!el.value;
    renderPremodResults();
}
function premodSetLang(i,val){
    setWorkLang(i,val);
    contentNormalizedItems[i]._lang_touched=true;
    renderPremodResults();
}
function premodApplyLangs(from){
    const src=contentNormalizedItems[from],rows=[];
    // список строк — до записи: новый язык оригинала сам меняет признак перевода
    premodSearchResults.forEach((r,i)=>{if(i>=from&&premodIsTranslated(i))rows.push(i)});
    rows.forEach(i=>{
        const ci=contentNormalizedItems[i];
        ci.orig_lang=src.orig_lang||'';ci._orig_touched=!!src.orig_lang;
        setWorkLang(i,src.work_lang||'ru');ci._lang_touched=true;
    });
    renderPremodResults();
}
function premodSetForm(i,val){
    setWorkForm(i,val);
    contentNormalizedItems[i]._form_touched=true;
    renderPremodResults();
}
function premodApplyForm(from){
    const val=contentNormalizedItems[from].work_form||'';
    premodSearchResults.forEach((r,i)=>{
        if(i<from||!premodFormMissing(r))return;
        contentNormalizedItems[i].work_form=val;
        contentNormalizedItems[i]._form_touched=true;
    });
    renderPremodResults();
}
/* форма, которая уйдёт в карточку произведения; пусто — не трогать */
function premodFormToAdd(i){
    return premodFormMissing(premodSearchResults[i])?String((contentNormalizedItems[i]||{}).work_form||''):'';
}
/* Стихотворение (28.12.2026): в источнике «Юдифь («Какой мудрейшею...»)», а
   карточка на сайте — одно название или одна первая строка. Название
   дополняется, только когда полной карточки «Юдифь («Какой...»)» на сайте нет.
   Остальные неполные карточки стихотворения показываются ссылками.
   cards приходят из поиска, решение зависит от выбранного варианта */
LLC.poemCardKinds={line:'только первая строка',name:'только название',fulldupe:'полная карточка — дубликат',};
/* список карточек для отдельной работы: открыть и сразу править */
LLC.poemCardsHtml=cards=>'<ul class="poem-cards">'+cards.map(c=>{
    const id=encodeURIComponent(c.value);
    const kind=LLC.poemCardKinds[c.kind]||'карточка того же произведения';
    return `<li><a class="poem-card-link" href="https://www.livelib.ru/work/${id}" target="_blank">${escHtml(fmtOptText(c.title))}&nbsp;↗</a> <span class="poem-card-kind">${kind}</span></li>`;
}).join('')+'</ul>';
/* groups — [{title, cards}]: все карточки книги одним списком */
LLC.poemCardsListHtml=groups=>groups.map(g=>{
    // заголовок — само привязанное произведение: белым, но кликабельным
    // со стрелкой (2.1.2027, замечание пользователя): рядом со ссылками
    // на карточки-дубли нужен и переход на основное произведение
    const head=g.url
        ?`<b><a class="poem-group-link" href="${g.url}" target="_blank" title="Открыть произведение на LiveLib">${escHtml(g.title)}&nbsp;&#8599;</a></b>`
        :`<b>${escHtml(g.title)}</b>`;
    return `<div class="poem-group">${head}${LLC.poemCardsHtml(g.cards)}</div>`;
}).join('');
function premodShowCards(){
    const groups=premodSearchResults.map((r,i)=>({title:(premodPoem(i)||{}).title,cards:premodCheckCards(i),url:r.best_match&&r.best_match.value?'https://www.livelib.ru/work/'+r.best_match.value:''})).filter(g=>g.cards.length);
    const box=document.getElementById('modal-content');
    box.innerHTML='<h3 style="margin:0 0 4px">Карточки для проверки</h3><div class="c-dim" style="font-size:12px;margin-bottom:10px">На LiveLib у этих стихотворений есть ещё карточки, где записано только название или только первая строка. Программа их не меняет.</div>'
        +`<div class="poem-list">${LLC.poemCardsListHtml(groups)}</div>`
        +'<div style="text-align:right;margin-top:14px"><button class="btn-back" data-action="dismiss" data-target="modal-overlay">Закрыть</button></div>';
    document.getElementById('modal-overlay').classList.add('active');
}
function premodPoem(i){
    const r=premodSearchResults[i],p=r&&r.poem;
    if(!p||r.is_separator||r.is_text)return null;
    const best=r.is_new_work?null:r.best_match;
    const me=best&&p.cards.find(c=>c.value===String(best.value));
    const others=p.cards.filter(c=>c!==me);
    const out={title:p.title,check:others.filter(c=>c.kind in LLC.poemCardKinds),from:'',why:''};
    // Ф1 (29.12.2026): два и более полных экземпляра одного стихотворения —
    // дубли на вид архивариусу в том же списке, что неполные карточки:
    // их тоже надо разбирать на сайте
    if(p.cards.filter(c=>c.kind==='full').length>=2)
        out.check=out.check.concat(others.filter(c=>c.kind==='full').map(c=>({...c,kind:'fulldupe'})));
    if(me&&me.kind in LLC.poemCardKinds&&!others.some(c=>c.kind==='full')){
        out.from=me.title;
        if(others.some(c=>c.kind==='name'||c.kind==='namesake')||!p.complete)out.why='multi';
        else if(premodIsDoubtful(r))out.why='doubt';
    }
    // выбор архивариуса сильнее; сомнительное само не включается
    out.on=!!out.from&&(r._rename==null?!out.why:r._rename);
    return out;
}
/* нормализация для сравнения названий: регистр, ё/е, знаки, пробелы */
function _normCmp(s){return (s||'').toLowerCase().replace(/ё/g,'е').replace(/[^\p{L}\p{N}\s]/gu,' ').replace(/\s+/g,' ').trim()}
/* название из текста варианта «Автор. «Название», переводчик , форма» */
function _cardTitle(text){
    const t=text||'',a=t.indexOf('«'),b=t.lastIndexOf('»');
    return a>=0&&b>a?t.slice(a+1,b).trim():'';
}
/* Ф2: парные прямые кавычки → ёлочки; непарные — брак, не предлагаем */
function fixStraightQuotes(title){
    if(!(title||'').includes('"'))return null;
    let out='',open=false;
    for(const ch of title){
        if(ch==='"'){out+=open?'»':'«';open=!open}
        else out+=ch;
    }
    return open?null:out;
}
/* скобка с жанровой пометой — не альтернативное название */
const _GENRE_HEAD_RE=/^(рассказ|повесть|роман|стихотворение|стих|поэма|новелла|очерк|эссе|пьеса|сказка|притча|послесловие|предисловие|перевод|заметки|глава|хроника|памяти|память)(?=\s|$)/i;
/* Ф5 (2.1.2027, замечание пользователя): стихотворение БЕЗ названия —
   источник пишет первую строку целиком в кавычках с многоточием:
   «Вероятно, в жизни предыдущей...» (fantlab work744696). На LiveLib
   карточка часто записана голой строкой без кавычек — каноническая форма
   сайта для таких стихотворений: ёлочки + многоточие */
function splitFirstLineTitle(title){
    const m=(title||'').trim().match(/^[«"“„](.+)[»"”“]\s*$/);
    if(!m)return null;
    const line=m[1].trim();
    // многоточие обязательно: без него это просто название в кавычках
    if(!/(\.\.|…)\s*[!?]?\s*$/.test(line))return null;
    return line;
}
/* каноническая форма карточки первой строки: ёлочки, многоточие внутри */
function canonicalFirstLine(line){
    const body=(line||'').replace(/(\.\.\.|…|\.\.)\s*[!?]?\s*$/,'').replace(/[«»"“”„]/g,'').trim();
    return body?'«'+body+'...»':'';
}
/* Ф3: «Название (Альтернативное название)» — скобка БЕЗ кавычек внутри
   (с кавычками — первая строка, тот случай обслуживает стихотворный контур) */
function splitAltTitle(title){
    const m=(title||'').match(/^(.+?)\s*\(([^()«»"“„]{3,})\)\s*[.,;]?\s*$/);
    if(!m)return null;
    const head=m[1].trim();
    if(!head||_GENRE_HEAD_RE.test(m[2].trim()))return null;
    return {head,full:(title||'').trim().replace(/[.,;]\s*$/,'')};
}
/* переименования нестихотворных произведений: прямые кавычки и
   альтернативное название в скобках (29.12.2026, Ф2/Ф3). Правила включения —
   как у дополнения первой строкой: галочка стоит сразу, кроме сомнительных */
function premodWorkRename(i){
    const r=premodSearchResults[i];
    if(!r||r.is_separator||r.is_text||r.is_new_work)return null;
    const best=r.best_match;
    if(!best||!best.text)return null;
    const card=_cardTitle(best.text);
    if(!card)return null;
    let out=null;
    const fixed=fixStraightQuotes(card);
    if(fixed&&fixed!==card)
        out={from:card,to:fixed,label:'Заменить кавычки на ёлочки'};
    if(!out){
        const ci=contentNormalizedItems[i]||{};
        // Ф5: первая строка без названия — карточка той же строкой, но голая:
        // предлагаем канонические ёлочки с многоточием. Уже оформленная
        // (ё/norm совпадает посимвольно) не предлагается
        const fl=splitFirstLineTitle(ci.title||'');
        if(fl){
            const canonical=canonicalFirstLine(fl);
            if(canonical&&card!==canonical&&_normCmp(card)===_normCmp(canonical))
                out={from:card,to:canonical,label:'Оформить как первую строку'};
        }
    }
    if(!out){
        const ci=contentNormalizedItems[i]||{};
        // В2 (1.1.2027): журнальный заголовок публикации. В периодике текст
        // выходил под газетным заголовком («На излете перестроечных надежд»),
        // а в базе хранится каноническое название («Письмо живым людям») —
        // предлагаем дополнение «(в журнале выходило как …)» по решению
        // архивариуса: не теряется ни точность, ни история публикации
        const pub=(ci.pub_title||'').trim();
        if(pub){
            const full=card+' (в журнале выходило как '+pub+')';
            const already=_normCmp(card).includes('в журнале выходило как');
            // полная карточка уже есть среди вариантов — дополнять нечего,
            // это дубль; показывается предупреждением в premodPubDupeHtml
            const fullExists=(r.options||[]).some(o=>_normCmp(_cardTitle(o.text))===_normCmp(full));
            if(!already&&!fullExists)out={from:card,to:full,label:'В журнале выходило иначе'};
        }
    }
    if(!out){
        const ci=contentNormalizedItems[i]||{};
        const alt=splitAltTitle(ci.title||'');
        if(alt&&_normCmp(card)===_normCmp(alt.head)&&_normCmp(card)!==_normCmp(alt.full)){
            // полная карточка с таким названием уже есть среди вариантов —
            // дополнять нечего (её вообще стоит выбрать вместо голой)
            const fullExists=(r.options||[]).some(o=>_normCmp(_cardTitle(o.text))===_normCmp(alt.full));
            if(!fullExists)out={from:card,to:alt.full,label:'Дополнить название'};
        }
    }
    if(!out)return null;
    out.on=r._rename==null?!premodIsDoubtful(r):r._rename;
    return out;
}
function premodRename(i){
    const p=premodPoem(i);
    if(p&&p.on)return {from:p.from,to:p.title};
    const w=premodWorkRename(i);
    return w&&w.on?{from:w.from,to:w.to}:null;
}
function premodCheckCards(i){
    const p=premodPoem(i);
    return p?p.check.map(c=>({value:c.value,title:c.title,kind:c.kind})):[];
}
function premodPoemHtml(i){
    const p=premodPoem(i);
    if(!p)return '';
    let h='';
    if(p.from)h+=`<label class="pm-poem" data-action="noop"><input type="checkbox" data-action-change="premod-set-rename" data-arg="${i}"${p.on?' checked':''}><span title="Название изменится в карточке произведения на LiveLib — во всех книгах, где оно есть">Дополнить название: ${escHtml(p.from)} → <b>${escHtml(p.title)}</b>${p.why==='doubt'?`<span class="pm-poem-why">совпадение не подтверждено</span>`:''}</span></label>`;
    if(p.check.length)h+=`<div class="pm-poem pm-poem-check" data-action="noop"><span>&#9888; Есть ещё карточки:${LLC.poemCardsHtml(p.check)}</span></div>`;
    return h;
}
/* В2: карточка, уже дополненная журнальным заголовком, найдена среди
   вариантов — дубль на вид архивариусу, как неполные карточки стихов */
function premodPubDupe(i){
    const r=premodSearchResults[i];
    if(!r||r.is_separator||r.is_text||r.is_new_work)return null;
    const ci=contentNormalizedItems[i]||{};
    const pub=(ci.pub_title||'').trim();
    if(!pub)return null;
    const best=r.best_match;
    if(!best||!best.text)return null;
    const card=_cardTitle(best.text);
    if(!card)return null;
    const full=card+' (в журнале выходило как '+pub+')';
    return (r.options||[]).find(o=>o!==best&&_normCmp(_cardTitle(o.text))===_normCmp(full))||null;
}
function premodPubDupeHtml(i){
    const d=premodPubDupe(i);
    if(!d)return '';
    return `<div class="pm-poem pm-poem-check" data-action="noop"><span>&#9888; Уже есть дополненная карточка — не дублировать:${premodWorkLink(d.value)}</span></div>`;
}
function premodWorkRenameHtml(i){
    const p=premodPoem(i);
    if(p&&p.from)return '';
    const w=premodWorkRename(i);
    if(!w)return premodPubDupeHtml(i);
    return `<label class="pm-poem" data-action="noop"><input type="checkbox" data-action-change="premod-set-rename" data-arg="${i}"${w.on?' checked':''}><span title="Название изменится в карточке произведения на LiveLib — во всех книгах, где оно есть">${escHtml(w.label)}: ${escHtml(w.from)} → <b>${escHtml(w.to)}</b></span></label>`+premodPubDupeHtml(i);
}
/* лучшее совпадение строки: текст + бейдж уверенности + раскрытие вариантов */
function premodBestHtml(i){
    const r=premodSearchResults[i];
    const best=r&&r.best_match;
    if(!best)return '';
    // средний кандидат (24.12.2026): автор совпал, название частично —
    // подставлен сразу, но жёлтым до решения архивариуса: «верно» снимает
    // пометку, «не то» возвращает строку в «не найдено»
    const yes=`<button class="link-btn" data-action="premod-accept-suggest" data-arg="${i}" title="Это верное произведение">верно</button>`;
    const no=`<button class="link-btn" data-action="premod-reject-suggest" data-arg="${i}" title="Не то произведение — строка вернётся в «не найдено»">не то</button>`;
    // выбор есть у каждой строки, которая считается сомнительной, и у
    // вариантов, взятых из памяти прошлых решений (27.12.2026)
    const conf=best.cached&&!r._confirmed
        ?`<span class="conf conf-high" title="Это произведение вы выбрали для такого названия в прошлый раз. Score ${best.score||0}">Выбрано раньше</span>${yes}${no}`
        :premodIsDoubtful(r)
        ?`<span class="conf conf-mid" title="Автор совпал, название — частично. Score ${best.score||0}. Проверьте и подтвердите">Средняя — проверьте</span>${yes}${no}`
        :r._confirmed
            ?`<span class="conf conf-high" title="Подтверждено архивариусом. Score ${best.score||0}">Проверено</span>`
            :LLC.ui.dt.confidence(best.score||0,premodFmtBreakdown(best));
    let h=`<div class="pm-best">${escHtml(fmtOptText(best.text))} ${premodWorkLink(best.value)}</div><div class="pm-meta">${conf}`;
    // отвергнутые скорингом варианты при совпадении — маленькая серая
    // пиктограмма у бейджа, а не большая синяя ссылка: основной сценарий —
    // доверие скорингу, но Архивариус может заглянуть и перепроверить
    if(r.options&&r.options.length>1)h+=`<button class="pm-opts-ico" data-action="premod-toggle-options" data-arg="${i}" title="Отвергнутые скорингом варианты (${r.options.length-1}) — показать для проверки" aria-label="Отвергнутые скорингом варианты (${r.options.length-1})">${LLC.ui.dt.icons.list}</button>`;
    // ручной выбор из отвергнутых вариантов обратим: возврат к «не найдено»
    if(r._manualPick)h+=`<button class="link-btn" data-action="premod-reset-pick" data-arg="${i}" title="Сбросить выбор — строка снова будет записана текстом">отменить выбор</button>`;
    return h+'</div>'+premodFormHtml(i)+premodPoemHtml(i)+premodWorkRenameHtml(i);
}
function initPremodDragDrop(){
    const tbody=document.querySelector('#premod-table tbody');
    if(!tbody||!window.LLC||!LLC.ui)return;
    LLC.ui.rowDrag(tbody,{
        handle:'.pmod-drag-handle',attr:'pi',
        label:i=>(i+1)+'. '+(premodSearchResults[i]?.search_title||'(пусто)'),
        onDrop:(from,target)=>{
            // строки content и premod связаны индексами — переносятся синхронно
            LLC.ui.moveIndex(contentNormalizedItems,from,target);
            const at=LLC.ui.moveIndex(premodSearchResults,from,target);
            premodChangedRows=LLC.ui.remapIndexSet(premodChangedRows,from,at);
            renderPremodResults();
        }
    });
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
/* ссылка на карточку произведения на LiveLib (29.12.2026): и выбранный
   вариант, и каждый отклонённый можно открыть глазами до решения */
function premodWorkLink(value,cls){
    if(!value)return '';
    return `<a href="https://www.livelib.ru/work/${value}" target="_blank" class="${cls||'pm-work-link'}" title="Открыть произведение на LiveLib" data-action="noop">↗</a>`;
}
/* отклонённые варианты списком вместо безликого select: у каждого ссылка
   на карточку, клик по тексту — выбор варианта */
function premodOptionsHtml(r,i){
    const rows=r.options.map((o,oi)=>{
        const sel=r.best_match&&o.value===r.best_match.value;
        return `<div class="pm-opt-row${sel?' pm-opt-sel':''}" data-action="premod-pick-option" data-arg="${i}" data-arg2="${oi}" title="Выбрать этот вариант">`
            +`<span class="pm-opt-text">${escHtml(fmtOptText(o.text.substring(0,120)))}</span>`
            +premodWorkLink(o.value)+'</div>';
    }).join('');
    return `<div id="premod-sel-${i}" class="pm-opts" style="display:none">${rows}</div>`;
}
function premodToggleOptions(idx){
    const sel=document.getElementById('premod-sel-'+idx);
    if(sel)sel.style.display=sel.style.display==='none'?'':'none';
}
function premodPickOption(idx,optIdx){
    premodChangeOption(idx,String(optIdx));
}
function premodChangeOption(idx,optIdx){
    const r=premodSearchResults[idx];
    const had=!!(r&&r.best_match);
    if(r&&r.options&&r.options[parseInt(optIdx)]){
        r.best_match={...r.options[parseInt(optIdx)],suggested:false};
        // выбор из списка — решение архивариуса, строка больше не сомнительна
        r._confirmed=true;
        // запоминаем ручное происхождение выбора — для ссылки «отменить выбор»
        r._manualPick=!had;
        // прежнее решение о названии относилось к другой карточке
        r._rename=null;
        if(!had||r.poem){
            // переход «не найдено → выбрано вручную»: меняется вся ячейка результата
            renderPremodResults();
            return;
        }
        const box=document.getElementById('premod-best-'+idx);
        if(box)box.innerHTML=premodBestHtml(idx);
    }
}
/* отмена ручного выбора: строка возвращается в состояние «не найдено — как текст»,
   отвергнутые варианты остаются доступными для повторного выбора */
function premodResetPick(idx){
    const r=premodSearchResults[idx];
    if(!r)return;
    r.best_match=null;
    r._manualPick=false;
    r._confirmed=false;
    renderPremodResults();
}
function premodAcceptSuggest(idx){
    const r=premodSearchResults[idx];
    if(!r||!r.best_match)return;
    r.best_match={...r.best_match,suggested:false};
    r._confirmed=true;
    renderPremodResults();
}
function premodRejectSuggest(idx){
    const r=premodSearchResults[idx];
    if(!r)return;
    r.best_match=null;
    r.rejected=true;
    r._manualPick=false;
    r._confirmed=false;
    // как у любого «не найдено» — по умолчанию новое произведение
    const ci=contentNormalizedItems[idx];
    if(!r.is_separator&&!r.is_text&&ci){
        r.is_new_work=true;r.is_work=false;
        ci.is_new_work=true;ci.is_work=false;
    }
    renderPremodResults();
}
/* строка требует внимания: средний кандидат или слабое совпадение */
function premodIsDoubtful(r){
    return !!(r&&r.best_match&&!r.is_separator&&!r.is_text&&!r.is_new_work
        &&!r._confirmed&&!r._manualPick&&!r.best_match.cached
        &&(r.best_match.suggested||(r.best_match.score||0)<1000));
}
/* клик по счётчику «сомнительно» — к следующей такой строке по кругу */
let _premodDoubtCursor=-1;
function premodJumpDoubtful(){
    const n=premodSearchResults.length;
    for(let k=1;k<=n;k++){
        const i=(_premodDoubtCursor+k)%n;
        if(premodIsDoubtful(premodSearchResults[i])){
            _premodDoubtCursor=i;
            const row=document.querySelector(`#premod-table tr[data-pi="${i}"]`);
            if(row){
                row.scrollIntoView({block:'center',behavior:'smooth'});
                row.classList.add('row-flash');
                setTimeout(()=>row.classList.remove('row-flash'),1200);
            }
            return;
        }
    }
}
function premodEditSearch(idx){
    const cell=document.getElementById('premod-search-'+idx);
    // клик внутри уже открытого поля всплывает до ячейки — не пересоздаём его
    if(!cell||cell.querySelector('input'))return;
    const r=premodSearchResults[idx];
    const cur=r.search_title||'';
    cell.innerHTML=`<input type="text" value="${escHtml(cur)}" style="width:100%;font-size:12px;padding:3px 6px;border:1px solid var(--accent);border-radius:4px;background:var(--surface);color:var(--text)" onkeydown="if(event.key==='Enter')this.blur()" onblur="premodSaveSearch(${idx},this.value)">`;
    cell.querySelector('input').focus();
}
/* нормализация для сравнения правки с оригиналом: невидимые различия
   (лишние пробелы) не должны навсегда помечать строку как изменённую */
function _premodNormCmp(s){
    return (s||'').replace(/\s+/g,' ').trim();
}
function premodSaveSearch(idx,val){
    val=val.trim();
    const r=premodSearchResults[idx];
    if(val && _premodNormCmp(val)!==_premodNormCmp(r.search_title)){
        r.search_title=val;
        contentNormalizedItems[idx].search_title=val;
        contentNormalizedItems[idx].title=val;
        contentNormalizedItems[idx].score_title=val;
        // Откат к оригиналу: состояние «изменено» вычисляется сравнением
        // с исходным запросом, а не липким флагом — если текст совпал
        // с первоначальным, перепоиск не нужен независимо от истории правок
        const orig=r._origSearch;
        if(orig && _premodNormCmp(val)===_premodNormCmp(orig.search_title)){
            r.options=orig.options;
            r.best_match=orig.best_match;
            r.searched=orig.searched;
            r._manualPick=false;
            premodChangedRows.delete(idx);
        }else{
            r.searched=false;
            r.best_match=null;
            r.options=[];
            r._manualPick=false;
            premodChangedRows.add(idx);
        }
    }
    renderPremodResults();
}
function premodEditTranslator(idx){
    const ci=contentNormalizedItems[idx];
    const cur=ci.translator||'';
    const cell=document.getElementById('premod-tr-'+idx);
    if(!cell||cell.querySelector('input'))return;
    cell.innerHTML=`<input type="text" value="${escHtml(cur)}" style="width:100%;font-size:11px;padding:3px 6px;border:1px solid var(--accent);border-radius:4px;background:var(--surface);color:var(--text)" onkeydown="if(event.key==='Enter')this.blur()" onblur="premodSaveTranslator(${idx},this.value)">`;
    cell.querySelector('input').focus();
}
function premodEditPages(idx){
    const ci=contentNormalizedItems[idx];
    const cur=ci.pages||'';
    const cell=document.getElementById('premod-pg-'+idx);
    if(!cell||cell.querySelector('input'))return;
    cell.innerHTML=`<input type="text" value="${escHtml(cur)}" style="width:100%;font-size:11px;padding:3px 6px;border:1px solid var(--accent);border-radius:4px;background:var(--surface);color:var(--text)" onkeydown="if(event.key==='Enter')this.blur()" onblur="premodSavePages(${idx},this.value)">`;
    cell.querySelector('input').focus();
}
function premodSavePages(idx,val){
    contentNormalizedItems[idx].pages=val.trim();
    renderPremodResults();
}
function premodSaveTranslator(idx,val){
    val=val.trim();
    const ci=contentNormalizedItems[idx];
    if(val!==(ci.translator||'')){
        ci.translator=val;
        // как у автора: ручное написание сверяется с карточкой произведения
        // при заполнении и чинит написание на сайте (28.12.2026)
        ci._translator_touched=true;
        premodChangedRows.add(idx);
    }
    renderPremodResults();
}
function premodEditAuthor(idx){
    const span=document.getElementById('premod-author-'+idx);
    if(!span||span.querySelector('input'))return;
    const ci=contentNormalizedItems[idx];
    const cur=(ci&&ci.author)||(premodBookAuthors.length===1?premodBookAuthors[0]:'');
    span.innerHTML=`<input type="text" value="${escHtml(cur)}" placeholder="пусто — это не автор" style="width:100%;font-size:11px;padding:2px 6px;border:1px solid var(--accent);border-radius:4px;background:var(--surface);color:var(--text)" onkeydown="if(event.key==='Enter')this.blur()" onblur="premodSaveAuthor(${idx},this.value)">`;
    span.querySelector('input').focus();
}
function premodSaveAuthor(idx,val){
    val=val.trim();
    const ci=contentNormalizedItems[idx];
    const prev=ci.author||'';
    if(_premodNormCmp(val)!==_premodNormCmp(prev)){
        ci.author=val;
        // правка руки важнее наследования: флаги происхождения снимаются;
        // отметка ручной правки — по ней карточка произведения получит
        // это написание автора при заполнении (27.12.2026)
        ci._author_touched=true;
        delete ci.author_inherited;
        // автор участвует в каскаде поиска — результат строки недействителен
        const r=premodSearchResults[idx];
        if(r){
            r.searched=false;
            r.best_match=null;
            r.options=[];
            r._manualPick=false;
        }
        premodChangedRows.add(idx);
    }
    renderPremodResults();
}
function premodChangeType(idx,type){
    const isSep=(type==='sep');
    const isTxt=(type==='text');
    const isWork=(type==='work');
    const isNew=(type==='new');
    const r=premodSearchResults[idx];
    r.is_separator=isSep;
    r.is_text=isTxt;
    r.is_new_work=isNew;
    r.is_work=isWork;
    contentNormalizedItems[idx].is_separator=isSep;
    contentNormalizedItems[idx].is_text=isTxt;
    contentNormalizedItems[idx].is_new_work=isNew;
    contentNormalizedItems[idx].is_work=isWork;
    // переключение типа не трогает поисковые данные: best_match и options
    // сохраняются, поэтому возврат к «произведению» бесплатен и не требует
    // перепоиска. Перепоиск нужен, только если поисковых данных нет вовсе —
    // строка никогда не искалась (служебная изначально, вставленная вручную)
    // либо правка запроса обесценила результаты (searched сброшен)
    if(isSep||isTxt){
        premodChangedRows.delete(idx);
    }else if(!r.searched){
        premodChangedRows.add(idx);
    }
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
            translator:ci.translator||'',
            title:ci.title||'',
            // начало стихотворения, если строку не переписали вручную
            search_alt:ci.search_alt&&ci.search_alt===ci.title?ci.search_alt:''
        };
    });
    // Mark rows as searching
    indices.forEach(i=>{
        const btn=document.querySelector(`tr[data-pi="${i}"] button[title="Повторный поиск"]`);
        if(btn){btn.classList.add('ib-busy');btn.disabled=true;}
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
            premodSearchResults[idx].searched=true;
            premodSearchResults[idx].poem=val.poem||null;
            premodSearchResults[idx]._rename=null;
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
    const indices=Array.from(premodChangedRows).filter(i=>{
        const r=premodSearchResults[i];
        return r&&!r.is_separator&&!r.is_text;
    }).sort((a,b)=>a-b);
    if(!indices.length){showToastError('Нет изменённых строк');return}
    _doResearch(indices);
}
function premodBackToPreview(){
    if(window.__llcShowImportArtifacts)window.__llcShowImportArtifacts(true);
    document.getElementById('content-step-premod').style.display='none';
    document.getElementById('content-step-preview').style.display='';
}
function confirmPremodFill(){
    const err=document.getElementById('error-msg');err.textContent='';
    if(!premodSearchResults.length){err.textContent='Нет результатов';return}
    const unmatched=premodSearchResults.filter(r=>!r.is_separator&&!r.is_text&&!r.is_new_work&&!r.best_match).length;
    const newCount=premodSearchResults.filter(r=>r.is_new_work).length;
    const realChanged=Array.from(premodChangedRows).filter(i=>{
        const r=premodSearchResults[i];
        return r&&!r.is_separator&&!r.is_text;
    });
    let text=`Заполнить содержание книги на сайте?\n\nПунктов: ${premodSearchResults.length}`;
    if(unmatched)text+=`, без совпадения: ${unmatched} (будут как текст)`;
    if(newCount)text+=`, новых произведений: ${newCount} (будут созданы на LiveLib)`;
    const doubtful=premodSearchResults.filter(premodIsDoubtful).length;
    if(doubtful)text+=`
Не проверено сомнительных совпадений: ${doubtful} — они будут привязаны как есть.`;
    const noForm=premodSearchResults.filter(premodFormMissing).length;
    const addForm=premodSearchResults.filter((r,i)=>premodFormToAdd(i)).length;
    if(addForm)text+=`\nФорма будет добавлена в карточки произведений на LiveLib: ${addForm}.`;
    const renames=premodSearchResults.filter((r,i)=>premodRename(i)).length;
    if(renames)text+=`
Название будет дополнено первой строкой: ${renames}.`;
    if(noForm>addForm)text+=`\nБез формы останутся: ${noForm-addForm}.`;
    const noOrig=premodSearchResults.filter((r,i)=>premodNoOriginal(i)).length;
    if(noOrig)text+=`\nПереводы, у которых не выбран язык оригинала: ${noOrig}. На LiveLib он останется пустым.`;
    if(realChanged.length)text+=`\nВнимание: ${realChanged.length} изменённых строк без перепоиска.`;
    llcConfirm(text,'Заполнить',()=>doPremodFill());
}
function doPremodFill(){
    // как и прямое заполнение — через merge preview с таблицей бейджей
    startFillMergePreview(premodBookUrl,contentNormalizedItems,
        premodSearchResults.map((r,i)=>({...r,add_form:premodFormToAdd(i),rename:premodRename(i),check_cards:premodCheckCards(i)})));
}

// LLC-075 bindings: делегированные обработчики динамической разметки
LLC.bindings.register('premod-edit-search',(e,el)=>premodEditSearch(parseInt(el.dataset.arg,10)));
LLC.bindings.register('premod-edit-translator',(e,el)=>premodEditTranslator(parseInt(el.dataset.arg,10)));
LLC.bindings.register('premod-apply-translator-down',(e,el)=>{
    e.stopPropagation();
    applyTranslatorDown(contentNormalizedItems,premodSearchResults,parseInt(el.dataset.arg,10),renderPremodResults);
});
LLC.bindings.register('premod-show-cards',premodShowCards);
LLC.bindings.register('premod-set-rename',(e,el)=>{premodSearchResults[parseInt(el.dataset.arg,10)]._rename=el.checked;renderPremodResults()});
LLC.bindings.register('premod-edit-pages',(e,el)=>premodEditPages(parseInt(el.dataset.arg,10)));
LLC.bindings.register('premod-edit-author',(e,el)=>premodEditAuthor(parseInt(el.dataset.arg,10)));
LLC.bindings.register('premod-apply-author-down',(e,el)=>{
    e.stopPropagation();
    premodApplyAuthorDown(parseInt(el.dataset.arg,10));
});
LLC.bindings.register('toggle-translator-col-premod',()=>{showTranslatorColPremod=!showTranslatorColPremod;renderPremodResults()});
LLC.bindings.register('premod-insert-row',(e,el)=>premodInsertRow(parseInt(el.dataset.arg,10)));
LLC.bindings.register('premod-remove-row',(e,el)=>premodRemoveRow(parseInt(el.dataset.arg,10)));
LLC.bindings.register('premod-research-row',(e,el)=>premodResearchRow(parseInt(el.dataset.arg,10)));
LLC.bindings.register('premod-toggle-options',(e,el)=>premodToggleOptions(parseInt(el.dataset.arg,10)));
LLC.bindings.register('premod-pick-option',(e,el)=>premodPickOption(parseInt(el.dataset.arg,10),parseInt(el.dataset.arg2,10)));
LLC.bindings.register('premod-reset-pick',(e,el)=>premodResetPick(parseInt(el.dataset.arg,10)));
LLC.bindings.register('premod-accept-suggest',(e,el)=>premodAcceptSuggest(parseInt(el.dataset.arg,10)));
LLC.bindings.register('premod-reject-suggest',(e,el)=>premodRejectSuggest(parseInt(el.dataset.arg,10)));
LLC.bindings.register('premod-set-form',(e,el)=>premodSetForm(parseInt(el.dataset.arg,10),el.value));
LLC.bindings.register('premod-set-orig',(e,el)=>premodSetOrig(parseInt(el.dataset.arg,10),el));
LLC.bindings.register('premod-set-lang',(e,el)=>premodSetLang(parseInt(el.dataset.arg,10),el.value));
LLC.bindings.register('premod-apply-langs',(e,el)=>premodApplyLangs(parseInt(el.dataset.arg,10)));
LLC.bindings.register('premod-apply-form',(e,el)=>premodApplyForm(parseInt(el.dataset.arg,10)));
LLC.bindings.register('premod-jump-doubtful',()=>premodJumpDoubtful());
LLC.bindings.register('premod-set-type',(e,el)=>premodChangeType(parseInt(el.dataset.arg,10),el.dataset.arg2));
