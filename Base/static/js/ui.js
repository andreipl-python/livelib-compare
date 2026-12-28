/*
 * Общие UI-примитивы: масштаб интерфейса, каркас экранов, перетаскивание.
 *
 * - масштаб: CSS zoom на body; режим «Авто» выбирает масштаб по ширине
 *   окна, явный выбор пользователя хранится в localStorage `llc-scale`;
 * - перевод экранных координат (clientX, getBoundingClientRect) в CSS px
 *   внутри body с учётом zoom — без этого плавающие элементы перетаскивания
 *   смещаются относительно курсора;
 * - прокрутка активного экрана: страница целиком не прокручивается,
 *   у каждого `.screen` своя прокрутка (шапка всегда на месте);
 * - sortable: плавная сортировка карточек сетки (placeholder + FLIP);
 * - rowDrag: перетаскивание строк таблиц с индикатором места вставки;
 * - автопрокрутка контейнера у краёв во время перетаскивания.
 */
(function(){
'use strict';
window.LLC=window.LLC||{};
const SCALE_KEY='llc-scale';

/* фактический коэффициент zoom, применённый к body */
function zoom(){
    const b=document.body;
    if(!b)return 1;
    const z=parseFloat(b.style.zoom||getComputedStyle(b).zoom);
    return z>0?z:1;
}

/* ===== Масштаб интерфейса ===== */
function autoScale(){
    const w=window.innerWidth||1366;
    return w>=1800?1.2:w>=1500?1.1:1;
}
function scaleSetting(){
    try{return localStorage.getItem(SCALE_KEY)||'auto'}catch(e){return 'auto'}
}
function applyScale(){
    if(!document.body)return;
    const s=scaleSetting();
    const z=s==='auto'?autoScale():(parseFloat(s)||1);
    document.body.style.zoom=String(z);
}
function setScale(v){
    try{
        if(!v||v==='auto')localStorage.removeItem(SCALE_KEY);
        else localStorage.setItem(SCALE_KEY,v);
    }catch(e){}
    applyScale();
}
window.addEventListener('resize',function(){if(scaleSetting()==='auto')applyScale()});

/* ===== Прокрутка активного экрана ===== */
function activeScreen(){return document.querySelector('.screen.active')}
function scrollActiveTop(){
    const s=activeScreen();
    if(s)s.scrollTo({top:0,behavior:'smooth'});
}
function syncScrollTopBtn(){
    const b=document.getElementById('scroll-top');
    const s=activeScreen();
    if(b)b.classList.toggle('visible',!!s&&s.scrollTop>300);
}
// scroll не всплывает — ловим в фазе перехвата от любого экрана
document.addEventListener('scroll',function(e){
    const t=e.target;
    if(t&&t.classList&&t.classList.contains('screen'))syncScrollTopBtn();
},true);

/* ближайший прокручиваемый по вертикали предок */
function scrollParent(node){
    for(let n=node;n&&n!==document.body&&n!==document.documentElement;n=n.parentElement){
        const oy=getComputedStyle(n).overflowY;
        if((oy==='auto'||oy==='scroll')&&n.scrollHeight>n.clientHeight)return n;
    }
    return null;
}

/* автопрокрутка контейнера, пока курсор у его верхнего/нижнего края;
   onTick вызывается после каждого сдвига — чтобы пересчитать место вставки
   без движения мыши */
function createAutoScroll(onTick){
    let raf=0,el=null,speed=0;
    function step(){
        if(!el||!speed){raf=0;return}
        const before=el.scrollTop;
        el.scrollTop+=speed;
        if(el.scrollTop!==before&&onTick)onTick();
        raf=requestAnimationFrame(step);
    }
    return {
        update:function(container,clientY){
            el=container;
            if(!el){speed=0;return}
            const r=el.getBoundingClientRect();
            const edge=Math.min(70,r.height/4);
            let d=0;
            if(clientY<r.top+edge)d=-(r.top+edge-clientY);
            else if(clientY>r.bottom-edge)d=clientY-(r.bottom-edge);
            speed=Math.max(-28,Math.min(28,Math.round(d/3)));
            if(speed&&!raf)raf=requestAnimationFrame(step);
        },
        stop:function(){speed=0;el=null;if(raf)cancelAnimationFrame(raf);raf=0}
    };
}

/* после перетаскивания браузер шлёт click по элементу под курсором —
   гасим его, чтобы отпускание карточки не открывало ссылку/подробности */
function suppressNextClick(){
    const h=function(e){e.stopPropagation();e.preventDefault()};
    document.addEventListener('click',h,true);
    setTimeout(function(){document.removeEventListener('click',h,true)},0);
}

/* ===== Сортировка карточек сетки =====
   opts: item — селектор карточек (прямых детей контейнера);
         ignore — селектор элементов, с которых перетаскивание не начинается;
         enabled() — разрешено ли перетаскивание сейчас;
         onDrop(cards) — итоговый порядок карточек после отпускания.
   Обработчик вешается на контейнер ОДИН раз: повторный вызов только
   обновляет opts (раньше каждый рендер добавлял новый слушатель, и при
   N рендерах одно перетаскивание создавало N клонов — отсюда «дёрганье»). */
function sortable(container,opts){
    if(!container)return;
    if(container._llcSortable){container._llcSortable.opts=opts;return}
    const st={opts:opts};
    container._llcSortable=st;
    if(getComputedStyle(container).position==='static')container.style.position='relative';
    let s=null;

    function sel(){return ':scope > '+st.opts.item}
    function cards(){return [...container.querySelectorAll(sel())].filter(el=>el!==s.item)}
    function box(el){return {l:el.offsetLeft,t:el.offsetTop,r:el.offsetLeft+el.offsetWidth,b:el.offsetTop+el.offsetHeight}}
    function inside(b,x,y){return x>=b.l&&x<b.r&&y>=b.t&&y<b.b}

    container.addEventListener('mousedown',function(e){
        const o=st.opts;
        if(e.button!==0||s)return;
        if(o.ignore&&e.target.closest(o.ignore))return;
        const item=e.target.closest(o.item);
        if(!item||item.parentNode!==container)return;
        if(o.enabled&&!o.enabled())return;
        e.preventDefault();
        s={item:item,x0:e.clientX,y0:e.clientY,lastX:e.clientX,lastY:e.clientY,started:false};
        document.addEventListener('mousemove',onMove);
        document.addEventListener('mouseup',onUp);
        document.addEventListener('keydown',onKey);
    });

    function start(e){
        const item=s.item,z=zoom(),r=item.getBoundingClientRect();
        // анимация появления карточек уже отработала: снимаем её, иначе
        // перестановка узлов перезапускает fade-in и карточки «мигают»,
        // а animation-fill-mode перекрывает transform анимации FLIP
        container.querySelectorAll(sel()).forEach(el=>{el.style.animation='none'});
        // точка захвата — место нажатия, а не первого движения (иначе клон
        // смещается от курсора на величину порога начала перетаскивания)
        s.z=z;s.offX=s.x0-r.left;s.offY=s.y0-r.top;
        const clone=item.cloneNode(true);
        clone.removeAttribute('id');
        clone.classList.add('dnd-clone');
        Object.assign(clone.style,{position:'fixed',left:'0',top:'0',margin:'0',
            width:(r.width/z)+'px',height:(r.height/z)+'px',pointerEvents:'none',
            zIndex:'1000',animation:'none',transition:'none'});
        document.body.appendChild(clone);
        const ph=document.createElement('div');
        ph.className='dnd-placeholder';
        ph.style.height=(r.height/z)+'px';
        container.insertBefore(ph,item);
        item.style.display='none';
        s.clone=clone;s.ph=ph;s.started=true;
        s.scroller=scrollParent(container);
        s.auto=createAutoScroll(function(){hitTest(s.lastX,s.lastY)});
        document.body.classList.add('dnd-dragging');
    }

    function placeClone(cx,cy){
        const z=s.z;
        s.clone.style.transform=`translate3d(${(cx-s.offX)/z}px,${(cy-s.offY)/z}px,0) rotate(1.5deg) scale(1.03)`;
    }

    /* проверка по layout-координатам (offsetLeft/Top не зависят от transform):
       идущая анимация FLIP не влияет на выбор места, поэтому placeholder
       не прыгает туда-обратно */
    function hitTest(cx,cy){
        if(!s||!s.started)return;
        const cr=container.getBoundingClientRect(),z=s.z;
        const x=(cx-cr.left)/z+container.scrollLeft,y=(cy-cr.top)/z+container.scrollTop;
        const ph=s.ph;
        if(inside(box(ph),x,y))return;
        const list=cards();
        if(!list.length)return;
        for(const el of list){
            if(!inside(box(el),x,y))continue;
            const children=[...container.children];
            // направление определяется относительно placeholder: так после
            // перестановки цель оказывается по другую сторону и не «качается»
            move(children.indexOf(el)<children.indexOf(ph)?el:el.nextSibling);
            return;
        }
        // курсор в промежутке между карточками — placeholder остаётся на месте;
        // переносим в конец, только если курсор явно ниже/правее последней
        const last=list[list.length-1],lb=box(last);
        if(y>=lb.b||(y>=lb.t&&x>=lb.r))move(last.nextSibling);
    }

    function move(ref){
        const ph=s.ph;
        if(ref===ph||ref===ph.nextSibling)return;
        const z=s.z;
        const els=[...cards(),ph];
        const before=new Map(els.map(el=>[el,el.getBoundingClientRect()]));
        container.insertBefore(ph,ref);
        els.forEach(el=>{el.style.transition='none';el.style.transform=''});
        // FLIP: стартуем из текущей визуальной позиции (в т.ч. из середины
        // прерванной анимации), заканчиваем в новой раскладке
        els.forEach(el=>{
            const a=before.get(el),b=el.getBoundingClientRect();
            const dx=(a.left-b.left)/z,dy=(a.top-b.top)/z;
            if(Math.abs(dx)>.5||Math.abs(dy)>.5)el.style.transform=`translate(${dx}px,${dy}px)`;
        });
        void container.offsetWidth;
        els.forEach(el=>{
            if(!el.style.transform)return;
            el.style.transition='transform .2s cubic-bezier(.2,.7,.3,1)';
            el.style.transform='';
        });
    }

    function onMove(e){
        if(!s)return;
        s.lastX=e.clientX;s.lastY=e.clientY;
        if(!s.started){
            if(Math.abs(e.clientX-s.x0)<5&&Math.abs(e.clientY-s.y0)<5)return;
            start(e);
        }
        placeClone(e.clientX,e.clientY);
        if(s.scroller)s.auto.update(s.scroller,e.clientY);
        hitTest(e.clientX,e.clientY);
    }

    function detach(){
        document.removeEventListener('mousemove',onMove);
        document.removeEventListener('mouseup',onUp);
        document.removeEventListener('keydown',onKey);
    }

    function finish(cur,commit){
        if(commit)container.insertBefore(cur.item,cur.ph);
        cur.ph.remove();
        cur.item.style.display='';
        cur.clone.remove();
        container.querySelectorAll(sel()).forEach(el=>{el.style.transform='';el.style.transition=''});
        document.body.classList.remove('dnd-dragging');
        if(commit&&st.opts.onDrop)st.opts.onDrop([...container.querySelectorAll(sel())]);
    }

    function onUp(){
        detach();
        const cur=s;s=null;
        if(!cur||!cur.started)return;
        cur.auto.stop();
        suppressNextClick();
        // плавно «приземляем» клон на место placeholder
        const pr=cur.ph.getBoundingClientRect(),z=cur.z;
        cur.clone.style.transition='transform .16s ease';
        cur.clone.style.transform=`translate3d(${pr.left/z}px,${pr.top/z}px,0)`;
        setTimeout(function(){finish(cur,true)},160);
    }

    function onKey(e){
        if(e.key!=='Escape')return;
        detach();
        const cur=s;s=null;
        if(!cur||!cur.started)return;
        cur.auto.stop();
        finish(cur,false);
    }
}

/* ===== Перетаскивание строк таблицы =====
   opts: handle — селектор ручки; attr — имя data-атрибута строки с индексом;
         enabled(idx); label(idx) — текст плашки у курсора;
         onDrop(fromIdx,targetIdx) — targetIdx в семантике «вставить перед».
   tbody пересоздаётся при каждом рендере таблицы — слушатели не копятся. */
function rowDrag(tbody,opts){
    if(!tbody)return;
    let s=null;
    function key(row){return +row.dataset[opts.attr]}
    function rows(){return [...tbody.children]}

    tbody.addEventListener('mousedown',function(e){
        const h=e.target.closest(opts.handle);
        if(!h||e.button!==0||s||!tbody.contains(h))return;
        const row=h.closest('tr');
        const idx=key(row);
        if(opts.enabled&&!opts.enabled(idx))return;
        e.preventDefault();
        s={row:row,idx:idx,y0:e.clientY,lastX:e.clientX,lastY:e.clientY,started:false,target:-1};
        document.addEventListener('mousemove',onMove);
        document.addEventListener('mouseup',onUp);
        document.addEventListener('keydown',onKey);
    });

    function start(){
        s.z=zoom();
        const lab=document.createElement('div');
        lab.className='cnt-clone';
        lab.textContent=opts.label(s.idx);
        lab.style.left='0';lab.style.top='0';
        document.body.appendChild(lab);
        s.label=lab;
        s.row.classList.add('cnt-row-dragging');
        document.body.classList.add('cnt-dragging');
        s.scroller=scrollParent(tbody);
        s.auto=createAutoScroll(function(){mark(s.lastY)});
        s.started=true;
    }

    function mark(cy){
        const list=rows();
        list.forEach(r=>r.classList.remove('cnt-drop-above','cnt-drop-below'));
        let target=-1;
        for(const r of list){
            const b=r.getBoundingClientRect();
            if(cy<b.top||cy>=b.bottom)continue;
            if(key(r)!==s.idx){
                const above=cy<b.top+b.height/2;
                r.classList.add(above?'cnt-drop-above':'cnt-drop-below');
                target=above?key(r):key(r)+1;
            }
            s.target=target;
            return;
        }
        // выше первой / ниже последней строки
        if(list.length){
            const first=list[0],last=list[list.length-1];
            if(cy<first.getBoundingClientRect().top){first.classList.add('cnt-drop-above');target=key(first)}
            else if(cy>=last.getBoundingClientRect().bottom){last.classList.add('cnt-drop-below');target=key(last)+1}
        }
        s.target=target;
    }

    function onMove(e){
        if(!s)return;
        s.lastX=e.clientX;s.lastY=e.clientY;
        if(!s.started){
            if(Math.abs(e.clientY-s.y0)<4)return;
            start();
        }
        s.label.style.transform=`translate3d(${(e.clientX+14)/s.z}px,${(e.clientY-14)/s.z}px,0)`;
        if(s.scroller)s.auto.update(s.scroller,e.clientY);
        mark(e.clientY);
    }

    function detach(){
        document.removeEventListener('mousemove',onMove);
        document.removeEventListener('mouseup',onUp);
        document.removeEventListener('keydown',onKey);
    }
    function cleanup(cur){
        cur.auto.stop();
        cur.label.remove();
        rows().forEach(r=>r.classList.remove('cnt-row-dragging','cnt-drop-above','cnt-drop-below'));
        document.body.classList.remove('cnt-dragging');
    }
    function onUp(){
        detach();
        const cur=s;s=null;
        if(!cur||!cur.started)return;
        cleanup(cur);
        suppressNextClick();
        const t=cur.target;
        if(t>=0&&t!==cur.idx&&t!==cur.idx+1)opts.onDrop(cur.idx,t);
    }
    function onKey(e){
        if(e.key!=='Escape')return;
        detach();
        const cur=s;s=null;
        if(cur&&cur.started)cleanup(cur);
    }
}

/* перенос элемента массива по семантике «вставить перед targetIdx»;
   возвращает итоговый индекс перенесённого элемента */
function moveIndex(arr,from,target){
    const [x]=arr.splice(from,1);
    const at=target>from?target-1:target;
    arr.splice(at,0,x);
    return at;
}
/* пересчёт множества индексов строк после такого переноса */
function remapIndexSet(set,from,at){
    const out=new Set();
    set.forEach(i=>{
        if(i===from){out.add(at);return}
        let n=i;
        if(i>from)n--;
        if(n>=at)n++;
        out.add(n);
    });
    return out;
}

/* ===== Общие элементы таблиц мастера «Содержания» =====
   Три таблицы (предпросмотр, проверка совпадений, редактирование) собираются
   из одних деталей и одного CSS-компонента `.dt` — раньше это были три
   разные реализации со строковыми стилями и расхождениями. */
const ICONS={
    grip:'<svg width="10" height="14" viewBox="0 0 10 14" fill="currentColor"><circle cx="3" cy="2" r="1.3"/><circle cx="7" cy="2" r="1.3"/><circle cx="3" cy="7" r="1.3"/><circle cx="7" cy="7" r="1.3"/><circle cx="3" cy="12" r="1.3"/><circle cx="7" cy="12" r="1.3"/></svg>',
    search:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.6" y2="16.6"/></svg>',
    plus:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>',
    x:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><line x1="6" y1="6" x2="18" y2="18"/><line x1="18" y1="6" x2="6" y2="18"/></svg>',
    restore:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polyline points="1 4 1 10 7 10"/><path d="M3.5 15a9 9 0 1 0 2.1-9.4L1 10"/></svg>',
    applyAll:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><line x1="3" y1="6" x2="13" y2="6"/><line x1="3" y1="12" x2="13" y2="12"/><line x1="3" y1="18" x2="13" y2="18"/><polyline points="16 9 20 12 16 15"/></svg>',
    book:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/></svg>',
    list:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/><circle cx="4" cy="6" r="1" fill="currentColor"/><circle cx="4" cy="12" r="1" fill="currentColor"/><circle cx="4" cy="18" r="1" fill="currentColor"/></svg>',
};
const TYPES=[
    ['work','Произв.','Произведение — ищется на LiveLib'],
    ['sep','Раздел','Разделитель — заголовок раздела'],
    ['text','Текст','Текст — вставляется как есть'],
    ['new','Новое','Новое произведение — создаётся на LiveLib при заполнении'],
];
/* форма произведения — значения дублируют список content[genre_id] попапа
   редактора содержания LiveLib (live probe 21.12.2026); value — то, что
   уходит на сайт, поэтому храним числовой id, а не название */
const WORK_FORMS=[
    ['','— форма —'],
    ['1','видения'],['2','новелла'],['3','ода'],['4','опус'],['5','очерк'],
    ['6','повесть'],['7','пьеса'],['8','рассказ'],['9','роман'],['10','скетч'],
    ['11','эпопея'],['12','эпос'],['13','эссе'],['14','поэма'],['15','стихотворение'],
    ['16','графический роман'],['17','документальное произведение'],['18','статья'],
    ['19','монография'],['20','сказка'],['21','микрорассказ'],['22','сонет'],['23','притча'],
];
/* язык — осознанно строго три (решение пользователя 21.12.2026): переводные
   редкости архивариус оформляет на сайте руками, расширим когда понадобится */
const WORK_LANGS=[
    ['ru','Русский'],['be','Белорусский'],['en','Английский'],
];
/* накопительная частота выбора форм (22.12.2026): архивариус выбирает одни
   и те же формы книга за книгой — частые всплывают наверх выпадающего
   списка, редкие не мельтешат. Хранится в localStorage, без backend */
function llcFormFreq(){
    try{return JSON.parse(localStorage.getItem('llcFormFreq')||'{}')}catch(e){return{}}
}
function llcBumpFormFreq(v){
    if(!v)return;
    const f=llcFormFreq();
    f[v]=(f[v]||0)+1;
    try{localStorage.setItem('llcFormFreq',JSON.stringify(f))}catch(e){}
}
/* WORK_FORMS, отсортированные по частоте: заглушка всегда первая, дальше
   по убыванию счётчика, при равенстве — штатный порядок списка */
function llcWorkFormsSorted(){
    const freq=llcFormFreq();
    const rest=WORK_FORMS.slice(1).map((f,i)=>({f,i,c:freq[f[0]]||0}));
    rest.sort((a,b)=>b.c-a.c||a.i-b.i);
    return [WORK_FORMS[0]].concat(rest.map(x=>x.f));
}
/* экспорт наружу замыкания: счётчик дёргают content.js/edit-content.js —
   без этого ReferenceError обрывал обработчики ПОСЛЕ мутации данных, но ДО
   перерисовки, и «всем» у формы выглядела мёртвой, а клик по языку потом
   показывал оба размножения разом (инцидент 22.12.2026) */
window.llcBumpFormFreq=llcBumpFormFreq;
window.llcWorkFormsSorted=llcWorkFormsSorted;
window.WORK_FORMS=WORK_FORMS;
window.WORK_LANGS=WORK_LANGS;
/* размножение переводчика ВНИЗ по списку (22.12.2026): в книге обычно один
   переводчик, но их бывает несколько — тогда они идут смежными участками,
   и распространение только вниз не затирает переводчика верхних строк.
   Затрагиваются строки от текущей до конца, только произведения (work/new)
   — разделители и текст пропускаются. items — канонический массив строк
   (contentNormalizedItems/editItems), mirror — зеркало premod/edit или null */
window.applyTranslatorDown=function(items,mirror,idx,rerender){
    const val=(items[idx]&&items[idx].translator||'').trim();
    if(!val)return;
    // тип — через канонический typeOf: реальные строки после нормализации НЕ
    // несут флага is_work вовсе (произведение там — тип по умолчанию), и
    // проверка по is_work молча пропускала ВСЕ строки — кнопка была глухой
    // на живых данных при зелёном зонде на фикстурах (инцидент 22.12.2026)
    const hit=(it)=>{const t=it&&typeOf0(it);if(t==='work'||t==='new'){it.translator=val;it._translator_touched=true}};
    for(let j=idx;j<items.length;j++){
        hit(items[j]);
        if(mirror&&mirror.length===items.length)hit(mirror[j]);
    }
    rerender();
};
function typeOf0(o){return o&&o.is_separator?'sep':o&&o.is_text?'text':o&&o.is_new_work?'new':'work'}
const dt={
    icons:ICONS,
    /* ячейка-ручка перетаскивания */
    grip:function(cls,attr,idx,disabled){
        return `<td class="c-grip ${cls}" data-${attr}="${idx}" title="Перетащить" aria-label="Перетащить строку">${disabled?'':ICONS.grip}</td>`;
    },
    /* сегмент-контрол типа пункта */
    seg:function(action,idx,type,disabled){
        return `<div class="seg" role="group" aria-label="Тип пункта">`+TYPES.map(([v,l,t])=>
            `<button class="s-${v}" data-action="${action}" data-arg="${idx}" data-arg2="${v}" title="${t}" aria-label="${t}" aria-pressed="${type===v}"${disabled?' disabled':''}>${l}</button>`
        ).join('')+'</div>';
    },
    /* иконка-кнопка действия строки; title используется и для поиска кнопки в DOM */
    ib:function(action,idx,icon,title,cls,disabled){
        return `<button class="ib ${cls||''}" data-action="${action}" data-arg="${idx}" title="${title}" aria-label="${title}"${disabled?' disabled':''}>${ICONS[icon]}</button>`;
    },
    /* содержимое редактируемой ячейки: клик по ячейке открывает поле ввода */
    /* строка прозрачности нормализации: по какому автору идёт поиск и как —
       фильтром, в тексте запроса (nonfiction) или унаследован от раздела */
    authorLine:function(it,extra){
        if(!it||!it.author)return '';
        let t='автор: '+escHtml(it.author);
        if(it.author_inherited==='book')t+=' · из книги';
        else if(it.author_inherited)t+=' · по разделу';
        // extra — кнопка «применить вниз»: она внутри строки рядом с
        // карандашом, чтобы не раздувать строку в высоту (27.12.2026)
        return '<div class="pm-author">'+t+'<span class="pen" aria-hidden="true">&#9998;</span>'+(extra||'')+'</div>';
    },
    /* селекты формы и языка нового произведения: рисуются под строкой автора
       в ячейке поиска, видны только у типа «новое». inline onchange — по
       прецеденту pm-select вариантов премодерации */
    newWorkFields:function(it,i,ns){
        ns=ns||'';
        const form=llcWorkFormsSorted().map(([v,l])=>`<option value="${v}"${String(it.work_form||'')===v?' selected':''}>${l}</option>`).join('');
        const lang=WORK_LANGS.map(([v,l])=>`<option value="${v}"${String(it.work_lang||'ru')===v?' selected':''}>${l}</option>`).join('');
        // noop на контейнере глотает click делегацией closest — редактирование
        // ячейки не срабатывает при работе с селектами (контракт LLC-075)
        // «вниз» — размножение значения строки на новые произведения ниже
        // по списку: один клик против N, когда секционное наследование не
        // сработало (решение 22.12.2026; с 23.12.2026 вниз, как у переводчика). Клик по кнопке не должен всплывать
        // в редактирование ячейки — контейнер noop глотает его раньше
        // название, под которым произведение будет СОЗДАНО (поле title), а не
        // поисковое: инцидент 23.12.2026 — ячейка показывала чистый поисковый
        // запрос «Соль», а в каталог ушло «Соль (рассказ,». Строка видна, когда
        // названия расходятся; подозрительный хвост (незакрытая скобка/кавычка,
        // висящая запятая) подсвечивается предупреждением
        const ct=(it.title||'').trim(), st=(it.search_title||'').trim();
        let createAs='';
        if(ct&&ct!==st){
            const cnt=(a,b)=>ct.split(a).length-ct.split(b).length;
            const bad=cnt('(',')')!==0||cnt('«','»')!==0||cnt('[',']')!==0||/[,;:(\-–—]\s*$/.test(ct);
            createAs=`<div class="nw-create-as${bad?' nw-create-bad':''}" title="${bad?'Название выглядит обрезанным — исправьте его в ячейке, прежде чем заполнять':'Под этим названием произведение будет создано на LiveLib'}">${bad?'! ':''}будет создано как: ${/^[«"“„]/.test(ct)?escHtml(ct):'«'+escHtml(ct)+'»'}</div>`;
        }
        return createAs+`<div class="nw-fields" data-action="noop">`
            +`<select class="nw-select" title="Форма произведения (как на LiveLib)" data-action-change="${ns}set-work-form" data-arg="${i}">${form}</select>`
            +`<button class="nw-all" data-action="${ns}apply-form-all" data-arg="${i}" title="Применить эту форму ко всем новым произведениям ниже включая эту строку" aria-label="Применить эту форму ко всем новым произведениям ниже">${ICONS.applyAll}</button>`
            +`<select class="nw-select" title="Язык произведения" data-action-change="${ns}set-work-lang" data-arg="${i}">${lang}</select>`
            +`<button class="nw-all" data-action="${ns}apply-lang-all" data-arg="${i}" title="Применить этот язык ко всем новым произведениям ниже включая эту строку" aria-label="Применить этот язык ко всем новым произведениям ниже">${ICONS.applyAll}</button>`
            +`</div>`;
    },
    editable:function(html,emptyLabel,extra){
        // карандаш и доп.контент (пиктограмма размножения переводчика) — в
        // nowrap-обёртке: в узкой колонке длинное значение переносится, и без
        // обёртки карандаш с пиктограммой разъезжаются на разные строки
        const pen='<span class="pen" aria-hidden="true">&#9998;</span>';
        return (html||`<span class="cell-empty">${emptyLabel||'добавить'}</span>`)+`<span class="cell-tools">${pen}${extra||''}</span>`;
    },
    /* текст разделителя */
    sep:function(text){return `<span class="sep-title">———${text||''}———</span>`},
    typeOf:typeOf0,
    /* бейдж уверенности совпадения по score */
    confidence:function(score,detail){
        const c=score>=1000?['high','Высокая']:score>=400?['mid','Средняя']:['low','Низкая'];
        return `<span class="conf conf-${c[0]}" title="Уверенность совпадения. Score ${score}${detail?': '+detail:''}">${c[1]}</span>`;
    },
    /* заглушка обложки той же пропорции, что и обложка */
    noCover:function(cls,title){
        return `<div class="${cls}">${ICONS.book}<span>${title||''}</span></div>`;
    },
};

LLC.ui={
    zoom:zoom,
    autoScale:autoScale,
    scaleSetting:scaleSetting,
    applyScale:applyScale,
    setScale:setScale,
    scrollActiveTop:scrollActiveTop,
    syncScrollTopBtn:syncScrollTopBtn,
    scrollParent:scrollParent,
    createAutoScroll:createAutoScroll,
    sortable:sortable,
    rowDrag:rowDrag,
    moveIndex:moveIndex,
    remapIndexSet:remapIndexSet,
    dt:dt,
};

applyScale();
})();
