// Node harness: diagnostics panel states (LLC-074).
// Smoke empty/error/queued states + export flow без секретов в output.
'use strict';
const fs=require('fs'),path=require('path'),vm=require('vm');
const code=fs.readFileSync(path.join(__dirname,'../../Base/static/js/diagnostics.js'),'utf8');

function makePanel(){
    return {innerHTML:'',textContent:'',_isPanel:true};
}
function makeCtx(summary,queue,opts){
    opts=opts||{};
    const panel=makePanel();
    const elements={'diag-panel':panel,'diag-msg':{textContent:''}};
    const ctx={
        window:{openSettings:opts.openSettings},
        document:{
            getElementById:id=>elements[id]||null,
            createElement:tag=>{
                // Mock с реальным escaping: escDiag полагается на DOM textContent→innerHTML
                const el={innerHTML:'',click(){},style:{},dataset:{}};
                Object.defineProperty(el,'textContent',{
                    set(v){el.innerHTML=String(v).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');},
                    get(){return el.innerHTML;}
                });
                return el;
            },
        },
        LLC:{api:{
            diagnosticsSummary:()=>summary instanceof Error?Promise.reject(summary):Promise.resolve(summary),
            queueState:()=>queue instanceof Error?Promise.reject(queue):Promise.resolve(queue),
        }},
        Promise,URL,Object,String,setTimeout,JSON,
        MutationObserver:function(){return{observe(){}}},
    };
    vm.createContext(ctx);
    vm.runInContext(code,ctx);
    return {ctx,panel,elements};
}
async function flush(){await new Promise(r=>setTimeout(r,10));}

(async()=>{
    let passed=0,failed=0;
    async function test(name,fn){
        try{await fn();passed++;console.log('PASS',name);}
        catch(e){failed++;console.log('FAIL',name,'-',e.message);}
    }

    // Empty state — нет событий, нет активных задач
    await test('empty state renders без ошибок',async()=>{
        const {ctx,panel}=makeCtx(
            {state:'empty',state_reason:'диагностические события отсутствуют',total_events:0,counts:{problem_events:0}},
            {active:null,queued:[],counts:{active:0,queued:0}},
            {openSettings:function(){}}
        );
        ctx.loadDiagnosticsPanel();await flush();
        if(!panel.innerHTML.includes('отсутствуют'))throw new Error('нет state reason');
        if(!panel.innerHTML.includes('Активная задача: нет'))throw new Error('нет queue empty');
    });

    // Error state — API недоступно не ломает panel
    await test('API failure показывает degraded state',async()=>{
        const {ctx,panel}=makeCtx(new Error('network'),new Error('network'),{openSettings:function(){}});
        ctx.loadDiagnosticsPanel();await flush();
        if(!panel.innerHTML.includes('Не удалось загрузить'))throw new Error('нет error text');
    });

    // Queued state — активная задача и FIFO очередь видны
    await test('queued state показывает active + FIFO',async()=>{
        const {ctx,panel}=makeCtx(
            {state:'issues_detected',state_reason:'обнаружены диагностические проблемы',total_events:12,counts:{problem_events:3},latest_problem_at:'2026-01-01T10:00:00Z'},
            {active:{task_id:'t1',type:'update_content',status:'running',cancel_requested:true},queued:[{type:'fill_content'},{type:'copy_content'}]},
            {openSettings:function(){}}
        );
        ctx.loadDiagnosticsPanel();await flush();
        if(!panel.innerHTML.includes('update_content'))throw new Error('нет active type');
        if(!panel.innerHTML.includes('отменяется'))throw new Error('нет cancel visibility');
        if(!panel.innerHTML.includes('В очереди: 2'))throw new Error('нет queued count');
        if(!panel.innerHTML.includes('fill_content'))throw new Error('нет FIFO types');
    });

    // Hook: openSettings wrap вызывает панель
    await test('openSettings hook загружает панель',async()=>{
        let origCalled=false;
        const {ctx,panel}=makeCtx(
            {state:'ok',state_reason:'проблемы не обнаружены',total_events:5,counts:{problem_events:0}},
            {active:null,queued:[]},
            {openSettings:function(){origCalled=true;}}
        );
        ctx.window.openSettings();await flush();
        if(!origCalled)throw new Error('original не вызван');
        if(!panel.innerHTML.includes('не обнаружены'))throw new Error('panel не загружена');
    });

    // XSS safety: данные summary escaped
    await test('данные экранируются',async()=>{
        const {ctx,panel}=makeCtx(
            {state:'ok',state_reason:'<script>alert(1)</script>',total_events:1,counts:{}},
            {active:null,queued:[]},
            {openSettings:function(){}}
        );
        ctx.loadDiagnosticsPanel();await flush();
        if(panel.innerHTML.includes('<script>alert'))throw new Error('неэкранированный HTML');
    });

    console.log(failed?'FAILURES':'ALL PASS');
    process.exit(failed?1:0);
})();
