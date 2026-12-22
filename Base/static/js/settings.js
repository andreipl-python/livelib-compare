/*
 * Settings feature: settings UI и theme (LLC-070).
 *
 * Settings contract синхронизирован с backend security (LLC-060): password
 * поле отображает masked value, masked никогда не отправляется как пароль.
 * localStorage ключи `llc-theme` не затронуты — theme IIFE перенесён verbatim.
 */

/* ===== THEME ===== */
(function(){const t=localStorage.getItem('llc-theme');if(t)document.documentElement.dataset.theme=t})();
/* масштаб интерфейса применяется модулем ui.js (LLC.ui.applyScale) */
function applyUiScale(){
    const sel=document.getElementById('set-ui-scale');
    LLC.ui.setScale(sel?sel.value:'auto');
}
function openSettings(){
    LLC.api.getSettings().then(data=>{
        document.getElementById('set-login').value=data.livelib_login||'';
        document.getElementById('set-password').value=data.livelib_password_masked||'';
        document.getElementById('set-tg-chat').value=data.telegram_chat_id||'';
        document.getElementById('settings-msg').textContent='';
        const sc=document.getElementById('set-ui-scale');
        if(sc)sc.value=LLC.ui.scaleSetting();
        const cu=document.getElementById('set-check-updates');
        if(cu)cu.checked=data.check_updates!==false;
        const nwt=document.getElementById('set-newwork-test');
        if(nwt)nwt.checked=data.new_work_test_mode===true;
        document.getElementById('settings-overlay').style.display='';
    }).catch(()=>{document.getElementById('settings-overlay').style.display=''});
    LLC.api.logsInfo().then(data=>{
        const sz=data.size_bytes||0;
        const label=sz<1024?sz+' Б':sz<1048576?Math.round(sz/1024)+' КБ':(sz/1048576).toFixed(1)+' МБ';
        document.getElementById('set-log-size').textContent='Размер: '+label;
    }).catch(()=>{document.getElementById('set-log-size').textContent=''});
}
function downloadLogs(){
    // blob+anchor в DOM: window.open в app-режиме Chrome порождает пустое
    // окно браузера, а anchor[download] скачивает внутри окна программы
    // (инцидент 22.12.2026); anchor обязан быть в DOM — иначе click молчит
    fetch('/logs/download').then(r=>{
        if(!r.ok)throw new Error('download failed');
        return r.blob().then(blob=>({blob:blob,disposition:r.headers.get('Content-Disposition')||''}));
    }).then(({blob,disposition})=>{
        const m=/filename="?([^";]+)"?/.exec(disposition);
        const url=URL.createObjectURL(blob);
        const a=document.createElement('a');
        a.href=url;
        a.download=m?m[1]:'livelib_compare_logs.txt';
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(()=>URL.revokeObjectURL(url),5000);
    }).catch(()=>{});
}
function closeSettings(){document.getElementById('settings-overlay').style.display='none'}
function saveSettings(){
    const tg=document.getElementById('set-tg-chat').value.trim();
    const tgErr=document.getElementById('set-tg-chat-err');
    if(tg&&!/^-?\d+$/.test(tg)){
        if(tgErr)tgErr.style.display='block';
        return;
    }
    if(tgErr)tgErr.style.display='none';
    const cu=document.getElementById('set-check-updates');
    const body={
        livelib_login:document.getElementById('set-login').value,
        livelib_password:document.getElementById('set-password').value,
        telegram_chat_id:document.getElementById('set-tg-chat').value,
        check_updates:cu?cu.checked:true,
        new_work_test_mode:(document.getElementById('set-newwork-test')||{}).checked===true
    };
    LLC.api.saveSettings(body)
    .then(data=>{
        if(data.ok){
            document.getElementById('settings-msg').textContent='Сохранено!';
            setTimeout(closeSettings,1000);
        }
    }).catch(()=>{document.getElementById('settings-msg').textContent='Ошибка сохранения'});
}
function toggleTheme(){
    const h=document.documentElement;
    const next=(h.dataset.theme||'dark')==='dark'?'light':'dark';
    h.dataset.theme=next;localStorage.setItem('llc-theme',next);updateThemeIcon();
}
function updateThemeIcon(){
    const dark=(document.documentElement.dataset.theme||'dark')==='dark';
    document.getElementById('btn-theme').innerHTML=dark
        ?'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="5"/><line x1="12" y1="1" x2="12" y2="3"/><line x1="12" y1="21" x2="12" y2="23"/><line x1="4.22" y1="4.22" x2="5.64" y2="5.64"/><line x1="18.36" y1="18.36" x2="19.78" y2="19.78"/><line x1="1" y1="12" x2="3" y2="12"/><line x1="21" y1="12" x2="23" y2="12"/><line x1="4.22" y1="19.78" x2="5.64" y2="18.36"/><line x1="18.36" y1="5.64" x2="19.78" y2="4.22"/></svg>'
        :'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>';
}

function togglePasswordVisibility(){
    const inp=document.getElementById('set-password');
    if(inp)inp.type=inp.type==='password'?'text':'password';
}
