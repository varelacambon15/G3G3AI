// G3 — extensión del navegador (Manifest V3, sin build).
// Menús contextuales y atajos: preparan el mensaje (título, URL y texto de la página o de la selección,
// recortado a ~30.000 caracteres) y lo abren en el panel lateral. El chat es con el G3 local (SSE).
const MAX_TEXT = 30000;

const ACTIONS = {
  "ask-selection": { title: "Preguntar a G3 sobre la selección", draft: true },
  "summarize-page": { title: "Resumir esta página", prompt: "Resume esta página en puntos clave." },
  "translate-selection": { title: "Traducir selección", prompt: "Traduce esta selección al español." },
  "explain": { title: "Explicar", prompt: "Explica con claridad el siguiente contenido." },
  "reply-email": { title: "Responder a este correo", prompt: "Redacta una respuesta a este correo, en el mismo idioma y con un tono natural." },
};

function createMenus() {
  chrome.contextMenus.removeAll(() => {
    for (const [id, a] of Object.entries(ACTIONS)) {
      chrome.contextMenus.create({ id, title: a.title + " — G3", contexts: ["all"] });
    }
  });
}

chrome.runtime.onInstalled.addListener(() => {
  createMenus();
  // El botón de la extensión abre el panel lateral.
  if (chrome.sidePanel?.setPanelBehavior) chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => {});
});

// Lo que se le envía a G3: título, URL y el texto de la página (o del correo abierto / la selección).
function extractPage() {
  const pick = (sels) => {
    for (const s of sels) {
      const el = document.querySelector(s);
      if (el && (el.innerText || "").trim()) return el.innerText.trim();
    }
    return "";
  };
  const isMail = /mail\.google\.com|outlook\.|mail\.yahoo|protonmail|mail\.icloud/i.test(location.host);
  const email = isMail ? pick(['div.a3s.aiL', 'div.a3s', '[data-testid="message-body"]',
    'div[role="main"] div[role="textbox"]', 'div._rp_r5', 'div[role="document"]']) : "";
  const main = document.querySelector("main,article,[role=main]") || document.body;
  return {
    title: (document.title || "").slice(0, 200),
    url: location.href.slice(0, 500),
    selection: (getSelection() || "").toString().trim(),
    email: !!email,
    text: (email || main.innerText || "").trim().slice(0, 30000),
  };
}

function buildMessage(actionId, info, page) {
  const a = ACTIONS[actionId] || {};
  const sel = (info?.selectionText || page.selection || "").trim().slice(0, MAX_TEXT);
  const text = (page.text || "").slice(0, MAX_TEXT);
  const ctx = (sel
    ? `Selección de la página «${page.title}» (${page.url}):\n«${sel}»\n\nContexto de la página:\n${text}`
    : `Página «${page.title}» (${page.url}):\n${text}`);
  if (a.draft) return { draft: `Sobre esta selección de la página «${page.title}» (${page.url}):\n«${sel}»\n\n` };
  return { prompt: `${a.prompt}\n\n${ctx}` };
}

async function handle(actionId, info, tab) {
  if (!tab?.id) return;
  let page = { title: "", url: "", selection: "", text: "" };
  try {
    const [res] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: extractPage });
    page = res?.result || page;
  } catch { /* páginas donde no se puede inyectar: se envía sólo lo que haya */ }
  const msg = buildMessage(actionId, info, page);
  await chrome.storage.local.set({ pending: { ...msg, action: actionId, ts: Date.now() } });
  try { await chrome.sidePanel.open({ tabId: tab.id }); } catch { /* el usuario puede abrirlo a mano */ }
  chrome.runtime.sendMessage({ type: "g3g3ai-pending" }).catch(() => {});
}

chrome.contextMenus.onClicked.addListener((info, tab) => handle(info.menuItemId, info, tab));

chrome.commands.onCommand.addListener((cmd) => {
  chrome.tabs.query({ active: true, currentWindow: true }, ([tab]) => handle(cmd, {}, tab));
});

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg?.type === "g3g3ai-get-pending") {
    chrome.storage.local.get("pending", (d) => {
      sendResponse(d.pending || null);
      if (d.pending) chrome.storage.local.remove("pending");
    });
    return true;   // respuesta asíncrona
  }
});
