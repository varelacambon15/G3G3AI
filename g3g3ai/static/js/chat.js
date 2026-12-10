// G3 · Code, conversaciones, mensajes, vista previa, envío, dictado y lectura en voz alta.
// Parte 4/8 de la interfaz: se cargan en orden y comparten el ámbito global.
// --- Code: proyecto, cambios, terminal y plan -------------------------------------------------
const codeState = { tab: "changes", open: new Set(), diffs: {} };
function enterCode() {
  const t = $("#tools-toggle"); if (!t.checked) { t.checked = true; renderActiveTools(); }
  if (S.workdir === undefined && !S.conv?.workdir) { const d = store.get("code_dir", ""); if (d) S.workdir = d; }
  renderCodePanel();
}
// En móvil (<900 px) el panel de Code se muestra como hoja inferior moviendo el MISMO nodo (sin duplicar lógica).
function syncCodeSheetButton() {
  const btn = $("#code-sheet-btn");
  if (btn) btn.classList.toggle("hidden", !(S.code && matchMedia("(max-width: 900px)").matches));
}
function openCodeSheet() {
  const sheet = $("#code-sheet"), panel = $("#code-panel");
  if (!sheet || !panel) return;
  $("#code-sheet-host").append(panel);              // mover el nodo: sus ids y renderCodePanel siguen igual
  sheet.classList.remove("hidden"); document.body.classList.add("code-sheet-open");
  renderCodePanel();
}
function closeCodeSheet() {
  const sheet = $("#code-sheet"), panel = $("#code-panel");
  if (!sheet || !panel) return;
  $("#view-chat").append(panel);
  sheet.classList.add("hidden"); document.body.classList.remove("code-sheet-open");
}
$("#code-sheet-btn")?.addEventListener("click", openCodeSheet);
$("#code-sheet-close")?.addEventListener("click", closeCodeSheet);
{
  const grab = $(".cs-grab");
  let dragY = 0;
  grab?.addEventListener("pointerdown", (e) => { dragY = e.clientY; grab.setPointerCapture?.(e.pointerId); });
  grab?.addEventListener("pointermove", (e) => {
    if (!dragY) return;
    const d = Math.max(0, e.clientY - dragY);
    $("#code-sheet").style.transform = d ? `translateY(${d}px)` : "";
  });
  grab?.addEventListener("pointerup", (e) => {
    if (dragY && e.clientY - dragY > 90) closeCodeSheet();
    dragY = 0; $("#code-sheet").style.transform = "";
  });
}
window.addEventListener("resize", syncCodeSheetButton);
syncCodeSheetButton();
$$("[data-ctab]").forEach((b) => b.addEventListener("click", () => {
  codeState.tab = b.dataset.ctab;
  $$("[data-ctab]").forEach((x) => x.classList.toggle("active", x === b));
  ["changes", "term", "plan", "team"].forEach((n) => $("#ctab-" + n).classList.toggle("hidden", n !== codeState.tab));
  if (codeState.tab === "team") renderTeamPanel();
}));
$("#code-dir-set").addEventListener("click", async () => {
  const dir = $("#code-dir").value.trim();
  S.workdir = dir; store.set("code_dir", dir);
  if (S.convId) await api(`/api/conversations/${S.convId}`, { method: "PATCH", body: { workdir: dir || null } }).catch((e) => toast(e.message));
  toast(dir ? "Proyecto: " + dir : "Sin carpeta de proyecto");
});
function diffPre(text) {
  const pre = h("pre", {});
  for (const line of text.split("\n")) {
    pre.append(h("span", { class: line.startsWith("+") && !line.startsWith("+++") ? "add" : line.startsWith("-") && !line.startsWith("---") ? "del" : "" }, line + "\n"));
  }
  return pre;
}
function renderCodeChanges() {
  const box = $("#ctab-changes"); box.innerHTML = "";
  const files = S.convId && S.code ? (S.changes || []) : [];
  $("#ct-changes").textContent = files.length;
  if (!files.length) { box.append(h("p", { class: "muted" }, "Aún no hay cambios. Los archivos que la IA cree o edite aparecerán aquí con su diff y podrás deshacerlos uno a uno.")); return; }
  box.append(h("div", { class: "row" }, h("button", { class: "ghost small", onclick: () => $("#undo-btn").click() }, ico("rewind"), " Deshacer todo")));
  for (const f of files) {
    const open = codeState.open.has(f.path);
    const card = h("div", { class: "cfile" }, h("div", { class: "cfile-head", onclick: async () => {
      if (open) codeState.open.delete(f.path); else {
        codeState.open.add(f.path);
        try { codeState.diffs[f.path] = (await api(`/api/conversations/${S.convId}/changes/diff?` + qs({ path: f.path }))).diff; } catch (e) { toast(e.message); }
      }
      renderCodeChanges();
    } }, h("span", { class: "cfile-ico" }, f.created ? ico("plus") : ico("pencil")), h("span", { class: "path", title: f.path }, f.path),
      h("button", { class: "ghost small", title: "Deshacer este archivo", onclick: async (e) => {
        e.stopPropagation();
        if (!(await uiConfirm(`${f.created ? "Se borrará" : "Se restaurará"}: ${f.path}`, { aceptar: "Continuar", peligro: true }))) return;
        try { await api(`/api/conversations/${S.convId}/undo_file`, { method: "POST", body: { path: f.path } }); } catch (er) { toast(er.message); }
        refreshChanges();
      } }, ico("rewind"))));
    if (open && codeState.diffs[f.path] !== undefined) card.append(diffPre(codeState.diffs[f.path]));
    box.append(card);
  }
}
function renderCodePanel(live) {
  if (!S.code) return;
  const dirIn = $("#code-dir");
  if (document.activeElement !== dirIn) dirIn.value = S.workdir ?? S.conv?.workdir ?? "";
  renderCodeChanges();
  const calls = [];
  const take = (tools) => {
    const found = [];
    for (const t of tools || []) {
      if (t.type === "tool_call" && t.name === "run_command") {
        let a = {}; try { a = typeof t.args === "string" ? JSON.parse(t.args) : t.args; } catch { /* */ }
        found.push({ cmd: (a && a.command) || "", out: null });
      } else if (t.type === "tool_result" && t.name === "run_command") {
        const last = found.find((x) => x.out === null); if (last) last.out = t.result;
      }
    }
    calls.push(...found);
  };
  for (const m of S.conv?.messages || []) if (m.role === "assistant") take(m.meta?.tools);
  if (live?.tools) take(live.tools);
  const term = $("#ctab-term"); term.innerHTML = "";
  if (!calls.length) term.append(h("p", { class: "muted" }, "Los comandos que ejecute la IA aparecerán aquí."));
  for (const c of calls.slice(-30)) term.append(h("div", { class: "term-line" }, h("span", { class: "cmd" }, "$ " + c.cmd), "\n", c.out === null ? (live?.liveOut ? live.liveOut.slice(-3000) + "\n" + ico("hourglass").outerHTML + " ejecutando…" : ico("hourglass").outerHTML + " ejecutando…") : c.out));
  const plan = $("#ctab-plan"); plan.innerHTML = "";
  const withTodos = (S.conv?.messages || []).filter((m) => m.role === "assistant" && m.meta?.todos);
  const todos = live?.todos?.length ? live.todos : (withTodos.length ? withTodos[withTodos.length - 1].meta.todos : []);
  plan.append(todos.length ? todoCard(todos) : h("p", { class: "muted" }, "Cuando la tarea sea larga, la IA mostrará aquí su plan y lo irá marcando."));
  renderTeamPanel(live);
}
function fmtTok(n) { n = n || 0; return n >= 1e6 ? (n / 1e6).toFixed(2) + "M" : n >= 1000 ? (n / 1000).toFixed(1) + "k" : String(n); }
// Pestaña «Equipo» del panel de Code: quién está trabajando ahora mismo y cuánto se consume
// (delegaciones en curso, consumo del mes por proveedor y límites de cada proveedor).
function renderTeamPanel(live) {
  const box = $("#ctab-team"); if (!box) return;
  const members = new Map();
  const take = (tools) => {
    for (const t of tools || []) {
      if (t.type === "member_progress") {
        const m = members.get(t.name) || { name: t.name, text: "", secs: 0, state: "running", usage: null };
        m.text = t.text || m.text; m.secs = t.secs || m.secs;
        if (t.done) m.state = t.state || "done";
        members.set(t.name, m);
      } else if (t.type === "member_usage") {
        const m = members.get(t.name) || { name: t.name, text: "", secs: 0, state: "done", usage: null };
        m.usage = t; m.secs = t.secs || m.secs; m.provider = t.provider; m.model = t.model;
        members.set(t.name, m);
      }
    }
  };
  for (const m of S.conv?.messages || []) if (m.role === "assistant") take(m.meta?.tools);
  if (live?.tools) take(live.tools);
  const list = [...members.values()];
  const running = list.filter((m) => m.state === "running");
  box.innerHTML = "";
  box.append(h("h4", { class: "team-h" }, `Equipo en curso (${running.length})`));
  if (!running.length) box.append(h("p", { class: "muted" }, S.streaming ? "El director está trabajando; ningún miembro está delegado ahora mismo." : "Ningún miembro está trabajando ahora mismo."));
  for (const m of running) {
    const u = m.usage;
    box.append(h("div", { class: "team-member running" },
      h("div", { class: "team-head" }, h("b", {}, m.name),
        h("span", { class: "muted" }, [m.provider && m.provider !== "local" ? m.provider : "", m.model || ""].filter(Boolean).join(" · ") || "miembro")),
      h("div", {}, m.text || "Trabajando…"),
      h("div", { class: "muted small" }, `${Math.round(m.secs || 0)} s` + (u ? ` · ↓ ${fmtTok(u.in)} ↑ ${fmtTok(u.out)} · ${money(u.cost || 0)}` : ""))));
  }
  if (list.length) {
    box.append(h("h4", { class: "team-h" }, "Delegaciones de esta conversación"));
    for (const m of list.slice(-8)) {
      if (m.state === "running") continue;
      const u = m.usage;
      box.append(h("div", { class: "team-member" + (m.state === "failed" ? " failed" : "") },
        h("div", { class: "team-head" }, h("b", {}, m.name), h("span", { class: "muted" }, m.state === "failed" ? "falló" : "terminado")),
        h("div", { class: "muted small" }, `${Math.round(m.secs || 0)} s` + (u ? ` · ↓ ${fmtTok(u.in)} ↑ ${fmtTok(u.out)} · ${money(u.cost || 0)}` : ""))));
    }
  }
  const lastA = [...(S.conv?.messages || [])].reverse().find((m) => m.role === "assistant" && m.meta?.usage);
  if (lastA?.meta?.usage) {
    const u = lastA.meta.usage;
    box.append(h("h4", { class: "team-h" }, "Última respuesta"),
      h("p", { class: "muted small" }, `↓ ${fmtTok(u.in)} ↑ ${fmtTok(u.out)} tokens · ${money(u.cost)}`));
  }
  box.append(h("h4", { class: "team-h" }, "Consumo este mes"));
  const st = codeState.teamUsage;
  if (!st?.data) box.append(h("p", { class: "muted" }, "Consultando consumo…"));
  else {
    const provs = st.data.providers || {};
    const names = Object.keys(provs).sort((a, b) => (provs[b].cost || 0) - (provs[a].cost || 0));
    if (!names.length) box.append(h("p", { class: "muted" }, "Sin consumo registrado este mes."));
    for (const pid of names) {
      const p = provs[pid];
      const nm = (S.providers || []).find((x) => x.id === pid)?.name || pid;
      box.append(h("div", { class: "team-row" }, h("span", {}, nm), h("span", { class: "muted" }, `${p.calls} resp. · ${money(p.cost)}` + (p.allowance ? ` (cupo ${money(p.allowance)})` : ""))));
    }
    if (st.data.total) box.append(h("p", { class: "muted small" }, `Total: ${money(st.data.total.cost)} · ↓ ${fmtTok(st.data.total.input)} ↑ ${fmtTok(st.data.total.output)} tokens`));
  }
  box.append(h("h4", { class: "team-h" }, "Límites por proveedor"));
  const lims = codeState.teamLimits || {};
  const limPids = [...new Set([...(st?.data ? Object.keys(st.data.providers || {}) : []), currentModel().provider])].filter((p) => p && p !== "local" && p !== "auto");
  if (!limPids.length) box.append(h("p", { class: "muted" }, "Sin límites que mostrar para el modelo actual."));
  for (const pid of limPids) {
    const d = lims[pid]?.data;
    const nm = (S.providers || []).find((x) => x.id === pid)?.name || pid;
    if (!d) { box.append(h("div", { class: "team-row" }, h("span", {}, nm), h("span", { class: "muted" }, "consultando…"))); continue; }
    if (!d.kind && !d.meters?.length && !d.credits) { box.append(h("div", { class: "team-row" }, h("span", {}, nm), h("span", { class: "muted" }, "sin datos de cupo"))); continue; }
    box.append(h("div", { class: "team-row" }, h("b", {}, nm)));
    for (const m of d.meters || []) {
      const lvl = m.status === "rate-limited" || m.percent >= 90 ? "full" : m.percent >= 70 ? "high" : "ok";
      box.append(h("div", { class: "meter" },
        h("div", { class: "meter-head" }, h("span", {}, m.name), h("b", {}, m.status === "rate-limited" ? "Agotado" : `${m.percent} %`)),
        h("div", { class: "meter-bar", "data-level": lvl }, h("span", { style: `width:${Math.min(100, m.percent)}%` })),
        h("small", { class: "muted" }, m.resets_at ? `Se reinicia ${until(m.resets_at)}` : "")));
    }
    if (d.credits) box.append(h("p", { class: "muted small" }, d.credits.remaining != null ? `Saldo que queda: ${money(d.credits.remaining)}` : `Gastado en la cuenta: ${money(d.credits.used)}`));
  }
  const now = Date.now();
  const needUsage = !st || now - st.at > 20000;
  const needLimits = limPids.some((p) => !lims[p] || now - lims[p].at > 60000);
  if ((needUsage || needLimits) && !codeState.teamFetching) {
    codeState.teamFetching = true;
    const jobs = [];
    if (needUsage) jobs.push(api("/api/usage").then((data) => { codeState.teamUsage = { at: Date.now(), data }; }).catch(() => {}));
    for (const pid of limPids) if (!lims[pid] || now - lims[pid].at > 60000)
      jobs.push(api(`/api/providers/${encodeURIComponent(pid)}/limits`).then((data) => { codeState.teamLimits = codeState.teamLimits || {}; codeState.teamLimits[pid] = { at: Date.now(), data }; }).catch(() => { codeState.teamLimits = codeState.teamLimits || {}; codeState.teamLimits[pid] = { at: Date.now(), data: { kind: null } }; }));
    Promise.all(jobs).finally(() => { codeState.teamFetching = false; if (codeState.tab === "team") renderTeamPanel(live); });
  }
}

// Comandos con «/» en el cuadro de texto
const SLASH = {
  "/plan": () => { const m = $("#mode-select"); m.value = m.value === "plan" ? "normal" : "plan"; m.dispatchEvent(new Event("change")); toast("Modo: " + m.value); },
  "/clear": () => { setView(S.code ? "code" : "chat"); newChat(); },
  "/undo": () => $("#undo-btn").click(),
  "/compact": () => { compactNow(); },
  "/init": () => "Explora este proyecto (estructura, tecnologías, cómo se ejecutan los tests y la build) y crea un archivo G3G3AI.md en la raíz con instrucciones breves y útiles para trabajar en él. No inventes nada que no hayas comprobado.",
  "/review": () => "Revisa los cambios que acabas de hacer en esta conversación: relee los archivos modificados, busca errores, casos límite y cosas que falten, y ejecuta los tests si existen. Corrige lo que encuentres.",
  "/test": () => "Ejecuta los tests del proyecto y, si fallan, diagnostica la causa y corrígela.",
  "/export": () => { S.convId ? exportDialog(S.convId) : toast("No hay ninguna conversación abierta"); },
  "/comparar": () => { openCompareDialog(); },
  "/plantillas": () => { openPromptsDialog(); },
  "/help": () => { toast("/plan · /clear · /undo · /compact · /export · /init · /review · /test · /comparar · /plantillas" + (S.pluginCommands.length ? " · " + S.pluginCommands.map((c) => "/" + c.name).join(" · ") : ""), 8000); },
};
S.pluginCommands = [];
function loadPluginCommands() { api("/api/plugins/commands").then((c) => { S.pluginCommands = c || []; }).catch(() => {}); }
loadPluginCommands();
function runSlash(text) {
  const cmd = text.split(/\s+/)[0].toLowerCase();
  const pc = !SLASH[cmd] && S.pluginCommands.find((c) => "/" + c.name.toLowerCase() === cmd || "/" + c.name.split(":").pop().toLowerCase() === cmd);
  if (pc) return pc.prompt.split("$ARGUMENTS").join(text.slice(cmd.length).trim());     // comando de un plugin
  if (!SLASH[cmd]) {   // ni comando fijo ni de plugin: ¿es una plantilla de «Mis instrucciones»?
    return typeof promptFromCommand === "function" ? promptFromCommand(text) : null;
  }
  const extra = text.slice(cmd.length).trim();
  const r = SLASH[cmd]();
  return typeof r === "string" ? (extra ? r + "\n\n" + extra : r) : "";
}

