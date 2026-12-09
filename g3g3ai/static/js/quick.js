// G3 · Ventana rápida (bandeja / atajos globales). Página ligera: sin core.js.
"use strict";
const $ = (s) => document.querySelector(s);
const params = new URLSearchParams(location.search);
const state = {
  selection: "",
  token: params.get("token") || "",
  conv: null,
  attachments: [],
  response: "",
  provider: "auto",
  model: "auto",
  busy: false,
  ctrl: null,
  openAfterDone: false,
  actionsMode: params.get("mode") === "actions",
  captureRequested: params.get("capture") === "1",
};

async function api(path, opts = {}) {
  const o = { headers: {}, ...opts };
  if (o.body && !(o.body instanceof FormData) && typeof o.body !== "string") {
    o.body = JSON.stringify(o.body);
    o.headers["Content-Type"] = "application/json";
  }
  const r = await fetch(path, o);
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail || msg; } catch { /* sin JSON */ }
    throw new Error(msg);
  }
  const ct = r.headers.get("content-type") || "";
  return ct.includes("json") ? r.json() : r.text();
}

function setStatus(text) { $("#status").textContent = text || ""; }
function setError(text) { $("#quick-error").textContent = text || ""; }
function scrollResponse() { const el = $("#response"); el.scrollTop = el.scrollHeight; }

async function loadProviders() {
  const list = await api("/api/providers");
  const sel = $("#provider-select");
  sel.innerHTML = "";
  const seen = new Set();
  for (const p of list) {
    if (!p.enabled && !["auto", "local"].includes(p.id)) continue;
    if (seen.has(p.id)) continue;
    seen.add(p.id);
    const label = p.id === "auto" ? "Auto" : p.id === "local" ? "Este equipo" : p.name;
    const opt = document.createElement("option");
    opt.value = p.id;
    opt.textContent = label;
    sel.append(opt);
  }
  let saved = localStorage.getItem("g3:quick_provider") || "auto";
  if (![...sel.options].some((o) => o.value === saved)) saved = "auto";
  sel.value = state.provider = saved;
  sel.onchange = () => {
    state.provider = sel.value;
    localStorage.setItem("g3:quick_provider", state.provider);
    loadModels().catch((e) => setError(e.message));
  };
  await loadModels();
}

async function loadModels() {
  const pid = state.provider;
  const sel = $("#model-select");
  sel.innerHTML = "";
  if (pid === "auto") {
    const opt = document.createElement("option");
    opt.value = "auto";
    opt.textContent = "Automático";
    sel.append(opt);
    sel.disabled = true;
    state.model = "auto";
    return;
  }
  sel.disabled = false;
  let models = [];
  let fallback = "local";
  if (pid === "local") {
    try {
      const st = await api("/api/status");
      if (st.llama?.model) models = [st.llama.model];
    } catch { /* sin estado */ }
    models = models.length ? models : ["local"];
    fallback = "local";
  } else {
    try { models = await api(`/api/providers/${encodeURIComponent(pid)}/models`); }
    catch { models = []; }
    fallback = models[0] || "";
  }
  for (const m of models) {
    const opt = document.createElement("option");
    opt.value = m;
    opt.textContent = m;
    sel.append(opt);
  }
  if (!models.length) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "(sin modelos)";
    sel.append(opt);
  }
  const wanted = localStorage.getItem(`g3:quick_model_${pid}`) || fallback;
  sel.value = models.includes(wanted) ? wanted : fallback;
  state.model = sel.value || fallback;
  sel.onchange = () => {
    state.model = sel.value;
    localStorage.setItem(`g3:quick_model_${pid}`, state.model);
  };
}

function renderAttachments() {
  const box = $("#attachments");
  box.innerHTML = "";
  state.attachments.forEach((p, i) => {
    const chip = document.createElement("span");
    chip.className = "chip";
    chip.title = p;
    const img = document.createElement("img");
    const name = String(p).split(/[\\/]/).pop();
    img.src = "/api/files/download?path=" + encodeURIComponent(p);
    img.alt = name;
    img.style.maxHeight = "34px";
    const label = document.createElement("span");
    label.textContent = name;
    const x = document.createElement("button");
    x.className = "icon-btn";
    x.textContent = "\u00D7";
    x.title = "Quitar captura";
    x.onclick = () => { state.attachments.splice(i, 1); renderAttachments(); };
    chip.append(img, label, x);
    box.append(chip);
  });
}

