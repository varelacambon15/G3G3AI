// G3 · Utilidades, API, Markdown, archivos en el chat, estado, acceso y navegación.
// Parte 1/8 de la interfaz: se cargan en orden y comparten el ámbito global.
"use strict";
/* G3 — interfaz web (sin dependencias) */

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const h = (tag, attrs = {}, ...kids) => {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid.nodeType ? kid : String(kid));
  return el;
};
const store = {
  get(k, d) { try { const v = localStorage.getItem("g3:" + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("g3:" + k, JSON.stringify(v)); } catch { /* sin almacenamiento */ } },
  remove(k) { try { localStorage.removeItem("g3:" + k); } catch { /* sin almacenamiento */ } },
};
const fmtSize = (b) => {
  if (!b) return "0 B";
  const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0;
  while (b >= 1024 && i < u.length - 1) { b /= 1024; i++; }
  return `${b.toFixed(b < 10 && i ? 1 : 0)} ${u[i]}`;
};
const baseName = (p) => String(p).split(/[\\/]/).pop();
const joinPath = (dir, name) => dir.replace(/[\\/]+$/, "") + (dir.includes("\\") && !dir.includes("/") ? "\\" : "/") + name;
function toast(msg, ms = 3500, kind = null) {
  const node = msg?.nodeType ? msg : String(msg);
  let k = kind;
  if (!k) {
    const s = typeof node === "string" ? node : "";
    k = /^(⚠|⛔)|\baviso/i.test(s) ? "warn" : /^(✕|Error)|no se pudo|falló|denegad/i.test(s) ? "error" : "ok";
  }
  const d = h("div", { class: "t-" + k }, ico({ ok: "check", warn: "alert", error: "x", info: "info" }[k] || "info"), node);
  $("#toast").append(d); setTimeout(() => d.remove(), ms);
}
// Esqueletos de carga (bloques grises animados) en lugar del texto «Cargando…» o spinners.
// Respeta prefers-reduced-motion (la animación se apaga en style.css).
function skeleton(lines = 3, { tall = false } = {}) {
  const box = h("div", { class: "skeleton", "aria-hidden": "true" });
  const widths = ["w-80", "w-60", "w-40"];
  for (let i = 0; i < Math.max(1, lines); i++) {
    box.append(h("div", { class: "sk-line " + (tall && i === 0 ? "tall" : widths[i % widths.length]) }));
  }
  return box;
}

// Errores de proveedor legibles, en un único sitio: los toasts y las tarjetas muestran la frase corta y
// el texto técnico original queda en «Detalles». Los que no se reconocen se muestran tal cual.
function providerError(raw) {
  const s = String(raw ?? "").trim();
  const m = s.match(/\b(401|403|404|408|429|5\d\d)\b/);
  const code = m ? Number(m[1]) : 0;
  let short = "";
  if (code === 401 || code === 403) short = "La clave no es válida";
  else if (code === 404) short = "La dirección (URL base) o el modelo no existe";
  else if (code === 429) short = "Sin cupo ahora: reintenta en un rato";
  else if (/ErrorOutOfDeviceMemory|OutOfWorkingMemory|allocateMemory|Out of memory/i.test(s))
    short = "La gráfica se ha quedado sin memoria. Baja el contexto de este modelo (prueba con 32 k) o desactiva la visión.";
  else if (code === 408 || /timeout|timed out|tiempo agotado|no responde/i.test(s)) short = "El proveedor no responde";
  else if (code >= 500) short = "El proveedor tiene un problema: reintenta en un rato";
  return { short: short || s, detail: s, mapped: !!short };
}
const providerErrorText = (raw) => providerError(raw).short;

// --- Diálogos propios ------------------------------------------------------------------------
// alert/confirm/prompt del navegador no son fiables en el móvil, en la app Android (WebView) ni
// en la de escritorio (pywebview). Este diálogo usa <dialog> (foco atrapado, Esc cancela) y se ve
// igual en todas partes: claro/oscuro, táctil y con el teclado.
function uiDialog(opts = {}) {
  const { title = "", text = "", fields = [], accept = "Aceptar", cancel = "Cancelar",
          danger = false, cancelValue = null, result = (v) => v, acceptValue } = opts;
  return new Promise((resolve) => {
    const titleId = "ui-title-" + Math.random().toString(36).slice(2, 8);
    const form = h("form", { class: "ui-form" });
    const err = h("p", { class: "ui-error hidden", role: "alert" });
    const wrap = h("div", { class: "ui-fields" });
    const els = new Map();
    const read = () => Object.fromEntries(fields.map((f) =>
      [f.key, f.type === "checkbox" ? els.get(f.key).inp.checked : (els.get(f.key)?.inp.value ?? "")]));
    const shows = (f, all) => !f.when || !!f.when(all, els);
    const values = () => {
      const all = read(), out = {};
      for (const f of fields) if (shows(f, all)) out[f.key] = all[f.key];
      return out;
    };
    const refresh = () => {
      const all = read();
      for (const f of fields) els.get(f.key)?.box.classList.toggle("hidden", !shows(f, all));
    };
    for (const f of fields) {
      const id = "ui-f-" + Math.random().toString(36).slice(2, 8);
      let inp;
      if (f.type === "select") {
        inp = h("select", { id }, (f.options || []).map((o) => {
          const [v, label] = Array.isArray(o) ? o : [o, o];
          return h("option", { value: v }, label);
        }));
        inp.value = f.value ?? "";
      } else if (f.type === "textarea") {
        inp = h("textarea", { id, rows: f.rows || 3, placeholder: f.placeholder || "" }, f.value ?? "");
      } else if (f.type === "checkbox") {
        inp = h("input", { id, type: "checkbox", checked: !!f.value });
      } else {
        inp = h("input", { id, type: f.type || "text", placeholder: f.placeholder || "", autocomplete: f.autocomplete || "off" });
        inp.value = f.value ?? "";
      }
      const box = h("div", { class: "ui-field" + (f.type === "checkbox" ? " check" : "") },
        h("label", { for: id }, f.label || ""), inp, f.help ? h("small", { class: "ui-help" }, f.help) : null);
      els.set(f.key, { box, inp });
      wrap.append(box);
      inp.addEventListener("input", () => { err.classList.add("hidden"); refresh(); });
      inp.addEventListener("change", () => { err.classList.add("hidden"); refresh(); });
    }
    const cancelBtn = cancel ? h("button", { type: "button", class: "ghost" }, cancel) : null;
    const acceptBtn = h("button", { type: "submit", class: "primary" + (danger ? " ui-danger" : "") }, accept);
    // append(null) pintaría el texto «null» en el diálogo: se filtran los hijos vacíos, igual que hace h().
    for (const kid of [title ? h("h3", { id: titleId }, title) : null,
                       text ? h("p", { class: "ui-text" }, text) : null,
                       fields.length ? wrap : null,
                       err,
                       h("div", { class: "ui-actions" }, cancelBtn, acceptBtn)]) {
      if (kid != null && kid !== false) form.append(kid);
    }
    const label = title || String(text).split("\n")[0].slice(0, 80);
    const dlg = h("dialog", { class: "ui-dialog", role: "dialog", "aria-modal": "true",
      ...(title ? { "aria-labelledby": titleId } : label ? { "aria-label": label } : {}) }, form);
    let done = false;
    const finish = (value) => {
      if (done) return;
      done = true;
      try { dlg.close(); } catch { /* ya cerrado */ }
      dlg.remove();
      resolve(value);
    };
    const submit = () => {
      const all = read();
      const missing = fields.find((f) => shows(f, all) && f.required && !String(all[f.key] ?? "").trim());
      if (missing) {
        err.textContent = `Completa «${missing.label || missing.key}».`;
        err.classList.remove("hidden");
        els.get(missing.key)?.inp.focus();
        return;
      }
      finish(acceptValue !== undefined ? acceptValue : result(values()));
    };
    form.addEventListener("submit", (e) => { e.preventDefault(); submit(); });
    cancelBtn?.addEventListener("click", () => finish(cancelValue));
    dlg.addEventListener("cancel", (e) => { e.preventDefault(); finish(cancelValue); });
    dlg.addEventListener("close", () => { if (!done) finish(cancelValue); });
    dlg.addEventListener("keydown", (e) => {
      if (e.key !== "Enter" || e.isComposing) return;
      const t = e.target;
      if (t.tagName === "TEXTAREA" || t.tagName === "BUTTON" || t.tagName === "SELECT") return;
      e.preventDefault();
      if (form.requestSubmit) form.requestSubmit(); else submit();
    });
    document.body.append(dlg);
    refresh();
    dlg.showModal();
    const first = [...els.values()].map((x) => x.inp).find((x) => x.offsetParent !== null && x.type !== "checkbox");
    (first || acceptBtn).focus();
    if (first && first.tagName === "INPUT" && first.type === "text" && first.value) first.select();
  });
}
// Confirmación: devuelve true/false. Con `peligro: true` el botón de aceptar sale en rojo.
const uiConfirm = (texto, { aceptar = "Aceptar", cancelar = "Cancelar", peligro = false } = {}) =>
  uiDialog({ text: texto, accept: aceptar, cancel: cancelar, danger: peligro, cancelValue: false, acceptValue: true });
// Pregunta corta: devuelve el texto o null si se cancela.
const uiPrompt = (titulo, { valor = "", placeholder = "", ayuda = "", aceptar = "Aceptar", cancelar = "Cancelar" } = {}) =>
  uiDialog({
    title: titulo, accept: aceptar, cancel: cancelar, cancelValue: null,
    fields: [{ key: "value", value: valor, placeholder, help: ayuda }],
    result: (v) => v.value,
  });
// Aviso: espera a que se cierre.
const uiAlert = (texto, { aceptar = "Cerrar" } = {}) =>
  uiDialog({ text: texto, accept: aceptar, cancel: null, cancelValue: undefined, result: () => undefined });
// Formulario corto: campos [{key, label, type, value, placeholder, help, required, options, when}].
// Devuelve un objeto con los valores o null si se cancela.
const uiForm = (titulo, campos, { aceptar = "Guardar", cancelar = "Cancelar", peligro = false } = {}) =>
  uiDialog({ title: titulo, fields: campos, accept: aceptar, cancel: cancelar, danger: peligro, cancelValue: null });

// Copiar al portapapeles: navigator.clipboard sólo existe en conexiones seguras (https o localhost);
// al entrar por la IP de la red local o desde la app se usa el método clásico.
async function copyText(text, okMsg = "Copiado") {
  try {
    if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(text); toast(okMsg); return; }
  } catch { /* se intenta el método clásico */ }
  const ta = document.createElement("textarea");
  ta.value = text; ta.setAttribute("readonly", ""); ta.style.position = "fixed"; ta.style.opacity = "0";
  document.body.append(ta); ta.select(); ta.setSelectionRange(0, text.length);
  let ok = false;
  try { ok = document.execCommand("copy"); } catch { ok = false; }
  ta.remove();
  toast(ok ? okMsg : "No se pudo copiar: selecciona el texto y usa Ctrl+C");
}