// --- Conversaciones -------------------------------------------------------------------
function dateGroup(ts) {
  const d = new Date(ts * 1000), now = new Date();
  const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const diff = Math.round((day(now) - day(d)) / 86400000);
  if (diff <= 0) return "Hoy";
  if (diff === 1) return "Ayer";
  if (diff < 7) return "Últimos 7 días";
  if (diff < 30) return "Últimos 30 días";
  return d.toLocaleDateString(undefined, { month: "long", year: "numeric" });
}
let convCache = [];
// Búsqueda: títulos al instante y, al dejar de escribir, también dentro de los mensajes (en el servidor)
const CS = { ticket: 0, res: null, timer: null };
$("#conv-search").addEventListener("input", () => {
  const q = $("#conv-search").value.trim();
  renderConvList(); clearTimeout(CS.timer);
  if (q.length < 2) { CS.res = null; return; }
  const t = ++CS.ticket;
  CS.timer = setTimeout(async () => {
    try { const items = await api("/api/search?" + qs({ q })); if (t === CS.ticket) { CS.res = { q, items }; renderConvList(); } } catch { /* */ }
  }, 220);
});
$("#conv-search").addEventListener("keydown", (e) => {
  if (e.key === "Escape") { e.target.value = ""; CS.res = null; renderConvList(); }
  else if (e.key === "Enter") $("#conv-list .conv-item")?.click();
});
// Resalta las palabras buscadas (sin tener en cuenta tildes ni mayúsculas)
function highlight(text, q) {
  const words = norm(q).split(/\s+/).filter(Boolean), frag = document.createDocumentFragment();
  if (!words.length || norm(text).length !== text.length) { frag.append(text); return frag; }
  const n = norm(text), marks = new Array(text.length).fill(false);
  for (const w of words) for (let i = n.indexOf(w); i >= 0; i = n.indexOf(w, i + 1)) marks.fill(true, i, i + w.length);
  let i = 0;
  while (i < text.length) {
    let j = i; while (j < text.length && marks[j] === marks[i]) j++;
    frag.append(marks[i] ? h("mark", {}, text.slice(i, j)) : text.slice(i, j)); i = j;
  }
  return frag;
}
function markIn(root, q) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);
  const words = norm(q).split(/\s+/).filter(Boolean);
  for (const t of nodes) if (words.some((w) => norm(t.nodeValue).includes(w))) t.replaceWith(highlight(t.nodeValue, q));
}
function renderSearchResults(ul, q, items) {
  if (!items.length) {
    ul.append(h("div", { class: "empty-box" }, ico("search", "empty-ico"),
      h("p", {}, `No hay resultados para «${q}» en los mensajes.`),
      h("button", { class: "ghost small", onclick: () => { $("#conv-search").value = ""; CS.res = null; renderConvList(); } }, "Limpiar la búsqueda")));
    return;
  }
  ul.append(h("div", { class: "conv-group" }, `${items.length} ${items.length > 1 ? "conversaciones" : "conversación"}`));
  for (const c of items) {
    ul.append(h("div", { class: "conv-item search-hit" + (c.id === S.convId ? " active" : ""), onclick: () => { setView("chat"); openConversation(c.id, c.message_id, q); } },
      h("span", { class: "t", title: c.title }, highlight(c.title, q)),
      c.snippet ? h("span", { class: "snip" }, highlight(c.snippet, q)) : null,
      c.hits > 1 ? h("span", { class: "hits" }, `${c.hits} mensajes`) : null));
  }
}
async function loadConversations() {
  if (!convCache.length) $("#conv-list").replaceChildren(skeleton(5));   // primera carga: esqueleto
  convCache = await api("/api/conversations");
  renderConvList();
  if (typeof fillTagFilter === "function") fillTagFilter();
}
// Exportar una conversación a Markdown, Word o PDF
async function exportConversation(id, fmt, tools = false) {
  const r = await fetch(`/api/conversations/${id}/export?` + qs({ fmt, tools }));
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  const cd = r.headers.get("Content-Disposition") || "", m = cd.match(/filename\*=UTF-8''([^;]+)/);
  const a = h("a", { href: URL.createObjectURL(await r.blob()), download: m ? decodeURIComponent(m[1]) : `conversacion.${fmt}` });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 30000);
}
function exportDialog(id) {
  const tools = h("input", { type: "checkbox" });
  const fmts = [["md", "Markdown", "Texto con formato; se abre en cualquier editor, Obsidian, GitHub…"],
                ["docx", "Word", "Para editar, compartir o imprimir"],
                ["pdf", "PDF", "Para enviar o archivar tal cual"]];
  const dlg = h("dialog", { class: "export-dialog" },
    h("h3", {}, "Exportar conversación"),
    h("div", { class: "export-opts" }, ...fmts.map(([f, name, sub]) =>
      h("button", { class: "export-opt", "data-fmt": f, onclick: async (e) => {
        const b = e.currentTarget; b.disabled = true;
        try { await exportConversation(id, f, tools.checked); dlg.close(); toast(`Exportada como ${name}`); }
        catch (err) { toast(err.message, 6000); } finally { b.disabled = false; }
      } }, h("b", {}, name), h("small", {}, sub)))),
    h("label", { class: "check" }, tools, " Incluir qué herramientas usó la IA"),
    h("div", { class: "row end" }, h("button", { class: "ghost", onclick: () => dlg.close() }, "Cancelar")));
  dlg.addEventListener("close", () => dlg.remove());
  document.body.append(dlg); dlg.showModal();
}
$("#top-export").addEventListener("click", () => S.convId && exportDialog(S.convId));

// --- Puente «Continuar en Code» ---------------------------------------------------------------
// En el menú «⋯» de un chat normal: crea una conversación de Code en la carpeta que elijas (con el
// selector existente), con un resumen breve de lo hablado como primer mensaje de contexto, y la abre.
function codeSummaryText(conv) {
  const lines = [];
  for (const m of (conv.messages || []).slice(-8)) {
    if (m.role !== "user" && m.role !== "assistant") continue;
    const t = String(m.content || "").replace(/\s+/g, " ").trim();
    if (!t) continue;
    lines.push(`${m.role === "user" ? "Tú" : "IA"}: ${t.slice(0, 220)}${t.length > 220 ? "…" : ""}`);
  }
  return `Contexto de la conversación «${conv.title}» que continúas aquí:\n\n${lines.join("\n")}`;
}
async function continueInCode(c) {
  if (!c || c.kind === "code") return;
  if (streamFor(c.id)) { toast("Espera a que termine la respuesta de esa conversación antes de continuar en Code", 5000); return; }
  let conv = c;
  try { conv = await api(`/api/conversations/${c.id}`); } catch (e) { toast(e.message, 6000); return; }
  pickFolder("Carpeta del proyecto para Code", async (folder) => {
    try {
      const created = await api("/api/conversations", { method: "POST", body: {
        title: ("Code · " + (baseName(folder) || conv.title)).slice(0, 80),
        kind: "code", workdir: folder, message: codeSummaryText(conv) } });
      store.set("code_dir", folder);
      setView("code", true);
      await openConversation(created.id);
      toast(`Sesión de Code creada con el resumen de «${conv.title}»`, 5000);
    } catch (e) { toast(e.message, 6000); }
  }, S.workdir || conv.workdir || store.get("code_dir", ""));
}
$("#continue-code-btn")?.addEventListener("click", () => {
  const c = S.conv || convCache.find((x) => x.id === S.convId);
  if (!c) { toast("Abre una conversación para continuarla en Code"); return; }
  continueInCode(c);
});

// Fijar (arriba del todo) y favoritas (estrella; filtro con el botón ☆ junto al buscador)
let favOnly = store.get("conv_fav_only", false);
async function markConv(c, fields) {
  Object.assign(c, { ...fields, pinned: "pinned" in fields ? (fields.pinned ? Date.now() / 1000 : null) : c.pinned });
  renderConvList();
  try { await api(`/api/conversations/${c.id}`, { method: "PATCH", body: fields }); }
  catch (e) { toast(e.message, 5000); loadConversations(); }
}
function syncFavButton() {
  const b = $("#conv-favs"); b.classList.toggle("on", favOnly); b.setAttribute("aria-pressed", String(favOnly));
  b.title = favOnly ? "Mostrar todas las conversaciones" : "Ver sólo las favoritas";
}
$("#conv-favs").addEventListener("click", () => { favOnly = !favOnly; store.set("conv_fav_only", favOnly); syncFavButton(); renderConvList(); });
syncFavButton();
function renderConvList() {
  $("#top-export").classList.toggle("hidden", !S.convId);
  const ccBtn = $("#continue-code-btn");
  if (ccBtn) ccBtn.classList.toggle("hidden", !S.convId || S.conv?.kind === "code");
  const ul = $("#conv-list"), q = $("#conv-search").value.trim().toLowerCase();
  const frag = document.createDocumentFragment();
  let group = null;
  if (q && CS.res && CS.res.q.toLowerCase() === q) { ul.innerHTML = ""; renderSearchResults(ul, CS.res.q, CS.res.items.filter((c) => convSpace(c) === space())); return; }
  const list = convCache.filter((c) => convSpace(c) === space() && (!q || norm(c.title).includes(norm(q)))
    && (!favOnly || c.favorite) && !PENDING_DELETE.has(c.id)
    && (typeof convVisible !== "function" || convVisible(c)));
  if (typeof fillTagFilter === "function") fillTagFilter();
  const pinned = list.filter((c) => c.pinned).sort((a, b) => b.pinned - a.pinned);
  if (!list.length) {
    const clearSearch = () => { $("#conv-search").value = ""; CS.res = null; renderConvList(); };
    const box = q
      ? h("div", { class: "empty-box" }, ico("search", "empty-ico"),
          h("p", {}, `No hay conversaciones que coincidan con «${q}».`),
          h("button", { class: "ghost small", onclick: clearSearch }, "Limpiar la búsqueda"))
      : ARCHIVED_VIEW
      ? h("div", { class: "empty-box" }, ico("folder", "empty-ico"),
          h("p", {}, "No hay conversaciones archivadas."),
          h("button", { class: "ghost small", onclick: toggleArchivedView }, "Volver a las conversaciones"))
      : favOnly
      ? h("div", { class: "empty-box" }, ico("star", "empty-ico"),
          h("p", {}, "Aún no hay favoritas: pulsa la estrella de una conversación."),
          h("button", { class: "ghost small", onclick: () => { favOnly = false; store.set("conv_fav_only", false); syncFavButton(); renderConvList(); } }, "Mostrar todas"))
      : S.code
      ? h("div", { class: "empty-box" }, ico("code", "empty-ico"),
          h("p", {}, "Aún no hay sesiones de Code: elige una carpeta y pide lo que quieras."),
          h("button", { class: "ghost small", onclick: () => { setView("code", true); newChat(); } }, "Nueva sesión de Code"))
      : h("div", { class: "empty-box" }, ico("chat", "empty-ico"),
          h("p", {}, "Aún no hay conversaciones."),
          h("button", { class: "ghost small", onclick: () => { setView("chat", true); newChat(); } }, "Nueva conversación"));
    frag.append(box);
  }
  if (pinned.length) frag.append(h("div", { class: "conv-group" }, "Fijadas"), ...pinned.map(convItem));
  for (const c of list) {
    if (c.pinned) continue;
    const g = dateGroup(c.updated);
    if (g !== group) { group = g; frag.append(h("div", { class: "conv-group" }, g)); }
    frag.append(convItem(c));
  }
  ul.replaceChildren(frag);
}
function convItem(c) {
  return h("div", { class: "conv-item" + (c.id === S.convId ? " active" : "") + (c.pinned ? " pinned" : "") + (c.archived ? " archived" : ""), "data-id": c.id, onclick: () => { setView("chat"); openConversation(c.id); } },
      c.favorite ? h("span", { class: "conv-star", title: "Favorita" }, ico("star")) : null,
      h("span", { class: "t", title: c.title + (c.workdir ? `\n${c.workdir}` : "") },
        c.title.startsWith("🕒") ? h("span", { class: "conv-clock", title: "Conversación de una tarea programada" }, ico("clock")) : null,
        c.title.replace(/^🕒\s*/, ""),
        c.kind === "code" && c.workdir ? h("small", { class: "conv-dir" }, baseName(c.workdir)) : null),
      (c.tags || []).length ? h("span", { class: "conv-tags" }, c.tags.slice(0, 2).map((t) => h("span", { class: "conv-tag" }, t))) : null,
      h("span", { class: "acts" },
        h("button", { title: c.pinned ? "Desfijar" : "Fijar arriba", "aria-label": c.pinned ? "Desfijar" : "Fijar arriba", class: c.pinned ? "on" : "",
          onclick: (e) => { e.stopPropagation(); markConv(c, { pinned: !c.pinned }); } }, ico("pin")),
        h("button", { title: c.favorite ? "Quitar de favoritas" : "Marcar como favorita", "aria-label": c.favorite ? "Quitar de favoritas" : "Marcar como favorita", class: c.favorite ? "on" : "",
          onclick: (e) => { e.stopPropagation(); markConv(c, { favorite: !c.favorite }); } }, ico("star")),
        h("button", { title: "Más acciones", "aria-label": "Más acciones", class: "conv-more", onclick: (e) => { e.stopPropagation(); convMenu(c, e.currentTarget); } }, "⋯")));
}
// Borrado con «Deshacer»: se oculta al momento y se borra de verdad a los 5 s (o al cerrar la pestaña).
const PENDING_DELETE = new Map();   // cid -> {timer}
function clearQueue(cid) {
  if (!cid) return;
  store.remove(queueKey(cid));
  S.queue = S.queue.filter((q) => qConv(q) !== cid);
  saveQueue(); renderQueue();
}
function deleteConversationNow(cid) {
  const p = PENDING_DELETE.get(cid); if (!p) return;
  clearTimeout(p.timer); PENDING_DELETE.delete(cid);
  clearQueue(cid);
  api(`/api/conversations/${encodeURIComponent(cid)}`, { method: "DELETE" })
    .catch((e) => { toast(e.message, 5000); loadConversations(); });
}
function undoDeleteConversation(cid) {
  const p = PENDING_DELETE.get(cid); if (!p) return;
  clearTimeout(p.timer); PENDING_DELETE.delete(cid);
  loadConversations();
  toast("Conversación restaurada", 2500);
}
function toastUndo(msg, cid, ms = 5000) {
  const el = h("div", { class: "toast-undo" }, h("span", { class: "grow" }, msg),
    h("button", { class: "ghost small", onclick: () => { el.remove(); undoDeleteConversation(cid); } }, "Deshacer"));
  $("#toast").append(el);
  setTimeout(() => el.remove(), ms);
}
function deleteConversation(c) {
  const busy = streamFor(c.id) || (S.convId === c.id && S.streaming);
  PENDING_DELETE.set(c.id, { timer: setTimeout(() => deleteConversationNow(c.id), 5000) });
  convCache = convCache.filter((x) => x.id !== c.id);
  if (S.convId === c.id) { newChat(); S.conv = null; }
  renderConvList();
  toastUndo(busy ? "Conversación borrada (se detuvo su respuesta)" : "Conversación borrada", c.id);
}
// Menú ⋯ de una conversación: renombrar, mover, exportar, borrar
function convMenu(c, anchor) {
  document.querySelector(".conv-menu")?.remove();
  const item = (icon, label, fn, cls = "") => h("button", { class: cls, onclick: (e) => { e.stopPropagation(); menu.remove(); fn(); } }, icon, label);
  const menu = h("div", { class: "conv-menu", role: "menu" },
    item(ico("pencil"), "Renombrar", async () => {
      const t = await uiPrompt("Renombrar conversación", { valor: c.title });
      if (t?.trim()) { await api(`/api/conversations/${c.id}`, { method: "PATCH", body: { title: t.trim() } }); loadConversations(); if (S.convId === c.id) $("#top-title").textContent = t.trim(); }
    }),
    item(ico("pin"), c.pinned ? "Desfijar" : "Fijar arriba", () => markConv(c, { pinned: !c.pinned })),
    item(ico("star"), c.favorite ? "Quitar de favoritas" : "Marcar como favorita", () => markConv(c, { favorite: !c.favorite })),
    item(ico("project"), "Mover a un proyecto", () => moveToProject(c)),
    item(ico("download"), "Exportar", () => exportDialog(c.id)),
    c.kind !== "code" ? item(ico("code"), "Continuar en Code", () => continueInCode(c)) : null,
    item(ico("folder"), c.archived ? "Desarchivar" : "Archivar", () => archiveConv(c, !c.archived)),
    item(ico("trash"), "Borrar", async () => {
      const busy = streamFor(c.id) || (S.convId === c.id && S.streaming);
      const msg = busy
        ? "Hay una respuesta en curso en esta conversación: se detendrá y se perderá lo generado. ¿Borrar la conversación?"
        : "¿Borrar esta conversación?";
      if (!(await uiConfirm(msg, { aceptar: "Borrar", peligro: true }))) return;
      deleteConversation(c);
    }, "danger"));
  document.body.append(menu);
  const r = anchor.getBoundingClientRect();
  menu.style.top = Math.min(r.bottom + 4, innerHeight - menu.offsetHeight - 8) + "px";
  menu.style.left = Math.max(8, Math.min(r.left, innerWidth - menu.offsetWidth - 8)) + "px";
  setTimeout(() => document.addEventListener("click", function close(ev) {
    if (!menu.contains(ev.target)) { menu.remove(); document.removeEventListener("click", close); }
  }), 0);
}
async function openConversation(id, focusMsg, q) {
  const seq = S.openSeq = (S.openSeq || 0) + 1;
  if (S.conv?.kind === "temp" && S.convId !== id) discardTemp(S.convId);   // lo temporal no sobrevive a salir de él
  else if (S.temp && S.convId && S.convId !== id) discardTemp(S.convId);
  S.temp = false;
  if (!(streamFor(id) && liveFor(id))) $("#messages").replaceChildren(skeleton(4, { tall: true }));   // esqueleto al abrir
  saveDraft();                                          // lo escrito pasa al borrador de su conversación
  const win = /^\d+$/.test(String(focusMsg || "")) ? `?limit=40&before=${Number(focusMsg) + 21}` : "?limit=40";
  const conv = await api(`/api/conversations/${id}${win}`);   // ventana: los últimos ~40 (o en torno al mensaje buscado)
  if (seq !== S.openSeq) return;                         // se pidió abrir otra entretanto: gana la última
  S.conv = conv;
  if ((S.view === "chat" || S.view === "code") && convSpace(conv) !== S.view) setView(convSpace(conv), true);  // es del otro apartado
  S.convId = id; S.system = undefined; store.set(convKey(convSpace(conv)), id);
  S.live = liveFor(id) || null; S.streaming = streamFor(id) || null;   // el stream de esta conversación, si sigue en curso
  loadDraft(id);                                        // y entra el borrador de la conversación abierta
  if (S.conv.provider) {
    const v = `${S.conv.provider}::${S.conv.model}`;  // las conversaciones en Auto no cambian el selector
    if ([...$("#model-select").options].some((o) => o.value === v)) { $("#model-select").value = v; updateFavButton(); }
  }
  if (typeof syncProfileSelect === "function") syncProfileSelect(S.conv.profile);
  if (typeof syncConvTeam === "function") syncConvTeam(S.conv.team_id || "");
  S.reasoningOnce = ""; if (typeof syncReasoningSelect === "function") syncReasoningSelect();
  S.workdir = undefined;
  S.projectId = S.conv.project_id || null;
  renderTempBanner();
  if (focusMsg) { const k = S.conv.messages.findIndex((m) => String(m.id) === String(focusMsg)); if (k >= 0) S.focusIndex = k; }
  renderMessages(); renderConvList(); refreshChanges(); refreshContext(); renderProjectChip(); loadQueue(id);
  if (conv.running && !streamFor(id)) {
    $$('#messages .msg.assistant [data-streaming]').forEach((x) => x.closest(".msg")?.remove());
    setTimeout(() => send("", [], false, id), 40);   // la respuesta sigue en el servidor: engancharse
  }
  if (focusMsg) requestAnimationFrame(() => {      // desde la búsqueda: ir al mensaje y resaltarlo
    const el = $(`#messages .msg[data-id="${focusMsg}"]`); if (!el) return;
    el.scrollIntoView({ block: "center" }); el.classList.add("flash"); setTimeout(() => el.classList.remove("flash"), 2400);
    if (q) for (const b of el.querySelectorAll(".bubble, .md")) markIn(b, q);
  });
  if (S.code) { S.workdir = S.conv.workdir || undefined; renderCodePanel(); }
  if (S.view === "chat" || S.view === "code") $("#top-title").textContent = S.conv.title;
  closeSide();
}
function newChat() {
  if (S.conv?.kind === "temp" || S.temp) discardTemp(S.convId);   // al salir, el chat temporal se borra
  S.temp = false;
  if (S.code) queueMicrotask(() => { S.workdir = store.get("code_dir", "") || undefined; renderCodePanel(); });
  if (S.live) S.live.isNew = false;
  S.live = null; S.streaming = null; if (typeof refreshSending === "function") refreshSending();   // lo que siga en otras conversaciones continúa en segundo plano
  saveDraft();
  S.openSeq = (S.openSeq || 0) + 1;                     // una apertura pendiente ya no debe pisar la nueva
  S.convId = null; S.conv = null; S.system = undefined; S.projectId = null; store.set(convKey(), null); renderProjectChip();
  loadDraft(null);
  if (typeof syncProfileSelect === "function") syncProfileSelect(null);
  if (typeof syncConvTeam === "function") syncConvTeam("");
  S.reasoningOnce = ""; if (typeof syncReasoningSelect === "function") syncReasoningSelect();
  renderMessages(); refreshChanges(); loadConversations(); closeSide(); $("#top-title").textContent = ""; loadQueue();
  renderTempBanner();
  S.prewarmKey = null; schedulePrewarm();               // modelo local: lee ya instrucciones y herramientas
  if (!isMobile()) $("#input").focus();
}
// Chat temporal: no se lista, no se busca, no se sincroniza, no va a la memoria y se borra al salir.
function startTempChat() {
  setView("chat", true);
  newChat();
  S.temp = true;
  renderTempBanner();
  if (typeof renderActiveTools === "function") renderActiveTools();   // el chip «Chat temporal» aparece al momento
  $("#top-title").textContent = "Chat temporal";
  toast("Chat temporal: no se guarda en el historial, la memoria ni la sincronización", 5000);
  if (!isMobile()) $("#input").focus();
}
const PENDING_TEMP = new Set();   // temporales que se borrarán en cuanto acabe su generación
function discardTemp(cid) {
  if (!cid) return;
  // Si aún se está generando en esa conversación, se borra al terminar: el servidor sigue escribiendo en ella.
  if (streamFor(cid) || (S.streaming && S.streaming.cid === cid)) {
    PENDING_TEMP.add(cid);
    return;
  }
  PENDING_TEMP.delete(cid);
  clearQueue(cid);
  fetch(`/api/conversations/${encodeURIComponent(cid)}`, { method: "DELETE", keepalive: true }).catch(() => {});
}
function renderTempBanner() {
  $("#temp-banner")?.remove();
  const on = !!S.temp || S.conv?.kind === "temp";
  document.body.classList.toggle("temp-chat", on);
  if (!on) return;
  $(".composer-wrap").prepend(h("div", { id: "temp-banner", class: "temp-banner", role: "status" },
    ico("lock"), h("span", { class: "grow" }, "Chat temporal: no se guarda en el historial, la memoria ni la sincronización. Se borra al salir."),
    h("button", { class: "ghost small", onclick: () => { setView(S.code ? "code" : "chat", true); newChat(); } }, "Salir")));
}
window.addEventListener("pagehide", () => {
  if (S.temp || S.conv?.kind === "temp") discardTemp(S.convId);
  for (const cid of PENDING_DELETE.keys()) {   // los borrados aplazados no se pierden al cerrar
    clearQueue(cid);
    fetch(`/api/conversations/${encodeURIComponent(cid)}`, { method: "DELETE", keepalive: true }).catch(() => {});
  }
});
$("#new-chat").addEventListener("click", () => { setView(S.code ? "code" : "chat", true); newChat(); });

