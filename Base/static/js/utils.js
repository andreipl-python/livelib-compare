/*
 * Shared render/escape helpers (LLC-070).
 *
 * `escHtml` — централизованный escaping для inline HTML generation всех
 * feature modules; `stripAuthor` — нормализация авторских префиксов заголовков.
 * Загружается первым — используется всеми modules.
 */

/* Отображение строки выдачи LiveLib: стихотворение с первой строкой в
   качестве названия приходит как ««Пощади, не довольно ли...»» — сайт
   заворачивает в кавычки дважды (29.12.2026). Для чтения достаточно одной
   пары: схлопываем только в UI, данные не трогаем — скорингу нужна
   исходная вложенная форма (extract_firstline_incipit). */
function fmtOptText(s){
    return (s||'').replace(/««+/g,'«').replace(/»»+/g,'»');
}
function escHtml(s){if(typeof s!=='string')s=String(s||'');return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;')}
function stripAuthor(title){if(!title)return title;
    // Pattern 1: "Author Name — Title..." or "Author Name - Title..."
    let m=title.match(/^.+?\s[-–—]\s(.+)$/);if(m)return m[1];
    // Pattern 2: "Фамилия Имя. Title..." / "Фамилия Имя Отчество. Title..."
    // точка обязательна после последнего слова — иначе «Анна Каренина.»
    // нельзя отличить от авторского префикса
    m=title.match(/^(?:[А-ЯЁA-Z][а-яёa-z]+\s+){1,2}[А-ЯЁA-Z][а-яёa-z]+\.\s+(.+)$/);if(m)return m[1];
    // Pattern 3: "И.О. Фамилия. Title..."
    m=title.match(/^(?:[А-ЯЁA-Z]\.\s*){1,2}[А-ЯЁA-Z][а-яёa-z]+\.\s+(.+)$/);if(m)return m[1];
    return title;
}

/* Ключ автора для сравнения «тот же ли это человек»: последнее слово
   (фамилия) в нижнем регистре, ё→е, без прочих знаков. «Н. С. Гумилев»
   и «Николай Гумилёв» дают один ключ — это один автор в разном написании,
   а «Ахматова» — уже другой. Используется размножением автора вниз:
   оно останавливается на первом произведении с чужим ключом (27.12.2026) */
function authorSurnameKey(name){
    // э→е вдобавок к ё→е (28.12.2026): заимствованные фамилии варьируются
    // транслитерацией — fantlab «Бредбери», LiveLib «Брэдбери»; без свёртки
    // размножение исправленного написания автора вниз останавливалось на
    // первой же строке как на «чужой фамилии», и кнопка «не работала»
    const words=(name||'').toLowerCase().replace(/ё/g,'е').replace(/э/g,'е').match(/[а-яa-z]+/g);
    return words?words[words.length-1]:'';
}

/* ===== Confirm dialog (P1.4): единый диалог подтверждения destructive-операций ===== */
let _confirmCb=null;
function llcConfirm(text,yesLabel,cb){
    document.getElementById('confirm-text').textContent=text;
    document.getElementById('confirm-yes-btn').textContent=yesLabel||'Подтвердить';
    _confirmCb=cb;
    document.getElementById('confirm-dialog').classList.add('active');
}
function closeConfirmDialog(){
    document.getElementById('confirm-dialog').classList.remove('active');
    _confirmCb=null;
}
