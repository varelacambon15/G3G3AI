// G3 · Arranque y paleta de comandos (Ctrl+K).
// Parte 8/8 de la interfaz: se cargan en orden y comparten el ámbito global.
// --- Arranque --------------------------------------------------------------------------
async function init() {
  try {
    if (location.search.includes("token=")) history.replaceState(null, "", "/");
    if (await checkLock()) return;
    try { await refreshStatus(); await api("/api/conversations"); } catch { return; }
    await loadProviders();
    await loadConversations();
    loadProjects().then(renderProjectChip);
    const v = store.get("view", "chat");
    setView(v, true);
    S.code = v === "code";
    const deep = new URLSearchParams(location.search).get("c") || (location.hash.match(/c=([^&]+)/) || [])[1];
    const last = deep || store.get(convKey(), null);
    const lc = last && convCache.find((x) => x.id === last);
    if (deep && lc && convSpace(lc) !== space()) {     // aviso del móvil de una conversación del otro apartado
      const target = convSpace(lc) === "code" ? "code" : "chat";
      setView(target, true); S.code = target === "code";
    }
    if (lc && convSpace(lc) === space()) await openConversation(last).catch(newChat); else newChat();
    if (deep) {
      const param = location.search.includes("c=") ? "search" : "hash";
      history.replaceState(null, "", location.pathname + (param === "search" ? "" : location.search));
    }
    api("/api/onboarding").then((o) => { if (o.needed) openWizard(); }).catch(() => {});
    renderActiveTools(); setSending(false);
    setInterval(refreshStatus, 8000);
  } finally {
    document.body.classList.remove("booting");   // ya hay estado inicial: fuera la pantalla de carga
  }
}
if ("serviceWorker" in navigator && location.protocol === "https:") navigator.serviceWorker.register("/sw.js").catch(() => {});
init();

// Enlace profundo con la app ya abierta: llegar a «/#c=id» desde la misma página es una navegación
// de mismo documento (no recarga, init no vuelve a correr y no hay otro lector del hash). El móvil
// comparte así una conversación para abrirla en el PC con la interfaz ya delante.
addEventListener("hashchange", () => {
  const c = (location.hash.match(/c=([^&]+)/) || [])[1];
  if (!c || c === S.convId) return;
  const lc = convCache.find((x) => x.id === c);
  if (!lc) return;                                 // no está en la lista cargada: no hay nada que abrir
  if (convSpace(lc) !== space()) setView(convSpace(lc) === "code" ? "code" : "chat", true);
  openConversation(c).catch(() => {});
  history.replaceState(null, "", location.pathname + location.search);   // como init: el enlace se consume
});