// --- Mensajes -----------------------------------------------------------------------
function renderMessages() {
  const box = $("#messages"); box.innerHTML = "";
  let msgs = S.conv?.messages || [];
  if (!msgs.length) {
    // 4 sugerencias pulsables, una por lo que la app sabe hacer: archivos, web, tareas y código.
    const ideas = [
      ["doc", "Trabajar con archivos", "Resume el documento que te adjunto en 5 puntos clave.", "attach"],
      ["globe", "Buscar en la web", "Busca las últimas novedades sobre ", "web"],
      ["clock", "Automatizar una tarea", "Crea una tarea programada que cada mañana ", "agent"],
      ["code", "Escribir código", "Escribe un script en Python que ", "agent"],
    ];
    $("#view-chat").classList.add("is-empty");
    box.append(h("div", { class: "empty-state" },
      h("h1", { class: "greeting" }, h("img", { class: "greeting-logo", src: "/static/icon.svg", alt: "" }), "G3")));
    if (typeof renderDailyCard === "function") renderDailyCard(box);
    $("#welcome-ideas")?.remove();
    $(".composer-wrap").append(h("div", { id: "welcome-ideas", class: "suggest" }, ideas.map(([icon, label, text, mode]) => h("button", { onclick: () => {
        input.value = text; input.focus(); input.dispatchEvent(new Event("input"));
        if (mode === "agent") { $("#tools-toggle").checked = true; $("#tools-toggle").dispatchEvent(new Event("change")); }
        if (mode === "attach") $("#attach-btn").click();
      } }, ico(icon), label))));
    return;
  }
  $("#view-chat").classList.remove("is-empty"); $("#welcome-ideas")?.remove();
  // Conversaciones largas: primero los últimos mensajes (lo que se ve) y los anteriores al subir.
  // El servidor puede haber enviado ya una ventana (?limit): «Ver anteriores» pide los suyos.
  const FIRST = 40, off = S.conv?.offset || 0, want = S.focusIndex ?? msgs.length, from = Math.max(0, Math.min(msgs.length - FIRST, want - 5));
  S.focusIndex = undefined;
  const olderLeft = () => (S.conv?.has_more ? S.conv.offset : from);
  if (from > 0 || S.conv?.has_more) {
    const more = h("button", { class: "ghost small load-older" }, `Ver ${olderLeft()} mensaje${olderLeft() > 1 ? "s" : ""} anteriores`);
    let upto = from, busy = false;
    const older = async () => {
      if (busy || !more.isConnected) return;
      busy = true;
      const prevH = box.scrollHeight, prevTop = box.scrollTop, frag = document.createDocumentFragment();
      if (S.conv?.has_more) {                       // quedan mensajes en el servidor: pedirlos
        try {
          const part = await api(`/api/conversations/${S.convId}?limit=${FIRST}&before=${msgs[0].id}`);
          S.conv.messages = [...(part.messages || []), ...S.conv.messages];
          S.conv.offset = part.offset || 0; S.conv.total = part.total || S.conv.messages.length;
          S.conv.has_more = !!part.has_more;
          msgs = S.conv.messages;
          part.messages.forEach((m, k) => frag.append(messageEl(m, S.conv.offset + k)));
        } catch { busy = false; return; }
        upto = 0;
      } else {                                      // conversación completa en memoria: pintar del caché
        const start = Math.max(0, upto - FIRST);
        msgs.slice(start, upto).forEach((m, k) => frag.append(messageEl(m, off + start + k)));
        upto = start;
      }
      more.after(frag);
      box.scrollTop = prevTop + (box.scrollHeight - prevH);          // la vista no salta
      const left = olderLeft();
      if (!left && !S.conv?.has_more) more.remove(); else more.textContent = `Ver ${left} mensaje${left > 1 ? "s" : ""} anteriores`;
      busy = false;
    };
    more.onclick = older;
    box.append(more);
    const io = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting) && box.scrollTop > 0) older(); }, { root: box });
    io.observe(more);
  }
  msgs.slice(from).forEach((m, k) => box.append(messageEl(m, off + from + k)));
  const lastMsg = msgs[msgs.length - 1], part = lastMsg?.meta?.streaming;
  if (part?.text && Date.now() / 1000 - (part.ts || 0) < 600) {
    const b = mdBubble(part.text);
    b.className = "bubble cursor streaming-partial";
    b.dataset.streaming = "1";
    b.append(h("small", { class: "muted" }, " · en curso…"));
    box.append(h("div", { class: "msg assistant" }, b));
  }
  if (S.live && S.streaming && S.live.conv && S.live.conv === S.convId) box.append(S.live.el);
  // Scroll suave al último mensaje (al abrir conversación); instantáneo si el usuario prefiere menos movimiento
  box.scrollTo({ top: box.scrollHeight, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
}
function diffBlock(path, diff) {
  const pre = h("pre", { class: "diff" }, h("div", { class: "diff-file" }, path));
  for (const line of diff.split("\n")) {
    const cls = line.startsWith("+++") || line.startsWith("---") ? "meta" : line.startsWith("+") ? "add" : line.startsWith("-") ? "del" : line.startsWith("@@") ? "hunk" : "";
    pre.append(h("div", { class: "dl " + cls }, line || " "));
  }
  return pre;
}
const TOOL_ARG_KEYS = ["path", "script", "command", "pattern", "query", "url", "game", "prompt"];
// Navegador: la tarjeta muestra la acción en lenguaje claro («Abrió gmail.com», «Pulsó “Siguiente”») y la captura si la hay.
function browserRow(a, result, shot, rowKey) {
  const failed = result != null && /^(Error|Bloqueado|El usuario ha denegado|Denegado)/.test(result);
  const running = result == null;
  const lines = String(result || "").split("\n");
  const first = running ? `Navegador · ${a.action || ""}${a.url ? " " + a.url : a.ref ? " " + a.ref : ""}` : lines.shift();
  return h("details", { class: "tool" + (failed ? " failed" : "") + (running ? " running" : ""), "data-trow": rowKey, "data-ttool": "browser" },
    h("summary", {}, ico("globe"), h("span", { class: "tool-verb" }, first),
      running ? h("span", { class: "spinner" }) : failed ? h("span", { class: "tool-err" }, "error") : null),
    shot ? h("img", { class: "tool-shot", src: fileUrl(shot), alt: "captura del navegador", loading: "lazy",
      style: "max-width:340px;border-radius:8px;margin:6px 0;display:block" }) : null,
    !running && lines.length ? h("pre", {}, lines.join("\n")) : null);
}
function toolRow(name, argsJson, result, shot, rowKey) {
  let a = {}; try { a = JSON.parse(argsJson || "{}"); } catch { /* */ }
  if (name === "browser") return browserRow(a, result, shot, rowKey);
  const key = TOOL_ARG_KEYS.find((k) => a[k]);
  let arg = key ? String(a[key]).replace(/\s+/g, " ") : "";
  if (key === "path" || key === "script") { const seg = arg.split(/[\\/]/).filter(Boolean); arg = seg.length > 2 ? "…/" + seg.slice(-2).join("/") : arg; }
  arg = arg.slice(0, 80);
  const failed = result != null && /^(Error|Bloqueado|El usuario ha denegado|Has repetido|Denegado)/.test(result);
  let pretty = argsJson || ""; try { pretty = JSON.stringify(JSON.parse(argsJson), null, 2); } catch { /* */ }
  const ui = TOOL_UI[name] || (name.startsWith("mcp__") ? ["cube", name.split("__").slice(1).join(" · "), name.split("__").slice(1).join(" · "), null] : ["cube", name, name, null]);
  const pick = ui[3] && a[ui[3]] != null ? String(a[ui[3]]) : arg;
  let shown = (pick || "").replace(/\s+/g, " ");
  if (ui[3] === "path" || ui[3] === "folder" || ui[3] === "a") { const seg = shown.split(/[\\/]/).filter(Boolean); shown = seg.slice(-2).join("/") || shown; }
  if (name === "mail_read" || name === "apply_patch") shown = "#" + shown;
  if (name === "list_dir" && !shown) shown = "carpeta de trabajo";
  if (name === "mail_search" && !a.query) shown = [a.sender && "de " + a.sender, a.person, a.subject, a.since && "desde " + a.since].filter(Boolean).join(" · ");
  shown = shown.slice(0, 90);
  const running = result == null;
  return h("details", { class: "tool" + (failed ? " failed" : "") + (running ? " running" : ""), "data-trow": rowKey },
    h("summary", {}, ico(ui[0]), h("span", { class: "tool-verb" }, running ? ui[2] : ui[1]),
      shown ? (name === "run_command" ? h("code", { class: "tool-arg" }, shown) : h("span", { class: "tool-arg" }, shown)) : null,
      running ? h("span", { class: "spinner" }) : failed ? h("span", { class: "tool-err" }, "error") : null),
    h("pre", {}, pretty), result != null ? h("pre", {}, result) : null);
}
function todoCard(items) {
  const done = items.filter((t) => t.status === "completed").length;
  const mark = { completed: ico("check"), in_progress: "●", pending: "○" };
  return h("div", { class: "todo-card" },
    h("div", { class: "todo-head" }, h("b", {}, "Plan"), h("span", { class: "muted" }, `${done}/${items.length}`),
      h("div", { class: "todo-bar" }, h("div", { style: `width:${Math.round(100 * done / items.length)}%` }))),
    h("ul", {}, items.map((t) => h("li", { class: t.status }, h("span", { class: "ti" }, mark[t.status] || "○"), t.content))));
}
// Delegaciones (miembros del equipo y ayudantes): cada llamada tiene su propia tarjeta, con lo que está haciendo,
// cuánto lleva y lo que gastó. El informe completo se despliega (el servidor ya no lo corta a 800 caracteres).
const DELEGATE_TOOLS = new Set(["team_delegate", "delegate", "delegate_edit"]);
function progressFor(tools, callId) {
  let prog = null, usage = null;
  for (const t of tools || []) {
    if (!callId || t.call !== callId) continue;
    if (t.type === "member_progress") prog = t;
    else if (t.type === "member_usage") usage = t;
  }
  return { prog, usage };
}
function delegationCard(name, argsJson, result, prog, usage, rowKey) {
  let a = {}; try { a = JSON.parse(argsJson || "{}"); } catch { /* */ }
  const who = prog?.name || a.member || (name === "delegate_edit" ? "Ayudante con copia aislada" : name === "delegate" ? "Ayudante" : "Miembro del equipo");
  const failed = result != null && /^(Error|Bloqueado|Denegado)/.test(result);
  const timeout = /sin respuesta en \d+ min|no pudo trabajar/.test(result || "") || prog?.state === "timeout";
  const state = result == null ? "working" : timeout ? "timeout" : failed ? "failed" : "done";
  const mark = { working: "▸", done: ico("check"), failed: ico("x"), timeout: ico("clock") }[state];
  const secs = usage?.secs ?? prog?.secs ?? null;
  const bits = [];
  if (state === "working") bits.push(prog?.text || "trabajando");
  else if (state === "timeout") bits.push("sin respuesta");
  else bits.push({ done: "terminado", failed: "falló" }[state]);
  if (secs != null) bits.push(Math.round(secs) + " s");
  if (usage && (usage.in || usage.out)) bits.push(`↑${fmtNum(usage.in)} ↓${fmtNum(usage.out)}`);
  if (usage?.cost) bits.push(`~$${usage.cost.toFixed(usage.cost < 0.01 ? 4 : 3)}`);
  return h("details", { class: `tool member ${state}` + (failed ? " failed" : ""), "data-trow": rowKey },
    h("summary", {}, h("span", { class: "member-mark" }, mark), h("span", { class: "tool-verb" }, who),
      h("span", { class: "tool-arg" }, bits.join(" · ")), state === "working" ? h("span", { class: "spinner" }) : null),
    result != null ? h("pre", { class: "member-report" }, result) : null);
}
// Texto de las esperas, aparte para poder actualizar sólo el contador cada segundo sin rehacer el mensaje.
function waitThinkText(extra) {
  const secs = Math.round((Date.now() - extra.t0) / 1000);
  if (extra.status) return "";
  return extra.reading ? `Leyendo ${extra.reading > 1 ? `los ${extra.reading} adjuntos` : "el adjunto"}… ${secs} s`
    : (secs < 2 ? "Pensando…" : `Pensando… ${secs} s`);
}
function stepWaitText(tools, extra) {
  const idle = Math.round((Date.now() - extra.last) / 1000);
  const pendingApproval = (tools || []).some((t) => t.type === "approval" && !t.state);
  const open = (tools || []).filter((t) => t.type === "tool_call"
    && !(tools || []).some((r) => r.type === "tool_result" && (r.id ? r.id === t.id : r.name === t.name) && tools.indexOf(r) > tools.indexOf(t)));
  const running = open[open.length - 1];
  const steps = (tools || []).filter((t) => t.type === "tool_call").length;
  const what = pendingApproval ? `Esperando tu permiso… ${idle} s`
    : running ? `Ejecutando ${TOOL_LABELS[running.name] || running.name}… ${idle} s`
    : `Esperando al modelo… ${idle} s`;
  return { show: idle >= 2, text: `${what} · paso ${steps + 1}`
    + (idle >= 40 ? " · el modelo va lento; puedes detener con ■ o cambiar de modelo" : "") };
}
// Coloca el texto y las tarjetas en el orden real: cada tarjeta en la posición (carácter) donde apareció.
function mdBubble(text, cites) {   // el Markdown se inserta como HTML: h() lo metería como texto
  const b = h("div", { class: "bubble" });
  b.innerHTML = md(text, cites);
  return b;
}
function interleave(body, blocks, liveBubble, cites) {
  const frag = document.createDocumentFragment();
  const sorted = blocks.map((b, i) => ({ at: b.at, node: b.node, i })).sort((x, y) => (x.at - y.at) || (x.i - y.i));
  let pos = 0;
  for (const b of sorted) {
    const at = Math.max(pos, Math.min(body.length, b.at));
    if (at > pos) frag.append(mdBubble(body.slice(pos, at), cites));
    frag.append(b.node);
    pos = at;
  }
  if (liveBubble) frag.append(liveBubble);            // el texto que sigue creciendo va en su burbuja
  else if (pos < body.length) frag.append(mdBubble(body.slice(pos), cites));
  return frag;
}
function approvalCard(a) {
  const args = a.args || {};
  const what = a.name === "build_exe" ? h("pre", {}, `${args.script}` + (args.packages?.length ? `\npaquetes: ${args.packages.join(", ")}` : "") + (args.windowed ? "\n(con ventana)" : ""))
    : a.name === "run_command" ? h("pre", {}, (args.cwd ? `[${args.cwd}] ` : "") + "$ " + args.command)
    : (a.name === "edit_file" || a.name === "write_file") && a.diff ? diffBlock(args.path, a.diff)
    : a.name === "edit_file" ? h("pre", {}, `${args.path}\n` + (args.edits || [{ old_text: args.old_text, new_text: args.new_text }]).map((e) => `--- antes\n${e.old_text}\n+++ después\n${e.new_text}`).join("\n\n"))
    : a.name === "write_file" || a.name === "create_document" ? h("pre", {}, `${args.path}\n\n${String(args.content || "").slice(0, 3000)}`)
    : h("pre", {}, JSON.stringify(args, null, 2));
  const title = { run_command: "ejecutar un comando", edit_file: "editar un archivo", write_file: "escribir un archivo", build_exe: "compilar un programa",
    create_document: "crear un documento" }[a.name] || a.name;
  const card = h("div", { class: "approval" + (a.state ? " " + a.state : "") + (a.dangerous ? " dangerous" : "") },
    h("b", {}, a.state === "approved" ? [ico("check"), " Permitido: "] : a.state === "expired" ? [ico("hourglass"), " Caducó: "]
      : a.state === "denied" ? [ico("x"), " Denegado: "] : (a.dangerous ? [ico("alert"), " Atención: la IA quiere "] : [ico("alert"), " La IA quiere "])), title,
    a.state === "expired" ? h("div", { class: "muted small" }, "No respondiste en los 15 minutos: la solicitud caducó y se deniega sola. Si aún la necesitas, pídesela de nuevo a la IA.") : null,
    a.sandboxed === true ? h("span", { class: "badge ok", title: "El comando sólo puede escribir en las carpetas permitidas" }, ico("shield"), " aislado") : null,
    what,
    (a.warnings || []).length ? h("ul", { class: "warnings" }, a.warnings.map((w) => h("li", {}, w))) : null);
  if (!a.state) {
    // Cuenta atrás visible: se ve que la solicitud se deniega sola a los 15 minutos.
    const deadline = (a.ts || Date.now() / 1000) + (a.timeout || 900);
    const cd = h("div", { class: "approval-cd" }, "");
    const tickCd = () => {
      if (!cd.isConnected) { clearInterval(tCd); return; }   // la tarjeta se repintó: este contador se apaga
      const s = Math.max(0, Math.round(deadline - Date.now() / 1000));
      cd.textContent = `Quedan ${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}; si no respondes se deniega sola.`;
      if (!s) clearInterval(tCd);
    };
    const tCd = setInterval(tickCd, 1000);
    tickCd();
    card.append(cd);
    const answer = async (ans) => {
      card.querySelectorAll("button").forEach((b) => (b.disabled = true));
      try { await api("/api/chat/approve", { method: "POST", body: { id: a.id, answer: ans } }); }
      catch (e) { toast(e.message); }
    };
    card.append(h("div", { class: "row" },
      h("button", { class: "primary small", onclick: () => answer("yes") }, "Permitir"),
      a.can_trust ? h("button", { class: "ghost small", title: "Activa en Ajustes «Confiar en mis carpetas»: las ediciones en tus carpetas modificables y los comandos de desarrollo habituales (python/pytest sobre scripts del proyecto, git de lectura, npm test) dejan de pedir permiso. Lo peligroso sigue preguntando.", onclick: async () => {
        if (!(await uiConfirm("¿Confiar en mis carpetas?\n\n• Editar y crear archivos dentro de tus carpetas modificables ya no pedirá permiso (se puede deshacer).\n• Se ejecutarán sin preguntar python/pytest sobre scripts de esas carpetas, git de solo lectura y npm test/build.\n• Siguen pidiendo permiso: pip install, git push, python -c, comandos encadenados y cualquier cosa fuera de tus carpetas.\n\nUn script de Python puede hacer lo mismo que tú: actívalo solo si confías en lo que escribe la IA. Puedes desactivarlo en Ajustes.", { aceptar: "Confiar", peligro: true }))) return;
        try { await api("/api/settings", { method: "PUT", body: { ...(await api("/api/settings")), commands_trusted: true } }); toast("Confianza activada", 4000); } catch (e) { toast(e.message); }
        answer("yes");
      } }, "Confiar en mis carpetas") : null,
      a.can_rule ? h("button", { class: "ghost small", title: "Guarda este comando en Ajustes → «Comandos permitidos» y no vuelve a preguntar", onclick: () => answer("rule") }, "Permitir este comando siempre") : null,
      a.can_always !== false ? h("button", { class: "ghost small", title: "No volver a preguntar por esta herramienta en esta conversación (salvo acciones peligrosas)", onclick: () => answer("always") }, "Permitir siempre aquí") : null,
      h("button", { class: "danger small", onclick: () => answer("no") }, "Denegar")));
  }
  return card;
}
// Razonamiento «vacío»: sólo espacios, saltos de línea o cercas de código sin contenido («```) — no se muestra.
function piensaVacio(txt) {
  return !String(txt || "").replace(/```[a-z]*[ \t]*\r?\n?([\s\S]*?)```/gi, (m, dentro) => dentro.trim()).replace(/```[a-z]*\s*/gi, "").trim();
}
function assistantInner(content, reasoning, tools, streaming, extra = {}) {
  const frag = document.createDocumentFragment();
  if (extra.todos?.length) frag.append(todoCard(extra.todos));
  if (extra.compacted) frag.append(h("div", { class: "route" }, `Se resumieron ${extra.compacted} mensajes antiguos para que la conversación quepa en el contexto`));
  if (extra.liveOut && streaming) frag.append(h("pre", { class: "live-out" }, extra.liveOut.slice(-4000)));
  if (extra.status && streaming) frag.append(h("div", { class: "route" }, extra.status));
  if (streaming && !content && !reasoning && !(tools || []).length && !extra.progress && extra.t0) {
    frag.append(h("div", { class: "waiting think-wait" }, h("span", { class: "dots" }, h("i"), h("i"), h("i")),
      h("span", { class: "wait-text" }, waitThinkText(extra))));
  }
  // Entre un paso y otro del agente (esperando al modelo, a una herramienta o tu permiso) se ve qué pasa y cuánto lleva
  if (streaming && (tools || []).length && extra.last && !extra.progress) {
    const w = stepWaitText(tools, extra);
    frag.append(h("div", { class: "waiting step-wait", style: w.show ? "" : "display:none" },
      h("span", { class: "dots" }, h("i"), h("i"), h("i")), h("span", { class: "wait-text" }, w.text)));
  }
  const pg = extra.progress;
  if (pg && streaming && pg.done < pg.total) {
    const { pct, text } = readProgressText(pg);
    // Con herramientas que trajeron material nuevo se nombra lo que lee («Leyendo 4 páginas web (5 k tokens)»);
    // sin ellas, el mensaje de siempre.
    frag.append(h("div", { class: "read-progress", title: "El modelo local lee la conversación y los documentos antes de responder. La próxima vez reutiliza lo ya leído." },
      h("div", { class: "rp-text" }, text),
      h("div", { class: "rp-bar" }, h("span", { style: `width:${pct}%` }))));
  }
  if (extra.route) frag.append(h("div", { class: "route" }, `Auto: ${extra.route.model}` + (extra.route.reason ? ` — ${extra.route.reason}` : "")));
  for (const f of extra.fallbacks || []) frag.append(h("div", { class: "route warn" }, "Falló " + f + ", probando el otro modelo…"));
  const { think, body, open } = splitThink(content || "");
  const r = [reasoning, think].filter((x) => x && !piensaVacio(x)).join("\n");   // sin razonamiento real no hay desplegable
  if (r) {
    const d = h("details", { class: "thinking", open: (extra.thinkOpen ?? (streaming && (open || !body))) ? true : false },
      h("summary", { onclick: () => { if (extra.onThinkToggle) extra.onThinkToggle(!d.open); } }, ico("brain"), streaming && !body ? "Pensando…" : "Razonamiento"), h("pre", {}, r));
    frag.append(d);
  }
  const pendingCalls = {};   // por id de llamada: dos delegaciones a la vez no se pisan
  const callKey = (t) => t.id || t.name;
  const blocks = [];         // tarjetas, con la posición del texto en la que aparecieron
  let galShown = false;      // la galería de show_images va junto a su fila, no al final del mensaje
  let lastAt = 0;
  const addBlock = (node, at) => {
    const v = typeof at === "number" ? at : lastAt;
    lastAt = Math.max(lastAt, v);
    blocks.push({ at: v, node });
  };
  for (const t of tools || []) {
    if (t.type === "member_progress" || t.type === "member_usage") continue;  // se ven en la tarjeta de su delegación
    if (t.name && t.name.startsWith("memory_")) {
      if (t.type === "tool_call") {
        let a = {}; try { a = JSON.parse(t.args || "{}"); } catch { /* */ }
        addBlock(h("div", { class: "memory-note", title: "Gestiona la memoria en Ajustes → Memoria" },
          t.name === "memory_save" ? `Recordado: ${a.content || ""}` : `Olvidado el recuerdo ${a.id}`), t.at);
      } else if (/^No guardado|^Error/.test(t.result || "")) addBlock(h("div", { class: "memory-note warn" }, t.result), t.at);
      continue;
    }
    if (t.name === "todo_write") continue;  // ya se ve en la tarjeta del plan
    if (t.name === "suggest_team" && !/^Error/.test(t.result || "")) continue;   // se ve como tarjeta del equipo
    if (t.type === "tool_call") {
      pendingCalls[callKey(t)] = t;  // se muestra junto a su resultado
      if (typeof t.at === "number") lastAt = Math.max(lastAt, t.at);
    } else if (t.type === "approval") addBlock(approvalCard(t));
    else if (t.type === "tool_result") {
      const c = pendingCalls[t.id] || pendingCalls[t.name];
      if (c) delete pendingCalls[callKey(c)];
      if (DELEGATE_TOOLS.has(t.name)) {
        const { prog, usage } = progressFor(tools, t.id);
        addBlock(delegationCard(t.name, c?.args, t.result, prog, usage, "res:" + (t.id || t.name)), c?.at);
      } else {
        addBlock(toolRow(t.name, c?.args, t.result, t.shot, "res:" + (t.id || t.name)), c?.at);
        if (t.name === "show_images" && !galShown && (extra.gallery || []).length) {
          galShown = true; addBlock(galeriaFotos(extra.gallery), c?.at);
        }
      }
    }
  }
  if (streaming) for (const c of Object.values(pendingCalls)) {  // en curso
    if ((tools || []).some((x) => x.type === "approval" && x.name === c.name && !x.state)) continue;
    if (DELEGATE_TOOLS.has(c.name)) {
      const { prog, usage } = progressFor(tools, c.id);
      addBlock(delegationCard(c.name, c.args, null, prog, usage, "run:" + (c.id || c.name)), c.at);
    } else addBlock(toolRow(c.name, c.args, null, null, "run:" + (c.id || c.name)), c.at);
  }
  frag.append(interleave(body, blocks, extra.liveBubble, extra.sources || []));   // texto y tarjetas en el orden real
  const sb = typeof sourcesBlock === "function" ? sourcesBlock(shownSourcesFor(body, extra.sources || [])) : null;
  if (sb) frag.append(sb);
  for (const t of extra.teams || []) frag.append(teamProposalCard(t, extra.msgId));
  if ((extra.cards || []).length) frag.append(optionCardsRow(extra.cards, extra.msgId));
  const outs = [...new Set(extra.files || [])];
  if (outs.length) frag.append(h("div", { class: "file-cards" }, outs.map(fileCard)));
  // Lo generado llega por el mismo canal: imágenes en miniatura; música y vídeo con su reproductor.
  const gen = extra.images || [];
  const gal = extra.gallery || [];
  if (gal.length && !galShown) frag.append(galeriaFotos(gal));
  const mediaKind = (p) => /\.(mp3|wav|ogg|flac|m4a|aac|opus)$/i.test(p) ? "audio" : /\.(mp4|webm|mov|mkv)$/i.test(p) ? "video" : "";
  const imgs = gen.filter((p) => !mediaKind(p));
  if (imgs.length) frag.append(h("div", { class: "gen-images" }, imgs.map((p) =>
    h("a", { href: fileUrl(p), target: "_blank", title: p }, h("img", { src: fileUrl(p), alt: "imagen generada", loading: "lazy" })))));
  for (const p of gen.filter(mediaKind)) frag.append(mediaPlayer(p, mediaKind(p)));
  return frag;
}
// ‹ 2/3 › para cambiar entre versiones (editar o regenerar guarda la anterior como rama)
function branchNav(pos) {
  const b = S.conv?.branches?.[String(pos)];
  if (!b || b.n < 2 || b.i < 0) return null;
  const go = async (step) => {
    if (S.streaming) return;
    try {
      S.conv = await api(`/api/conversations/${S.convId}/branch`, { method: "POST", body: { position: pos, step } });
      renderMessages(); refreshContext();
    } catch (e) { toast(providerErrorText(e.message), 6000); }
  };
  return h("span", { class: "branch-nav", title: "Versiones de este mensaje" },
    h("button", { class: "act", disabled: b.i === 0, title: "Versión anterior", onclick: () => go(-1) }, "‹"),
    h("span", {}, `${b.i + 1}/${b.n}`),
    h("button", { class: "act", disabled: b.i === b.n - 1, title: "Versión siguiente", onclick: () => go(1) }, "›"));
}
// Galería de fotos traídas con show_images (Wikipedia/Wikimedia): miniatura con pie y enlace a la fuente;
// al pulsar una se abre en grande. Las imágenes cargan desde el servidor de Wikimedia, no desde G3.
function galeriaFotos(items) {
  return h("div", { class: "gal-fotos" }, (items || []).map((it) =>
    h("figure", {},
      h("a", { href: it.url, target: "_blank", rel: "noopener", title: "Abrir en grande" },
        h("img", { src: it.url, alt: it.title || "", loading: "lazy", referrerpolicy: "no-referrer" })),
      h("figcaption", {}, h("a", { href: it.source, target: "_blank", rel: "noopener" }, it.title)))));
}
function messageEl(m, pos = -1) {
  const el = h("div", { class: `msg ${m.role}`, "data-id": m.id });
  if (m.role === "user") {
    // Adjuntos siempre visibles, encima del mensaje (como en Claude): imágenes en miniatura y tarjetas de archivo
    const att = m.meta?.attachments || [];
    const imgs = att.filter((a) => a.kind === "image" || (!a.kind && isImage(a.name)));
    const docs = att.filter((a) => !imgs.includes(a));
    if (imgs.length) el.append(h("div", { class: "msg-images" }, imgs.map((a) =>
      h("img", { src: fileUrl(a.path), alt: a.name, loading: "lazy", onclick: () => previewFile(a.path) }))));
    if (docs.length) el.append(h("div", { class: "msg-files" }, docs.map((a) => {
      const ext = (a.name.split(".").pop() || "").toUpperCase().slice(0, 4);
      return h("button", { class: "att-card", title: a.preview ? "Se ha enviado una vista previa; la IA lee el resto si lo necesita" : a.path, onclick: () => previewFile(a.path) },
        h("span", { class: "att-ext", "data-ext": ext }, ext),
        h("span", { class: "att-name" }, a.name));
    })));
    if (m.content) el.append(h("div", { class: "bubble" }, m.content));
    el.append(h("div", { class: "meta" },
      h("button", { class: "act", title: "Copiar", onclick: () => { copyText(m.content); } }, ico("copy")),
      h("button", { class: "act", title: "Editar", onclick: () => editFrom(m, el) }, ico("pencil")),
      branchNav(pos),
      (S.checkpoints || []).some((c) => c.id >= m.id) ? h("button", { class: "act", title: "Volver aquí: los archivos que la IA tocó desde este mensaje vuelven a como estaban antes", onclick: () => rewindTo(m) }, ico("rewind")) : null));
  } else {
    el.append(assistantInner(m.content, m.reasoning, m.meta?.tools, false, { images: m.meta?.images || [], files: m.meta?.files || [], todos: m.meta?.todos || [], teams: m.meta?.team_proposals || [], cards: m.meta?.option_cards || [], msgId: m.id, sources: m.meta?.sources || [], gallery: m.meta?.gallery || [] }));
    const st = m.meta?.stats || {};
    el.append(h("div", { class: "meta" },
      h("button", { class: "act", title: "Copiar", onclick: () => { copyText(m.content); } }, ico("copy")),
      h("button", { class: "act", title: "Volver a generar (la respuesta actual se conserva)", onclick: () => regenerate(m) }, ico("retry")),
      m.meta?.log ? h("button", { class: "act", title: "Detalles: qué hizo la IA, avisos y tiempos", onclick: () => showGenLog(m) }, ico("info")) : null,
      h("button", { class: "act", title: "Comparar con otro modelo", onclick: () => openCompareDialog() }, ico("share")),
      "speechSynthesis" in window ? h("button", { class: "act speak", title: "Leer en voz alta", onclick: (e) => speak(m.content, e.currentTarget) }, ico("speaker")) : null,
      branchNav(pos),
      m.meta?.finish ? h("button", { class: "act continue", title: "La respuesta quedó incompleta",
        onclick: () => { if (!S.streaming) send("Continúa exactamente donde lo dejaste.", []); } }, ico("play"), "Continuar") : null,
      m.meta?.thinking ? h("span", { title: "Este mensaje respondió razonando («Pensar»)" }, "pensó") : null,
      h("span", { class: "meta-model", title: (m.meta?.provider === "local" ? "Modelo local" : "API") + (m.meta?.route ? " · " + m.meta.route : "") }, m.meta?.model || ""),
      st.tokens_per_second ? h("span", {}, `${st.tokens_per_second.toFixed(1)} tok/s`) : null,
      st.prompt_ms >= 100 ? h("span", { title: readingDetail(st) + " · Total leyendo en esta conversación: " + (readingTotalMs() / 1000).toFixed(1) + " s" }, `leído en ${(st.prompt_ms / 1000).toFixed(1)} s`) : null,
      st.cache_n > 0 ? h("span", { title: cacheDetail(st) }, `reaprovechó ${fmtK(st.cache_n)}`) : null,
      m.meta?.usage ? h("span", { title: "Tokens de entrada/salida de toda la respuesta (incluidas las herramientas)" }, `↑${m.meta.usage.in} ↓${m.meta.usage.out}` + (m.meta.usage.cost ? ` · ~$${m.meta.usage.cost.toFixed(m.meta.usage.cost < 0.01 ? 4 : 3)}` : "")) : null));
  }
  return el;
}
$("#messages").addEventListener("click", (e) => {
  const card = e.target.closest(".art-card");
  if (card) { openArtifactCard(card); return; }
  const pre = e.target.closest("pre");
  if (!pre) return;
  const code = pre.querySelector("code")?.textContent || "";
  if (e.target.classList.contains("copy")) copyText(code, "Código copiado");
  if (e.target.classList.contains("preview")) openArtifact(code, artKind(pre.querySelector("code")?.dataset.lang || "", code));
});
// --- Panel de vista previa (HTML / SVG en un iframe aislado) -----------------------------------
function artKind(lang, code) {
  if (lang === "mermaid") return "mermaid";
  if (lang === "svg" || (["", "xml"].includes(lang) && /^\s*<svg/i.test(code))) return "svg";
  if (lang === "html" || (["", "xml"].includes(lang) && /^\s*<(!doctype|html)/i.test(code))) return "html";
  return null;
}
function artMeta(kind, code) {
  const t = code.match(/<title>([^<]{1,80})<\/title>/i)?.[1] || code.match(/<h1[^>]*>([^<]{1,80})<\/h1>/i)?.[1];
  if (kind === "mermaid") {
    const first = code.trim().split(/\s/)[0].toLowerCase();
    const names = { graph: "Diagrama de flujo", flowchart: "Diagrama de flujo", sequencediagram: "Diagrama de secuencia", classdiagram: "Diagrama de clases",
      gantt: "Diagrama de Gantt", pie: "Gráfico circular", erdiagram: "Diagrama entidad-relación", mindmap: "Mapa mental", timeline: "Cronología", statediagram: "Diagrama de estados" };
    return { icon: "share", title: code.match(/^\s*title\s+(.+)$/m)?.[1]?.trim() || names[first.replace(/-v2$/, "")] || "Diagrama", label: "Diagrama", ext: "mmd" };
  }
  if (kind === "svg") return { icon: "image", title: t || "Imagen SVG", label: "SVG", ext: "svg" };
  return { icon: "globe", title: t?.trim() || "Página web", label: "HTML", ext: "html" };
}
const ART = { list: [], idx: 0 };
function artifactsInView() {
  return [...$$("#messages .art-card")].map((c) => ({ kind: c.dataset.kind, code: c.querySelector(".art-code").textContent, card: c }));
}
function openArtifactCard(card) {
  ART.list = artifactsInView(); ART.idx = Math.max(0, ART.list.findIndex((a) => a.card === card));
  const a = ART.list[ART.idx]; openArtifact(a.code, a.kind, true);
}
let mermaidReady = null;
function loadMermaid() {
  mermaidReady ??= new Promise((ok, fail) => {
    const s = document.createElement("script"); s.src = "/static/vendor/mermaid.min.js";
    s.onload = () => { window.mermaid.initialize({ startOnLoad: false, securityLevel: "strict", theme: matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "default" }); ok(window.mermaid); };
    s.onerror = () => { mermaidReady = null; fail(new Error("No se pudo cargar el motor de diagramas")); };
    document.head.append(s);
  });
  return mermaidReady;
}
async function artDoc(code, kind) {
  const wrap = (body, bg = "#fff") => `<!doctype html><meta charset="utf-8"><body style="margin:0;display:grid;place-items:center;min-height:100vh;background:${bg};font-family:system-ui,sans-serif">${body}</body>`;
  if (kind === "svg") return wrap(code);
  if (kind === "mermaid") {
    try {
      const m = await loadMermaid();
      const { svg } = await m.render("mmd" + Date.now(), code);
      return wrap(`<div style="padding:16px;max-width:100%">${svg}</div>`);
    } catch (e) {
      return wrap(`<pre style="color:#b3261e;white-space:pre-wrap;padding:16px">El diagrama tiene un error de sintaxis:\n${esc(String(e.message || e))}</pre>`);
    }
  }
  return code;
}
async function openArtifact(code, kind, fromCard = false) {
  if (!fromCard) ART.list = [];
  kind = kind || "html";
  const meta = artMeta(kind, code), doc = await artDoc(code, kind);
  $("#artifact-frame").srcdoc = doc;
  $("#artifact-src").textContent = code;
  $("#artifact-title").textContent = meta.title;
  $("#artifact-frame").classList.remove("hidden"); $("#artifact-src").classList.add("hidden");
  $("#artifact-code").textContent = "Código";
  const multi = ART.list.length > 1;
  $("#artifact-ver").classList.toggle("hidden", !multi);
  if (multi) {
    $("#artifact-vn").textContent = `${ART.idx + 1} / ${ART.list.length}`;
    $("#artifact-prev").disabled = ART.idx === 0; $("#artifact-next").disabled = ART.idx === ART.list.length - 1;
  }
  $$("#messages .art-card").forEach((c) => c.classList.toggle("open", fromCard && c === ART.list[ART.idx]?.card));
  $("#artifact").classList.remove("hidden");
  // La pestaña nueva sólo contiene un <iframe sandbox> sin «allow-same-origin»: el código que escribió la IA se
  // ejecuta aislado y no puede llamar a la API de G3 con tu sesión (un blob directo heredaría el origen).
  $("#artifact-open").onclick = () => {
    const wrap = `<!doctype html><meta charset="utf-8"><title>${esc(meta.title || "Vista previa")}</title>` +
      `<style>html,body{margin:0;height:100%}iframe{border:0;width:100%;height:100%}</style>` +
      `<iframe sandbox="allow-scripts allow-forms allow-popups allow-modals" srcdoc="${esc(doc)}"></iframe>`;
    window.open(URL.createObjectURL(new Blob([wrap], { type: "text/html" })), "_blank", "noopener");
  };
  $("#artifact-copy").onclick = () => copyText(code, "Código copiado");
  $("#artifact-dl").onclick = () => {
    const a = h("a", { href: URL.createObjectURL(new Blob([code], { type: "text/plain" })), download: meta.title.replace(/[\\/:*?"<>|]+/g, " ").trim() + "." + meta.ext });
    document.body.append(a); a.click(); a.remove();
  };
}
const artStep = (d) => { const i = ART.idx + d; if (ART.list[i]) { ART.idx = i; openArtifact(ART.list[i].code, ART.list[i].kind, true); ART.list[i].card.scrollIntoView({ block: "nearest", behavior: "smooth" }); } };
$("#artifact-prev").addEventListener("click", () => artStep(-1));
$("#artifact-next").addEventListener("click", () => artStep(1));
$("#artifact-close").addEventListener("click", () => { $("#artifact").classList.add("hidden"); $$("#messages .art-card.open").forEach((c) => c.classList.remove("open")); });
$("#artifact-code").addEventListener("click", () => {
  const showCode = !$("#artifact-frame").classList.contains("hidden");
  $("#artifact-frame").classList.toggle("hidden", showCode); $("#artifact-src").classList.toggle("hidden", !showCode);
  $("#artifact-code").textContent = showCode ? "Vista previa" : "Código";
});
async function loadCheckpoints() {
  if (!S.convId) { S.checkpoints = []; return; }
  try { S.checkpoints = (await api(`/api/conversations/${S.convId}/checkpoints`)).checkpoints; } catch { S.checkpoints = []; }
}
async function rewindTo(m) {
  if (S.streaming) return;
  const touched = (S.checkpoints || []).filter((c) => c.id >= m.id).flatMap((c) => c.files);
  const list = [...new Set(touched)].slice(0, 12).map((p) => "• " + p).join("\n");
  if (!(await uiConfirm(`Volver a antes de este mensaje:\n\n• Los archivos que la IA modificó desde aquí vuelven a su estado anterior:\n${list}\n• Se borran este mensaje y los siguientes (tu texto vuelve al cuadro para editarlo).\n• Se descartan las versiones posteriores de los mensajes; las anteriores se conservan.\n\nLo que hicieran los comandos no se deshace. ¿Continuar?`, { aceptar: "Volver atrás", peligro: true }))) return;
  try {
    const r = await api(`/api/conversations/${S.convId}/restore`, { method: "POST", body: { id: m.id, truncate: true } });
    toast(`Restaurado: ${r.restored.length} archivos, ${r.deleted.length} borrados` + (r.failed.length ? `, ${r.failed.length} con problemas` : ""), 5000);
    input.value = m.content; input.dispatchEvent(new Event("input")); input.focus();
    await openConversation(S.convId);
  } catch (e) { toast(e.message); }
}
// Editar en el sitio, como en Claude: la versión anterior y sus respuestas se guardan como rama
function editFrom(m, el) {
  if (S.streaming || !el || el.querySelector(".edit-box")) return;
  const bubble = el.querySelector(".bubble"), meta = el.querySelector(".meta");
  const ta = h("textarea", { class: "edit-text", rows: 3 }, m.content);
  const done = () => { box.remove(); bubble.classList.remove("hidden"); meta?.classList.remove("hidden"); };
  const submit = async () => {
    const t = ta.value.trim(); if (!t) return;
    if (t === m.content.trim()) return done();
    try {
      S.conv = await api(`/api/conversations/${S.convId}/fork`, { method: "POST", body: { message_id: m.id } });
    } catch (e) { toast(providerErrorText(e.message), 6000); return; }
    renderMessages();
    send(t, (m.meta?.attachments || []).map((a) => a.path));
  };
  const box = h("div", { class: "edit-box" }, ta, h("div", { class: "row end" },
    h("button", { class: "ghost small", onclick: done }, "Cancelar"), h("button", { class: "primary small", onclick: submit }, "Enviar")));
  ta.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit(); }
    else if (e.key === "Escape") { e.preventDefault(); done(); }
  });
  bubble.classList.add("hidden"); meta?.classList.add("hidden"); bubble.after(box);
  ta.style.height = ta.scrollHeight + "px"; ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length);
}
async function regenerate(m) {
  if (S.streaming) return;
  try {
    S.conv = await api(`/api/conversations/${S.convId}/fork`, { method: "POST", body: { message_id: m.id } });
  } catch (e) { toast(providerErrorText(e.message), 6000); return; }
  renderMessages();
  send("", [], true);
}

// --- Envío con streaming -----------------------------------------------------------------
// --- Varios chats a la vez (como en Claude): cada conversación tiene su propio stream ----------
// S.streaming = el stream de la conversación ABIERTA (o null). S.streams/S.lives guardan TODOS los que
// siguen en curso, para poder enviar en otro chat sin esperar a que termine el anterior (tope en el
// servidor: 1 local + 3 en la nube). Cambiar de conversación no para nada: sigue en segundo plano.
S.streams = S.streams || new Map();
S.lives = S.lives || new Map();
function streamFor(cid) { return cid ? (S.streams.get(cid) || null) : null; }
function liveFor(cid) { return cid ? (S.lives.get(cid) || null) : null; }
function localRunning() {
  for (const c of S.streams.values()) if (c && c.provider === "local") return true;
  return !!(S.streaming && S.streaming.provider === "local");
}
function stopStream(ctrl) {
  if (!ctrl) return;
  ctrl.stoppedByUser = true;
  const cid = ctrl.cid || ctrl.live?.conv;
  if (cid && ctrl.cid !== "__attach" && !ctrl.stopping) {
    // Se espera el cierre del servidor (guarda lo escrito y cierra con «done: stopped») en vez de cortar ya:
    // cortar enseguida rehacía la pantalla antes de guardar la respuesta parcial y se veía desaparecer.
    // Segunda pulsación, o 8 s sin cierre, y se corta. (Fusión 0.49.1: semántica de la 0.48.5.)
    ctrl.stopping = true;
    ctrl.stopTimer = setTimeout(() => ctrl.abort(), 8000);
    api(`/api/chat/${encodeURIComponent(cid)}/stop`, { method: "POST" })
      .then((r) => { if (!r || !r.ok) ctrl.abort(); }).catch(() => ctrl.abort());
    return;
  }
  clearTimeout(ctrl.stopTimer);
  ctrl.abort();
}
function refreshSending() {
  const on = !!S.streaming;
  const b = $("#send-btn"); if (!b) return;
  b.innerHTML = ""; b.classList.toggle("stop", on);
  if (on) b.textContent = "Parar";            // «Parar» con texto: un icono sin rotular se confunde con una espera
  else b.append(ico("arrowUp"));
  b.title = on ? "Detener la respuesta de esta conversación" : "Enviar"; b.dataset.state = on ? "sending" : "idle";
  if (window.G3Native?.setBusy) { try { window.G3Native.setBusy(!!on); } catch { /* navegador */ } }
  if (on && typeof syncSendButton === "function") syncSendButton();
  if (typeof renderQueue === "function" && S.queue) renderQueue();
}
function setSending(on) { refreshSending(); }
const input = $("#input");
// --- Borrador por conversación: lo escrito se recuerda al cambiar de una conversación a otra ------
const draftKey = (cid) => "draft:" + (cid || "_new");
let draftReady = false;                             // no guardar un cuadro vacío antes del primer borrador
const saveDraft = () => { if (!draftReady && !input.value) return; store.set(draftKey(S.convId), input.value); };
const clearDraft = (cid = S.convId) => store.remove(draftKey(cid));
function loadDraft(cid) {
  input.value = store.get(draftKey(cid), "");
  input.style.height = "auto"; input.style.height = input.scrollHeight + "px";
  input.dispatchEvent(new Event("input"));          // sincroniza altura y botón de enviar
  draftReady = true;
}
input.addEventListener("input", saveDraft);
addEventListener("pagehide", saveDraft);            // al cerrar la pestaña, lo escrito no se pierde
// Arrastrar y soltar archivos en toda la ventana del chat (el cuadro de mensajes tiene su propio
// manejador: si él ya lo atendió, no se duplica). Pegar una imagen del portapapeles la adjunta.
let dragDepth = 0;
document.addEventListener("dragenter", (e) => {
  if (![...(e.dataTransfer?.types || [])].includes("Files")) return;
  e.preventDefault(); dragDepth++; document.body.classList.add("dropping");
});
document.addEventListener("dragover", (e) => { if (dragDepth) e.preventDefault(); });
document.addEventListener("dragleave", () => { if (--dragDepth <= 0) { dragDepth = 0; document.body.classList.remove("dropping"); } });
document.addEventListener("drop", (e) => {
  dragDepth = 0; document.body.classList.remove("dropping");
  if (e.defaultPrevented) return;                   // el cuadro de mensajes (u otro campo) ya lo gestionó
  e.preventDefault();
  if (e.dataTransfer?.files?.length) attachLocalFiles(e.dataTransfer.files);
});
input.addEventListener("paste", (e) => {
  const files = [...(e.clipboardData?.files || [])];
  if (files.length) { e.preventDefault(); attachLocalFiles(files); }
});
document.addEventListener("paste", (e) => {         // pegar fuera del cuadro (p. ej. tras hacer clic en la página)
  if (e.defaultPrevented || e.target.closest("input, textarea, [contenteditable=true], dialog")) return;
  const imgs = [...(e.clipboardData?.files || [])].filter((f) => (f.type || "").startsWith("image/"));
  if (imgs.length) { e.preventDefault(); attachLocalFiles(imgs); }
});
input.addEventListener("input", () => { input.style.height = "auto"; input.style.height = input.scrollHeight + "px"; });
// --- Dictado por voz ------------------------------------------------------------------------
// Graba en el navegador a WAV de 16 kHz (lo que usa Whisper, sin ffmpeg) y lo transcribe G3:
// con whisper.cpp local, con Groq/OpenAI, o —si no hay ninguno— con el reconocimiento del navegador.
const VOICE = { rec: null, timer: null };
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
function insertDictation(text) {
  text = (text || "").trim(); if (!text) { toast("No se entendió nada; prueba a hablar más cerca del micrófono"); return; }
  const a = input.selectionStart ?? input.value.length, b = input.selectionEnd ?? a, before = input.value.slice(0, a);
  const sep = before && !/\s$/.test(before) ? " " : "";
  input.value = before + sep + text + input.value.slice(b);
  const pos = (before + sep + text).length; input.setSelectionRange(pos, pos);
  input.dispatchEvent(new Event("input")); input.focus();
}
function micState(state, label) {
  const b = $("#mic-btn"); b.dataset.state = state || "";
  b.title = { rec: "Detener y transcribir (Esc cancela)", busy: "Transcribiendo…" }[state] || "Dictar (Ctrl+Mayús+Espacio) · clic derecho: configurar";
  let t = $("#mic-time");
  if (state === "rec") { if (!t) { t = h("span", { id: "mic-time", class: "mic-time" }); b.before(t); } t.textContent = label || "0:00"; }
  else if (state === "busy") { if (!t) { t = h("span", { id: "mic-time", class: "mic-time" }); b.before(t); } t.textContent = "Transcribiendo…"; }
  else t?.remove();
}
function encodeWav(chunks, rate) {
  const len = chunks.reduce((n, c) => n + c.length, 0), target = 16000, ratio = rate / target;
  const out = new Int16Array(Math.floor(len / ratio));
  const all = new Float32Array(len); let o = 0; for (const c of chunks) { all.set(c, o); o += c.length; }
  for (let i = 0; i < out.length; i++) {          // promedio de cada tramo: submuestreo sin aliasing grave
    const s = Math.floor(i * ratio), e = Math.min(len, Math.floor((i + 1) * ratio)); let acc = 0;
    for (let j = s; j < e; j++) acc += all[j];
    const v = Math.max(-1, Math.min(1, acc / Math.max(1, e - s))); out[i] = v < 0 ? v * 0x8000 : v * 0x7fff;
  }
  const buf = new ArrayBuffer(44 + out.length * 2), dv = new DataView(buf);
  const str = (p, s) => [...s].forEach((ch, i) => dv.setUint8(p + i, ch.charCodeAt(0)));
  str(0, "RIFF"); dv.setUint32(4, 36 + out.length * 2, true); str(8, "WAVEfmt "); dv.setUint32(16, 16, true);
  dv.setUint16(20, 1, true); dv.setUint16(22, 1, true); dv.setUint32(24, target, true); dv.setUint32(28, target * 2, true);
  dv.setUint16(32, 2, true); dv.setUint16(34, 16, true); str(36, "data"); dv.setUint32(40, out.length * 2, true);
  new Int16Array(buf, 44).set(out);
  return new Blob([buf], { type: "audio/wav" });
}
async function startRecording() {
  if (!navigator.mediaDevices?.getUserMedia) { toast("El micrófono sólo funciona en este mismo ordenador o con https.", 6000); return; }
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } }); }
  catch (e) { toast("No hay acceso al micrófono: " + (e.name === "NotAllowedError" ? "permiso denegado" : e.message), 6000); return; }
  const ac = new (window.AudioContext || window.webkitAudioContext)();
  const src = ac.createMediaStreamSource(stream), node = ac.createScriptProcessor(4096, 1, 1), chunks = [];
  node.onaudioprocess = (e) => chunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
  src.connect(node); node.connect(ac.destination);
  const t0 = Date.now();
  VOICE.rec = { stream, ac, node, src, chunks, rate: ac.sampleRate };
  micState("rec");
  VOICE.timer = setInterval(() => {
    const s = Math.floor((Date.now() - t0) / 1000);
    micState("rec", `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`);
    if (s >= 300) stopRecording(true);           // tope de 5 minutos
  }, 500);
}
async function stopRecording(send) {
  const r = VOICE.rec; if (!r) return;
  VOICE.rec = null; clearInterval(VOICE.timer);
  r.node.disconnect(); r.src.disconnect(); r.stream.getTracks().forEach((t) => t.stop()); r.ac.close();
  if (!send) { micState(""); return; }
  micState("busy");
  try {
    const res = await fetch("/api/voice/transcribe", { method: "POST", headers: { "Content-Type": "audio/wav" }, body: encodeWav(r.chunks, r.rate) });
    const j = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(j.detail || res.statusText);
    insertDictation(j.text);
  } catch (e) { toast(e.message, 7000); }
  finally { micState(""); }
}
function browserDictation() {
  const r = new SR(); r.lang = navigator.language || "es-ES"; r.interimResults = false;
  VOICE.sr = r; micState("rec", "Escuchando…");
  r.onresult = (e) => insertDictation([...e.results].map((x) => x[0].transcript).join(" "));
  r.onerror = (e) => {
    if (e.error === "no-speech" || e.error === "aborted") return toast("No se oyó nada");
    voiceSetupDialog();          // p. ej. la ventana de escritorio no trae reconocimiento: se ofrecen las otras opciones
  };
  r.onend = () => { VOICE.sr = null; micState(""); };
  r.start();
}
window.g3VoiceResult = async (base64Wav) => {
  try {
    const bin = atob(String(base64Wav || ""));
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    micState("busy");
    const fd = new FormData(); fd.append("audio.wav", new Blob([bytes], { type: "audio/wav" }), "audio.wav");
    const res = await fetch("/api/voice/transcribe", { method: "POST", body: fd });
    const j = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(j.detail || res.statusText);
    insertDictation(j.text);
  } catch (e) { toast(e.message, 7000); }
  finally { micState(""); }
};
async function toggleDictation() {
  if (window.G3Native?.recordStart) {                  // app Android: http://IP no es contexto seguro
    if (VOICE.native) { VOICE.native = false; micState("busy"); window.G3Native.recordStop(); }
    else { VOICE.native = true; micState("rec", "Grabando…"); window.G3Native.recordStart(); }
    return;
  }
  if (VOICE.rec) return stopRecording(true);
  if (VOICE.sr) return VOICE.sr.stop();
  if ($("#mic-btn").dataset.state === "busy") return;
  let st; try { st = await api("/api/voice"); } catch { st = { use: null }; }
  if (st.use === "local" || st.use === "cloud") return startRecording();
  if (SR && (st.use === "browser" || st.engine === "auto")) return browserDictation();
  voiceSetupDialog(st);
}
async function voiceSetupDialog(st) {
  st = st || await api("/api/voice");
  const body = h("div", { class: "voice-setup" });
  const dlg = h("dialog", { class: "export-dialog" }, h("h3", {}, "Dictado por voz"), body,
    h("div", { class: "row end" }, h("button", { class: "ghost", onclick: () => dlg.close() }, "Cerrar")));
  dlg.addEventListener("close", () => dlg.remove());
  const status = st.use === "local" ? `Listo: se transcribe en este ordenador con ${st.model}.`
    : st.use === "cloud" ? `Se transcribe con ${st.cloud} (el audio sale de tu ordenador). Descarga un modelo para hacerlo en local.`
    : "Aún no está configurado.";
  body.append(h("p", {}, status));
  if (st.binary) {
    body.append(h("p", { class: "muted" }, "Modelo de voz para usar en local (privado, sin Internet):"));
    for (const [name, desc] of Object.entries(st.models)) {
      const btn = h("button", { class: "export-opt", onclick: async () => {
        btn.disabled = true;
        try {
          const d = await api("/api/voice/setup", { method: "POST", body: { model: name } });
          const tick = setInterval(async () => {
            const all = await api("/api/hub/downloads"), x = all.find((y) => y.id === d.id);
            if (!x) return;
            btn.querySelector("small").textContent = x.status === "downloading" ? `Descargando… ${x.total ? Math.round(100 * x.done / x.total) : 0} %` : x.status === "done" ? "Listo" : x.status === "error" ? "Error: " + x.error : "Preparando…";
            if (["done", "error", "cancelled"].includes(x.status)) { clearInterval(tick); btn.disabled = false; if (x.status === "done") toast("Dictado listo: pulsa el micrófono y habla"); }
          }, 800);
        } catch (e) { toast(e.message, 6000); btn.disabled = false; }
      } }, h("b", {}, name.replace(/^ggml-|\.bin$/g, ""), name === st.model ? [" ", ico("check")] : null), h("small", {}, desc));
      body.append(btn);
    }
  } else {
    body.append(h("p", { class: "muted" }, "Para dictar en local hace falta whisper.cpp: viene incluido en la edición completa para Windows. " +
      "En Linux instálalo (whisper-cli) o indica su ruta en Ajustes."),
      h("p", { class: "muted" }, "También puedes usar Groq (tiene plan gratuito) u OpenAI: añade el proveedor y el dictado lo usará."),
      h("button", { class: "primary", onclick: () => { dlg.close(); providerDialog("groq"); } }, "Añadir Groq"));
  }
  document.body.append(dlg); dlg.showModal();
}
let micLongPress = null;
$("#mic-btn").addEventListener("pointerdown", (e) => {
  if (e.pointerType !== "touch") return;
  micLongPress = setTimeout(() => { micLongPress = null; voiceSetupDialog(); }, 600);
});
$("#mic-btn").addEventListener("pointerup", () => { if (micLongPress) { clearTimeout(micLongPress); micLongPress = null; } });
$("#mic-btn").addEventListener("pointercancel", () => { if (micLongPress) { clearTimeout(micLongPress); micLongPress = null; } });
$("#mic-btn").addEventListener("click", toggleDictation);
$("#mic-btn").addEventListener("contextmenu", (e) => { e.preventDefault(); voiceSetupDialog(); });   // clic derecho: configurar
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.code === "Space") { e.preventDefault(); toggleDictation(); }
  else if (e.key === "Escape" && VOICE.rec) { e.preventDefault(); stopRecording(false); toast("Dictado cancelado"); }
});

input.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !matchMedia("(pointer: coarse)").matches) {
    e.preventDefault();
    if (S.streaming) { enqueueComposer(); return; }   // mientras trabaja se puede seguir escribiendo: va a la cola
    $("#send-btn").click();
  } else if (e.key === "ArrowUp" && !input.value && !S.streaming && !e.isComposing) {
    // ↑ en el cuadro vacío: editar tu último mensaje (como en ChatGPT)
    const lastU = [...(S.conv?.messages || [])].reverse().find((m) => m.role === "user" && m.content);
    const el = lastU && $(`#messages .msg.user[data-id="${lastU.id}"]`);
    if (lastU && el && !el.querySelector(".edit-box")) { e.preventDefault(); editFrom(lastU, el); }
  }
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && S.streaming && !document.querySelector("dialog[open]")) {
    stopActive(); toast(queueFor().length ? "Detenido. Lo que está en cola espera a que lo envíes" : "Detenido");
  }
  if (e.key === "Tab" && e.shiftKey && document.activeElement === input) {  // Mayús+Tab: cambia el modo de permisos
    e.preventDefault();
    const m = $("#mode-select"), order = ["normal", "edits", "plan"];
    m.value = order[(order.indexOf(m.value) + 1) % order.length]; m.dispatchEvent(new Event("change"));
    toast("Modo: " + { normal: "Normal", edits: "Aceptar ediciones", plan: "Plan" }[m.value]);
  }
  if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === "o") { e.preventDefault(); setView(S.code ? "code" : "chat"); newChat(); }
  if (((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === "i")
      || ((e.ctrlKey || e.metaKey) && e.altKey && e.key.toLowerCase() === "t")) {
    e.preventDefault(); startTempChat();   // conversación temporal (en el navegador, Ctrl+Mayús+I puede abrir las herramientas)
  }
});
$("#send-btn").addEventListener("click", () => {
  if (S.streaming) {
    if (input.value.trim() || S.attachments.length) { enqueueComposer(); return; }   // hay algo escrito: a la cola
    stopActive(); return;
  }
  const text = input.value.trim();
  if (!text && !S.attachments.length) return;
  const att = S.attachments.map((a) => a.path);
  input.value = ""; input.style.height = "auto"; S.attachments = []; renderAttachments(); syncSendButton(); clearDraft();
  dispatchMessage(text, att);
});
// Envía un texto (con /comandos) y adjuntos
function dispatchMessage(text, att) {
  let outgoing = text;
  if (text.startsWith("/")) {
    const r = runSlash(text);
    if (r !== null) { if (!r) return; outgoing = r; }
  }
  send(outgoing, att);
}