async function loadSelection() {
  if (!state.token) return;
  try {
    const r = await api("/api/desktop/selection?token=" + encodeURIComponent(state.token));
    state.selection = r.text || "";
  } catch { state.selection = ""; }
  if (!state.selection) return;
  const n = state.selection.length;
  $("#selection-chip").classList.remove("hidden");
  $("#selection-chip").textContent = `Texto seleccionado · ${n} caracteres`;
  $("#selection-note").classList.remove("hidden");
  $("#selection-note").textContent = "Sobre el texto seleccionado: " +
    state.selection.replace(/\s+/g, " ").slice(0, 140) + (n > 140 ? "…" : "");
}

async function loadActions() {
  if (!state.actionsMode) return;
  try {
    const r = await api("/api/quick/actions");
    const box = $("#actions");
    box.innerHTML = "";
    box.classList.remove("hidden");
    for (const a of r.actions || []) {
      const b = document.createElement("button");
      b.className = "ghost";
      b.textContent = a.label;
      b.title = a.prompt;
      b.onclick = () => {
        box.classList.add("hidden");
        const msg = a.prompt + (state.selection ? `\n\nSobre el texto seleccionado:\n\n${state.selection}` : "");
        sendMessage(msg).catch((e) => setError(e.message));
      };
      box.append(b);
    }
    if (!(r.actions || []).length) box.classList.add("hidden");
  } catch (e) { setError(e.message); }
}

function handleEvent(ev) {
  if (ev.type === "start") {
    state.conv = ev.conversation_id;
    setStatus("Escribiendo…");
  } else if (ev.type === "content") {
    state.response += ev.text || "";
    $("#response").textContent = state.response;
    scrollResponse();
  } else if (ev.type === "status") {
    setStatus(ev.text || "");
  } else if (ev.type === "error") {
    setError(ev.message || "No se pudo completar la respuesta.");
  } else if (ev.type === "done") {
    setStatus(ev.stopped ? "Detenido" : "");
    finishResponse();
  }
}

async function readStream(r) {
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let idx;
    while ((idx = buf.indexOf("\n\n")) >= 0) {
      const block = buf.slice(0, idx);
      buf = buf.slice(idx + 2);
      for (const line of block.split("\n")) {
        if (!line.startsWith("data:")) continue;
        try { handleEvent(JSON.parse(line.slice(5).trim())); } catch { /* latido */ }
      }
    }
  }
}

function finishResponse() {
  state.busy = false;
  $("#send-btn").textContent = "Preguntar";
  const has = !!state.response.trim();
  $("#copy-btn").classList.toggle("hidden", !has);
  $("#open-btn").classList.toggle("hidden", !state.conv);
  $("#replace-btn").classList.toggle("hidden", !(has && state.selection));
  if (state.openAfterDone && state.conv) {
    state.openAfterDone = false;
    openInApp();
  }
}

async function sendMessage(explicit) {
  if (state.busy) return;
  const typed = typeof explicit === "string" ? explicit : $("#prompt").value.trim();
  let message = typed;
  if (typeof explicit !== "string" && state.selection) {
    message += (message ? "\n\n" : "") + `Sobre el texto seleccionado:\n\n${state.selection}`;
  }
  if (!message.trim() && !state.attachments.length) return;
  setError("");
  $("#response").textContent = "";
  state.response = "";
  state.busy = true;
  $("#send-btn").textContent = "Parar";
  $("#copy-btn").classList.add("hidden");
  $("#open-btn").classList.add("hidden");
  $("#replace-btn").classList.add("hidden");
  setStatus("Conectando…");
  const body = {
    message, provider: state.provider, model: state.model,
    attachments: state.attachments, desktop: true,
  };
  if (state.conv) body.conversation_id = state.conv;
  state.ctrl = new AbortController();
  try {
    const r = await fetch("/api/chat", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      signal: state.ctrl.signal,
    });
    if (!r.ok) {
      let msg = r.statusText;
      try { msg = (await r.json()).detail || msg; } catch { /* sin JSON */ }
      throw new Error(msg);
    }
    await readStream(r);
    if (state.response) $("#prompt").value = "";
  } catch (e) {
    if (e.name !== "AbortError") setError(e.message);
  } finally {
    state.ctrl = null;
    if (state.busy) finishResponse();
  }
}

