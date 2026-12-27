let currentTaskId=null,currentEvtSource=null,totalEditions=0,parsedEditions=0;
let allEditions=[];
let selectedSet=new Set();
let currentMode='editions';
let currentParseUrl='';
let currentSaveId=null;
let parsingActive=false;
let pendingTaskId=null;
let parseSaveId=null; // saveId captured at parse start to avoid race conditions



/* ===== TOAST ===== */
let _toastTimer=null;
function showToast(text,btnText,btnFn,variant){
    const t=document.getElementById('toast');
    t.classList.remove('active','toast-success','toast-error');
    if(variant)t.classList.add('toast-'+variant);
    document.getElementById('toast-text').textContent=text;
    const btn=document.getElementById('toast-btn');
    if(btnText){btn.textContent=btnText;btn.style.display='';btn.onclick=()=>{t.classList.remove('active');btnFn&&btnFn()}}
    else btn.style.display='none';
    t.classList.add('active');
    if(_toastTimer)clearTimeout(_toastTimer);
    _toastTimer=setTimeout(()=>{t.classList.remove('active');_toastTimer=null},8000);
}
function showToastSuccess(text){showToast(text,null,null,'success')}
function showToastError(text){showToast(text,null,null,'error')}

function showScreen(id){document.querySelectorAll('.screen').forEach(s=>s.classList.remove('active'));document.getElementById(id).classList.add('active');if(window.LLC&&LLC.ui)LLC.ui.syncScrollTopBtn();syncWizardMode()}

/* Рабочие шаги «Содержания» (предпросмотр/проверка/редактирование) занимают
   весь экран: вкладки и рамка стартовой карточки скрываются, таблица
   растягивается по высоте, панель действий закреплена внизу */
function syncWizardMode(){
    const scr=document.getElementById('screen-input');
    if(!scr)return;
    const panel=document.getElementById('mode-content');
    const vis=id=>{const el=document.getElementById(id);return !!el&&el.style.display!=='none'};
    const on=!!panel&&panel.classList.contains('active')
        &&(vis('content-step-preview')||vis('content-step-premod')||vis('content-step-edit'));
    scr.classList.toggle('wizard',on);
}

/* ===== MODE SWITCH ===== */
function switchMode(mode){
    document.querySelectorAll('.mode-tab').forEach(t=>t.classList.remove('active'));
    document.querySelectorAll('.mode-panel').forEach(p=>p.classList.remove('active'));
    const savedBtn=document.getElementById('btn-saved-icon');
    if(savedBtn)savedBtn.classList.remove('active');
    const tabs=document.querySelectorAll('.mode-tab');
    const modeMap={editions:0,books:1,viz:2,content:3,series:4};
    if(mode in modeMap){
        tabs[modeMap[mode]].classList.add('active');
        document.getElementById('mode-'+mode).classList.add('active');
        if(mode==='content'){
            document.getElementById('content-widgets').style.display='';
            document.getElementById('content-step-preview').style.display='none';
            document.getElementById('content-step-premod').style.display='none';
            document.getElementById('content-step-edit').style.display='none';
        }
    }else if(mode==='saved'){
        if(savedBtn)savedBtn.classList.add('active');
        document.getElementById('mode-saved').classList.add('active');
        loadSavedList();
    }
    document.getElementById('error-msg').textContent='';
    document.getElementById('screen-input').dataset.mode=mode;
    syncWizardMode();
}


