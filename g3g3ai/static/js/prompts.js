// G3 · «Mis instrucciones»: biblioteca de plantillas y menú «/» del cuadro de mensaje.
// Parte 6b/8 de la interfaz: se apoya en chat.js (SLASH, dispatchMessage) y core.js (h, uiDialog, api).
const PM = { list: [], hi: 0, rows: [], menu: null, q: "" };
const PROMPT_VAR_RX = /\{([a-záéíóúñ_][a-z0-9áéíóúñ_]*)\}/gi;

// Nombres legibles de las variables habituales (las demás se muestran tal cual, con mayúscula).
const VAR_LABELS = {
  texto: "Texto", tono: "Tono", fecha: "Fecha", idioma: "Idioma", nombre: "Nombre",
  destinatario: "Destinatario", asunto: "Asunto", formato: "Formato", publico: "Público",
};
const VAR_PLACEHOLDERS = {
  texto: "Pega aquí el texto o los datos", tono: "formal, cercano, técnico…", fecha: "AAAA-MM-DD",
  idioma: "inglés, francés…", nombre: "Nombre de la persona", destinatario: "A quién va dirigido",
  asunto: "Asunto del mensaje", formato: "tabla, lista, párrafos…", publico: "a quién se dirige",
};
const SLASH_HELP = {
  "/plan": "Cambiar entre modo normal y plan",
  "/clear": "Empezar una conversación nueva",
  "/undo": "Deshacer los archivos que cambió la IA",
  "/compact": "Resumir la conversación para liberar contexto",
  "/init": "Crear G3G3AI.md con las instrucciones del proyecto",
  "/review": "Revisar los cambios hechos en esta conversación",
  "/test": "Ejecutar los tests y corregir lo que falle",
  "/export": "Exportar la conversación",
  "/comparar": "Comparar la misma pregunta con dos modelos",
  "/plantillas": "Gestionar mis instrucciones guardadas",
  "/help": "Ver todos los comandos",
};

async function loadPrompts() {
  try { PM.list = await api("/api/prompts"); } catch { PM.list = []; }
  return PM.list;
}
loadPrompts();

function templateVars(text) {
  const seen = [];
  for (const m of String(text || "").matchAll(PROMPT_VAR_RX)) {
    const key = m[1].toLowerCase();
    if (!seen.includes(key)) seen.push(key);
  }
  return seen;
}

function expandTemplate(text, values = {}) {
  const today = new Date().toLocaleDateString("sv-SE");   // AAAA-MM-DD en hora local
  return String(text || "").replace(PROMPT_VAR_RX, (_, raw) => {
    const key = raw.toLowerCase();
    if (Object.prototype.hasOwnProperty.call(values, key)) return values[key] == null ? "" : String(values[key]);
    return key === "fecha" ? today : "";
  });
}

// Atajo escrito a mano: «/correo-formal texto…» → plantilla expandida (lo llama runSlash de chat.js).
function promptFromCommand(text) {
  const m = String(text || "").trim().match(/^\/([^\s/]+)(?:\s+([\s\S]*))?$/);
  if (!m) return null;
  const key = m[1].toLowerCase();
  const p = PM.list.find((x) => (x.shortcut || "").toLowerCase() === key);
  if (!p) return null;
  const rest = (m[2] || "").trim();
  const vars = templateVars(p.text);
  const values = {};
  if (rest && vars.includes("texto")) values.texto = rest;
  let out = expandTemplate(p.text, values);
  if (rest && !vars.includes("texto")) out += "\n\n" + rest;
  return out;
}

function insertComposer(text) {
  const input = $("#input");
  if (!input) return;
  input.value = text;
  input.style.height = "auto";
  input.style.height = input.scrollHeight + "px";
  input.dispatchEvent(new Event("input"));
  input.focus();
  input.setSelectionRange(input.value.length, input.value.length);
}

