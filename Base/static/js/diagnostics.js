/*
 * Diagnostics UI (LLC-074): состояние browser runtime и очереди в settings shell.
 *
 * Компактная панель — намеренно НЕ analytics dashboard: state/причина, счётчики
 * проблем, последние типы проблем, активная задача и FIFO очередь. Секреты не
 * отображаются — backend уже санитизирует export и summary не содержит raw
 * sensitive payloads. Панель не блокирует основные workflows: все запросы
 * отказоустойчивы, ошибка API показывает текст и не мешает закрытию overlay.
 */

function escDiag(s){const d=document.createElement('div');d.textContent=String(s==null?'':s);return d.innerHTML}

function loadDiagnosticsPanel(){
    const panel=document.getElementById('diag-panel');
    if(!panel)return;
    panel.textContent='Загрузка…';
    Promise.allSettled([LLC.api.diagnosticsSummary(),LLC.api.queueState()])
    .then(results=>{
        const html=[];
        // ── diagnostics state ──
        if(results[0].status==='fulfilled'){
            const s=results[0].value;
            const stateColor=s.state==='ok'?'#22c55e':s.state==='empty'?'var(--text-dim)':'#eab308';
            html.push('<div><span style="color:'+stateColor+';font-weight:600">●</span> '+escDiag(s.state_reason||'нет данных')+'</div>');
            html.push('<div>Событий: '+(s.total_events||0)+(s.events_truncated?' (анализ ограничен)':'')+'</div>');
            const problems=(s.counts&&s.counts.problem_events)||0;
            if(problems)html.push('<div style="color:#eab308">Проблемных событий: '+problems+'</div>');
            if(s.latest_problem_at)html.push('<div>Последняя проблема: '+escDiag(String(s.latest_problem_at).slice(0,19).replace('T',' '))+'</div>');
        }else{
            html.push('<div style="color:#eab308">Не удалось загрузить состояние диагностики</div>');
        }
        // ── browser queue ──
        if(results[1].status==='fulfilled'){
            const q=results[1].value;
            if(q.active){
                const cancel=q.active.cancel_requested?' — отменяется':'';
                html.push('<div style="margin-top:6px">Активная задача: '+escDiag(q.active.type||'?')+' ('+escDiag(q.active.status||'')+cancel+')</div>');
            }else{
                html.push('<div style="margin-top:6px">Активная задача: нет</div>');
            }
            const queued=(q.queued||[]).length;
            html.push('<div>В очереди: '+queued+(queued?' ('+q.queued.map(t=>escDiag(t.type||'?')).join(', ')+')':''));
        }
        panel.innerHTML=html.join('');
    });
}

function downloadDiagnostics(){
    const msg=document.getElementById('diag-msg');
    if(msg){msg.textContent='Формируется архив…';}
    // Export идёт через raw fetch: response — JSON file download, не typed JSON contract.
    fetch('/diagnostics/export').then(r=>{
        if(!r.ok)throw new Error('export failed');
        return r.blob().then(blob=>({blob:blob,disposition:r.headers.get('Content-Disposition')||''}));
    }).then(({blob,disposition})=>{
        const m=/filename="?([^";]+)"?/.exec(disposition);
        const name=m?m[1]:'livelib-diagnostics.zip';
        const url=URL.createObjectURL(blob);
        const a=document.createElement('a');
        a.href=url;a.download=name;document.body.appendChild(a);a.click();a.remove();
        setTimeout(()=>URL.revokeObjectURL(url),5000);
        if(msg)msg.textContent='';
    }).catch(()=>{
        if(msg)msg.textContent='Не удалось сформировать архив';
    });
}

// Load panel при открытии settings overlay — hook в openSettings
(function(){
    const orig=window.openSettings;
    if(typeof orig==='function'){
        window.openSettings=function(){orig();loadDiagnosticsPanel();};
    }else{
        // openSettings объявлен в settings.js после этого файла при исходном порядке;
        // перехват через периодический hook ненадёжен — вызываем при первом открытии
        // overlay через MutationObserver.
        const overlay=document.getElementById('settings-overlay');
        if(overlay){
            new MutationObserver(()=>{
                if(overlay.style.display!=='none')loadDiagnosticsPanel();
            }).observe(overlay,{attributes:true,attributeFilter:['style']});
        }
    }
})();
