// Фоновый worker: приём содержания от content script и POST в программу.
// Fetch делается здесь, а не в content script — у расширения с
// host_permissions нет CORS-ограничений страницы fantlab.
const API_URL = "http://127.0.0.1:5000/api/import_content";

// Переводим пользователя на вкладку программы: клик по кнопке — это переход
// в программу, логично что фокус следует за ним. Вкладку не нашли — открываем.
// url-паттерны покрыты host_permissions, отдельного permission "tabs" не нужно.
function focusProgramTab() {
  const patterns = ["http://127.0.0.1:5000/*", "http://localhost:5000/*"];
  try {
    chrome.tabs.query({ url: patterns }, (tabs) => {
      if (chrome.runtime.lastError) return;
      if (tabs && tabs.length) {
        chrome.tabs.update(tabs[0].id, { active: true });
        chrome.windows.update(tabs[0].windowId, { focused: true });
      } else {
        chrome.tabs.create({ url: "http://127.0.0.1:5000/" });
      }
    });
  } catch (e) { /* фокус — best effort, импорт от него не зависит */ }
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type !== "llc-import") return false;
  focusProgramTab();
  fetch(API_URL, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(msg.payload),
  })
    .then((r) => r.json())
    .then((data) => sendResponse({ ok: true, data }))
    .catch((err) =>
      sendResponse({ ok: false, error: "программа не отвечает — запущена ли LiveLib Compare?" })
    );
  return true; // асинхронный sendResponse
});