// Pide los valores de las variables y deja la instrucción escrita en el cuadro (sin enviarla todavía).
async function applyPrompt(p) {
  hidePromptMenu();
  const vars = templateVars(p.text);
  let values = {};
  if (vars.length) {
    const fields = vars.map((key) => ({
      key,
      label: VAR_LABELS[key] || key.charAt(0).toUpperCase() + key.slice(1),
      type: key === "texto" ? "textarea" : "text",
      rows: 4,
      value: key === "fecha" ? new Date().toLocaleDateString("sv-SE") : "",
      placeholder: VAR_PLACEHOLDERS[key] || "",
      required: false,
    }));
    const res = await uiDialog({
      title: p.name,
      text: "Completa las variables de la plantilla. Puedes dejar vacías las que no necesites.",
      fields,
      accept: "Usar plantilla",
    });
    if (res === null) return;
    values = res;
  }
  insertComposer(expandTemplate(p.text, values));
  toast(`Plantilla «${p.name}» lista para editar y enviar`, 2600);
}

// --- Menú «/» del cuadro de mensaje ---------------------------------------------------------
function slashCommands() {
  const out = [];
  for (const key of Object.keys(SLASH)) {
    out.push({ kind: "cmd", key, title: key, sub: SLASH_HELP[key] || "Comando del chat", run: () => insertComposer(key + " ") });
  }
  for (const c of S.pluginCommands || []) {
    const key = "/" + c.name;
    out.push({ kind: "cmd", key, title: key, sub: c.description || "Comando de un plugin", run: () => insertComposer(key + " ") });
  }
  for (const p of PM.list) {
    const key = p.shortcut ? "/" + p.shortcut : "";
    out.push({ kind: "prompt", key, title: p.name, sub: (key ? key + " · " : "") + (p.description || "Plantilla de instrucciones"),
      run: () => applyPrompt(p) });
  }
  return out;
}

function hidePromptMenu() {
  PM.menu?.remove();
  if (PM.menu) document.removeEventListener("pointerdown", outsidePromptMenu, true);
  PM.menu = null; PM.rows = []; PM.hi = 0;
}

function drawPromptMenu() {
  const input = $("#input");
  if (!input) return;
  const m = input.value.match(/^\/([^\s]*)$/);       // sólo mientras se escribe el nombre del comando
  if (!m || document.activeElement !== input) return hidePromptMenu();
  const q = m[1].toLowerCase();
  PM.q = q;
  const items = slashCommands().filter((it) => !q || normLite(it.key + " " + it.title + " " + it.sub).includes(q));
  if (!items.length) return hidePromptMenu();
  if (!PM.menu) {
    PM.menu = h("div", { id: "prompt-menu", class: "model-picker prompt-menu", role: "listbox", "aria-label": "Comandos y plantillas" });
    $(".composer")?.append(PM.menu);
    document.addEventListener("pointerdown", outsidePromptMenu, true);
  }
  PM.rows = items;
  PM.hi = Math.min(PM.hi, items.length - 1);
  const sec = h("div", { class: "mp-sec" }, "Comandos y plantillas");
  const rows = items.map((it, i) => h("div", { class: "mp-row" + (i === PM.hi ? " hi" : ""), role: "option", "data-i": i,
    onpointerdown: (e) => e.preventDefault(),
    onclick: () => { hidePromptMenu(); it.run(); } },
    h("span", { class: "mp-ico" }, ico(it.kind === "prompt" ? "doc" : "terminal")),
    h("span", { class: "mp-name" }, h("b", {}, it.title), h("small", {}, it.sub))));
  PM.menu.replaceChildren(sec, ...rows);
}
function outsidePromptMenu(e) {
  if (PM.menu && !PM.menu.contains(e.target) && e.target !== $("#input")) hidePromptMenu();
}
const normLite = (s) => String(s || "").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");