// --- Cola de mensajes (como en Claude Code) ------------------------------------------------------
// Mientras la IA responde puedes seguir escribiendo: cada mensaje queda en la cola, a la vista, y se envía
// solo al terminar. «Enviar ahora» corta la respuesta en curso y lo manda ya; también se puede editar o quitar.
// La cola se guarda por conversación: si se cierra el móvil, lo escrito no se pierde.
const queueKey = (cid) => "queue:" + (cid || "_new");
function saveQueue() {
  for (const cid of [...new Set([null, ...S.queue.map(qConv)])]) {
    store.set(queueKey(cid), queueFor(cid));
  }
}
function loadQueue() {
  const saved = store.get(queueKey(S.convId), []);
  S.queue = Array.isArray(saved) ? saved.filter((q) => q && typeof q.text === "string") : [];
}
S.queue = [];
loadQueue();
const qConv = (q) => q.conv || q.live?.conv || null;
function queueFor(cid = S.convId) { return S.queue.filter((q) => qConv(q) === (cid || null) || (!qConv(q) && q.live && q.live === S.live && !cid)); }
function enqueueComposer() {
  const text = input.value.trim(), att = S.attachments.map((a) => a.path);
  if (!text && !att.length) return;
  S.queue.push({ id: Math.random().toString(36).slice(2), text, att, conv: S.convId || null, live: S.live });
  input.value = ""; input.style.height = "auto"; S.attachments = []; renderAttachments(); clearDraft();
  saveQueue(); renderQueue(); syncSendButton();
}
function renderQueue() {
  const box = $("#queue"), items = queueFor();
  box.classList.toggle("hidden", !items.length);
  box.replaceChildren(...items.map((q, i) => h("div", { class: "queue-item", "data-id": q.id },
    h("span", { class: "q-badge", title: "En cola" }, String(i + 1)),
    h("span", { class: "q-text", title: q.text }, q.text || "(sólo adjuntos)",
      q.att.length ? h("small", { class: "muted" }, ` · ${q.att.length} adjunto${q.att.length > 1 ? "s" : ""}`) : null),
    h("span", { class: "q-acts" },
      h("button", { class: "ghost small q-now", title: S.streaming ? "Detener la respuesta actual y enviar este mensaje ya" : "Enviar este mensaje",
        onclick: () => sendQueuedNow(q.id) }, ico("arrowUp"), S.streaming ? "Enviar ahora" : "Enviar"),
      h("button", { class: "icon-btn", title: "Editar (vuelve al cuadro de texto)", "aria-label": "Editar", onclick: () => {
        S.queue = S.queue.filter((x) => x !== q); saveQueue();
        input.value = q.text + (input.value ? "\n" + input.value : ""); input.dispatchEvent(new Event("input")); input.focus();
        for (const p of q.att) addAttachment(p);
        renderQueue(); syncSendButton();
      } }, ico("pencil")),
      h("button", { class: "icon-btn", title: "Quitar de la cola", "aria-label": "Quitar de la cola", onclick: () => { S.queue = S.queue.filter((x) => x !== q); saveQueue(); renderQueue(); } }, ico("x"))))));
}
function sendQueuedNow(id) {
  const q = S.queue.find((x) => x.id === id); if (!q) return;
  S.queue = [q, ...S.queue.filter((x) => x !== q)]; saveQueue();  // pasa la primera
  const ctrl = streamFor(qConv(q)) || (qConv(q) === S.convId ? S.streaming : null);
  if (ctrl) { ctrl.sendNow = true; stopStream(ctrl); }  // al cortarse, el final de send() la manda
  else { S.queue.shift(); renderQueue(); dispatchMessage(q.text, q.att); }
}
// Al acabar una respuesta: si no la paraste tú, se envía lo siguiente de la cola de esa conversación
function nextFromQueue(conv, ctrl) {
  const stopped = ctrl ? (ctrl.stoppedByUser && !ctrl.sendNow) : false;
  renderQueue();
  if (stopped || streamFor(conv) || S.convId !== conv) return;
  const q = queueFor(conv)[0]; if (!q) return;
  S.queue = S.queue.filter((x) => x !== q); saveQueue(); renderQueue();
  setTimeout(() => dispatchMessage(q.text, q.att), 150);
}
// El botón: «Parar» para detener; ↑ si hay algo escrito (se pone en cola)
function syncSendButton() {
  const b = $("#send-btn");
  if (!S.streaming) return;
  const typed = !!(input.value.trim() || S.attachments.length);
  b.innerHTML = ""; b.classList.toggle("stop", !typed);
  if (typed) b.append(ico("arrowUp")); else b.textContent = "Parar";
  b.title = typed ? "Poner en cola (se envía al terminar)" : "Detener";
}
input.addEventListener("input", syncSendButton);
input.addEventListener("input", () => { if (!S.convId && !S.attachments?.length) schedulePrewarm(); });

