/*
 * Центральное связывание событий UI (LLC-075).
 *
 * Заменяет inline onclick/onchange/oninput handlers на делегирование:
 * - статические элементы template используют data-action (+ data-arg/data-view/…);
 * - динамическая разметка модулей использует тот же механизм;
 * - модули регистрируют обработчики через LLC.bindings.register(name, fn)
 *   при загрузке файла; bindings.js загружается раньше всех feature-модулей.
 *
 * Семантика: на один click срабатывает ОДИН обработчик — ближайший [data-action]
 * к target (closest). Это заменяет stopPropagation-цепочки legacy: вложенная
 * кнопка перехватывает событие у родительской карточки. Там, где раньше был
 * чистый stopPropagation без действия, ставится data-action="noop".
 *
 * Форма элементов (select/input/checkbox) используют data-action-change /
 * data-action-input — click-делегация их не трогает.
 *
 * Обработчик получает (event, element) — element это несущий data-action
 * элемент, НЕ target. Аргументы передаются через data-arg (строка; числовые
 * индексы парсятся обработчиком), data-arg2, data-view и т.п.
 */
(function(){
'use strict';
const handlers={};
window.LLC=window.LLC||{};
LLC.bindings={
    register:function(name,fn){handlers[name]=fn;},
    // для тестов: проверка наличия регистрации
    has:function(name){return Object.prototype.hasOwnProperty.call(handlers,name);}
};

function dispatchAttr(attr){
    return function(e){
        const el=e.target.closest?e.target.closest('['+attr+']'):null;
        if(!el)return;
        const fn=handlers[el.getAttribute(attr)];
        if(fn)fn(e,el);
    };
}
document.addEventListener('click',dispatchAttr('data-action'));
document.addEventListener('change',dispatchAttr('data-action-change'));
document.addEventListener('input',dispatchAttr('data-action-input'));

/* Внешние ссылки открываются в системном браузере пользователя, а не внутри
   app-окна (у него отдельный профиль без сессий и вкладок пользователя).
   Capture-фаза — перехват раньше любой навигации и делегированных handlers. */
document.addEventListener('click',function(e){
    if(e.defaultPrevented||e.button!==0)return;
    const a=e.target.closest?e.target.closest('a[href]'):null;
    if(!a)return;
    const href=a.getAttribute('href')||'';
    if(!/^https?:\/\//i.test(href))return;
    try{
        if(new URL(href).host===location.host)return; // внутренняя навигация
    }catch(err){return}
    e.preventDefault();
    e.stopPropagation();
    if(window.LLC&&LLC.api&&LLC.api.openExternal){
        LLC.api.openExternal(href).catch(()=>{window.open(href,'_blank')});
    }else{
        window.open(href,'_blank');
    }
},true);

// вспомогательное: числовой аргумент
function intArg(el){return parseInt(el.dataset.arg,10);}

/* ===== статические обработчики template ===== */
/* регистрация отложена до DOMContentLoaded: функции объявлены в feature-модулях
   и доступны глобально сразу после их загрузки, но bindings.js загружается
   РАНЬШЕ них — поэтому регистрируем лениво через обёртки с поздним связыванием. */
function lazy(fn){return function(e,el){fn(e,el);};}

const R=LLC.bindings.register;
// header / screens
R('go-back',lazy(()=>goBack()));
R('show-terminal',lazy(()=>showScreen('screen-terminal')));
R('open-settings',lazy(()=>openSettings()));
R('toggle-theme',lazy(()=>toggleTheme()));
R('close-settings',lazy(()=>closeSettings()));
R('download-logs',lazy(()=>downloadLogs()));
R('download-diagnostics',lazy(()=>downloadDiagnostics()));
R('save-settings',lazy(()=>saveSettings()));
R('toggle-password',lazy(()=>togglePasswordVisibility()));
R('confirm-yes',()=>{const cb=_confirmCb;closeConfirmDialog();if(cb)cb();});
R('confirm-cancel',lazy(()=>closeConfirmDialog()));
R('term-pause',lazy(()=>termTogglePause()));
R('term-filter',(e,el)=>termApplyFilter(el.value));
R('term-clear-filter',lazy(()=>termClearFilter()));
R('apply-ui-scale',lazy(()=>applyUiScale()));
R('paste-into',(e,el)=>{
    const inp=document.getElementById(el.dataset.target);
    if(!inp||!navigator.clipboard)return;
    navigator.clipboard.readText().then(t=>{if(t){inp.value=t.trim();inp.focus();}}).catch(()=>{});
});
R('switch-mode',(e,el)=>switchMode(el.dataset.arg));
R('start-series-index',()=>startSeriesIndex());
R('open-series-index',(e,el)=>openSeriesIndex(el.dataset.arg));
R('apply-series-filter',()=>applySeriesFilter());
R('series-toggle-finding',(e,el)=>toggleSeriesFinding(el.dataset.arg,parseInt(el.dataset.arg2,10)));
R('series-clear-finding',()=>clearSeriesFinding());
R('series-sort',(e,el)=>toggleSeriesSort(el.dataset.arg));
R('series-export',(e,el)=>exportSeriesList(el));
R('show-favs-screen',lazy(()=>showFavsScreen()));
// input flows
R('start-parsing',lazy(()=>startParsing()));
R('add-url-row',lazy(()=>addUrlRow()));
R('remove-url-row',(e,el)=>removeUrlRow(el));
R('start-books-parsing',lazy(()=>startBooksParsing()));
R('start-author-parsing',lazy(()=>startAuthorParsing()));
R('select-content-widget',(e,el)=>selectContentWidget(el.dataset.arg));
// content flow
R('normalize-content',lazy(()=>normalizeContent()));
R('load-active-content',lazy(()=>loadActiveContent()));
R('show-snapshot-restore',lazy(()=>showSnapshotRestore()));
R('close-snapshot-restore',lazy(()=>closeSnapshotRestore()));
R('apply-snapshot-restore',(e,el)=>applySnapshotRestore(el.dataset.arg));
R('start-copy-content',lazy(()=>startCopyContent()));
R('content-back-to-input',lazy(()=>contentBackToInput()));
R('content-retry-normalize',lazy(()=>contentRetryNormalize()));
R('insert-last-content-item',lazy(()=>insertContentItem(contentNormalizedItems.length-1)));
R('start-content-search',lazy(()=>startContentSearch()));
R('confirm-content-fill',lazy(()=>confirmContentFill()));
// premod
R('premod-back-to-preview',lazy(()=>premodBackToPreview()));
R('premod-research-changed',lazy(()=>premodResearchChanged()));
R('confirm-premod-fill',lazy(()=>confirmPremodFill()));
// edit content
R('edit-content-back',lazy(()=>editContentBack()));
R('edit-research-changed',lazy(()=>editResearchChanged()));
R('edit-insert-new-row',lazy(()=>editInsertNewRow()));
R('edit-mark-all-delete',lazy(()=>editMarkAllDelete()));
R('confirm-edit-content',lazy(()=>confirmEditContent()));
// terminal
R('stop-parsing',lazy(()=>stopParsing()));
R('minimize-terminal',lazy(()=>minimizeTerminal()));
// results / saved / viz
R('open-save-dialog',lazy(()=>openSaveDialog()));
R('refresh-results',lazy(()=>refreshResults()));
R('go-to-saved',lazy(()=>goToSaved()));
R('open-viz-save-dialog',lazy(()=>openVizSaveDialog()));
R('viz-undo',lazy(()=>vizUndo()));
R('open-compare',lazy(()=>openCompare()));
R('reset-selection',lazy(()=>resetSelection()));
R('scroll-top',lazy(()=>LLC.ui.scrollActiveTop()));
R('set-viz-view',(e,el)=>setVizView(el.dataset.view));
// overlays: закрытие по клику на фон (target === сам overlay)
R('overlay-self-close',(e,el)=>{if(e.target===el&&!el.dataset.locked)el.classList.remove('active');});
// скрытие overlay/диалога по id из data-target; data-locked снимается —
// закрытие штатной кнопкой разрешается всегда, замок только от случайных кликов
R('dismiss',(e,el)=>{const t=document.getElementById(el.dataset.target);if(t){t.classList.remove('active');delete t.dataset.locked;}});
R('confirm-save',lazy(()=>confirmSave()));
// compare diff toggle (change)
R('render-compare-diff',(e,el)=>renderCompare(el.checked));
// фильтры — одинаковые функции на change и input
R('apply-filters',lazy(()=>applyFilters()));
R('apply-viz-filters',(e,el)=>{if(typeof syncAnthologyFilters==='function')syncAnthologyFilters(el.id);applyVizFilters();});
R('apply-fav-filters',lazy(()=>applyFavFilters()));
// noop — замена чистого stopPropagation в динамической разметке
R('noop',()=>{});
})();
