/*
 * Баннер автообновления.
 *
 * Backend (updater.py) проверяет GitHub Releases при старте и раз в час;
 * этот модуль опрашивает /api/update/status и показывает баннер в шапке:
 * - «Доступна версия X» → кнопка «Скачать»;
 * - прогресс скачивания;
 * - «установлено, перезапустить» → подтверждение → apply → приложение
 *   завершается, установщик заменяет файлы и запускает новую версию.
 *
 * Ручная проверка доступна из меню трея и кнопкой в настройках.
 * Опрос статуса — раз в 30 секунд: приложение открыто весь день, а релиз
 * может выйти в любой момент; состояние на backend обновляется независимо.
 */
(function(){
'use strict';

let pollTimer=null;
let pollIntervalMs=30000;
let applying=false;
// версия сервера при загрузке страницы: если позже сервер начнёт отвечать
// другой версией — приложение обновилось и перезапустилось, страница устарела
let serverVersion=null;

function el(id){return document.getElementById(id);}

function banner(){return el('update-banner');}

function show(text,btnText){
    const b=banner();if(!b)return;
    b.style.display='flex';
    el('update-banner-text').textContent=text;
    const btn=el('update-banner-btn');
    btn.textContent=btnText;
    btn.style.display=btnText?'':'none';
}

function hide(){
    const b=banner();if(!b)return;
    b.style.display='none';
}

function setProgress(pct){
    const wrap=el('update-banner-progress');
    if(!wrap)return;
    if(pct==null){wrap.style.display='none';return;}
    wrap.style.display='';
    el('update-banner-fill').style.width=pct+'%';
}

async function refresh(){
    let st;
    try{
        st=await LLC.api.updateStatus();
    }catch(e){return;}
    // watchdog перезапуска: сервер отвечает другой версией — значит приложение
    // уже обновлено и запущено заново, а эта страница принадлежит старому UI.
    // Перезагружаемся, чтобы подхватить свежий интерфейс; проверка стоит
    // раньше флага applying, который иначе навсегда блокирует обновление баннера
    if(st.current){
        if(serverVersion===null){
            serverVersion=st.current;
        }else if(st.current!==serverVersion){
            location.reload();
            return;
        }
    }
    if(applying)return;
    // зеркало в окне настроек: те же действия, что у баннера, доступны
    // не закрывая настройки — иначе после «Проверить обновления» окно
    // приходилось закрывать, чтобы нажать «Скачать» в шапке (22.12.2026)
    const sb=document.getElementById('update-settings-btn');
    const sp=document.getElementById('update-settings-progress');
    if(sb){
        sb.disabled=false;
        if(st.state==='available'||(st.state==='error'&&st.error&&st.latest)){
            sb.style.display='';sb.textContent='Скачать обновление';
            if(sp)sp.textContent='';
        }else if(st.state==='ready'){
            sb.style.display='';sb.textContent='Установить и перезапустить';
            if(sp)sp.textContent='';
        }else if(st.state==='downloading'){
            sb.style.display='';sb.textContent='Скачивается…';sb.disabled=true;
            if(sp)sp.textContent=(st.progress||0)+'%';
        }else if(st.state==='applying'){
            sb.style.display='';sb.textContent='Установка…';sb.disabled=true;
            if(sp)sp.textContent='';
        }else{
            sb.style.display='none';
            if(sp)sp.textContent='';
        }
    }
    if(st.state==='available'){
        show('Доступна новая версия '+st.latest+' (у вас '+st.current+')','Скачать обновление');
        setProgress(null);
    }else if(st.state==='downloading'){
        show('Скачивается обновление '+st.latest+'…','');
        setProgress(st.progress||0);
    }else if(st.state==='ready'){
        show('Обновление '+st.latest+' готово к установке','Установить и перезапустить');
        setProgress(100);
    }else if(st.state==='applying'){
        show('Установка обновления, приложение перезапустится…','');
        setProgress(100);
    }else if(st.state==='error'&&st.error&&st.latest){
        // ошибку скачивания показываем только если версия была найдена —
        // отсутствие сети при пассивной проверке пользователя не беспокоит
        show('Не удалось скачать обновление: '+st.error,'Повторить');
        setProgress(null);
    }else{
        hide();
        setProgress(null);
    }
}

async function onAction(){
    let st;
    try{
        st=await LLC.api.updateStatus();
    }catch(e){return;}
    if(st.state==='available'||st.state==='error'){
        await LLC.api.updateDownload();
        // чаще опрашиваем во время скачивания
        pollIntervalMs=1000;restartPoll();
        refresh();
    }else if(st.state==='ready'){
        llcConfirm(
            'Приложение будет закрыто, обновление установлено, затем LiveLib Compare запустится снова. Активные задачи будут остановлены. Продолжить?',
            'Обновить',
            async()=>{
                applying=true;
                show('Установка обновления, приложение перезапустится…','');
                try{await LLC.api.updateApply();}catch(e){}
            }
        );
    }
}

function restartPoll(){
    if(pollTimer)clearInterval(pollTimer);
    pollTimer=setInterval(refresh,pollIntervalMs);
}

function dismiss(){
    hide();
    // скрытие — только до следующего изменения состояния: баннер вернётся,
    // когда начнётся/закончится скачивание или выйдет ещё более новая версия
    if(pollTimer)clearInterval(pollTimer);
    pollTimer=setInterval(refresh,10*60*1000);
}

async function manualCheck(){
    const msg=document.getElementById('update-check-msg');
    if(msg)msg.textContent='проверяю…';
    try{
        await LLC.api.updateCheck();
    }catch(e){}
    pollIntervalMs=2000;restartPoll();
    setTimeout(async()=>{
        try{
            const st=await LLC.api.updateStatus();
            if(msg){
                if(st.state==='available'||st.state==='ready')msg.textContent='есть новая версия '+st.latest;
                else if(st.state==='none')msg.textContent='у вас последняя версия';
                else if(st.state==='error')msg.textContent=st.error||'нет связи с сервером обновлений';
                else msg.textContent='';
            }
        }catch(e){if(msg)msg.textContent='';}
        pollIntervalMs=30000;restartPoll();
    },6000);
}

LLC.bindings.register('update-banner-action',()=>onAction());
LLC.bindings.register('update-banner-dismiss',()=>dismiss());
LLC.bindings.register('check-updates-manual',()=>manualCheck());
LLC.bindings.register('update-settings-action',()=>onAction());

document.addEventListener('DOMContentLoaded',()=>{
    refresh();
    restartPoll();
});
})();