function disableInputs(v){
    document.getElementById('btn-start').disabled=v;
    document.getElementById('btn-start-books').disabled=v;
    document.getElementById('btn-start-viz').disabled=v;
    document.getElementById('btn-start-content').disabled=v;
    document.getElementById('btn-normalize-content').disabled=v;
    const bs=document.getElementById('btn-start-series');if(bs)bs.disabled=v;
}
/* ===== FUN FACTS (from API with fallback) ===== */
const fallbackFacts=[
    ['\u{1F4DA}','Самая длинная книга — «В поисках утраченного времени» Пруста: ~1,2 млн слов.'],
    ['\u{1F4D6}','Слово «бестселлер» впервые появилось в 1889 году в газете The Kansas Times & Star.'],
    ['\u{1F4A1}','Агата Кристи — самый переводимый автор художественной литературы: 103 языка.'],
    ['\u{1F4AD}','Гоголь сжёг второй том «Мёртвых душ» за 10 дней до смерти.'],
    ['\u2615','Пушкин писал «Евгения Онегина» 7 лет. Роман содержит 5541 строку.'],
    ['\u{1F3A8}','Достоевский написал «Игрока» за 26 дней, диктуя стенографистке.'],
];
let funFactTimer=null;
let factCache=[];
function fetchFunFact(){
    return fetch('/api/fun-fact').then(r=>r.json()).then(d=>[d.icon,d.text]).catch(()=>{
        const f=fallbackFacts[Math.floor(Math.random()*fallbackFacts.length)];return f;
    });
}
function startFunFacts(){
    const el=document.getElementById('fun-fact');
    el.style.display='flex';
    fetchFunFact().then(([icon,text])=>{
        el.querySelector('.fun-fact-icon').textContent=icon;
        el.querySelector('.fun-fact-text').textContent=text;
    });
    funFactTimer=setInterval(()=>{
        el.classList.add('fade-out');
        setTimeout(()=>{
            fetchFunFact().then(([icon,text])=>{
                el.querySelector('.fun-fact-icon').textContent=icon;
                el.querySelector('.fun-fact-text').textContent=text;
                el.classList.remove('fade-out');
            });
        },500);
    },12000);
}
function stopFunFacts(){
    if(funFactTimer){clearInterval(funFactTimer);funFactTimer=null}
    document.getElementById('fun-fact').style.display='none';
}

function resetTerminal(){
    document.getElementById('terminal').innerHTML='';
    document.getElementById('progress-bar').style.width='0%';
    document.getElementById('progress-text').textContent='';
    document.getElementById('btn-stop').style.display='block';
    document.getElementById('btn-minimize').style.display='block';
    totalEditions=0;parsedEditions=0;selectedSet.clear();updateFab();
    parsingActive=true;
    document.getElementById('header-progress').classList.add('active');
    document.getElementById('hp-text').textContent='Парсинг...';
    startFunFacts();
}

function stopParsing(){
    if(currentEvtSource){currentEvtSource.cancel();currentEvtSource=null}
    else if(currentTaskId)LLC.api.cancelTask(currentTaskId).catch(()=>{})
    stopFunFacts();disableInputs(false);
    parsingActive=false;
    document.getElementById('header-progress').classList.remove('active');
    showScreen('screen-input');
}
function minimizeTerminal(){
    showScreen('screen-input');
}
function startStream(taskId){
    pendingTaskId=taskId;
    const terminal=document.getElementById('terminal');
    // SSE lifecycle/parsing/rendering делегированы task-stream module (LLC-067);
    // mode-specific result loading — explicit handler handleTaskDone.
    const controller=LLC.taskStream.createController({
        taskId:taskId,
        terminal:terminal,
        mode:currentMode,
        onDone:function(id){handleTaskDone(id,terminal)},
    });
    currentEvtSource=controller;
}

function handleTaskDone(taskId,terminal){
    currentEvtSource=null;
    parsingActive=false;
    document.getElementById('header-progress').classList.remove('active');
    const last=terminal.lastElementChild;
    if(last&&last.textContent.includes('Отменено')){disableInputs(false);showScreen('screen-input');return}
    document.getElementById('progress-bar').style.width='100%';
    document.getElementById('progress-text').textContent='Загрузка результатов...';
    document.getElementById('btn-stop').style.display='none';
    document.getElementById('btn-minimize').style.display='none';
    stopFunFacts();
    if(currentMode==='edit_load'){
        document.getElementById('progress-text').textContent='Содержание загружено';
        disableInputs(false);
        setTimeout(()=>loadEditContentResults(taskId),500);
        return;
    }
    if(currentMode==='create_book'){
        document.getElementById('progress-text').textContent='Создание завершено';
        disableInputs(false);
        if(window.__llcAfterCreateBook)setTimeout(()=>window.__llcAfterCreateBook(taskId),500);
        return;
    }
    if(currentMode==='content_search'){
        document.getElementById('progress-text').textContent='Поиск завершён';
        disableInputs(false);
        setTimeout(()=>loadSearchResults(taskId),500);
        return;
    }
    if(currentMode==='content'){
        document.getElementById('progress-text').textContent='Заполнение завершено';
        // отчёт показывается всегда, даже если результаты задачи недоступны
        LLC.api.taskResults(taskId).catch(()=>null).then(data=>{
            LLC.fillReport.show(terminal,data&&data.fill_report);
            if(!document.getElementById('screen-terminal').classList.contains('active')){
                showToast('Заполнение завершено','Посмотреть отчёт',()=>{
                    showScreen('screen-terminal');
                    terminal.querySelector('.fill-report').scrollIntoView({block:'start'});
                });
            }
        });
        disableInputs(false);
        return;
    }
    if(currentMode==='series'){
        document.getElementById('progress-text').textContent='Сбор завершён';
        disableInputs(false);
        refreshSeriesIndexesList();
        const onTerm=document.getElementById('screen-terminal').classList.contains('active');
        if(onTerm){setTimeout(()=>loadSeriesResults(taskId),500)}
        else{showToast('Индекс серии собран','Посмотреть',()=>loadSeriesResults(taskId))}
        return;
    }
    const onTerminal=document.getElementById('screen-terminal').classList.contains('active');
    if(onTerminal){
        setTimeout(()=>{if(currentMode==='viz')loadVizResults(taskId);else loadResults(taskId)},500);
    }else{
        showToast('Парсинг завершён','Посмотреть',()=>{if(currentMode==='viz')loadVizResults(taskId);else loadResults(taskId)});
    }
    return;

}