// --- Leer en voz alta (voces del sistema) --------------------------------------------------------
function plainForSpeech(md) {
  return md.replace(/```[\s\S]*?```/g, " (bloque de código) ").replace(/`([^`]+)`/g, "$1")
    .replace(/!\[[^\]]*\]\([^)]*\)/g, "").replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/^\s*[#>|-]+\s*/gm, "").replace(/[*_~]+/g, "").replace(/\|/g, ", ").replace(/\n{2,}/g, ". ").trim();
}
let speakingBtn = null;
function speak(text, btn) {
  const synth = window.speechSynthesis;
  if (speakingBtn) { synth.cancel(); const was = speakingBtn; speakingBtn.classList.remove("on"); speakingBtn = null; if (was === btn) return; }
  const u = new SpeechSynthesisUtterance(plainForSpeech(text || ""));
  const lang = (navigator.language || "es-ES").slice(0, 2);
  const voices = synth.getVoices().filter((v) => v.lang.toLowerCase().startsWith(lang));
  u.voice = voices.find((v) => /natural|neural|online/i.test(v.name)) || voices[0] || null;   // las voces «naturales» suenan mucho mejor
  u.lang = u.voice?.lang || navigator.language || "es-ES";
  u.onend = u.onerror = () => { btn.classList.remove("on"); if (speakingBtn === btn) speakingBtn = null; };
  speakingBtn = btn; btn.classList.add("on"); btn.title = "Detener lectura";
  synth.speak(u);
}

// Tiempo que el modelo local tardó en leer el contexto (stats.prompt_ms) y total de la conversación
function readingDetail(st) {
  const sec = (st.prompt_ms / 1000).toFixed(1);
  return `Lectura del contexto: ${fmtNum(st.prompt_tokens || 0)} tokens en ${sec} s` + (st.prompt_tokens_per_second ? ` (${st.prompt_tokens_per_second.toFixed(1)} tok/s)` : "");
}
// Lo que el servidor local reaprovechó de su caché (stats.cache_n) en vez de volver a leerlo
function fmtK(n) {
  n = Number(n) || 0;
  return n >= 1000 ? `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)} k` : String(n);
}
function cacheDetail(st) {
  return `Reaprovechado de la caché: ${fmtNum(st.cache_n || 0)} tokens`;
}
function readingTotalMs() {
  return (S.conv?.messages || []).reduce((t, x) => t + (Number(x.meta?.stats?.prompt_ms) || 0), 0);
}
// Registro de una respuesta: modelo, pasos, reintentos, avisos y tiempos (para entender qué pasó)
function showGenLog(m) {
  const meta = m.meta || {}, u = meta.usage || {}, st = meta.stats || {};
  const rows = (meta.log || []).map((l) => h("tr", {}, h("td", { class: "muted" }, `${l.t.toFixed(1)} s`), h("td", {}, l.text)));
  const text = [`Modelo: ${meta.model || "?"} (${meta.provider || "?"})`, `Tiempo total: ${meta.elapsed ?? "?"} s`,
    u.in || u.out ? `Tokens: ↑${u.in || 0} ↓${u.out || 0}` + (u.cost ? ` · ~$${u.cost.toFixed(4)}` : "") : "",
    st.tokens_per_second ? `Velocidad: ${st.tokens_per_second.toFixed(1)} tok/s` : "",
    st.prompt_ms >= 100 ? readingDetail(st) : "",
    st.cache_n > 0 ? cacheDetail(st) : "",
    st.prompt_ms >= 100 ? `Total leyendo en esta conversación: ${(readingTotalMs() / 1000).toFixed(1)} s` : "",
    ...(meta.log || []).map((l) => `${l.t.toFixed(1)} s  ${l.text}`)].filter(Boolean).join("\n");
  const dlg = h("dialog", { class: "export-dialog log-dialog" },
    h("h3", {}, "Detalles de la respuesta"),
    h("p", { class: "muted" }, `${meta.model || ""} · ${meta.elapsed ?? "?"} s` + (u.in || u.out ? ` · ↑${u.in || 0} ↓${u.out || 0} tokens` : "")
      + (st.tokens_per_second ? ` · ${st.tokens_per_second.toFixed(1)} tok/s` : "")),
    st.prompt_ms >= 100 ? h("p", { class: "muted" }, readingDetail(st) + " · Total leyendo en esta conversación: " + (readingTotalMs() / 1000).toFixed(1) + " s") : null,
    st.cache_n > 0 ? h("p", { class: "muted" }, cacheDetail(st)) : null,
    h("table", { class: "log-table" }, rows),
    h("div", { class: "row end" },
      h("button", { class: "ghost", onclick: () => copyText(text, "Registro copiado: pégalo donde quieras para revisarlo") }, ico("copy"), "Copiar"),
      h("button", { class: "primary", onclick: () => dlg.close() }, "Cerrar")));
  dlg.addEventListener("close", () => dlg.remove());
  document.body.append(dlg); dlg.showModal();
}

// Al acabar una respuesta: se trae la conversación guardada y sólo se cambian los mensajes nuevos (el del usuario y
// la respuesta) por su versión definitiva. Si algo no cuadra (resumen, ramas…), se repinta entera como antes.
async function finishInPlace(liveEl) {
  const cid = S.convId, old = S.conv?.messages || [];
  const lastSaved = (arr) => { for (let i = arr.length - 1; i >= 0; i--) if (arr[i].id) return arr[i]; return null; };
  let conv = await api(`/api/conversations/${cid}?limit=40`);
  // el final puede tardar un instante en guardarse: si lo más nuevo guardado sigue siendo lo que ya
  // teníamos, esperar un poco y volver a pedir (con ventanas, la longitud ya no sirve de señal)
  const olast = lastSaved(old), flast = lastSaved(conv.messages || []);
  if (!flast || (olast && flast.id === olast.id)) {
    await new Promise((r) => setTimeout(r, 300));
    conv = await api(`/api/conversations/${cid}?limit=40`);
  }
  if (S.convId !== cid) return;
  const box = $("#messages"), msgs = conv.messages || [];
  const fromBottom = box.scrollHeight - box.scrollTop - box.clientHeight;
  const same = old.length < msgs.length && old.every((m, i) => m.id === msgs[i].id && m.content === msgs[i].content);
  S.conv = conv;
  if (!same || !liveEl.isConnected) { renderMessages(); return; }
  // fuera lo provisional (el mensaje del usuario pintado con id 0 y la respuesta en curso); dentro lo guardado
  box.querySelectorAll(':scope > .msg[data-id="0"]').forEach((x) => x.remove());
  liveEl.remove();
  const frag = document.createDocumentFragment();
  msgs.slice(old.length).forEach((m, i) => frag.append(messageEl(m, old.length + i)));
  box.append(frag);
  if (fromBottom < 80) box.scrollTop = box.scrollHeight;
  if (S.view === "chat" || S.view === "code") $("#top-title").textContent = conv.title;
  renderConvList(); refreshChanges();
}

// --- Respuesta en curso sin tirones -------------------------------------------------------------
// Antes se reconstruía TODO (markdown completo, razonamiento, herramientas) en cada fotograma: con respuestas
// largas la página se trababa, no se podía seleccionar texto y el razonamiento abierto se cerraba solo.
// Ahora: el «armazón» (razonamiento, herramientas, avisos) sólo se rehace cuando cambia, y del texto sólo se
// vuelve a convertir el último párrafo; lo anterior queda fijo.
function liveView() {
  const stable = h("div", { class: "md-part" }), tail = h("div", { class: "md-part" });
  return { key: null, body: null, prefix: "", stable, tail, tailStart: 0,
    bubble: h("div", { class: "bubble cursor" }, stable, tail), thinkOpen: undefined };
}
function stableCut(body) {
  let cut = body.lastIndexOf("\n\n");
  while (cut > 0 && ((body.slice(0, cut).match(/^\s*```/gm) || []).length % 2)) cut = body.lastIndexOf("\n\n", cut - 1);
  return cut > 0 ? cut : 0;
}
function liveMd(v, body) {
  if (body === v.body) return false;
  v.body = body;
  const prefix = body.slice(0, stableCut(body));
  if (prefix !== v.prefix) {
    // Una línea en blanco cierra cualquier bloque (párrafo, lista, tabla, cita): lo nuevo se añade sin rehacer lo anterior
    if (v.prefix && prefix.startsWith(v.prefix)) v.stable.insertAdjacentHTML("beforeend", md(prefix.slice(v.prefix.length)));
    else v.stable.innerHTML = prefix ? md(prefix) : "";
    v.prefix = prefix;
  }
  v.tail.innerHTML = md(body.slice(prefix.length));
  return true;
}
const TOOL_LABELS = { run_command: "un comando", read_file: "una lectura", read_table: "una lectura", write_file: "una escritura", edit_file: "una edición",
  grep_files: "una búsqueda", list_dir: "un listado", web_search: "una búsqueda web", fetch_url: "una página", github: "GitHub",
  build_exe: "la compilación", delegate: "un ayudante", team_delegate: "un miembro del equipo", create_document: "un documento",
  open_file: "abrir un archivo",
  browser: "el navegador" };
