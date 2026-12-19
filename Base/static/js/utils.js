/*
 * Shared render/escape helpers (LLC-070).
 *
 * `escHtml` — централизованный escaping для inline HTML generation всех
 * feature modules; `stripAuthor` — нормализация авторских префиксов заголовков.
 * Загружается первым — используется всеми modules.
 */

function escHtml(s){if(typeof s!=='string')s=String(s||'');return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;')}
function stripAuthor(title){if(!title)return title;
    // Pattern 1: "Author Name — Title..." or "Author Name - Title..."
    let m=title.match(/^.+?\s[-–—]\s(.+)$/);if(m)return m[1];
    // Pattern 2: "Фамилия Имя. Title..." or "Н.А. Фамилия. Title..."
    m=title.match(/^(?:[А-ЯЁA-Z][а-яёa-z]+\.?\s+){1,3}(?:[А-ЯЁA-Z]\.\s*){0,2}\.\s*(.+)$/);if(m)return m[1];
    // Pattern 3: "И.О. Фамилия. Title..."
    m=title.match(/^(?:[А-ЯЁA-Z]\.\s*){1,2}[А-ЯЁA-Z][а-яёa-z]+\.\s+(.+)$/);if(m)return m[1];
    return title;
}