// --- Paleta de comandos (Ctrl+K): conversaciones, acciones, secciones y ajustes en un solo buscador ---
function openPalette() {
  if ($("#palette")) { $("#palette").remove(); return; }
  const actions = [
    ["new", "Nueva conversación", () => { setView("chat"); newChat(); }],
    ["chat", "Ir a Chats", () => setView("chat")],
    ["project", "Ir a Proyectos", () => setView("projects")],
    ["code", "Ir a Code", () => setView("code")],
    ["cube", "Ir a Modelos", () => setView("models")],
    ["users", "Ir a Equipo", () => setView("team")],
    ["clock", "Ir a Tareas", () => setView("tasks")],
    ["folder", "Ir a Archivos", () => setView("files")],
    ["gear", "Abrir Ajustes", () => setView("settings")],
    ["globe", "Cambiar de modelo", () => { setView(S.code ? "code" : "chat"); openModelPicker(); }],
    ["mic", "Dictar por voz", () => { setView(S.code ? "code" : "chat"); toggleDictation(); }],
    ["download", "Exportar esta conversación", () => S.convId ? exportDialog(S.convId) : toast("No hay ninguna conversación abierta")],
    ["lock", "Abrir un chat temporal", () => startTempChat()],
    ["doc", "Mis instrucciones (plantillas)", () => openPromptsDialog()],
    ["share", "Comparar dos modelos", () => openCompareDialog()],
    ["check", "Comprobar todo (diagnóstico)", () => { setView("settings"); openDiagnostics(); }],
    ["bolt", "Atajos de teclado", () => openShortcutsDialog()],
  ];
  const input = h("input", { type: "search", placeholder: "Buscar conversaciones, acciones o ajustes…", autocomplete: "off" });
  const list = h("div", { class: "mp-list", role: "listbox" });
  const box = h("div", { class: "model-picker palette-box" }, input, list,
    h("div", { class: "mp-foot muted small" }, "↑↓ para moverte · Enter para abrir · Esc para cerrar"));
  const wrap = h("div", { id: "palette", class: "palette", onpointerup: (e) => { if (e.target === wrap) wrap.remove(); } }, box);
  let rows = [], hi = 0, ticket = 0;
  const row = (icon, title, sub, run) => {
    const el = h("div", { class: "mp-row", role: "option", onclick: () => { wrap.remove(); run(); } },
      h("span", { class: "mp-ico" }, ico(icon)), h("span", { class: "mp-name" }, h("b", {}, title), sub ? h("small", {}, sub) : null));
    rows.push({ el, run }); return el;
  };
  const mark = () => rows.forEach((r, i) => { r.el.classList.toggle("hi", i === hi); if (i === hi) r.el.scrollIntoView({ block: "nearest" }); });
  const sec = (t) => list.append(h("div", { class: "mp-sec" }, t));
  const draw = async () => {
    const q = input.value.trim(), nq = norm(q), t = ++ticket;
    list.innerHTML = ""; rows = []; hi = 0;
    const acts = actions.filter(([, title]) => !nq || norm(title).includes(nq));
    const convs = convCache.filter((c) => !nq || norm(c.title).includes(nq)).slice(0, q ? 8 : 6);
    if (acts.length) { sec("Acciones"); acts.forEach(([i, title, run]) => list.append(row(i, title, "", run))); }
    if (convs.length) { sec(q ? "Conversaciones" : "Recientes"); convs.forEach((c) => list.append(row("chat", c.title, dateGroup(c.updated), () => { setView("chat"); openConversation(c.id); }))); }
    if (nq.length >= 2) {
      const opts = FIELDS.filter(([k, label, , help]) => norm(label + " " + (help || "") + " " + k).includes(nq)).slice(0, 5);
      if (opts.length) { sec("Ajustes"); opts.forEach(([k, label]) => list.append(row("gear", label, "Ajustes", () => { setView("settings"); const s = $("#settings-search"); s.value = label; s.dispatchEvent(new Event("input")); }))); }
    }
    mark();
    if (q.length >= 3) {                       // también dentro de los mensajes
      try {
        const res = (await api("/api/search?" + qs({ q }))).filter((r) => r.snippet).slice(0, 6);
        if (t !== ticket || !res.length) return;
        sec("En los mensajes");
        res.forEach((r) => list.append(row("search", r.title, r.snippet, () => { setView("chat"); openConversation(r.id, r.message_id, q); })));
        mark();
      } catch { /* */ }
    }
  };
  input.addEventListener("input", draw);
  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); hi = Math.min(rows.length - 1, hi + 1); mark(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); hi = Math.max(0, hi - 1); mark(); }
    else if (e.key === "Enter") { e.preventDefault(); const r = rows[hi]; if (r) { wrap.remove(); r.run(); } }
    else if (e.key === "Escape") { e.preventDefault(); wrap.remove(); }
  });
  document.body.append(wrap); draw(); input.focus();
}
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === "k") { e.preventDefault(); openPalette(); }
});