function liveKey(content, reasoning, tools, extra) {
  const { body } = splitThink(content || "");
  // Sin valores que cambian a cada token o aviso (el razonamiento, la salida en vivo y la barra de lectura se
  // actualizan en su nodo): así no se rehace el mensaje entero mientras la IA trabaja y se conserva la selección.
  return JSON.stringify([!body,
    (tools || []).filter((t) => t.type !== "member_progress" && t.type !== "member_usage")
      .map((t) => [t.type, t.id, t.name, t.state, (t.result || "").length]),
    extra.todos, extra.compacted, extra.status, extra.route, extra.fallbacks.length,
    extra.files.length, extra.images.length, extra.teams.length, extra.cards.length, (extra.gallery || []).length,
    extra.reading]);
}
// Dónde empieza el texto que aún crece: tras la última tarjeta (cada tarjeta lleva la posición `at`).
function tailStart(tools) {
  let at = 0;
  for (const t of tools || []) if (t.type === "tool_call" && typeof t.at === "number") at = Math.max(at, t.at);
  return at;
}
// Texto de la barra de lectura, aparte para poder actualizarla en su nodo mientras se genera.
function readProgressText(pg) {
  const pct = Math.round(100 * pg.done / pg.total);
  const left = pg.ms && pg.done ? Math.round((pg.ms / pg.done) * (pg.total - pg.done) / 1000) : null;
  const leyendo = pg.what ? `Leyendo ${pg.what}` : "Leyendo el contexto…";
  return { pct, text: `${leyendo} ${pct} % · ${fmtNum(pg.done)} de ${fmtNum(pg.total)} tokens` + (left != null && left > 2 ? ` · ~${left < 90 ? left + " s" : Math.round(left / 60) + " min"}` : "") };
}
// Novedades que cambian a cada instante (razonamiento token a token, salida de un comando, barra de lectura):
// se actualizan en su nodo, sin recrear el mensaje. Así las filas de pasos ya pintadas no parpadean ni
// pierden la selección mientras la IA sigue trabajando. Devuelve false si falta algún nodo (se rehace una vez).
function liveSync(root, content, reasoning, extra) {
  let ok = true;
  const { think } = splitThink(content || "");
  const r = [reasoning, think].filter((x) => x && !piensaVacio(x)).join("\n");
  const pre = root.querySelector("details.thinking > pre");
  if (r && pre) pre.textContent = r;
  else if (r) ok = false;                        // el desplegable aún no existe: hay que crearlo
  const out = root.querySelector("pre.live-out");
  if (extra.liveOut) { if (out) out.textContent = extra.liveOut.slice(-4000); else ok = false; }
  const pg = extra.progress, activo = pg && pg.done < pg.total;
  const bar = root.querySelector(".read-progress");
  if (activo) {
    if (!bar) ok = false;
    else {
      const { pct, text } = readProgressText(pg);
      const txt = bar.querySelector(".rp-text");
      if (txt) txt.textContent = text;
      const fill = bar.querySelector(".rp-bar > span");
      if (fill) fill.style.width = pct + "%";
    }
  } else if (bar) bar.remove();
  return ok;
}
// Llegó el resultado de una herramienta: se actualiza su fila en el sitio (estado, spinner e informe) en vez de
// rehacer el mensaje. Devuelve false si alguna fila no se pudo actualizar (se rehace entonces, una vez).
function applyResults(root, extra) {
  const cola = extra.results || [];
  if (!cola.length) return true;
  extra.results = [];
  let ok = true;
  for (const ev of cola) {
    const node = root.querySelector(`[data-trow="run:${CSS.escape(String(ev.id || ev.name))}"]`);
    if (!node || node.dataset.ttool === "browser") { ok = false; continue; }   // su fila cambia de forma: se rehace
    if (DELEGATE_TOOLS.has(ev.name)) updateMemberRow(node, ev);
    else updateToolRow(node, ev.result);
  }
  root.querySelector("pre.live-out")?.remove();  // la salida en vivo de un comando termina con su resultado
  return ok;
}
function updateToolRow(node, result) {
  const failed = result != null && /^(Error|Bloqueado|El usuario ha denegado|Has repetido|Denegado)/.test(result);
  node.classList.remove("running");
  node.querySelector(".spinner")?.remove();
  if (failed) {
    node.classList.add("failed");
    const sum = node.querySelector("summary");
    if (sum && !sum.querySelector(".tool-err")) sum.append(h("span", { class: "tool-err" }, "error"));
  }
  if (result != null && !node.dataset.resultado) { node.dataset.resultado = "1"; node.append(h("pre", {}, result)); }
}
function updateMemberRow(node, ev) {
  const result = String(ev.result ?? "");
  const failed = /^(Error|Bloqueado|Denegado)/.test(result);
  const timeout = /sin respuesta en \d+ min|no pudo trabajar/.test(result);
  const state = timeout ? "timeout" : failed ? "failed" : "done";
  node.className = `tool member ${state}` + (failed ? " failed" : "");
  const mark = node.querySelector(".member-mark");
  if (mark) mark.replaceChildren(state === "timeout" ? ico("clock") : state === "failed" ? ico("x") : ico("check"));
  const bits = node.querySelector(".tool-arg");
  if (bits) bits.textContent = timeout ? "sin respuesta" : failed ? "falló" : "terminado";
  node.querySelector(".spinner")?.remove();
  if (ev.result != null && !node.dataset.resultado) { node.dataset.resultado = "1"; node.append(h("pre", { class: "member-report" }, ev.result)); }
}
// Actualiza sólo los contadores de espera (y su visibilidad) sin rehacer el mensaje.
function updateWaitText(root, content, reasoning, tools, extra) {
  const think = root.querySelector(".waiting.think-wait .wait-text");
  if (think) think.textContent = waitThinkText(extra);
  const step = root.querySelector(".waiting.step-wait");
  if (step) {
    const w = stepWaitText(tools, extra);
    step.style.display = w.show ? "" : "none";
    const txt = step.querySelector(".wait-text");
    if (txt) txt.textContent = w.text;
  }
}