// --- API ---------------------------------------------------------------------------
async function api(path, opts = {}) {
  const o = { headers: {}, ...opts };
  if (o.body && !(o.body instanceof FormData) && typeof o.body !== "string") {
    o.body = JSON.stringify(o.body); o.headers["Content-Type"] = "application/json";
  }
  const r = await fetch(path, o);
  if (r.status === 401 && path !== "/api/login" && !path.startsWith("/api/lock/")) { showLogin(); throw new Error("No autorizado"); }
  if (r.status === 423) {
    showLockScreen().catch(() => {});
    let msg = "G3 está bloqueado";
    try { const j = await r.json(); msg = j.detail || msg; } catch { /* */ }
    throw new Error(msg);
  }
  if (r.status === 402) {
    let j = {};
    try { j = await r.json(); } catch { /* */ }
    const err = new Error(j.detail || "Tope de gasto alcanzado");
    err.budgetStop = true; err.spent = j.spent; err.limit = j.limit;
    throw err;
  }
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = j.detail || msg; } catch { /* */ }
    throw new Error(msg);
  }
  const ct = r.headers.get("content-type") || "";
  return ct.includes("json") ? r.json() : r.text();
}
const qs = (o) => new URLSearchParams(o).toString();

// --- Markdown mínimo y seguro --------------------------------------------------------------
const esc = (s) => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
// --- Archivos en el chat: tarjeta con «Abrir» y una flecha con más opciones ---------------------------
const IS_LOCAL = ["127.0.0.1", "localhost", "[::1]"].includes(location.hostname);
const downloadUrl = (p) => "/api/files/download?" + qs({ path: p });
async function openPath(p, reveal = false) {
  if (!IS_LOCAL) { location.href = downloadUrl(p); return; }       // desde el móvil: se descarga
  try { await api("/api/files/open", { method: "POST", body: { path: p, reveal } }); toast(reveal ? "Abriendo la carpeta…" : "Abriendo " + baseName(p) + "…", 2500); }
  catch (e) { toast(e.message, 6000); }
}
function fileMenu(p, anchor) {
  $("#file-menu")?.remove();
  const item = (icon, label, fn) => h("button", { onclick: () => { menu.remove(); fn(); } }, ico(icon), label);
  const menu = h("div", { id: "file-menu", class: "file-menu" },
    IS_LOCAL ? item("file", "Abrir", () => openPath(p)) : null,
    IS_LOCAL ? item("folder", "Mostrar en la carpeta", () => openPath(p, true)) : null,
    item("download", "Descargar", () => { location.href = downloadUrl(p); }),
    item("copy", "Copiar ruta", () => copyText(p, "Ruta copiada")),
    item("search", "Vista previa", () => previewFile(p)));
  document.body.append(menu);
  const r = anchor.getBoundingClientRect();
  menu.style.top = Math.min(innerHeight - menu.offsetHeight - 8, r.bottom + 4) + "px";
  menu.style.left = Math.max(8, Math.min(innerWidth - menu.offsetWidth - 8, r.right - menu.offsetWidth)) + "px";
  setTimeout(() => document.addEventListener("pointerup", function off(e) { if (!menu.contains(e.target)) { menu.remove(); document.removeEventListener("pointerup", off); } }), 0);
}
function fileCard(p) {
  const ext = (String(p).split(".").pop() || "").toUpperCase().slice(0, 4);
  return h("div", { class: "file-card", title: p },
    h("button", { class: "fc-main", onclick: () => openPath(p) },
      h("span", { class: "att-ext", "data-ext": ext }, ext),
      h("span", { class: "fn" }, baseName(p), h("small", {}, IS_LOCAL ? "Abrir" : "Descargar"))),
    h("button", { class: "fc-more", title: "Más opciones", onclick: (e) => fileMenu(p, e.currentTarget) }, "▾"));
}
// Música o vídeo generado: reproductor + la tarjeta de archivo (abrir, mostrar en la carpeta…)
function mediaPlayer(p, kind) {
  const src = fileUrl(p);
  return h("div", { class: "gen-media" },
    kind === "video" ? h("video", { src, controls: true, preload: "metadata", playsinline: true })
      : h("audio", { src, controls: true, preload: "metadata" }),
    fileCard(p));
}
// Rutas que escribe la IA (`C:\…\informe.xlsx` o enlaces file:///…): clicables, con el mismo menú
const PATH_RX = /^(?:[A-Za-z]:[\\/]|\/(?:home|Users|mnt|tmp|root)\/|~[\\/])[^<>"|?*\n]*\.[A-Za-z0-9]{1,5}$/;
document.addEventListener("click", (e) => {
  const a = e.target.closest("[data-path]");
  if (!a || !e.target.closest("#messages")) return;
  e.preventDefault(); fileMenu(a.dataset.path, a);
});
// Citas pegadas: «[7891011]» -> «[7][8][9][10][11]» si 7..11 son fuentes existentes y consecutivas (igual que citations.py)
function splitGlued(text, valid) {
  return String(text || "").replace(/(?<![\w])\[(\d{2,12})\]/g, (m, digits) => {
    if (valid.has(Number(digits))) return m;
    for (let size = 1; size <= 3 && size < digits.length; size++) {
      let n = Number(digits.slice(0, size)), joined = String(n);
      const parts = [n];
      while (joined.length < digits.length) { n++; parts.push(n); joined += String(n); }
      if (joined === digits && parts.length >= 2 && parts.every((p) => valid.has(p))) return parts.map((p) => `[${p}]`).join("");
    }
    return m;
  });
}
// Fuentes que se muestran bajo la respuesta: sólo las citadas; si no cita ninguna, todas las consultadas
function shownSourcesFor(text, sources) {
  if (!sources?.length) return [];
  const by = new Map(sources.map((s) => [Number(s.n), s]));
  const fixed = splitGlued(text, new Set(by.keys()));
  const seen = new Set(), out = [];
  for (const m of fixed.matchAll(/(?<![\w])\[(\d{1,3})\]/g)) {
    const n = Number(m[1]);
    if (by.has(n) && !seen.has(n)) { seen.add(n); out.push(by.get(n)); }
  }
  return out.length ? out : sources;
}
let MD_CITES = null, MD_DEPTH = 0;
function inlineMd(s) {
  const codes = [];
  s = s.replace(/`([^`]+)`/g, (_, c) => { codes.push(c); return `\u0000${codes.length - 1}\u0000`; });
  s = esc(s)
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*\s][^*]*?)\*(?!\*)/g, "$1<em>$2</em>")
    .replace(/~~(.+?)~~/g, "<del>$1</del>")
    .replace(/\[([^\]]+)\]\(file:\/\/\/?([^)]+)\)/g, (_, t, p) => {
      const path = decodeURIComponent(p).replace(/^\/(?=[A-Za-z]:)/, "");
      return `<a href="#" class="path-link" data-path="${esc(path)}">${ico("file").outerHTML} ${t}</a>`;
    })
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  if (MD_CITES?.length) {
    s = splitGlued(s, new Set(MD_CITES.map((x) => Number(x.n))));
    s = s.replace(/(?<![\w])\[(\d{1,3})\]/g, (m, n) => {
      const src = MD_CITES.find((x) => Number(x.n) === Number(n));
      return src && typeof citeChipHtml === "function" ? citeChipHtml(Number(n), src) : m;
    });
  }
  return s.replace(/\u0000(\d+)\u0000/g, (_, i) => {
    const c = codes[+i].trim();
    return PATH_RX.test(c) ? `<code class="path-link" data-path="${esc(c)}" title="Abrir / descargar">${esc(codes[+i])}</code>` : `<code>${esc(codes[+i])}</code>`;
  });
}
function md(src, cites) {
  if (cites !== undefined) MD_CITES = cites;
  MD_DEPTH++;
  src = src.replace(/\s*<registro_de_herramientas>[\s\S]*?(<\/registro_de_herramientas>|$)/g, "");   // registro interno que el modelo imita
  const lines = src.replace(/\r/g, "").split("\n");
  let out = "", i = 0, para = [];
  const flush = () => { if (para.length) { out += `<p>${para.map(inlineMd).join("<br>")}</p>`; para = []; } };
  while (i < lines.length) {
    const l = lines[i];
    const fence = l.match(/^\s*```(\S*)/);
    if (fence) {
      flush(); const buf = []; i++;
      while (i < lines.length && !/^\s*```/.test(lines[i])) buf.push(lines[i++]);
      i++;
      const lang = (fence[1] || "").toLowerCase();
      const kind = artKind(lang, buf.join("\n"));
      if (kind && (kind === "mermaid" || buf.length >= 15)) {   // pieza grande o diagrama: tarjeta que se abre al lado
        const code = buf.join("\n"), meta = artMeta(kind, code);
        out += `<div class="art-card" data-kind="${kind}"><span class="art-ico">${ico(meta.icon).outerHTML}</span>`
          + `<span class="art-info"><b>${esc(meta.title)}</b><small>${meta.label} · ${buf.length} líneas</small></span>`
          + `<button class="art-open">Abrir</button><code class="art-code" hidden>${esc(code)}</code></div>`;
        continue;
      }
      const canPreview = !!kind;
      out += `<pre><div class="code-head"><span class="lang">${esc(lang || "código")}</span>`
        + (canPreview ? `<button class="preview">▶ Vista previa</button>` : "")
        + `<button class="copy">Copiar</button></div><code data-lang="${esc(lang)}">${esc(buf.join("\n"))}</code></pre>`;
      continue;
    }
    let m;
    if ((m = l.match(/^(#{1,4})\s+(.*)/))) { flush(); out += `<h${m[1].length}>${inlineMd(m[2])}</h${m[1].length}>`; i++; continue; }
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(l)) { flush(); out += "<hr>"; i++; continue; }
    if (/^\s*>/.test(l)) {
      flush(); const buf = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) buf.push(lines[i++].replace(/^\s*>\s?/, ""));
      out += `<blockquote>${md(buf.join("\n"))}</blockquote>`; continue;
    }
    if (/^\s*\|.*\|\s*$/.test(l) && i + 1 < lines.length && /^\s*\|?[\s:-]+\|[\s|:-]*$/.test(lines[i + 1])) {
      flush();
      const row = (r) => r.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
      let t = "<table><thead><tr>" + row(l).map((c) => `<th>${inlineMd(c)}</th>`).join("") + "</tr></thead><tbody>";
      i += 2;
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) t += "<tr>" + row(lines[i++]).map((c) => `<td>${inlineMd(c)}</td>`).join("") + "</tr>";
      out += t + "</tbody></table>"; continue;
    }
    if (/^\s*([-*+]|\d+[.)])\s+/.test(l)) {
      flush();
      const ordered = /^\s*\d/.test(l), start = ordered ? parseInt(l.trim(), 10) : 1; let items = "";
      while (i < lines.length && /^\s*([-*+]|\d+[.)])\s+/.test(lines[i])) {
        let item = lines[i++].replace(/^\s*([-*+]|\d+[.)])\s+/, "");
        while (i < lines.length && /^\s{2,}\S/.test(lines[i]) && !/^\s*([-*+]|\d+[.)])\s+/.test(lines[i])) item += " " + lines[i++].trim();
        items += `<li>${inlineMd(item)}</li>`;
      }
      out += ordered ? `<ol${start > 1 ? ` start="${start}"` : ""}>${items}</ol>` : `<ul>${items}</ul>`; continue;
    }
    if (!l.trim()) { flush(); i++; continue; }
    para.push(l); i++;
  }
  flush();
  const result = out;
  if (--MD_DEPTH === 0) MD_CITES = null;
  return result;
}
// Separa <think>…</think> que algunos modelos meten en el contenido.
function splitThink(text) {
  const m = text.match(/^\s*<think>([\s\S]*?)(<\/think>|$)([\s\S]*)/);
  if (!m) return { think: "", body: text };
  return { think: m[1].trim(), body: m[3] || "" , open: !m[2] };
}

// --- Estado -----------------------------------------------------------------------------
// El teclado virtual tapa parte de la pantalla: lo exponemos como --kb para el compositor y menús.
function syncKeyboard() {
  const vv = window.visualViewport;
  const covered = vv ? Math.max(0, window.innerHeight - vv.height - vv.offsetTop) : 0;
  document.documentElement.style.setProperty("--kb", Math.round(covered) + "px");
}
if (window.visualViewport) {
  window.visualViewport.addEventListener("resize", syncKeyboard);
  window.visualViewport.addEventListener("scroll", syncKeyboard);
  syncKeyboard();
}
const S = {
  view: "chat", convId: null, conv: null, providers: [], models: {}, attachments: [],
  streaming: null, status: null, settings: null, filesPath: "", pickerPath: "", system: undefined,
  convTeam: "",   // equipo elegido para esta conversación ("" = el de su proyecto o el general)
  reasoningOnce: "",   // esfuerzo de razonamiento solo para el próximo mensaje ("" = el ajuste general)
  hubRepoOpen: null,
};

// --- Login ---------------------------------------------------------------------------
function showLogin() { $("#login").classList.remove("hidden"); $("#login-token").focus(); }
$("#login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await api("/api/login", { method: "POST", body: { token: $("#login-token").value.trim() } });
    $("#login").classList.add("hidden"); $("#login-error").textContent = ""; init();
  } catch (err) { $("#login-error").textContent = err.message; }
});

// --- Navegación ----------------------------------------------------------------------
const isMobile = () => matchMedia("(max-width: 900px)").matches;
function closeSide() { document.body.classList.remove("side-open"); }
// Chats y Code son apartados distintos (como en Claude): cada uno con su lista y su última conversación abierta
const space = () => (S.code ? "code" : "chat");
const convSpace = (c) => (c && c.kind === "code" ? "code" : "chat");
const convKey = (sp = space()) => (sp === "code" ? "conv_code" : "conv");
// Nueva navegación agrupada: Biblioteca (Archivos, Mis instrucciones, Perfiles), Automatizar (Tareas, Equipo)
// y Configuración (Modelos, Conectores, Ajustes). Las vistas siguen siendo las mismas: sólo cambia cómo se llega.
const VIEW_GROUP = { files: "library", prompts: "library", profiles: "library",
                     tasks: "automate", team: "automate",
                     models: "config", connectors: "config", settings: "config" };
const GROUP_DEFAULT = { library: "files", automate: "tasks", config: "settings" };
const VIEW_TITLES = { models: "Modelos", team: "Equipo", connectors: "Conectores", tasks: "Tareas",
  files: "Archivos", settings: "Ajustes", projects: "Proyectos",
  prompts: "Mis instrucciones", profiles: "Perfiles" };
function setView(v, keepConv = false) {
  if (GROUP_DEFAULT[v]) v = store.get("view_" + v, GROUP_DEFAULT[v]);   // un grupo abre su última pestaña
  S.view = v;
  const real = v === "code" ? "chat" : v;
  const wasCode = !!S.code;
  if (v === "chat" || v === "code") S.code = v === "code";
  else S.code = false;
  document.body.classList.toggle("code-mode", S.code);
  syncCodePanelBtn();
  $("#new-chat").lastChild.textContent = S.code ? " Nueva sesión de Code" : " Nueva conversación";
  $("#conv-search").placeholder = S.code ? "Buscar sesiones de Code…" : "Buscar conversaciones…";
  if (!keepConv && (v === "chat" || v === "code") && S.conv && convSpace(S.conv) !== v) openSpaceConv();
  else if (!keepConv && (v === "chat" || v === "code") && !S.conv && wasCode !== S.code) openSpaceConv();
  if (wasCode !== S.code && typeof renderConvList === "function") renderConvList();
  const group = VIEW_GROUP[real] || null;
  if (group) store.set("view_" + group, real);
  $$("[data-view]").forEach((b) => {
    const bv = b.dataset.view;
    b.classList.toggle("active", bv === v || (!!group && bv === group));
  });
  $$(".view").forEach((s) => s.classList.toggle("active",
    s.id === "view-" + real || (!!group && s.id === "view-" + group)));
  $("#top-title").textContent = real === "chat" ? (S.conv?.title || (S.code ? "Code" : "")) : (VIEW_TITLES[real] || "");
  // «Deshacer cambios» sólo tiene sentido en la conversación a la que pertenece, no en Modelos/Ajustes…
  const undoBtn = $("#undo-btn");
  if (undoBtn) undoBtn.classList.toggle("hidden", real !== "chat" || !S.convId || !(S.changes || []).length);
  closeSide();
  if (S.code && !wasCode) enterCode();
  if (!S.code && typeof closeCodeSheet === "function") closeCodeSheet();
  if (typeof syncCodeSheetButton === "function") syncCodeSheetButton();
  if (real === "models") refreshModels();
  if (real === "files") loadFiles(S.filesPath);
  if (real === "tasks") loadTasks();
  if (real === "projects") renderProjects();
  if (real === "team") loadTeam();
  if (real === "connectors") loadConnectors();
  if (real === "prompts" && typeof renderPromptsPage === "function") renderPromptsPage();
  if (real === "profiles" && typeof renderProfilesSettings === "function") renderProfilesSettings();
  if (real === "settings") { loadSettings(); if (typeof drawUpdateCard === "function") { drawUpdateCard(); if (!UPD.info) checkUpdate(false, true); } }
  store.set("view", v);
}
// Abre la última conversación del apartado actual (o una nueva si no hay)
function openSpaceConv() {
  const last = store.get(convKey(), null);
  const c = last && convCache.find((x) => x.id === last);
  if (c && convSpace(c) === space()) openConversation(last).catch(newChat); else newChat();
}
$$("[data-view]").forEach((b) => b.addEventListener("click", () => setView(b.dataset.view)));
$("#menu-btn").addEventListener("click", () => {
  if (isMobile()) document.body.classList.toggle("side-open");
  else { document.body.classList.remove("side-collapsed"); store.set("collapsed", false); }
});
$("#side-collapse").addEventListener("click", () => { document.body.classList.add("side-collapsed"); store.set("collapsed", true); });
$("#side-search").addEventListener("click", () => { closeSide(); if (typeof openPalette === "function") openPalette(); });
$("#top-menu-btn").addEventListener("click", (e) => { e.stopPropagation(); togglePopover($("#top-menu"), e.currentTarget); });
$("#scrim").addEventListener("click", closeSide);
$("#top-new").addEventListener("click", () => { setView(S.code ? "code" : "chat", true); newChat(); });
if (store.get("collapsed", false)) document.body.classList.add("side-collapsed");
$$("dialog [data-close]").forEach((b) => b.addEventListener("click", () => b.closest("dialog").close()));

// --- Panel de Code: mostrar/ocultar (botón de la barra o Ctrl+J) y ancho a medida (arrastrar su borde izquierdo) ---
const CODE_W = { min: 260, def: 360 };
function codePanelMax() { return Math.max(CODE_W.min + 40, Math.round(window.innerWidth * 0.6)); }
function setCodePanelWidth(w, save = true) {
  const v = Math.min(codePanelMax(), Math.max(CODE_W.min, Math.round(w)));
  document.documentElement.style.setProperty("--code-w", v + "px");
  if (save) store.set("code_panel_w", v);
  return v;
}
function syncCodePanelBtn() {
  const btn = $("#code-panel-btn"); if (!btn) return;
  const hidden = document.body.classList.contains("code-panel-hidden");
  btn.classList.toggle("hidden", !S.code);
  btn.setAttribute("aria-pressed", String(!hidden));
  btn.title = (hidden ? "Mostrar" : "Ocultar") + " el panel de Code (Ctrl+J)";
}
function toggleCodePanel(force) {
  const hide = typeof force === "boolean" ? !force : !document.body.classList.contains("code-panel-hidden");
  document.body.classList.toggle("code-panel-hidden", hide);
  store.set("code_panel_hidden", hide ? "1" : "");
  syncCodePanelBtn();
}
(function initCodePanel() {
  const saved = Number(store.get("code_panel_w", 0));
  if (saved) setCodePanelWidth(saved, false);
  if (store.get("code_panel_hidden", "")) document.body.classList.add("code-panel-hidden");
  $("#code-panel-btn")?.addEventListener("click", () => toggleCodePanel());
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "j" && S.code) {
      e.preventDefault(); toggleCodePanel();
    }
  });
  const bar = $("#code-resizer"), panel = $("#code-panel");
  if (!bar || !panel) return;
  bar.addEventListener("pointerdown", (e) => {
    e.preventDefault(); bar.setPointerCapture(e.pointerId);
    bar.classList.add("drag"); document.body.classList.add("code-resizing");
    const move = (ev) => setCodePanelWidth(window.innerWidth - ev.clientX, false);
    const up = () => {
      bar.removeEventListener("pointermove", move); bar.removeEventListener("pointerup", up);
      bar.classList.remove("drag"); document.body.classList.remove("code-resizing");
      setCodePanelWidth(panel.getBoundingClientRect().width);
    };
    bar.addEventListener("pointermove", move); bar.addEventListener("pointerup", up);
  });
  bar.addEventListener("dblclick", () => setCodePanelWidth(CODE_W.def));
  bar.addEventListener("keydown", (e) => {   // con el teclado: flechas ← → (Mayús = más rápido)
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    const step = e.shiftKey ? 80 : 20, w = panel.getBoundingClientRect().width;
    setCodePanelWidth(e.key === "ArrowLeft" ? w + step : w - step);
  });
  window.addEventListener("resize", () => { const w = panel.getBoundingClientRect().width; if (w) setCodePanelWidth(w, false); });
  syncCodePanelBtn();
})();
