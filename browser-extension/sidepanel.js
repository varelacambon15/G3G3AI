// G3 — panel lateral: chat con el G3 local (SSE) y Markdown simple. Sin build, sin dependencias.
const $ = (s) => document.querySelector(s);
const S = { url: "http://127.0.0.1:8800", token: "", conv: null };

// --- Configuración --------------------------------------------------------------------------
async function loadCfg() {
  const d = await chrome.storage.local.get(["url", "token", "conv"]);
  S.url = (d.url || S.url).replace(/\/+$/, "");
  S.token = d.token || "";
  S.conv = d.conv || null;
  $("#open-options").disabled = false;
  setState(S.token ? "conectado" : "falta la contraseña (Opciones)", !S.token);
}
function setState(text, err) {
  const el = $("#state");
  el.textContent = text;
  el.classList.toggle("err", !!err);
}
function auth() {
  return S.token ? { Authorization: "Bearer " + S.token } : {};
}

// --- Mensajes -------------------------------------------------------------------------------
function esc(t) {
  return String(t).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}
function md(text) {
  // Markdown mínimo: títulos, listas, negrita, cursiva, código y enlaces.
  const blocks = esc(text).split(/```/);
  let out = "";
  for (let i = 0; i < blocks.length; i++) {
    if (i % 2) { out += "<pre>" + blocks[i].replace(/^[a-z]*\n/, "") + "</pre>"; continue; }
    let b = blocks[i]
      .replace(/^###### (.*)$/gm, "<b>$1</b>").replace(/^##### (.*)$/gm, "<b>$1</b>")
      .replace(/^#### (.*)$/gm, "<b>$1</b>").replace(/^### (.*)$/gm, "<b>$1</b>")
      .replace(/^## (.*)$/gm, "<b>$1</b>").replace(/^# (.*)$/gm, "<b>$1</b>")
      .replace(/`([^`\n]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*\n]+)\*\*/g, "<b>$1</b>")
      .replace(/(^|\W)\*([^*\n]+)\*/g, "$1<i>$2</i>")
      .replace(/\[([^\]\n]+)\]\((https?:[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
    b = b.replace(/^(\s*)[-*] (.*)$/gm, "$1• $2");
    out += b.split(/\n{2,}/).map((p) => (p.trim() ? "<p>" + p.trim().replace(/\n/g, "<br>") + "</p>" : "")).join("");
  }
  return out;
}
function addMsg(role, html) {
  const box = h("div", { class: "msg " + role });
  box.innerHTML = html;
  $("#messages").append(box);
  box.scrollIntoView({ block: "end" });
  return box;
}
function h(tag, attrs) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v);
  return el;
}

// --- Chat (POST /api/chat con SSE) -----------------------------------------------------------
async function send(text) {
  text = String(text || "").trim();
  if (!text) return;
  if (!S.token) { setState("falta la contraseña: ábrela en Opciones", true); return; }
  addMsg("user", esc(text));
  $("#input").value = "";
  $("#send").disabled = true;
  const bubble = addMsg("assistant", "<span class='err'>…</span>");
  let content = "";
  try {
    const r = await fetch(S.url + "/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...auth() },
      body: JSON.stringify({ message: text, conversation_id: S.conv || undefined, use_tools: false }),
    });
    if (!r.ok) {
      let detail = "";
      try { detail = (await r.json()).detail || ""; } catch { /* */ }
      throw new Error(detail || `El servidor respondió ${r.status}`);
    }
    const reader = r.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      const parts = buf.split("\n\n");
      buf = parts.pop();
      for (const part of parts) {
        const line = part.split("\n").find((l) => l.startsWith("data:"));
        if (!line) continue;
        let ev = {};
        try { ev = JSON.parse(line.slice(5)); } catch { /* */ }
        if (ev.type === "start" && ev.conversation_id) {
          S.conv = ev.conversation_id;
          chrome.storage.local.set({ conv: S.conv });
        } else if (ev.type === "content") {
          content += ev.text;
          bubble.innerHTML = md(content);
          bubble.scrollIntoView({ block: "end" });
        }
      }
    }
    bubble.innerHTML = content ? md(content) : "<span class='err'>(sin respuesta)</span>";
    setState("conectado");
  } catch (e) {
    bubble.innerHTML = `<span class='err'>No se pudo conectar con G3: ${esc(e.message)}. ` +
      "¿Está en marcha en este equipo? Revisa la URL y la contraseña en Opciones.</span>";
    setState("sin conexión", true);
  } finally {
    $("#send").disabled = false;
    bubble.scrollIntoView({ block: "end" });
  }
}

// --- Acciones de la extensión (menú contextual / atajos) --------------------------------------
async function takePending() {
  let pending = null;
  try {
    pending = await chrome.runtime.sendMessage({ type: "g3g3ai-get-pending" });
  } catch { /* el fondo puede no estar listo */ }
  if (!pending) return;
  if (pending.draft) {
    $("#input").value = pending.draft + $("#input").value;
    $("#input").focus();
  } else if (pending.prompt) {
    send(pending.prompt);
  }
}

// --- Eventos ---------------------------------------------------------------------------------
$("#send").addEventListener("click", () => send($("#input").value));
$("#input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send($("#input").value); }
});
$("#open-options").addEventListener("click", () => chrome.runtime.openOptionsPage());
$("#open-app").addEventListener("click", () => {
  const url = S.url + (S.token ? "/?token=" + encodeURIComponent(S.token) : "");
  chrome.tabs.create({ url });
});
chrome.runtime.onMessage.addListener((msg) => {
  if (msg?.type === "g3g3ai-pending") takePending();
});

loadCfg().then(takePending);