// Un error no debe dejar la respuesta en blanco: queda en la conversación con su causa y un botón para reintentar
function showChatError(msg, retry = null, offline = null) {
  $("#chat-error")?.remove();
  const pe = providerError(msg);
  const card = h("div", { id: "chat-error", class: "chat-error" },
    h("div", { class: "ce-text" }, h("b", {}, "No se pudo completar la respuesta"), h("span", {}, pe.short),
      pe.mapped ? h("details", { class: "tech" }, h("summary", {}, "Detalles"), h("pre", {}, pe.detail)) : null),
    h("div", { class: "row" },
      h("button", { class: "ghost small", onclick: () => {
        card.remove();
        if (S.streaming) return;
        if (retry) {
          if (retry.text && input.value.trim() === retry.text.trim()) { input.value = ""; input.dispatchEvent(new Event("input")); }
          const keep = S.attachments.filter((a) => !retry.attachments.includes(a.path));
          if (keep.length !== S.attachments.length) { S.attachments = keep; renderAttachments(); }
          send(retry.text, retry.attachments);
        } else send("", [], true);
      } }, ico("retry"), "Reintentar"),
      offline?.model ? h("button", { class: "primary small", title: "Sin conexión con la nube: responde con un modelo de este equipo",
        onclick: () => {
          card.remove();
          if (S.streaming) return;
          S.modelOverride = { provider: "local", model: offline.model };   // sólo para este envío; no cambia tu selección
          if (retry) {
            if (retry.text && input.value.trim() === retry.text.trim()) { input.value = ""; input.dispatchEvent(new Event("input")); }
            const keep = S.attachments.filter((a) => !retry.attachments.includes(a.path));
            if (keep.length !== S.attachments.length) { S.attachments = keep; renderAttachments(); }
            send(retry.text, retry.attachments);
          } else send("", [], true);
        } }, "Responder con " + String(offline.model).replace(/\.gguf$/i, "")) : null,
      /modelo local|Modelos/i.test(msg) ? h("button", { class: "primary small", onclick: () => { card.remove(); setView("models"); } }, "Abrir Modelos") : null,
      h("button", { class: "ghost small", onclick: () => { card.remove(); retryWithNewModel(); } }, "Cambiar de modelo"),
      h("button", { class: "ghost small", onclick: () => { card.remove(); openDiagnostics(); } }, "Diagnosticar")));
  $("#messages").append(card); card.scrollIntoView({ block: "nearest" });
}
// Desde la tarjeta de error: al elegir el modelo nuevo, se relanza la última petición con él.
function retryWithNewModel() {
  S.retryAfterModel = true;
  toast("Elige el modelo con el que reintentar", 4000);
  openModelPicker();
}
// --- Stream resistente a cortes de red --------------------------------------------------------------
// La generación vive en el servidor; aquí sólo leemos eventos con su id y, si se corta la conexión,
// volvemos a enganchar desde el último id. La burbuja sigue ahí y las aprobaciones se vuelven a mostrar.
const sleepMs = (ms) => new Promise((r) => setTimeout(r, ms));
function waitVisible() {
  if (!document.hidden) return Promise.resolve();
  return new Promise((resolve) => {
    const off = () => { document.removeEventListener("visibilitychange", off); resolve(); };
    document.addEventListener("visibilitychange", off);
  });
}
async function pumpStream(response, st) {
  const reader = response.body.getReader(), dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let idx;
    while ((idx = buf.indexOf("\n\n")) >= 0) {
      const chunk = buf.slice(0, idx); buf = buf.slice(idx + 2);
      if (chunk.startsWith(":")) continue;                     // latido
      let id = null, data = null;
      for (const line of chunk.split("\n")) {
        if (line.startsWith("id:")) id = Number(line.slice(3).trim()) || id;
        else if (line.startsWith("data:")) data = line.slice(5);
      }
      if (data == null) continue;
      if (id != null) st.lastId = id;
      st.last = Date.now();
      st.event(JSON.parse(data));
    }
  }
}
async function followStream(response, cid, st, ctrl) {
  let res = response, delay = 1000;
  for (;;) {
    await pumpStream(res, st);
    if (st.gotDone || st.stopped || ctrl.signal.aborted) return;
    if (!cid) return;
    st.reconnecting(true);
    await waitVisible();                                       // en segundo plano no gastamos reintentos
    await sleepMs(delay);
    delay = Math.min(delay * 2, 60000);                        // 1, 2, 4, 8, 16, 32, 60 s…
    if (ctrl.signal.aborted) return;
    let r;
    try {
      r = await fetch(`/api/chat/${encodeURIComponent(cid)}/stream?after=${st.lastId}`, { signal: ctrl.signal });
    } catch (e) {
      if (e.name === "AbortError") return;
      continue;
    }
    if (r.status === 204) { st.reconnecting(false); return; }   // ya no hay ejecución/reciente
    if (!r.ok) continue;
    res = r;
  }
}
// Parar es la única forma de cancelar la generación: desconectar el stream nunca la cancela.
function stopActive() { stopStream(S.streaming); }
// Botón «Pensar»: razonamiento SÓLO para el próximo mensaje (al enviarlo se apaga). El estado inicial es el
// ajuste general (`local_thinking`); pulsarlo lo fuerza para el siguiente envío, sin cambiar el ajuste.
// Sólo se ve con modelo local (los de API no tienen el interruptor de razonamiento).
S.thinkOnce = null;   // null = seguir el ajuste general; true/false = forzado para el próximo mensaje
function thinkGeneral() { return !!S.settings?.local_thinking; }
function syncThinkBtn() {
  const b = $("#think-btn"); if (!b) return;
  const { provider } = S.modelOverride || currentModel();
  const local = provider === "local";
  b.classList.toggle("hidden", !local);
  const on = local && (S.thinkOnce === null ? thinkGeneral() : S.thinkOnce);
  b.classList.toggle("on", on);
  b.setAttribute("aria-pressed", on ? "true" : "false");
  b.title = "Pensar antes de responder (más lento, mejor en problemas difíciles)"
    + (on === thinkGeneral() ? "" : " · sólo este mensaje");
}
$("#think-btn").addEventListener("click", () => {
  S.thinkOnce = S.thinkOnce === null ? !thinkGeneral() : !S.thinkOnce;
  syncThinkBtn();
});
if (!S.settings) api("/api/settings").then((st) => { S.settings = st; syncThinkBtn(); }).catch(() => {});
syncThinkBtn();
// «think» sólo viaja en el cuerpo cuando difiere del ajuste general (el servidor ya aplica el ajuste por defecto)
function thinkBody() {
  return S.thinkOnce !== null && S.thinkOnce !== thinkGeneral() ? { think: S.thinkOnce } : {};
}
// Pre-lectura del adjunto (sólo modelo local): mientras escribes, el modelo ya procesa el adjunto para que, al enviar,
// sólo quede tu texto. Sin avisos ni errores visibles; se repite (con 500 ms de espera) cuando cambian los adjuntos.
let prewarmTimer = 0;
function schedulePrewarm() {
  clearTimeout(prewarmTimer);
  // Sin adjuntos sólo en un chat nuevo y una vez: deja leídas las instrucciones y herramientas (miles de tokens)
  // mientras escribes, para que el primer «Hola» no tenga que leerlas.
  const base = !S.attachments?.length;
  if (base && (S.convId || (S.prewarmKey && S.prewarmedBase === S.prewarmKey))) return;
  prewarmTimer = setTimeout(() => {
    try {
      const { provider, model } = S.modelOverride || currentModel();
      if (provider !== "local" || S.streaming) return;
      if (!S.convId && !S.prewarmKey) S.prewarmKey = Math.random().toString(36).slice(2, 12);
      if (base) S.prewarmedBase = S.prewarmKey;
      const body = { conversation_id: S.convId, attachments: (S.attachments || []).map((a) => a.path), provider, model,
        use_tools: $("#tools-toggle").checked, mode: $("#mode-select").value,
        profile: typeof profileValue === "function" ? profileValue() : null, prewarm_key: S.convId ? null : S.prewarmKey,
        ...thinkBody() };
      if (S.workdir !== undefined) body.workdir = S.workdir;
      if (S.system !== undefined) body.system = S.system;
      if (!S.convId && S.projectId) body.project_id = S.projectId;
      if (!S.convId) body.kind = space();
      if (!S.convId && S.temp) body.temporary = true;
      api("/api/chat/prewarm", { method: "POST", body }).catch(() => {});
    } catch { /* la pre-lectura nunca debe molestar */ }
  }, 500);
}

async function send(text, attachments, isContinue = false, attach = null) {
  $("#chat-error")?.remove();
  const { provider, model } = S.modelOverride || currentModel();
  S.modelOverride = null;
  const box = $("#messages");
  if (!S.conv?.messages?.length) { box.innerHTML = ""; $("#view-chat").classList.remove("is-empty"); $("#welcome-ideas")?.remove(); }
  if (!attach && (text || attachments.length)) {
    const um = { id: 0, role: "user", content: text, meta: { attachments: attachments.map((p) => ({ name: baseName(p), path: p })) } };
    box.append(messageEl(um));
  }
  const el = h("div", { class: "msg assistant" });
  el.append(h("div", { class: "bubble cursor" }));
  box.append(el); box.scrollTop = box.scrollHeight;
  // Respuesta en curso: si te vas a otra conversación y vuelves, se vuelve a mostrar y sigue escribiéndose
  const live = S.live = { el, conv: S.convId || null, isNew: !S.convId, space: space(), temp: !!S.temp,
    key: attach || S.convId || ("__new_" + Math.random().toString(36).slice(2)) };
  if (attach) live.conv = attach;
  S.lives.set(live.key, live);

  const ctrl = new AbortController();
  ctrl.live = live; ctrl.key = live.key; ctrl.provider = provider; ctrl.cid = attach || null;
  S.streams.set(ctrl.key, ctrl);
  S.streaming = ctrl;
  refreshSending();
  let content = "", reasoning = "", tools = [], errorMsg = null, raf = 0;
  const extra = { route: null, fallbacks: [], images: [], files: [], todos: [], teams: [], cards: [], gallery: [], t0: Date.now(), reading: attachments.length, results: [], structural: false };
  // Mientras no llegue nada, «Pensando… N s» (y la fase: leyendo adjuntos, conectando…) para que nunca parezca colgado
  const waitTick = setInterval(() => { if ((!content && !reasoning && !tools.length && !extra.progress) || (tools.length && extra.last && Date.now() - extra.last > 1500)) paint(); }, 1000);
  const view = liveView();
  const paint = () => {
    raf = 0;
    if (!el.isConnected) return;   // estás en otra conversación: se sigue recibiendo en segundo plano, sin pintar
    const stick = box.scrollHeight - box.scrollTop - box.clientHeight < 80;
    const key = liveKey(content, reasoning, tools, extra);
    // Sólo se rehace el mensaje con novedades estructurales (una fila nueva, un desplegable…). El resultado de
    // una herramienta y lo que cambia a cada instante se aplican en su sitio: las filas ya pintadas no se tocan.
    let estructural = key !== view.key;
    const filasOk = applyResults(el, extra);
    if (estructural && filasOk && !extra.structural) estructural = false;
    if (estructural || !liveSync(el, content, reasoning, extra)) {
      view.key = key;
      el.replaceChildren(assistantInner(content, reasoning, tools, true,
        { ...extra, liveBubble: view.bubble, thinkOpen: view.thinkOpen, onThinkToggle: (o) => { view.thinkOpen = o; } }));
      liveSync(el, content, reasoning, extra);
    } else view.key = key;
    extra.structural = false;
    const body = splitThink(content || "").body, ts = tailStart(tools);
    if (ts !== view.tailStart) {           // llegó una tarjeta: el texto anterior queda fijo y la burbuja sigue después
      view.tailStart = ts; view.body = null; view.prefix = "";
      view.stable.innerHTML = ""; view.tail.innerHTML = "";
    }
    liveMd(view, body.slice(ts));
    updateWaitText(el, content, reasoning, tools, extra);
    if (stick) box.scrollTop = box.scrollHeight;
  };
  // State que se pasa al lector de SSE: conserva el último id para reengancharse sin duplicar eventos.
  const streamState = {
    lastId: 0, last: 0, gotDone: false, stopped: false,
    reconnecting: (on) => { if (!streamState.gotDone) { extra.status = on ? "Reconectando…" : null; if (!raf) raf = setTimeout(() => requestAnimationFrame(paint), 0); } },
    event: (ev) => {
      extra.last = Date.now();
      const hereNow = !live.conv || live.conv === S.convId;
      // Novedades que cambian la estructura del mensaje (una fila nueva, un desplegable, una tarjeta…):
      // éstas sí rehacen el mensaje. Lo que sólo actualiza contenido se aplica en su sitio (ver paint).
      extra.structural = extra.structural
        || !["reasoning", "progress", "tool_output", "tool_result", "member_progress", "member_usage"].includes(ev.type);
      if (ev.type === "start") {
        live.conv = ev.conversation_id; ctrl.cid = live.conv; extra.reading = 0;
        if (live.key !== live.conv) {            // la conversación nueva ya tiene id: se registra con él
          if (S.lives.get(live.key) === live) S.lives.delete(live.key);
          live.key = live.conv; S.lives.set(live.key, live);
          if (S.streams.get(ctrl.key) === ctrl) S.streams.delete(ctrl.key);
          ctrl.key = live.conv; S.streams.set(ctrl.key, ctrl);
        }
        for (const q of S.queue) if (!q.conv && q.live === live) q.conv = live.conv;
        saveQueue();
        if (!S.convId && live.isNew) { S.convId = ev.conversation_id; store.set(convKey(live.space), S.convId); }
        loadConversations();
      }
      else if (ev.type === "resume") { content = ev.text || ""; extra.status = null; extra.progress = null; }
      else if (ev.type === "content") { content += ev.text; extra.status = null; extra.progress = null; }
      else if (ev.type === "reasoning") { reasoning += ev.text; extra.progress = null; }
      else if (ev.type === "progress") { extra.progress = ev; extra.status = null; }
      else if (ev.type === "tool_output") { extra.liveOut = (extra.liveOut || "") + ev.text; if (S.code && hereNow) { const t = $("#ctab-term"); if (t) renderCodePanel({ tools, todos: extra.todos, liveOut: extra.liveOut }); } }
      else if (ev.type === "tool_call" || ev.type === "tool_result") {
        tools.push(ev); extra.progress = null;
        if (ev.type === "tool_result") { extra.results.push(ev); extra.liveOut = ""; if (ev.name === "app_settings" || ev.name === "request_folder_access") S.settings = null; }
      }
      else if (ev.type === "member_progress" || ev.type === "member_usage") { tools.push(ev); extra.progress = null; }
      else if (ev.type === "approval") { tools.push(ev); notifyApproval(ev, live.conv || ctrl.cid || S.convId); }
      else if (ev.type === "approval_result") {
        const a = tools.find((t) => t.id === ev.id);
        if (a) a.state = ev.approved ? "approved" : (ev.timed_out ? "expired" : "denied");
      }
      else if (ev.type === "route") extra.route = ev;
      else if (ev.type === "status") extra.status = ev.text;
      else if (ev.type === "image") extra.images.push(ev.path);
      else if (ev.type === "images") extra.gallery = (extra.gallery || []).concat(ev.items || []);   // show_images
      else if (ev.type === "todos") extra.todos = ev.items;
      else if (ev.type === "retract") { if (content.endsWith(ev.text)) content = content.slice(0, content.length - ev.text.length); }
      else if (ev.type === "file") extra.files.push(ev.path);
      else if (ev.type === "team_proposal") extra.teams.push(ev.team);
      else if (ev.type === "option_cards") extra.cards.push(...[].concat(ev.cards || []));
      else if (ev.type === "model_change") applyModelChoice(ev.value);
      else if (ev.type === "compacted") extra.compacted = ev.messages;
      else if (ev.type === "route_fallback") extra.fallbacks.push(ev.message);
      else if (ev.type === "budget") toast(ev.pct >= 100 ? `Has superado tu límite mensual (${ev.cost} de ${ev.limit} $)` : `Gasto del mes: ${ev.pct}% de tu límite (${ev.cost} de ${ev.limit} $)`, 7000, ev.pct >= 100 ? "warn" : "info");
      else if (ev.type === "error") { errorMsg = ev.message; streamState.offline = ev.offline_fallback || null; }
      else if (ev.type === "done") { streamState.gotDone = true; streamState.stopped = !!ev.stopped; streamState.reconnecting(false); }
      if (S.code && hereNow && (ev.type === "tool_call" || ev.type === "tool_result" || ev.type === "todos")) {
        renderCodePanel({ tools, todos: extra.todos }); if (ev.type === "tool_result") refreshChanges();
      }
      // Un repintado por fotograma como mucho (y menos en respuestas enormes, donde el último párrafo pesa más)
      if (!raf) raf = setTimeout(() => requestAnimationFrame(paint), content.length > 30000 ? 120 : 0);
    },
  };
  const thinkSent = S.thinkOnce;   // para devolvérselo al botón si el envío falla antes de empezar
  const reasoningSent = S.reasoningOnce || "";
  try {
    const body = { conversation_id: S.convId, message: text, attachments, provider, model,
      use_tools: $("#tools-toggle").checked, continue: isContinue,
      mode: $("#mode-select").value, ...thinkBody() };
    S.thinkOnce = null;   // «Pensar» era sólo para este mensaje: se apaga al enviarlo
    syncThinkBtn();
    if (S.reasoningOnce) body.reasoning_effort = S.reasoningOnce;
    S.reasoningOnce = "";   // el esfuerzo elegido era sólo para este mensaje: vuelve a «Según ajustes»
    if (typeof syncReasoningSelect === "function") syncReasoningSelect();
    body.profile = typeof profileValue === "function" ? profileValue() : null;
    if (S.workdir !== undefined) body.workdir = S.workdir;
    if (S.system !== undefined) body.system = S.system;
    if (!S.convId && S.projectId) body.project_id = S.projectId;
    if (!S.convId && S.convTeam) body.team_id = S.convTeam;
    if (!S.convId) body.kind = space();
    if (!S.convId && S.temp) body.temporary = true;
    if (!S.convId && S.prewarmKey) body.prewarm_key = S.prewarmKey;
    S.prewarmKey = null;
    let r;
    if (attach) {
      r = await fetch(`/api/chat/${encodeURIComponent(attach)}/stream?after=0`, { signal: ctrl.signal });
    } else {
      r = await fetch("/api/chat", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body), signal: ctrl.signal });
    }
    if (r.status === 401) { showLogin(); throw new Error("No autorizado"); }
    if (r.status === 204) { if (attach) return; throw new Error("No hay respuesta en curso"); }
    if (!r.ok) {
      let j = {};
      try { j = await r.json(); } catch { /* respuesta sin JSON */ }
      if (r.status === 402 && j.budget_stop) {
        budgetStopDialog(j.detail).then((ok) => { if (ok) toast("Pulsa enviar otra vez para continuar.", 5000); }).catch(() => {});
      }
      throw new Error(j.detail || r.statusText);
    }
    ctrl.cid = attach || live.conv || r.headers.get("X-Conversation-Id") || S.convId;
    await followStream(r, ctrl.cid, streamState, ctrl);
  } catch (e) {
    if (e.name !== "AbortError") errorMsg = e.message;
  } finally {
    clearInterval(waitTick);
    if (S.streaming === ctrl) S.streaming = null;   // sólo se limpia si este stream era el de la conversación abierta
    if (S.streams.get(ctrl.key) === ctrl) S.streams.delete(ctrl.key);
    if (S.lives.get(live.key) === live) S.lives.delete(live.key);
    if (live.conv && live.conv !== live.key && S.lives.get(live.conv) === live) S.lives.delete(live.conv);
    refreshSending();
    if (S.live === live) S.live = null;
    const here = !!live.conv && S.convId === live.conv;
    // Falló antes de empezar (4xx, red): el texto y los adjuntos vuelven al cuadro, como en ChatGPT/Claude.
    const earlyFailure = !!errorMsg && !streamState.gotDone && !streamState.stopped && !streamState.lastId
      && !attach && !isContinue && (!!text || attachments.length > 0);
    if (earlyFailure) {
      if ((here || !live.conv) && text && !input.value.trim()) { input.value = text; input.dispatchEvent(new Event("input")); }  // P11: chat nuevo sin arrancar: el texto también vuelve al cuadro
      for (const p of attachments) if (!S.attachments.some((a) => a.path === p)) S.attachments.push({ path: p, name: baseName(p) });
      if (attachments.length) renderAttachments();
      if (thinkSent !== null) S.thinkOnce = thinkSent;   // tampoco llegó a salir: el botón vuelve a su estado
      syncThinkBtn();
      if (reasoningSent) { S.reasoningOnce = reasoningSent; if (typeof syncReasoningSelect === "function") syncReasoningSelect(); }
      syncSendButton();
    }
    if (!here && live.temp && live.conv) discardTemp(live.conv);   // temporal que terminó fuera de la vista: se borra
    if (live.temp && live.conv && PENDING_TEMP.has(live.conv)) discardTemp(live.conv);   // saliste a mitad: se borra ahora
    if (here) {
      const wd = S.workdir; await finishInPlace(el).catch(() => openConversation(S.convId).catch(() => {})); S.workdir = wd;
      const cards = $$("#messages .msg.assistant:last-child .art-card");   // la IA acaba de crear una página o diagrama: se muestra al lado
      if (cards.length && !isMobile()) openArtifactCard(cards[cards.length - 1]);
    } else {
      el.remove();
      loadConversations();
      if (live.conv && !PENDING_DELETE.has(live.conv)) {   // terminó mientras mirabas otra conversación: aviso con enlace
        const title = (convCache.find((c) => c.id === live.conv) || {}).title || "otra conversación";
        toast(errorMsg ? `No se pudo completar la respuesta en «${title}»` : `Respuesta lista en «${title}»`, 6000);
      }
    }
    if (errorMsg && (here || !live.conv)) showChatError(errorMsg, earlyFailure ? { text, attachments } : null, streamState.offline || null);
    const secs = Math.round((Date.now() - extra.t0) / 1000);
    if ((document.hidden || !document.hasFocus()) && (errorMsg || secs >= 20)) {
      systemNotify(errorMsg ? "G3: no se pudo responder" : "G3 ha respondido",
        errorMsg || plainForSpeech(content).slice(0, 180) || "La respuesta está lista", live.conv);
    }
    refreshContext(); refreshUsage(true);
    for (const q of S.queue) if (!q.conv && q.live === live) q.conv = live.conv;   // la conversación ya tiene id
    nextFromQueue(live.conv, ctrl);
  }
}