// --- Atajos de teclado y chuleta (Ctrl+/) -----------------------------------------------------------
const isMac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
const modKey = () => (isMac ? "⌘" : "Ctrl");
// [grupo, [[tecla, descripción], …]]. «Mod» se pinta como Ctrl (o ⌘ en Mac).
const SHORTCUT_GROUPS = [
  ["General", [
    ["Mod+K", "Buscar todo: conversaciones, acciones y ajustes"],
    ["Mod+N · Mod+Mayús+O", "Nueva conversación"],
    ["Mod+Mayús+S", "Mostrar u ocultar la barra lateral"],
    ["Mod+,", "Abrir Ajustes"],
    ["Mod+/", "Esta chuleta"],
  ]],
  ["Conversación", [
    ["Esc", "Detener la respuesta en curso (o cerrar lo que esté abierto)"],
    ["Mod+Mayús+C", "Copiar la última respuesta"],
    ["Mod+Mayús+;", "Copiar el último bloque de código"],
    ["↑", "En el cuadro vacío: editar tu último mensaje"],
    ["Mod+Mayús+Espacio", "Dictar por voz"],
    ["Mod+Mayús+M", "Cambiar de modelo"],
    ["Mod+Mayús+I", "Chat temporal (no se guarda)"],
    ["Mayús+Tab", "Cambiar el modo de permisos (Normal · Aceptar ediciones · Plan)"],
  ]],
];
const prettyKey = (k) => k.replace(/Mod\+/g, modKey() + " + ").replace("Espacio", "Space");
function openShortcutsDialog() {
  $("#shortcuts-dlg")?.remove();
  const groups = SHORTCUT_GROUPS.map(([t, items]) => h("div", { class: "sc-group" },
    h("h3", {}, t),
    items.map(([k, d]) => h("div", { class: "sc-row" }, h("span", { class: "sc-desc" }, d), h("kbd", {}, prettyKey(k))))));
  const dlg = h("dialog", { id: "shortcuts-dlg", class: "ui-dialog shortcuts", role: "dialog", "aria-modal": "true", "aria-label": "Atajos de teclado" },
    h("div", { class: "sc-body" },
      h("h3", {}, "Atajos de teclado"), groups,
      isMac ? h("p", { class: "muted small" }, "En Mac, ⌘ hace lo mismo que Ctrl.") : null,
      h("div", { class: "ui-actions" }, h("button", { class: "primary", type: "button", onclick: () => dlg.close() }, "Entendido"))));
  document.body.append(dlg);
  dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });
  dlg.addEventListener("close", () => dlg.remove());
  dlg.showModal();
}
function toggleSidebar() {
  if (isMobile()) document.body.classList.toggle("side-open");
  else if (document.body.classList.contains("side-collapsed")) { document.body.classList.remove("side-collapsed"); store.set("collapsed", false); }
  else { document.body.classList.add("side-collapsed"); store.set("collapsed", true); }
}
const lastAssistant = () => [...(S.conv?.messages || [])].reverse().find((m) => m.role === "assistant" && m.content);
const lastCodeBlock = () => {
  const codes = $$("#messages .msg.assistant pre code");
  if (codes.length) return codes[codes.length - 1].textContent;
  const md = [...$$("#messages .msg.assistant .bubble")].pop();   // sin <pre>: buscar ``` en el texto
  const m = [...(md?.textContent || "").matchAll(/```[^\n]*\n([\s\S]*?)```/g)].pop();
  return m ? m[1] : null;
};
document.addEventListener("keydown", (e) => {
  const mod = e.ctrlKey || e.metaKey;
  if (!mod) return;
  if (e.key.toLowerCase() === "n" && !e.shiftKey) { e.preventDefault(); setView(S.code ? "code" : "chat"); newChat(); }
  else if (e.shiftKey && e.key.toLowerCase() === "s") { e.preventDefault(); toggleSidebar(); }
  else if (e.key === "/" && !e.shiftKey) { e.preventDefault(); openShortcutsDialog(); }
  else if (e.key === "," && !e.shiftKey) { e.preventDefault(); setView("settings"); }
  else if (e.shiftKey && e.key.toLowerCase() === "c") {
    e.preventDefault();
    const m = lastAssistant();
    m ? copyText(m.content, "Última respuesta copiada") : toast("No hay ninguna respuesta que copiar");
  } else if (e.shiftKey && e.code === "Semicolon") {
    e.preventDefault();
    const code = lastCodeBlock();
    code ? copyText(code, "Último bloque de código copiado") : toast("No hay ningún bloque de código que copiar");
  }
});
$("#top-shortcuts")?.addEventListener("click", openShortcutsDialog);