function copyResponse() {
  if (!state.response) return;
  navigator.clipboard?.writeText(state.response).then(() => setStatus("Copiado")).catch(() => {
    const ta = document.createElement("textarea");
    ta.value = state.response;
    document.body.append(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
    setStatus("Copiado");
  });
}

async function replaceSelection() {
  if (!state.response) return;
  try {
    let ok;
    if (window.pywebview?.api?.replace_selection) {
      ok = await window.pywebview.api.replace_selection(state.response, state.token);
    } else {
      await api("/api/desktop/replace", { method: "POST", body: { text: state.response, token: state.token } });
      ok = true;
    }
    if (!ok) throw new Error("No se pudo pegar el texto");
    setStatus("Texto reemplazado");
    setTimeout(closeQuick, 400);
  } catch {
    copyResponse();
  }
}

function openInApp() {
  if (!state.conv) return;
  if (window.pywebview?.api?.open_in_app) {
    window.pywebview.api.open_in_app(state.conv);
  } else {
    location.href = "/?c=" + encodeURIComponent(state.conv);
  }
}

function closeQuick() {
  if (window.pywebview?.api?.close_quick) {
    window.pywebview.api.close_quick();
  } else {
    window.close();
  }
}

async function captureScreen() {
  setStatus("Capturando…");
  try {
    const r = await api("/api/desktop/capture", { method: "POST", body: { mode: "window" } });
    if (r.path) {
      state.attachments.push(r.path);
      renderAttachments();
      setStatus("Captura adjunta. Escribe qué quieres saber.");
      $("#prompt").focus();
    }
  } catch (e) {
    setError(e.message);
    setStatus("");
  }
}

function setupKeys() {
  $("#close-btn").onclick = closeQuick;
  $("#send-btn").onclick = () => {
    if (state.busy) {
      if (state.conv) api(`/api/chat/${encodeURIComponent(state.conv)}/stop`, { method: "POST" }).catch(() => {});
      state.ctrl?.abort();
      state.busy = false;
      finishResponse();
      return;
    }
    sendMessage().catch((e) => setError(e.message));
  };
  $("#copy-btn").onclick = copyResponse;
  $("#replace-btn").onclick = replaceSelection;
  $("#open-btn").onclick = openInApp;
  $("#capture-btn").onclick = captureScreen;
  $("#prompt").addEventListener("keydown", (e) => {
    if (e.key === "Escape") { e.preventDefault(); closeQuick(); }
    else if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      if (state.busy) {
        state.openAfterDone = true;
        setStatus("Se abrirá en la app al terminar…");
      } else if (state.conv) {
        openInApp();
      } else {
        state.openAfterDone = true;
        sendMessage().catch((er) => setError(er.message));
      }
    } else if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      sendMessage().catch((er) => setError(er.message));
    }
  });
  $("#prompt").addEventListener("input", () => {
    const ta = $("#prompt");
    ta.style.height = "auto";
    ta.style.height = Math.min(160, ta.scrollHeight) + "px";
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && document.activeElement !== $("#prompt")) closeQuick();
  });
}

(async function init() {
  setupKeys();
  await loadSelection();
  await loadProviders().catch((e) => setError(e.message));
  await loadActions();
  if (state.actionsMode) {
    $("#prompt").placeholder = "O escribe otra instrucción sobre el texto…";
    setStatus("Elige una acción o escribe la tuya.");
  } else if (state.token) {
    $("#prompt").placeholder = "Pregunta sobre el texto seleccionado…";
  }
  if (state.captureRequested) captureScreen();
  $("#prompt").focus();
})();
