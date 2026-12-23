// Фоновый worker: приём содержания от content script и POST в программу.
// Fetch делается здесь, а не в content script — у расширения с
// host_permissions нет CORS-ограничений страницы fantlab.
const API_URL = "http://127.0.0.1:5000/api/import_content";

// Переводим пользователя на вкладку программы: клик по кнопке — это переход
// в программе, логично что фокус следует за ним.
// Ищем перебором всех вкладок, а не url-фильтром query: паттерны с портом
// в url-фильтре работают нестабильно — совпадение не находилось, и открывалась
// лишняя вкладка-дубль (23.12.2026). url виден только для вкладок, покрытых
// host_permissions, — нам ровно это и нужно, чужие вкладки просто без url.
function focusProgramTab() {
  try {
    chrome.tabs.query({}, (tabs) => {
      if (chrome.runtime.lastError || !tabs) return;
      const hit = tabs.find((t) =>
        typeof t.url === "string" &&
        (t.url.startsWith("http://127.0.0.1:5000") || t.url.startsWith("http://localhost:5000")));
      if (hit) {
        chrome.tabs.update(hit.id, { active: true });
        chrome.windows.update(hit.windowId, { focused: true });
      }
      // вкладка не нашлась — молчим: установленная программа держит интерфейс
      // в app-окне отдельного браузерного профиля, которое расширение не видит
      // в принципе — его активирует сам сервер через Win32. Открытие новой
      // вкладки здесь плодило дубли (23.12.2026)
    });
  } catch (e) { /* фокус — best effort, импорт от него не зависит */ }
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type !== "llc-import") return false;
  fetch(API_URL, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(msg.payload),
  })
    .then((r) => r.json())
    .then((data) => {
      // фокус только после ответа программы: если она не запущена, открывать
      // вкладку с «ошибкой соединения» бессмысленно — кнопка скажет об этом
      focusProgramTab();
      sendResponse({ ok: true, data });
    })
    .catch((err) =>
      sendResponse({ ok: false, error: "запустите приложение LiveLib Compare" })
    );
  return true; // асинхронный sendResponse
});