// Avisos cuando estás en otra ventana o app: en Android, notificación del sistema (puente G3Notify);
// en el navegador, la API de notificaciones. En la app de escritorio, aviso nativo de Windows.
function systemNotify(title, body, cid = null) {
  try {
    fetch("/api/notify", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title, body, cid }) }).catch(() => {});
  } catch { /* sin red */ }
  if (window.G3Notify) { try { window.G3Notify.notify(title, body); } catch { /* */ } return; }
  if ("Notification" in window && Notification.permission === "granted") new Notification(title, { body });
}
function notifyApproval(ev, cid = null) {
  const other = !!(cid && S.convId && cid !== S.convId);
  const what = ev.name + ": " + (ev.args?.command || ev.args?.path || ev.args?.url || "");
  if (other) {
    // Estás viendo OTRA conversación: aviso global con «Ir» (si no, sólo te enterarías al volver a ella)
    const title = (convCache.find((c) => c.id === cid) || {}).title || "otra conversación";
    toast(h("span", {}, `La IA pide permiso en «${title}» · `,
      h("button", { class: "ghost small", onclick: () => openConversation(cid).catch(() => {}) }, "Ir")), 20000, "warn");
    systemNotify("G3 necesita tu permiso", what, cid);
    return;
  }
  if (document.hidden || !document.hasFocus()) systemNotify("G3 necesita tu permiso", what, cid);
}
document.addEventListener("click", () => {
  if (window.G3Notify) { try { window.G3Notify.requestPermission(); } catch { /* */ } }
  else if ("Notification" in window && Notification.permission === "default") Notification.requestPermission().catch(() => {});
}, { once: true });

// «Compartir con G3» (Android): llega texto y/o archivos; se dejan en el cuadro sin enviar
window.g3Share = async ({ text = "", files = [] } = {}) => {
  setView("chat"); newChat();
  if (text) { input.value = text; input.dispatchEvent(new Event("input")); }
  if (files.length) {
    toast(`Subiendo ${files.length} archivo${files.length > 1 ? "s" : ""}…`);
    const list = files.map((f) => {
      const bin = atob(f.data), bytes = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      return new File([bytes], f.name, { type: f.mime });
    });
    const res = await uploadFiles(list, await uploadsDir());
    res.forEach((r) => addAttachment(r.path));
    if (!text) { input.value = res.length > 1 ? "Revisa estos archivos" : "Revisa este archivo"; input.dispatchEvent(new Event("input")); }
  }
  input.focus();
};

// --- Propuesta de equipo de la IA: tarjeta con el organigrama y botón para guardarla ---------------------
function teamModelLabel(v) {
  const m = (typeof MS !== "undefined" && MS.catalog || []).find((x) => x.value === v);
  if (m) return { name: shortModel(m), group: m.group };
  const [p, ...rest] = String(v).split("::");
  return p === "local" ? { name: "Modelo local", group: "Este ordenador" } : { name: rest.join("::") || v, group: p };
}
function teamProposalCard(t, msgId) {
  const card = h("div", { class: "team-prop", "data-id": t.id });
  const draw = () => {
    card.innerHTML = "";
    const saved = t.saved_as;
    card.append(h("div", { class: "tp-head" },
      h("span", { class: "tp-ico" }, ico("users")),
      h("div", { class: "grow" }, h("small", { class: "muted" }, "Propuesta de equipo"), h("b", {}, t.name),
        t.purpose ? h("div", { class: "muted small" }, t.purpose) : null),
      saved ? h("span", { class: "tp-saved" }, ico("check"), "Guardado") : null));
    card.append(h("div", { class: "tp-dir" }, h("b", {}, "G3 · director"), h("small", { class: "muted" }, t.director || "El modelo que elijas en el chat reparte el trabajo y revisa lo que le devuelven.")));
    card.append(h("div", { class: "tp-members" }, t.members.map((m) => {
      const ml = teamModelLabel(m.model);
      return h("div", { class: "tp-mem" },
        h("div", { class: "tp-mem-head" }, h("span", { class: "tp-mico" }, ico(m.model.startsWith("local::") ? "cpu" : "globe")), h("b", {}, m.name),
          m.tools === "read" ? h("span", { class: "tp-badge", title: "Puede leer archivos, la web y el correo (sin modificar nada)" }, "lee") : null),
        h("div", { class: "tp-model", title: m.model }, ml.name, h("small", { class: "muted" }, " · " + ml.group)),
        h("div", { class: "tp-role" }, m.role || ""),
        m.why ? h("div", { class: "tp-why muted" }, m.why) : null);
    })));
    const acts = h("div", { class: "tp-acts" });
    const save = async (projectId) => {
      try {
        const r = await api("/api/teams/from-proposal", { method: "POST", body: { team: t, message_id: msgId || null, project_id: projectId || null } });
        t.saved_as = r.team.id; if (projectId) t.project_id = projectId;
        if (typeof TEAM !== "undefined") { TEAM.all = null; TEAM.data = null; TEAM.dirty = false; }
        toast(projectId ? `Equipo «${r.team.name}» guardado y asignado al proyecto` : `Equipo «${r.team.name}» guardado. Asígnalo a un proyecto o úsalo desde Equipo.`, 6000);
        draw();
      } catch (e) { toast(e.message, 6000); }
    };
    if (!saved) acts.append(h("button", { class: "primary small", onclick: () => save() }, ico("check"), "Guardar equipo"));
    const projs = (typeof PJ !== "undefined" && PJ.list) || [];
    if (projs.length && !t.project_id) {
      const sel = h("select", { class: "small", "aria-label": "Proyecto" }, h("option", { value: "" }, "Asignar a un proyecto…"), projs.map((p) => h("option", { value: p.id }, p.name)));
      sel.value = S.projectId && projs.some((p) => p.id === S.projectId) ? S.projectId : "";
      acts.append(sel, h("button", { class: "ghost small", onclick: () => sel.value ? save(sel.value) : toast("Elige un proyecto") }, saved ? "Asignar" : "Guardar y asignar"));
    } else if (t.project_id) acts.append(h("span", { class: "muted small" }, "Asignado a «" + ((projs.find((p) => p.id === t.project_id) || {}).name || "un proyecto") + "»"));
    acts.append(h("button", { class: "ghost small", onclick: () => openProposalInTeam(t) }, saved ? "Ver en Equipo" : "Retocar en Equipo"));
    card.append(acts);
  };
  draw();
  return card;
}
async function openProposalInTeam(t) {
  if (TEAM.dirty && !(await uiConfirm("Hay cambios sin guardar en la sección Equipo. ¿Descartarlos?", { aceptar: "Descartar" }))) return;
  TEAM.dirty = false; TEAM.data = null;
  setView("team");
  await loadTeam();
  if (t.saved_as && TEAM.all?.saved?.some((x) => x.id === t.saved_as)) { selectTeam(t.saved_as, true); return; }
  selectTeam("new", true);
  TEAM.data.name = t.name;
  TEAM.data.members = t.members.map((m) => ({ id: m.id, name: m.name, role: m.role, model: m.model, tools: m.tools }));
  drawTeamBar(); drawTeam();
}

// --- Tarjetas con botones (lote 20b): propuestas de la IA y resultados de manage_models -------------------
// Pulsar un botón ES la confirmación de esa acción concreta: el servidor ejecuta lo guardado en la tarjeta.
function optionCardsRow(cards, msgId) {
  return h("div", { class: "opt-cards", role: "group", "aria-label": "Opciones propuestas por la IA" },
    cards.map((c) => optionCard(c, msgId)));
}
function optionCard(c, msgId) {
  const card = h("div", { class: "opt-card" + (c.chosen ? " chosen" : ""), "data-card": c.id });
  const draw = () => {
    card.innerHTML = "";
    if (c.chosen) card.classList.add("chosen"); else card.classList.remove("chosen");
    card.append(h("div", { class: "tp-head" },
      h("span", { class: "tp-mico" }, ico(c.kind === "models" ? "cube" : "flask")),
      h("div", { class: "grow" },
        h("b", {}, c.title || ""),
        c.subtitle ? h("div", { class: "muted small" }, c.subtitle) : null)));
    if ((c.badges || []).length) card.append(h("div", { class: "opt-badges" },
      c.badges.map((b) => h("span", { class: "tp-badge" }, b))));
    if ((c.bullets || []).length) card.append(h("ul", { class: "opt-bullets" },
      c.bullets.map((b) => h("li", {}, b))));
    const acts = h("div", { class: "tp-acts" });
    const activeDl = c.download && c.download.status !== "done";
    for (const b of c.buttons || []) {
      const dl = activeDl && b.args && b.args.action === "download" && b.args.repo === c.download.repo;
      if (c.chosen && !dl) {   // ya se eligió: las demás opciones quedan atenuadas y sin función
        acts.append(h("span", { class: "opt-btn-done" }, b.label));
        continue;
      }
      if (dl) {   // estado en vivo: «Descargando…» (el sondeo añade el porcentaje); pulsarlo ya no hace nada
        acts.append(h("span", { class: "opt-downloading tp-badge", "data-btn": b.id }, "Descargando…"));
        continue;
      }
      acts.append(h("button", {
        class: (b.tool ? "primary" : "ghost") + " small", title: b.show || b.label,
        "data-btn": b.id, onclick: () => chooseCardOption(c, b, msgId, draw),
      }, ico(b.tool ? "bolt" : "chat"), b.label));
    }
    // En propuestas de la IA, lo que hará cada botón de acción se ve SIEMPRE (en móvil no hay «hover»).
    if (c.kind === "options" && !c.chosen) {
      const shows = (c.buttons || []).filter((b) => b.tool && b.show);
      if (shows.length) card.append(h("div", { class: "opt-show muted small" },
        shows.map((b) => h("div", {}, ico("bolt"), " ", b.label + ": " + b.show))));
    }
    if (c.chosen) acts.append(h("span", { class: "tp-saved" }, ico("check"), "Elegiste: " + (c.chosen.label || "")));
    card.append(acts);
  };
  draw();
  return card;
}
async function chooseCardOption(c, b, msgId, redraw) {
  if (!msgId) { toast("Espera a que termine la respuesta para elegir.", 5000); return; }
  if (S.streaming && b.reply) { toast("Espera a que termine la respuesta.", 5000); return; }
  try {
    const r = await api("/api/chat/card-action", { method: "POST",
      body: { message_id: msgId, card_id: c.id, button_id: b.id } });
    if (r.confirm_required) {   // «Borrar» fuera de Control total o aviso fuerte: confirmación aparte, en la propia tarjeta
      const sure = h("span", { class: "opt-confirm" }, `¿Seguro? ${r.what || ""} `,
        h("button", { class: "primary small", onclick: async () => {
          try {
            const r2 = await api("/api/chat/card-action", { method: "POST",
              body: { message_id: msgId, card_id: c.id, button_id: b.id, confirm: true } });
            c.chosen = { button: b.id, label: b.label }; redraw();
            toast(r2.result || "Hecho", 6000);
          } catch (e) { toast(e.message, 6000); }
        } }, b.label === "Borrar" ? "Sí, borrar" : "Sí, continuar"),
        h("button", { class: "ghost small", onclick: () => { sure.remove(); } }, "Cancelar"));
      sure.querySelectorAll("button")[0].classList.add("opt-danger");
      (cardOf(c) || document.querySelector(`[data-card="${c.id}"]`))?.append(sure);
      return;
    }
    c.chosen = { button: b.id, label: b.label }; redraw();
    if (r.download) {   // el botón cambia en vivo: Descargando… → el sondeo añade el porcentaje
      c.download = { ...r.download, status: r.download.status || "downloading" }; redraw();
      DOWNLOADING_CARDS.set(c.id, r.download.repo); startCardsPoll();
    }
    if (r.model) applyModelChoice(r.model);
    if (r.result && /^(Error|Bloqueado|Denegado)/.test(r.result)) toast(r.result, 7000);
  } catch (e) { toast(e.message, 7000); }
}
function cardOf(c) { return document.querySelector(`[data-card="${c.id}"]`); }
// Descargas empezadas desde tarjetas: id de tarjeta → repo. El sondeo actualiza el porcentaje en vivo.
const DOWNLOADING_CARDS = new Map();
// Sondeo ligero mientras haya tarjetas descargando: «Descargando 45 %» y, al acabar, se quita el estado.
let cardsPollTimer = null;
function startCardsPoll() {
  if (cardsPollTimer) return;
  cardsPollTimer = setInterval(async () => {
    if (!DOWNLOADING_CARDS.size) { clearInterval(cardsPollTimer); cardsPollTimer = null; return; }
    let dls = null;
    try { dls = await api("/api/hub/downloads"); } catch { return; }   // sin conexión: se reintenta
    for (const [cardId, repo] of [...DOWNLOADING_CARDS]) {
      const el = document.querySelector(`[data-card="${cardId}"]`);
      const d = (dls || []).find((x) => x.repo === repo && x.status !== "done" && x.status !== "error"
        && x.status !== "cancelled");
      if (!el || !d) { DOWNLOADING_CARDS.delete(cardId); continue; }
      const btn = el.querySelector(".opt-downloading");
      if (btn) btn.textContent = `Descargando ${d.total ? Math.round(100 * (d.done || 0) / d.total) : 0} %…`;
    }
  }, 1500);
}
// La IA (o un botón) cambió el modelo: mismo efecto que tocar el selector (sin cambiar el comportamiento).
function applyModelChoice(value) {
  if (!value) return;
  store.set("model", value);
  const sel = $("#model-select");
  if (sel && [...sel.options].some((o) => o.value === value)) { sel.value = value; updateFavButton(); }
  setTimeout(() => { if (typeof refreshContext === "function") refreshContext(); }, 0);
}