// Con captura para adelantarse al Enter de enviar de chat.js.
$("#input")?.addEventListener("input", () => drawPromptMenu());
$("#input")?.addEventListener("keydown", (e) => {
  if (!PM.menu || !PM.rows.length) { if (e.key === "Escape") hidePromptMenu(); return; }
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault(); e.stopPropagation();
    PM.hi = (PM.hi + (e.key === "ArrowDown" ? 1 : -1) + PM.rows.length) % PM.rows.length;
    drawPromptMenu();
  } else if (e.key === "Enter" || e.key === "Tab") {
    e.preventDefault(); e.stopPropagation();
    const it = PM.rows[PM.hi];
    hidePromptMenu();
    it?.run();
  } else if (e.key === "Escape") {
    e.preventDefault(); e.stopPropagation(); hidePromptMenu();
  }
}, true);

// --- Gestión de la biblioteca ----------------------------------------------------------------
async function editPromptDialog(p) {
  const isNew = !p;
  const res = await uiDialog({
    title: isNew ? "Nueva plantilla" : "Editar plantilla",
    text: "Guarda las instrucciones que más repites. En el chat se usan escribiendo «/atajo».",
    fields: [
      { key: "name", label: "Nombre", value: p?.name || "", required: true, placeholder: "Responder correo formal" },
      { key: "shortcut", label: "Atajo (sin la barra)", value: p?.shortcut || "", placeholder: "correo-formal",
        help: "Sólo letras, números y guiones. Escribe /atajo en el chat para usarla." },
      { key: "description", label: "Descripción corta", value: p?.description || "", placeholder: "Para qué sirve" },
      { key: "text", label: "Texto de la instrucción", type: "textarea", rows: 7, value: p?.text || "", required: true,
        help: "Usa variables entre llaves: {texto}, {tono}, {fecha}, {idioma}… Al usarla, la app te pide los valores." },
    ],
    accept: isNew ? "Crear" : "Guardar",
  });
  if (res === null) return false;
  const body = {
    name: res.name.trim(),
    shortcut: String(res.shortcut || "").trim().replace(/^\/+/, "").replace(/\s+/g, "-").toLowerCase(),
    description: String(res.description || "").trim(),
    text: res.text,
  };
  try {
    if (isNew) await api("/api/prompts", { method: "POST", body });
    else await api(`/api/prompts/${p.id}`, { method: "PATCH", body });
    await loadPrompts();
    toast(isNew ? "Plantilla creada" : "Plantilla guardada", 1800);
    return true;
  } catch (err) {
    toast(err.message, 6000);
    return false;
  }
}

async function openPromptsDialog() {
  document.querySelector(".prompts-dialog")?.remove();
  await loadPrompts();
  const list = h("div", { class: "prompts-list" });
  const draw = () => {
    list.innerHTML = "";
    if (!PM.list.length) { list.append(h("p", { class: "muted" }, "Aún no hay plantillas. Crea la primera con el botón de abajo.")); return; }
    for (const p of PM.list) {
      list.append(h("div", { class: "prompt-item" },
        h("div", { class: "grow" }, h("b", {}, p.name),
          p.shortcut ? h("small", { class: "prompt-key" }, " /" + p.shortcut) : null,
          p.description ? h("div", { class: "muted small" }, p.description) : null),
        h("div", { class: "prompt-acts" },
          h("button", { class: "ghost small", onclick: () => { dlg.close(); applyPrompt(p); } }, "Usar"),
          h("button", { class: "icon-btn", title: "Editar", "aria-label": "Editar", onclick: async () => { dlg.close(); if (await editPromptDialog(p)) openPromptsDialog(); } }, ico("pencil")),
          h("button", { class: "icon-btn", title: "Duplicar", "aria-label": "Duplicar", onclick: async () => {
            try { await api(`/api/prompts/${p.id}/duplicate`, { method: "POST" }); await loadPrompts(); draw(); } catch (e) { toast(e.message); }
          } }, ico("copy")),
          h("button", { class: "icon-btn", title: "Borrar", "aria-label": "Borrar", onclick: async () => {
            if (!(await uiConfirm(`¿Borrar la plantilla «${p.name}»?`, { aceptar: "Borrar", peligro: true }))) return;
            try { await api(`/api/prompts/${p.id}`, { method: "DELETE" }); await loadPrompts(); draw(); } catch (e) { toast(e.message); }
          } }, ico("trash")))));
    }
  };
  const dlg = h("dialog", { class: "prompts-dialog" },
    h("div", { class: "row" }, h("h3", { class: "grow" }, "Mis instrucciones"),
      h("button", { class: "icon-btn", title: "Cerrar", "aria-label": "Cerrar", onclick: () => dlg.close() }, ico("x"))),
    h("p", { class: "muted" }, "Plantillas de instrucciones con variables. Escribe «/» en el cuadro de mensaje para usarlas sin recordar el nombre."),
    list,
    h("div", { class: "row end" },
      h("button", { class: "ghost", onclick: () => dlg.close() }, "Cerrar"),
      h("button", { class: "primary", onclick: async () => { dlg.close(); if (await editPromptDialog(null)) openPromptsDialog(); } }, ico("plus"), "Nueva plantilla")));
  dlg.addEventListener("close", () => dlg.remove());
  document.body.append(dlg);
  dlg.showModal();
  draw();
}