/* ===== GLOBAL KEYBOARD =====
   Единый обработчик: раньше два дублирующих listener'а запускали сравнение
   по Enter дважды, а Esc закрывал не все окна. */
function closeTopOverlay(){
    const plan=document.getElementById('update-plan-overlay');
    if(plan){plan.remove();return true}
    const confirmDlg=document.getElementById('confirm-dialog');
    if(confirmDlg.classList.contains('active')){closeConfirmDialog();return true}
    const snap=document.getElementById('snapshot-restore-overlay');
    if(snap&&snap.style.display!=='none'){closeSnapshotRestore();return true}
    if(document.getElementById('settings-overlay').style.display!=='none'){closeSettings();return true}
    for(const id of ['save-dialog','modal-overlay','compare-overlay','toast']){
        const el=document.getElementById(id);
        // data-locked — диалог с вводом данных (создание книги): случайный
        // Esc не должен хоронить введённые поля, только штатная «Отмена»
        if(el.classList.contains('active')){if(!el.dataset.locked)el.classList.remove('active');return true}
    }
    return false;
}
document.addEventListener('keydown',function(e){
    if(e.key==='Escape'){
        if(document.body.classList.contains('dnd-dragging')||document.body.classList.contains('cnt-dragging'))return;
        if(closeTopOverlay())e.preventDefault();
        return;
    }
    if(e.key!=='Enter'||e.ctrlKey||e.shiftKey||e.altKey)return;
    const active=document.activeElement;
    // textarea — многострочный ввод, Enter не перехватываем
    if(active&&active.tagName==='TEXTAREA')return;
    const sd=document.getElementById('save-dialog');
    if(sd.classList.contains('active')){e.preventDefault();confirmSave();return}
    if(document.getElementById('settings-overlay').style.display!=='none')return;
    if(!document.getElementById('screen-input').classList.contains('active'))return;
    if(!active||active.tagName!=='INPUT')return;
    const panel=document.querySelector('.mode-panel.active');
    if(!panel)return;
    if(panel.id==='mode-editions'){e.preventDefault();startParsing()}
    else if(panel.id==='mode-books'){e.preventDefault();startBooksParsing()}
    else if(panel.id==='mode-viz'){e.preventDefault();startAuthorParsing()}
});

// Init
document.addEventListener('DOMContentLoaded',()=>{
    loadSavedList();
    updateThemeIcon();
    renderHistory();
});

// LLC-075 bindings: делегированные обработчики динамической разметки
LLC.bindings.register('done-new-content',()=>{if(window.__llcClearImportArtifacts)window.__llcClearImportArtifacts();delete window.__llcFreshBookUrl;contentBackToInput();showScreen('screen-input');switchMode('content');disableInputs(false);});
LLC.bindings.register('done-new-editions',()=>{showScreen('screen-input');switchMode('editions');disableInputs(false);});
LLC.bindings.register('done-new-viz',()=>{showScreen('screen-input');switchMode('viz');disableInputs(false);});
