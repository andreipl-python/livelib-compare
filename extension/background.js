// Фоновый worker: приём содержания от content script и POST в программу.
// Fetch делается здесь, а не в content script — у расширения с
// host_permissions нет CORS-ограничений страницы fantlab.
const API_URL = "http://127.0.0.1:5000/api/import_content";

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type !== "llc-import") return false;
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