// Botones del menú «+»
$("#prompts-btn")?.addEventListener("click", openPromptsDialog);
$("#temp-btn")?.addEventListener("click", () => startTempChat());

// --- Página «Mis instrucciones» (Biblioteca) --------------------------------------------------
// Muestra la misma biblioteca de plantillas dentro de la vista (pestaña de Biblioteca), reutilizando
// la lógica de edición y uso del diálogo.
async function renderPromptsPage() {
  const page = $("#prompts-page"); if (!page) return;
  await loadPrompts();
  const list = h("div", { class: "prompts-list" });
  const draw = () => {
    list.innerHTML = "";
    if (!PM.list.length) {
      list.append(h("div", { class: "empty-box" }, ico("doc", "empty-ico"),
        h("p", { class: "muted" }, "Aún no hay plantillas. Guarda las instrucciones que más repites y úsalas escribiendo «/atajo»."),
        h("button", { class: "primary small", onclick: async () => { if (await editPromptDialog(null)) renderPromptsPage(); } }, ico("plus"), "Nueva plantilla")));
      return;
    }
    for (const p of PM.list) {
      list.append(h("div", { class: "prompt-item" },
        h("div", { class: "grow" }, h("b", {}, p.name),
          p.shortcut ? h("small", { class: "prompt-key" }, " /" + p.shortcut) : null,
          p.description ? h("div", { class: "muted small" }, p.description) : null),
        h("div", { class: "prompt-acts" },
          h("button", { class: "ghost small", onclick: () => { applyPrompt(p); setView("chat", true); } }, "Usar"),
          h("button", { class: "icon-btn", title: "Editar", "aria-label": "Editar", onclick: async () => { if (await editPromptDialog(p)) renderPromptsPage(); } }, ico("pencil")),
          h("button", { class: "icon-btn", title: "Duplicar", "aria-label": "Duplicar", onclick: async () => {
            try { await api(`/api/prompts/${p.id}/duplicate`, { method: "POST" }); await loadPrompts(); draw(); } catch (e) { toast(e.message); }
          } }, ico("copy")),
          h("button", { class: "icon-btn", title: "Borrar", "aria-label": "Borrar", onclick: async () => {
            if (!(await uiConfirm(`¿Borrar la plantilla «${p.name}»?`, { aceptar: "Borrar", peligro: true }))) return;
            try { await api(`/api/prompts/${p.id}`, { method: "DELETE" }); await loadPrompts(); draw(); } catch (e) { toast(e.message); }
          } }, ico("trash")))));
    }
  };
  draw();
  page.replaceChildren(h("h1", { class: "page-title" }, "Mis instrucciones"),
    h("div", { class: "card" },
      h("p", { class: "muted" }, "Plantillas de instrucciones con variables. Escribe «/» en el cuadro de mensaje para usarlas sin recordar el nombre, o pulsa «Usar»."),
      list,
      h("div", { class: "row end" }, h("button", { class: "primary", onclick: async () => { if (await editPromptDialog(null)) renderPromptsPage(); } }, ico("plus"), "Nueva plantilla"))));
}
