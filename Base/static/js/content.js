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
function normalizeContent(){
    const url=document.getElementById('content-url-input').value.trim();
    const worksText=document.getElementById('content-works-input').value.trim();
    const err=document.getElementById('error-msg');err.textContent='';
    if(!url||!url.includes('livelib.ru/book/')){err.textContent='Введите корректную ссылку на книгу LiveLib';return}
    if(!worksText){err.textContent='Введите список произведений';return}
    document.getElementById('btn-normalize-content').disabled=true;
    document.getElementById('btn-normalize-content').textContent='Обработка...';
    LLC.api.normalizeContent({text:worksText})
    .then(data=>{
        document.getElementById('btn-normalize-content').disabled=false;
        document.getElementById('btn-normalize-content').textContent='Подготовить список';
        if(data.error){err.textContent=data.error;return}
        contentNormalizedItems=data.items||[];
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
function renderContentPreview(){
    const tbl=document.getElementById('content-preview-table');
    let html='<table style="width:100%;border-collapse:collapse;font-size:12px">';
    html+='<thead><tr style="background:var(--surface3);position:sticky;top:0;z-index:1">'
        +'<th style="padding:8px 2px;border-bottom:1px solid var(--border);width:20px"></th>'
        +'<th style="padding:8px 6px;text-align:left;border-bottom:1px solid var(--border);width:28px">#</th>'
        +'<th style="padding:8px 8px;text-align:left;border-bottom:1px solid var(--border);width:32%">Оригинал</th>'
        +'<th style="padding:8px 8px;text-align:left;border-bottom:1px solid var(--border);width:28%">Поиск</th>'
        +'<th style="padding:8px 8px;text-align:left;border-bottom:1px solid var(--border);width:90px">Переводчик</th>'
        +'<th style="padding:8px 4px;text-align:center;border-bottom:1px solid var(--border);width:100px">Тип</th>'
        +'<th style="padding:8px 4px;text-align:center;border-bottom:1px solid var(--border);width:50px"></th>'
        +'</tr></thead><tbody>';
    contentNormalizedItems.forEach((it,i)=>{
        const isSep=!!it.is_separator;
        const isTxt=!!it.is_text;
        const searchRaw=it.search_title||it.title;
        let searchDisp;
        if(isSep) searchDisp='<span class="u-dim">\u2014\u2014\u2014'+escHtml(searchRaw)+'\u2014\u2014\u2014</span>';
        else if(isTxt) searchDisp='<span class="u-dim">'+escHtml(searchRaw)+'</span>';
        else searchDisp='<span style="font-weight:500">'+escHtml(searchRaw)+'</span>';
        const origDisp=escHtml(it.original||'');
        const transDisp=escHtml(it.translator||'');
        const rowBg=isSep?'background:rgba(100,100,100,.06)':isTxt?'background:rgba(100,100,100,.04)':i%2===0?'':'background:var(--surface3)';
        const bdr='border-bottom:1px solid var(--border)';
        const pencil='<span data-action="edit-content-item" data-arg="'+i+'" style="cursor:pointer;color:var(--text-dim);font-size:11px;margin-left:4px;opacity:.5;vertical-align:middle" title="Редактировать">&#9998;</span>';
        const trPencil=transDisp?'<span data-action="edit-translator" data-arg="'+i+'" style="cursor:pointer;color:var(--text-dim);font-size:11px;margin-left:4px;opacity:.5;vertical-align:middle" title="Редактировать">&#9998;</span>':'<span data-action="edit-translator" data-arg="'+i+'" style="cursor:pointer;color:var(--text-dim);font-size:11px;opacity:.4;vertical-align:middle" title="Добавить переводчика">&#9998;</span>';
        let typeVal=isSep?'sep':isTxt?'text':'work';
        const typeBorderColor=isSep?'#e67e22':isTxt?'#888':'var(--accent)';
        const _rb=(v,l,c,sel)=>`<label style="display:inline-flex;align-items:center;gap:2px;cursor:pointer;font-size:10px;font-weight:${sel?700:400};color:${sel?c:'var(--text-dim)'};opacity:${sel?1:.6}"><input type="radio" name="ctype-${i}" value="${v}" ${sel?'checked':''} onchange="changeContentType(${i},'${v}')" style="accent-color:${c};width:12px;height:12px;margin:0">${l}</label>`;
        let typeHtml=`<div style="display:flex;flex-direction:column;gap:1px;align-items:flex-start">`
            +_rb('work','Произв.','var(--accent)',typeVal==='work')
            +_rb('sep','Раздел.','#e67e22',typeVal==='sep')
            +_rb('text','Текст','#888',typeVal==='text')
            +`</div>`;
        html+=`<tr style="${rowBg}" data-ci="${i}">`
            +`<td class="cnt-drag-handle" data-ci="${i}" title="Перетащить">&#10495;</td>`
            +`<td style="padding:6px 6px;${bdr};color:var(--text-dim);border-left:3px solid ${typeBorderColor}">${i+1}</td>`
            +`<td style="padding:6px 8px;${bdr};color:var(--text-dim);font-size:11px;word-break:break-word">${origDisp}</td>`
            +`<td id="cnt-cell-${i}" style="padding:6px 8px;${bdr}">${searchDisp}${pencil}</td>`
            +`<td id="cnt-tr-${i}" style="padding:6px 8px;${bdr};color:var(--text-dim);font-size:11px">${transDisp}${trPencil}</td>`
            +`<td style="padding:6px 4px;${bdr};text-align:center">${typeHtml}</td>`
            +`<td style="padding:6px 4px;${bdr};text-align:center;white-space:nowrap">`
            +`<button data-action="insert-content-item" data-arg="${i}" style="background:none;border:none;color:var(--accent);cursor:pointer;font-size:15px;padding:2px 3px;font-weight:700" title="Вставить строку ниже">+</button>`
            +`<button data-action="remove-content-item" data-arg="${i}" style="background:none;border:none;color:var(--red);cursor:pointer;font-size:14px;padding:2px 3px" title="Удалить">&times;</button>`
            +`</td></tr>`;
    });
    html+='</tbody></table>';
    tbl.innerHTML=html;
    document.getElementById('content-preview-count').textContent=contentNormalizedItems.length;
    initContentDragDrop();
}
function changeContentType(idx,type){
    contentNormalizedItems[idx].is_separator=(type==='sep');
    contentNormalizedItems[idx].is_text=(type==='text');
    contentNormalizedItems[idx].is_work=(type==='work');
    renderContentPreview();
}
function editContentItem(idx){
    const cell=document.getElementById('cnt-cell-'+idx);
    if(!cell)return;
    const cur=contentNormalizedItems[idx].search_title||contentNormalizedItems[idx].title;
    cell.innerHTML=`<input type="text" value="${escHtml(cur)}" style="width:100%;padding:3px 6px;font-size:12px;border:1px solid var(--accent);border-radius:4px;background:var(--surface);color:var(--text);outline:none" onkeydown="if(event.key==='Enter')saveContentEdit(${idx},this.value)" onblur="saveContentEdit(${idx},this.value)" autofocus>`;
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
function editTranslator(idx){
    const cell=document.getElementById('cnt-tr-'+idx);
    if(!cell)return;
    const cur=contentNormalizedItems[idx].translator||'';
    cell.innerHTML=`<input type="text" value="${escHtml(cur)}" style="width:100%;padding:3px 6px;font-size:12px;border:1px solid #e67e22;border-radius:4px;background:var(--surface);color:var(--text);outline:none" onkeydown="if(event.key==='Enter')saveTranslatorEdit(${idx},this.value)" onblur="saveTranslatorEdit(${idx},this.value)" autofocus>`;
    cell.querySelector('input').focus();
}
function saveTranslatorEdit(idx,val){
    contentNormalizedItems[idx].translator=val.trim();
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
    const tbl=document.querySelector('#content-preview-table table');
    if(!tbl)return;
    const tbody=tbl.querySelector('tbody');
    if(!tbody)return;
    let dragIdx=-1,cloneEl=null,startY=0;
    function getRows(){return [...tbody.querySelectorAll('tr')];}
    tbody.addEventListener('mousedown',function(e){
        const handle=e.target.closest('.cnt-drag-handle');
        if(!handle||e.button!==0)return;
        e.preventDefault();
        dragIdx=+handle.dataset.ci;
        startY=e.clientY;
        document.addEventListener('mousemove',onMove);
        document.addEventListener('mouseup',onUp);
    });
    function onMove(e){
        if(dragIdx<0)return;
        if(!cloneEl){
            if(Math.abs(e.clientY-startY)<4)return;
            const row=getRows()[dragIdx];
            if(!row)return;
            const text=contentNormalizedItems[dragIdx].search_title||contentNormalizedItems[dragIdx].title||'(пусто)';
            cloneEl=document.createElement('div');
            cloneEl.className='cnt-clone';
            cloneEl.textContent=(dragIdx+1)+'. '+text;
            cloneEl.style.left=(e.clientX+12)+'px';
            cloneEl.style.top=(e.clientY-14)+'px';
            document.body.appendChild(cloneEl);
            row.classList.add('cnt-row-dragging');
            document.body.classList.add('cnt-dragging');
        }
        cloneEl.style.left=(e.clientX+12)+'px';
        cloneEl.style.top=(e.clientY-14)+'px';
        const rows=getRows();
        rows.forEach(r=>{r.classList.remove('cnt-drop-above','cnt-drop-below')});
        for(let i=0;i<rows.length;i++){
            if(i===dragIdx)continue;
            const r=rows[i].getBoundingClientRect();
            if(e.clientY>=r.top&&e.clientY<r.bottom){
                const mid=r.top+r.height/2;
                if(e.clientY<mid)rows[i].classList.add('cnt-drop-above');
                else rows[i].classList.add('cnt-drop-below');
                break;
            }
        }
    }
    function onUp(){
        document.removeEventListener('mousemove',onMove);
        document.removeEventListener('mouseup',onUp);
        document.body.classList.remove('cnt-dragging');
        if(cloneEl){cloneEl.remove();cloneEl=null}
        const rows=getRows();
        let targetIdx=-1;
        for(let i=0;i<rows.length;i++){
            if(rows[i].classList.contains('cnt-drop-above')){targetIdx=i;break}
            if(rows[i].classList.contains('cnt-drop-below')){targetIdx=i+1;break}
        }
        rows.forEach(r=>{r.classList.remove('cnt-row-dragging','cnt-drop-above','cnt-drop-below')});
        if(dragIdx>=0&&targetIdx>=0&&targetIdx!==dragIdx&&targetIdx!==dragIdx+1){
            const [item]=contentNormalizedItems.splice(dragIdx,1);
            const insertAt=targetIdx>dragIdx?targetIdx-1:targetIdx;
            contentNormalizedItems.splice(insertAt,0,item);
            renderContentPreview();
        }
        dragIdx=-1;
    }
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
    const err=document.getElementById('error-msg');
    currentMode='content';
    disableInputs(true);
    resetTerminal();
    LLC.api.fillContent({url,items:contentNormalizedItems})
    .then(data=>{
        if(data.error){err.textContent=data.error;disableInputs(false);return}
        currentTaskId=data.task_id;showScreen('screen-terminal');startStream(data.task_id);
    }).catch(()=>{err.textContent='Ошибка подключения';disableInputs(false)});
}

// LLC-075 bindings: делегированные обработчики динамической разметки
LLC.bindings.register('edit-content-item',(e,el)=>editContentItem(parseInt(el.dataset.arg,10)));
LLC.bindings.register('edit-translator',(e,el)=>editTranslator(parseInt(el.dataset.arg,10)));
LLC.bindings.register('insert-content-item',(e,el)=>insertContentItem(parseInt(el.dataset.arg,10)));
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
