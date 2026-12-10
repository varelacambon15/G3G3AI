// G3 · Tareas, Equipo, «Comprobar todo», asistente inicial y medidor de contexto.
function taskModelShort(t) {
  const v = `${t.provider || "local"}::${t.model || ""}`;
  const cat = (typeof MS !== "undefined" && MS.catalog) ? MS.catalog : [];
  const m = cat.find((x) => x.value === v);
  if (m && typeof shortModel === "function") return shortModel(m);
  if ((t.provider || "") === "auto") return "Auto";
  if ((t.provider || "") === "local" || !t.provider) return "Modelo local";
  return (t.model || "").split("/").pop() || t.model || "";
}
// Nombre corto del modelo + proveedor (sin el «provider · model» crudo)
function taskModelLabel(t) {
  const v = `${t.provider || "local"}::${t.model || ""}`;
  const cat = (typeof MS !== "undefined" && MS.catalog) ? MS.catalog : [];
  const m = cat.find((x) => x.value === v);
  const short = taskModelShort(t);
  if ((t.provider || "local") === "local" || (t.provider || "") === "auto") return short;
  return `${short} · ${(m && m.group) || t.provider}`;
}
// Parte 3/8 de la interfaz: se cargan en orden y comparten el ámbito global.
// --- Tareas programadas ---------------------------------------------------------------------
const fmtWhen = (ts) => ts ? new Date(ts * 1000).toLocaleString(undefined, { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "—";
const RUN_ST = { ok: ["check", "ok"], error: ["x", "bad"], denied: ["alert", "warn"], skipped: ["skip", "muted"],
                 timeout: ["clock", "bad"], interrupted: ["retry", "bad"], running: ["play", "muted"] };
const RUN_TXT = { ok: "Terminada", error: "Falló", denied: "Denegada", skipped: "Saltada",
                  timeout: "Tiempo agotado", interrupted: "Interrumpida", running: "En curso" };
const RUN_BAD = ["error", "denied", "timeout", "skipped", "interrupted"];
const fmtDur = (sec) => {
  if (!(sec >= 0)) return "";
  const s = Math.round(sec);
  return s >= 3600 ? `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min` : s >= 60 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${s} s`;
};
const fmtCost = (c) => (c > 0 ? ` · ${c.toFixed(4)} $` : "");
function updateTaskBadge(n) {
  const b = $("#tasks-badge");
  if (!b) return;
  b.textContent = n > 99 ? "99+" : String(n);
  b.classList.toggle("hidden", !n);
}
function taskRunRow(r) {
  const [mark] = RUN_ST[r.status] || ["•"];
  const dur = r.finished && r.started ? fmtDur(r.finished - r.started) : "";
  return h("div", { class: "task-run " + (RUN_ST[r.status] || ["", "muted"])[1] },
    h("span", { class: "run-ico" }, ico(mark)), " ",
    h("span", { class: "muted" }, fmtWhen(r.finished || r.started)), " ",
    h("span", { class: "grow" }, r.summary || RUN_TXT[r.status] || r.status),
    h("span", { class: "muted" }, (dur ? " · " + dur : "") + fmtCost(r.cost || 0) + (r.manual ? " · manual" : "")
      + (r.denied_count ? ` · ${r.denied_count} permiso${r.denied_count === 1 ? "" : "s"} denegado${r.denied_count === 1 ? "" : "s"}` : "")),
    r.conv_id ? h("button", { class: "ghost small", onclick: async () => { setView("chat"); await openConversation(r.conv_id); } }, "Ver") : null);
}
async function runTask(t) {
  const r = await api(`/api/tasks/${t.id}/run`, { method: "POST" }).catch((e) => ({ ok: false, error: e.message }));
  if (r && r.ok === false) toast(r.error || "No se pudo ejecutar", 6000);   // p. ej. «Ya se está ejecutando»
  else { toast("Ejecutando…"); setTimeout(loadTasks, 800); }
}
async function loadTasks() {
  if (typeof renderTaskModelSelect === "function") renderTaskModelSelect();
  const box = $("#task-list");
  if (!box.children.length) box.replaceChildren(skeleton(3));   // primera carga: esqueleto
  try {
    const { tasks, unseen_failures } = await api("/api/tasks");
    box.innerHTML = "";
    S.taskSeen = S.taskSeen || {};
    if (S.view === "tasks") {
      api("/api/tasks/seen", { method: "POST" }).catch(() => {});   // abrir Tareas limpia el aviso
      updateTaskBadge(0);
    } else {
      updateTaskBadge(unseen_failures || 0);
    }
    renderTaskTemplates(tasks.length > 0);
    if (!tasks.length) box.append(h("div", { class: "empty-box" }, ico("clock", "empty-ico"),
      h("p", {}, "Aún no hay tareas programadas. Crea la primera y el agente trabajará solo a la hora que elijas."),
      h("button", { class: "primary small", onclick: () => {
        const f = $("#task-form"); f?.scrollIntoView({ behavior: "smooth", block: "start" }); f?.elements?.name?.focus();
      } }, ico("plus"), "Nueva tarea")));
    for (const t of tasks) {
      S.taskSeen[t.id] = t.last_run;
      const last = (t.runs || [])[0];
      const done = t.schedule.kind === "once" && !t.next_run;       // «Terminada», no «pausada»
      const lastLine = last
        ? `Última (${fmtWhen(last.finished || last.started)}): ${RUN_ST[last.status] ? RUN_ST[last.status][0] + " " : ""}`
          + `${RUN_TXT[last.status] || last.status}${last.summary ? ": " + last.summary : ""}`
          + ((last.finished && last.started) ? ` (${fmtDur(last.finished - last.started)})` : "") + fmtCost(last.cost || 0)
        : (t.last_status ? `Última (${fmtWhen(t.last_run)}): ${t.last_status}` : "Sin ejecuciones todavía");
      box.append(h("div", { class: "task" + (t.enabled ? "" : " off") },
        h("div", { class: "grow" },
          h("b", {}, t.running ? ico("clock") : null, t.running ? " " : null, t.name), " ", h("span", { class: "muted" }, `· ${t.when}${t.mode === "edits" ? " · puede editar" : ""}${t.level ? " · " + { manual: "Manual", semi: "Semi-auto", auto: "Auto" }[t.level] : ""}`),
          h("div", { class: "muted" }, `Modelo: ${taskModelLabel(t)} · próxima: ${t.enabled ? (done ? "Terminada" : fmtWhen(t.next_run)) : "pausada"}`),
          (Array.isArray(t.write_roots) && t.write_roots.length) || t.create_only ? h("div", { class: "muted" },
            [Array.isArray(t.write_roots) && t.write_roots.length ? `Escribe solo en: ${t.write_roots.join(", ")}` : null,
             t.create_only ? "solo crea archivos nuevos" : null].filter(Boolean).join(" · ")) : null,
          h("div", { class: "task-last " + (last ? (RUN_ST[last.status] || ["", "muted"])[1] : "muted") },
            lastLine,
            last && ["error", "denied", "timeout", "interrupted"].includes(last.status)
              ? h("button", { class: "ghost small", title: "Volver a ejecutar esta tarea ahora", disabled: t.running,
                              onclick: () => runTask(t) }, "Reintentar") : null),
          (t.runs || []).length ? h("details", { class: "task-history" },
            h("summary", {}, `Historial (${t.runs.length})`),
            t.runs.map(taskRunRow)) : null),
        h("div", { class: "row" },
          t.last_conv ? h("button", { class: "ghost small", onclick: async () => { setView("chat"); await openConversation(t.last_conv); } }, "Ver resultado") : null,
          h("button", { class: "ghost small", disabled: t.running, onclick: () => runTask(t) }, "Ejecutar ahora"),
          h("button", { class: "ghost small", onclick: () => duplicateTask(t) }, "Duplicar"),
          done ? null : h("button", { class: "ghost small", onclick: async () => {
            try { await api(`/api/tasks/${t.id}`, { method: "PATCH", body: { enabled: !t.enabled } }); }
            catch (e) { toast(e.message, 6000); }   // p. ej. «Esa fecha ya pasó: edítala»
            loadTasks();
          } }, t.enabled ? "Pausar" : "Reanudar"),
          h("button", { class: "ghost small", onclick: () => startEditTask(t) }, "Editar"),
          h("button", { class: "danger small", onclick: async () => {
            const convs = Number(t.convs || 0);
            const v = await uiForm(`¿Borrar la tarea «${t.name}»?`, [
              ...(convs ? [{ key: "convs", type: "checkbox", value: true,
                             label: `Borrar también sus ${convs} conversación${convs === 1 ? "" : "es"} de tareas programadas`,
                             help: "Son las conversaciones que dejó al ejecutarse. Si no las marcas, se quedan guardadas "
                               + "(ya nadie las podará al terminar cada ejecución)." }] : []),
            ], { aceptar: "Borrar", peligro: true });
            if (v === null) return;
            try {
              await api(`/api/tasks/${t.id}${v.convs ? "?with_convs=1" : ""}`, { method: "DELETE" });
            } catch (e) { toast(e.message, 6000); return; }
            loadTasks();
          } }, "Borrar"))));
    }
  } catch (e) { box.innerHTML = ""; box.append(h("p", { class: "muted" }, e.message)); }
}
async function duplicateTask(t) {
  try {
    await api("/api/tasks", { method: "POST", body: {
      name: `${t.name} (copia)`.slice(0, 80), prompt: t.prompt, schedule: t.schedule, provider: t.provider,
      model: t.model, workdir: t.workdir, mode: t.mode, level: t.level, write_roots: t.write_roots,
      create_only: t.create_only, timeout_min: t.timeout_min, keep_runs: t.keep_runs } });
    toast("Tarea duplicada");
    loadTasks();
  } catch (e) { toast(e.message, 6000); }
}
function taskWhenInput() {
  const f = $("#task-form"), kind = f.elements.kind.value, w = $("#task-when-wrap");
  w.innerHTML = "";
  if (kind === "daily") {
    const inp = h("input", { name: "when", type: "time", required: true, value: "03:00" });
    w.append("Hora ", inp);
    const days = h("span", { class: "task-days" }, ["L", "M", "X", "J", "V", "S", "D"].map((d, i) =>
      h("label", { class: "day-chip", title: ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"][i] },
        h("input", { type: "checkbox", name: "day", value: i, checked: true }), d)));
    w.append(days);
  } else if (kind === "interval") {
    const inp = h("input", { name: "when", type: "number", required: true, min: 5, value: 60 });
    w.append("Minutos ", inp);
    w.append(h("label", { class: "check" }, h("input", { type: "checkbox", name: "weekdays" }), " Solo de lunes a viernes"));
    w.append(h("span", { class: "task-window" }, " Ventana horaria (opcional): ",
      h("input", { name: "win_from", type: "time" }), " a ", h("input", { name: "win_to", type: "time" })));
    w.append(h("span", { class: "task-days", id: "interval-days" }));   // días propios: sólo al editar una programación con días
  } else {
    w.append("Fecha y hora ", h("input", { name: "when", type: "datetime-local", required: true }));
  }
  taskPreview();
}
taskWhenInput();
$("#task-form").elements.kind.addEventListener("change", taskWhenInput);

// --- Vista previa de las próximas ejecuciones (misma regla que el servidor) ------------------
function nextAtTask(sch, after) {
  if (sch.kind === "once") return sch.at > after ? sch.at : null;
  const days = new Set(sch.days && sch.days.length ? sch.days : [0, 1, 2, 3, 4, 5, 6]);
  if (sch.kind === "daily") {
    const [hh, mm] = sch.time.split(":").map(Number);
    for (let add = 0; add <= 7; add++) {
      const d = new Date(after * 1000);
      d.setDate(d.getDate() + add);
      d.setHours(hh, mm, 0, 0);
      const cand = d.getTime() / 1000;
      if (cand > after && days.has((d.getDay() + 6) % 7)) return cand;
    }
    return null;
  }
  let cand = after + sch.minutes * 60;
  const [fh, fm] = (sch.window?.from || "00:00").split(":").map(Number);
  const [th, tm] = (sch.window?.to || "24:00").split(":").map(Number);
  for (let i = 0; i < 20000; i++) {
    const d = new Date(cand * 1000), hm = d.getHours() * 60 + d.getMinutes();
    if (days.has((d.getDay() + 6) % 7) && hm >= fh * 60 + fm && hm < th * 60 + tm) return cand;
    cand += sch.minutes * 60;
  }
  return null;
}
function taskPreview() {
  const box = $("#task-preview"), f = $("#task-form");
  if (!box || !f) return;
  let sch, times = [];
  try {
    sch = taskFormBody(f).schedule;
    let t = Date.now() / 1000;
    for (let i = 0; i < 3; i++) {
      t = nextAtTask(sch, t);
      if (t == null) break;
      times.push(t);
    }
  } catch { box.textContent = ""; return; }
  const fmt = (ts) => new Date(ts * 1000).toLocaleString(undefined, { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
  const tz = (typeof Intl !== "undefined" && Intl.DateTimeFormat) ? Intl.DateTimeFormat().resolvedOptions().timeZone : "";
  box.textContent = times.length
    ? `Próximas ejecuciones: ${times.map(fmt).join(" · ")} (hora del equipo${tz ? " · " + tz : ""})`
    : `Próximas ejecuciones: — (hora del equipo${tz ? " · " + tz : ""})`;
}

// --- Galería de plantillas (backend: incluidas + del usuario) --------------------------------
// Siempre visible en Tareas, en un bloque plegable: abierto si aún no hay tareas, cerrado si ya las hay.
let taskTplList = null;   // caché de GET /api/task-templates (se recarga al guardar o borrar)
async function loadTaskTemplates(hasTasks = false) {
  try { taskTplList = (await api("/api/task-templates")).templates || []; }
  catch (e) { taskTplList = taskTplList || []; toast(e.message, 6000); }
  renderTaskTemplates(hasTasks);
}
function taskTplCard(tpl) {
  const desc = (tpl.prompt || "").split("\n")[0];   // descripción corta: primera línea del encargo
  return h("div", { class: "task-tpl-card" },
    h("div", { class: "task-tpl-head" }, h("b", { class: "grow" }, tpl.name),
      h("span", { class: "badge" + (tpl.included ? "" : " mine") }, tpl.included ? "incluida" : "mía")),
    h("div", { class: "task-tpl-desc", title: desc }, desc.length > 90 ? desc.slice(0, 90) + "…" : desc),
    h("div", { class: "row wrap" },
      h("button", { class: "ghost small", type: "button", onclick: () => useTaskTemplate(tpl) }, "Usar"),
      tpl.included
        ? h("button", { class: "ghost small", type: "button", title: "Guardar una copia como plantilla tuya", onclick: () => copyTaskTemplate(tpl) }, ico("copy"), "Guardar copia")
        : [h("button", { class: "ghost small", type: "button", title: "Abrir el formulario relleno para modificarla", onclick: () => useTaskTemplate(tpl, true) }, "Editar"),
           h("button", { class: "danger small", type: "button", onclick: () => deleteTaskTemplate(tpl) }, "Borrar")]));
}
function renderTaskTemplates(hasTasks = false) {
  const box = $("#task-templates");
  if (!box) return;
  if (!taskTplList) { loadTaskTemplates(hasTasks); return; }   // primera carga: pide las plantillas al backend
  const open0 = box.querySelector("details")?.open;            // conserva abierto/cerrado al repintar (sondeo cada 30 s)
  box.classList.remove("hidden");
  box.innerHTML = "";
  if (!taskTplList.length) return;
  box.append(h("details", { class: "task-tpl-box", open: open0 !== undefined ? open0 : !hasTasks },
    h("summary", {}, `Plantillas de tareas (${taskTplList.length})`),
    h("div", { class: "task-tpl-grid" }, taskTplList.map(taskTplCard))));
}
// Pide los campos de la plantilla (si tiene), la rellena en el backend y carga el resultado en el formulario
async function useTaskTemplate(tpl, edit = false) {
  let values = {};
  const fields = tpl.fields || [];
  if (fields.length) {
    const dlgFields = fields.map((f) => ({
      key: f.key, label: (f.label || f.key) + (f.required ? " *" : ""),
      type: f.type === "list" ? "textarea" : f.type === "number" ? "number" : "text",
      value: f.default ?? "", required: !!f.required,
      help: f.type === "list" ? [f.help, "Una por línea"].filter(Boolean).join(" · ") : f.help,
    }));
    const p = uiDialog({ title: tpl.name, text: "Completa los datos de la plantilla:", fields: dlgFields, accept: "Continuar", cancelValue: null });
    // Campos «folder»: botón «Elegir…» que abre el selector de carpetas que ya existe (pickFolder)
    const dlg = $$("dialog.ui-dialog").pop();
    const boxes = dlg ? [...dlg.querySelectorAll(".ui-field")] : [];
    fields.forEach((f, i) => {
      if (f.type !== "folder" || !boxes[i]) return;
      const inp = boxes[i].querySelector("input");
      inp.after(h("button", { type: "button", class: "ghost small task-tpl-pick", onclick: () =>
        pickFolder(f.label || "Elegir carpeta", (path) => { inp.value = path; inp.dispatchEvent(new Event("input")); }) },
        ico("folder"), "Elegir…"));
    });
    const v = await p;
    if (v === null) return;
    values = v;
  }
  try {
    const filled = await api(`/api/task-templates/${tpl.id}/fill`, { method: "POST", body: { values } });
    applyTaskTemplate(filled, edit);
  } catch (e) { toast(e.message, 6000); }
}
function applyTaskTemplate(tpl, edit = false) {
  resetTaskForm();   // siempre como tarea nueva: no hereda una edición anterior
  const f = $("#task-form");
  f.elements.name.value = tpl.name;
  f.elements.prompt.value = tpl.prompt;
  f.elements.kind.value = tpl.kind;
  taskWhenInput();
  f.elements.when.value = tpl.when;
  const days = (tpl.days && tpl.days.length) ? tpl.days : [0, 1, 2, 3, 4, 5, 6];   // sin días = todos
  if (tpl.kind === "daily") {
    f.querySelectorAll("input[name=day]").forEach((x) => { x.checked = days.includes(+x.value); });
  } else if (tpl.kind === "interval" && f.elements.weekdays) {
    f.elements.weekdays.checked = days.length === 5 && days.every((d, i) => d === i);   // exactamente L-V
  }
  f.elements.what.value = tpl.what;
  f.elements.write_roots.value = tpl.write_roots || "";
  syncLevelNote(); taskPreview();
  f.scrollIntoView({ behavior: "smooth", block: "start" });
  toast(edit ? "Plantilla cargada: modifícala y vuelve a guardarla como plantilla"
             : "Plantilla cargada: revisa el encargo y crea la tarea");
}
// Incluidas: «Guardar copia» crea una plantilla de usuario con los mismos datos (el id se regenera del nombre)
async function copyTaskTemplate(tpl) {
  const { included, ...body } = tpl;
  try {
    await api("/api/task-templates", { method: "POST", body });
    toast("Copia guardada en tus plantillas");
    loadTaskTemplates();
  } catch (e) { toast(e.message, 6000); }
}
async function deleteTaskTemplate(tpl) {
  if (!(await uiConfirm(`¿Borrar la plantilla «${tpl.name}»? Las tareas ya creadas con ella no se tocan.`, { aceptar: "Borrar", peligro: true }))) return;
  try {
    await api(`/api/task-templates/${tpl.id}`, { method: "DELETE" });
    toast("Plantilla borrada");
    loadTaskTemplates();
  } catch (e) { toast(e.message, 6000); }
}
// «Guardar como plantilla»: construye la plantilla desde los valores actuales del formulario de tarea
async function saveTaskTemplate() {
  const f = $("#task-form");
  if (!f.elements.name.value.trim() || !f.elements.prompt.value.trim()) { toast("Ponle nombre y encargo a la tarea antes de guardarla como plantilla"); return; }
  const kind = f.elements.kind.value;
  if (kind !== "daily" && kind !== "interval") { toast("Las plantillas solo admiten «cada día» o «cada N minutos»"); return; }
  if (!f.elements.when.value) { toast("Indica cuándo se ejecuta la tarea"); return; }
  const b = taskFormBody(f);
  const v = await uiForm("Guardar como plantilla", [
    { key: "name", label: "Nombre de la plantilla", value: b.name, required: true,
      help: "Se guarda en tus plantillas; podrás usarla para crear tareas nuevas." },
  ], { aceptar: "Guardar" });
  if (v === null) return;
  const tpl = { name: v.name.trim(), prompt: b.prompt, kind,
    when: kind === "daily" ? b.schedule.time : b.schedule.minutes,
    days: b.days || [], what: f.elements.what.value,
    write_roots: (b.write_roots || []).join("\n"), fields: [] };
  try {
    await api("/api/task-templates", { method: "POST", body: tpl });
    toast("Plantilla guardada");
    loadTaskTemplates();
  } catch (e) { toast(e.message, 6000); }
}
$("#task-form .row.end").append(h("button", { type: "button", class: "ghost", id: "task-save-tpl", onclick: saveTaskTemplate }, ico("copy"), "Guardar como plantilla"));
function syncLevelNote() {
  const f = $("#task-form"), note = $("#task-level-note");
  if (!f || !note) return;
  if (S.editTaskId && S.taskEdit0 && !S.taskEdit0.level) {
    note.textContent = "Esta tarea hereda los permisos del chat (no tiene nivel propio).";
    return;
  }
  note.textContent = ({
    read: "Solo lectura: no modifica nada.",
    create: "Solo crea archivos nuevos: no modifica, sobrescribe ni borra, y no ejecuta comandos.",
    edit: "Edita archivos de tus carpetas permitidas; los comandos siguen tus permisos del chat.",
    editcmd: "Edita y ejecuta comandos (lo peligroso se sigue bloqueando).",
  })[f.elements.what.value] || "";
}

// Formulario de tareas: sirve para crear y para editar (S.editTaskId = id de la tarea que se edita)
// «Qué puede hacer» → los campos actuales: level (permisos), create_only (solo crear) y mode/can_edit (editar).
const WHATS = {
  read:    { mode: "plan",  create_only: false, level: "manual" },
  create:  { mode: "edits", create_only: true,  level: "semi" },
  edit:    { mode: "edits", create_only: false, level: "semi" },
  editcmd: { mode: "edits", create_only: false, level: "auto" },
};
function whatOfTask(t) {
  if (t.create_only) return "create";
  if (t.mode !== "edits") return "read";
  return t.level === "auto" ? "editcmd" : "edit";
}
function taskFormBody(f) {
  const kind = f.elements.kind.value, when = f.elements.when.value;
  const days = [...f.querySelectorAll("input[name=day]:checked")].map((x) => +x.value);
  let schedule;
  if (kind === "daily") {
    schedule = { kind, time: when, days: days.length === 7 ? undefined : days };
  } else if (kind === "interval") {
    schedule = { kind, minutes: +when };
    const custom = f.querySelector("#interval-days input");   // días propios (al editar una programación con días)
    if (f.elements.weekdays && f.elements.weekdays.checked) schedule.days = [0, 1, 2, 3, 4];
    else if (custom) schedule.days = days.length === 7 ? undefined : days;
    const wf = f.elements.win_from && f.elements.win_from.value, wt = f.elements.win_to && f.elements.win_to.value;
    if (wf && wt) schedule.window = { from: wf, to: wt };
  } else {
    schedule = { kind, at: new Date(when).getTime() / 1000 };
  }
  const modelChoice = f.elements.model.value;
  let provider, model;
  if (modelChoice) {
    const [p, ...rest] = modelChoice.split("::");
    provider = p; model = rest.join("::");
  } else {
    ({ provider, model } = currentModel());
  }
  const writeRoots = f.elements.write_roots.value.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
  const what = f.elements.what.value;
  const body = { name: f.elements.name.value, prompt: f.elements.prompt.value, schedule, provider, model,
    workdir: f.elements.workdir.value.trim() || null, write_roots: writeRoots.length ? writeRoots : null,
    timeout_min: +f.elements.timeout_min.value || 30, keep_runs: +f.elements.keep_runs.value || 20,
    kind, days: kind === "daily" ? days : (schedule.days || []) };
  if (S.editTaskId && what === S.taskWhat0 && S.taskEdit0) {
    // no se tocó «Qué puede hacer»: se conserva lo que ya tenía (una tarea sin level sigue sin fijarlo)
    body.mode = S.taskEdit0.mode;
    body.create_only = !!S.taskEdit0.create_only;
    if (S.taskEdit0.level) body.level = S.taskEdit0.level;
  } else {
    Object.assign(body, WHATS[what]);
  }
  return body;
}
function resetTaskForm() {
  const f = $("#task-form");
  S.editTaskId = null; S.taskWhat0 = null; S.taskEdit0 = null;
  f.reset(); taskWhenInput(); renderTaskModelSelect(); syncLevelNote();
  f.querySelector("button.primary").textContent = "Crear tarea";
  f.querySelector("#task-cancel-edit")?.remove();
}
function startEditTask(t) {
  const f = $("#task-form");
  S.editTaskId = t.id;
  S.taskWhat0 = whatOfTask(t);
  S.taskEdit0 = { mode: t.mode, create_only: !!t.create_only, level: t.level || null };
  f.elements.name.value = t.name;
  f.elements.prompt.value = t.prompt || "";
  f.elements.kind.value = t.schedule.kind;
  taskWhenInput();
  if (t.schedule.kind === "daily") {
    f.elements.when.value = t.schedule.time;
    const days = t.schedule.days || [0, 1, 2, 3, 4, 5, 6];
    f.querySelectorAll("input[name=day]").forEach((x) => { x.checked = days.includes(+x.value); });
  } else if (t.schedule.kind === "interval") {
    f.elements.when.value = t.schedule.minutes;
    const days = t.schedule.days, isLV = Array.isArray(days) && days.length === 5 && days.every((d, i) => d === i);
    if (f.elements.weekdays) f.elements.weekdays.checked = isLV;   // sólo «Solo de lunes a viernes» si es exactamente L-V
    const box = f.querySelector("#interval-days");
    if (box) {
      box.innerHTML = "";
      if (Array.isArray(days) && days.length && !isLV) {
        // días reales, distintos de L-V: se muestran tal cual y se conservan al guardar
        box.append(" Días: ", ...["L", "M", "X", "J", "V", "S", "D"].map((d, i) =>
          h("label", { class: "day-chip", title: ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"][i] },
            h("input", { type: "checkbox", name: "day", value: i, checked: days.includes(i) }), d)));
      }
    }
    if (f.elements.win_from) f.elements.win_from.value = (t.schedule.window || {}).from || "";
    if (f.elements.win_to) f.elements.win_to.value = (t.schedule.window || {}).to || "";
  } else {
    const d = new Date(t.schedule.at * 1000), pad = (n) => String(n).padStart(2, "0");
    f.elements.when.value = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }
  f.elements.workdir.value = t.workdir || "";
  const wanted = `${t.provider || "local"}::${t.model || ""}`;
  f.elements.model.value = "";
  renderTaskModelSelect();   // limpia opciones «oculto» de una edición anterior
  if (t.model && ![...f.elements.model.options].some((o) => o.value === wanted)) {
    // El modelo guardado está oculto (o ya no aparece): se conserva como opción para no perderlo.
    const known = (MS.catalog || []).find((m) => m.value === wanted);
    const label = known ? `${known.label} · ${known.group} (oculto)` : `${t.model || wanted} (oculto)`;
    f.elements.model.append(h("optgroup", { label: "Oculto" }, h("option", { value: wanted }, label)));
  }
  f.elements.model.value = wanted;
  f.elements.write_roots.value = (t.write_roots || []).join("\n");
  f.elements.what.value = S.taskWhat0;
  f.elements.timeout_min.value = t.timeout_min || 30;
  f.elements.keep_runs.value = t.keep_runs || 20;
  syncLevelNote();
  f.querySelector("button.primary").textContent = "Guardar cambios";
  if (!f.querySelector("#task-cancel-edit")) {
    f.querySelector("button.primary").after(h("button", { type: "button", id: "task-cancel-edit", class: "ghost", onclick: resetTaskForm }, "Cancelar edición"));
  }
  f.scrollIntoView({ behavior: "smooth", block: "start" });
  taskPreview();
  toast(`Editando «${t.name}»`);
}
$("#task-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  const b = taskFormBody(f);
  const customDays = f.querySelector("#interval-days input");   // intervalo con días propios (edición)
  if ((b.kind === "daily" || (b.kind === "interval" && customDays)) && !b.days.length) {
    toast("Elige al menos un día");   // no se guarda sin días marcados
    return;
  }
  const { kind, days, ...body } = b;
  try {
    if (S.editTaskId) {
      await api(`/api/tasks/${S.editTaskId}`, { method: "PATCH", body });
      toast("Tarea actualizada");
    } else {
      await api("/api/tasks", { method: "POST", body });
      toast("Tarea creada");
    }
    resetTaskForm(); loadTasks();
  } catch (er) { toast(er.message, 6000); }
});
$("#task-form").addEventListener("input", taskPreview);
$("#task-form").addEventListener("change", () => { syncLevelNote(); taskPreview(); });
syncLevelNote(); taskPreview();
// Aviso cuando una tarea termina o falla (sondeo suave; la notificación del sistema salta si estás en otra app)
setInterval(async () => {
  try {
    const { tasks, unseen_failures } = await api("/api/tasks");
    S.taskSeen = S.taskSeen || {};
    for (const t of tasks) {
      if (S.taskSeen[t.id] !== undefined && t.last_run && t.last_run !== S.taskSeen[t.id]) {
        const last = (t.runs || [])[0] || {};
        const bad = RUN_BAD.includes(last.status);
        if (!document.hidden) toast(`Tarea «${t.name}»: ${t.last_status}`, 8000, bad ? "error" : "ok");
        if (document.hidden && typeof systemNotify === "function") {
          systemNotify(bad ? `Tarea «${t.name}» falló` : `Tarea «${t.name}» terminó`, t.last_status || "");
        }
      }
      S.taskSeen[t.id] = t.last_run;
    }
    if (S.view === "tasks") loadTasks();
    else updateTaskBadge(unseen_failures || 0);
  } catch { /* sin sesión o sin red */ }
}, 30000);

// --- Equipo: organigrama visual (director y miembros) ---------------------------------------------
const TEAM = { data: null, sel: null, dirty: false, cur: "general", all: null };
const TEAM_TEMPLATES = [
  ["Investigador", "Busca información en la web y en los archivos, contrasta fuentes y resume lo importante con enlaces.", "read"],
  ["Programador", "Escribe y revisa código: lee el proyecto, propone el cambio exacto y explica cómo probarlo.", "read"],
  ["Correo privado", "Busca y resume correos del usuario. Usa el modelo local para que el correo no salga de tu ordenador.", "mail"],
  ["Revisor", "Revisa críticamente el trabajo que le pasen: errores, riesgos, cosas que faltan. Breve y concreto.", "none"],
  ["Redactor", "Redacta textos claros y bien escritos (correos, informes, resúmenes) con el tono que se le pida.", "none"],
];
const modelLabel = (v) => { if (!v) return "sin modelo"; const [p, m] = v.split("::"); return p === "local" ? "Modelo local" : m; };
const modelKind = (v) => (v || "").startsWith("local::") ? "cpu" : "globe";
const teamProblem = (v) => (TEAM.all?.model_problems || {})[v] || null;   // «ese modelo ya no está disponible»
// Respaldo de un miembro: en el equipo es un array de «proveedor::modelo»; en el editor, texto separado por comas.
const fallbackList = (v) => (Array.isArray(v) ? v : String(v || "").split(",")).map((x) => String(x).trim()).filter(Boolean);
const fallbackText = (v) => fallbackList(v).join(", ");
async function loadTeam() {
  if (TEAM.data && TEAM.dirty) { drawTeam(); return; }      // hay cambios sin guardar: no se pisan
  const ticket = TEAM.ticket = (TEAM.ticket || 0) + 1;
  const all = await api("/api/teams");
  if (ticket !== TEAM.ticket || TEAM.dirty) return;          // llegó tarde: ya hay otra carga o cambios nuevos
  TEAM.all = all;
  if (TEAM.cur !== "general" && TEAM.cur !== "new" && !all.saved.some((t) => t.id === TEAM.cur)) TEAM.cur = "general";
  selectTeam(TEAM.cur, true);
}
// Equipo que se está editando: el general (el de siempre, con interruptor) o uno guardado (se asigna a proyectos)
async function selectTeam(id, force = false) {
  if (!force && TEAM.dirty && !(await uiConfirm("Hay cambios sin guardar en este equipo. ¿Descartarlos?", { aceptar: "Descartar" }))) { drawTeamBar(); return; }
  const all = TEAM.all, g = all.general;
  TEAM.cur = id;
  if (id === "general") TEAM.data = JSON.parse(JSON.stringify(g));
  else if (id === "new") TEAM.data = { id: Math.random().toString(36).slice(2, 10), name: "", members: [], enabled: true, show_claude: g.show_claude, isNew: true };
  else { const t = all.saved.find((x) => x.id === id); TEAM.data = { ...JSON.parse(JSON.stringify(t)), enabled: true, show_claude: t.show_claude !== false }; }
  TEAM.sel = null; TEAM.dirty = id === "new";
  $("#team-enabled").checked = TEAM.data.enabled;
  $(".team-switch").classList.toggle("hidden", id !== "general");
  $("#team-templates").innerHTML = "";
  $("#team-templates").append(h("span", { class: "muted small" }, "Añadir:"),
    ...TEAM_TEMPLATES.map(([n, role, tools]) => h("button", { class: "ghost small", onclick: () => addMember(n, role, tools) }, ico("plus"), n)),
    h("button", { class: "ghost small", onclick: () => addMember("Nuevo miembro", "", "none") }, ico("plus"), "Personalizado"));
  drawTeamBar();
  drawTeam();
}
function drawTeamBar() {
  const bar = $("#team-bar"), all = TEAM.all, t = TEAM.data;
  bar.innerHTML = "";
  const pick = h("select", { id: "team-pick", "aria-label": "Equipo que estás editando", onchange: (e) => selectTeam(e.target.value) },
    h("option", { value: "general" }, "Equipo general"),
    all.saved.length ? h("optgroup", { label: "Equipos guardados" }, all.saved.map((x) => h("option", { value: x.id }, x.name))) : null,
    TEAM.cur === "new" ? h("option", { value: "new" }, "Equipo nuevo (sin guardar)") : null);
  pick.value = TEAM.cur;
  const names = (ps) => ps.map((p) => `«${p.name}»`).join(", ");
  let info;
  if (TEAM.cur === "general") {
    info = h("span", { class: "muted small team-info" }, "Trabaja en las conversaciones sin proyecto y en los proyectos sin equipo propio"
      + (all.general_projects.length ? ` (${names(all.general_projects)})` : "") + ".");
  } else {
    const used = (all.saved.find((x) => x.id === TEAM.cur) || {}).projects || [];
    info = h("span", { class: "muted small team-info" }, used.length ? `Lo usan los proyectos ${names(used)}.` : "Aún no lo usa ningún proyecto: asígnalo desde la página del proyecto.");
  }
  bar.append(h("label", { class: "team-pick" }, "Editando", pick));
  if (TEAM.cur !== "general") {
    bar.append(h("input", { class: "team-name", placeholder: "Nombre del equipo (p. ej. «Juego 3D»)", value: t.name || "",
      oninput: (e) => { t.name = e.target.value; TEAM.dirty = true; } }));
  }
  bar.append(...[
    h("button", { class: "ghost small", title: "Guardar estos miembros como un equipo nuevo con nombre", onclick: async () => {
      const copy = JSON.parse(JSON.stringify(TEAM.data.members)).map((m) => ({ ...m, id: Math.random().toString(36).slice(2, 10) }));
      await selectTeam("new"); if (TEAM.cur !== "new") return;
      TEAM.data.members = copy; TEAM.data.name = ""; drawTeamBar(); drawTeam(); $(".team-name")?.focus();
    } }, ico("copy"), TEAM.cur === "general" ? "Guardar como equipo…" : "Duplicar"),
    h("button", { class: "ghost small", onclick: async () => { await selectTeam("new"); if (TEAM.cur === "new") { drawTeamBar(); drawTeam(); $(".team-name")?.focus(); } } }, ico("plus"), "Nuevo equipo"),
    TEAM.cur !== "general" && TEAM.cur !== "new" ? h("button", { class: "ghost small danger", onclick: async () => {
      if (!(await uiConfirm(`¿Borrar el equipo «${t.name}»? Los proyectos que lo usan pasarán al equipo general.`, { aceptar: "Borrar", peligro: true }))) return;
      try { TEAM.all = await api(`/api/teams/${TEAM.cur}`, { method: "DELETE" }); TEAM.dirty = false; selectTeam("general", true); toast("Equipo borrado", 2500); }
      catch (e) { toast(e.message, 6000); }
    } }, ico("trash"), "Borrar") : null, info].filter(Boolean));
}
function addMember(name, role, tools) {
  let n = name, i = 2;
  while (TEAM.data.members.some((m) => m.name.toLowerCase() === n.toLowerCase())) n = `${name} ${i++}`;
  const local = MS.catalog.find((m) => m.pid === "local");
  // Por defecto, el modelo del director (el del chat) o el primer favorito: no el primero del catálogo, que puede ser caro.
  const { provider, model } = (typeof currentModel === "function" ? currentModel() : {});
  const director = provider && provider !== "auto" ? `${provider}::${model}` : "";
  const def = name === "Correo privado" && local ? local.value
    : director || (MS.favs || [])[0] || (local || {}).value || (MS.catalog[0] || {}).value || "";
  const m = { id: Math.random().toString(36).slice(2, 10), name: n, role, model: def, tools, timeout_min: 5 };
  TEAM.data.members.push(m); TEAM.sel = m.id; TEAM.dirty = true;
  if (!TEAM.data.enabled) { TEAM.data.enabled = true; $("#team-enabled").checked = true; }
  drawTeam();
}
function teamNode(kind, title, sub, extra, opts = {}) {
  return h("button", { class: "tnode " + kind + (opts.selected ? " sel" : "") + (opts.dim ? " dim" : "") + (opts.bad ? " bad" : ""),
    onclick: opts.onclick, style: opts.style || "", title: opts.title || null },
    h("span", { class: "tnode-ico" }, ico(opts.icon || "spark")), h("span", { class: "tnode-t" }, title),
    sub ? h("span", { class: "tnode-s" }, sub) : null, extra ? h("span", { class: "tnode-x" }, extra) : null);
}
function drawTeam(withEditor = true) {
  const c = $("#team-canvas"); c.innerHTML = "";
  const t = TEAM.data, W = c.clientWidth || 800, members = t.members;
  const NW0 = W < 700 ? 150 : 190;                                   // ancho de cada recuadro
  const perRow = Math.max(1, Math.min(4, Math.floor((W - 16) / (NW0 + 14))));
  const rows = []; for (let i = 0; i < members.length; i += perRow) rows.push(members.slice(i, i + perRow));
  const yClaude = 20, yDir = t.show_claude ? 150 : 30, yMem = yDir + 150;
  const H = yMem + Math.max(1, rows.length) * 150 + 10;
  c.style.height = H + "px";
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", "tlines"); svg.setAttribute("width", W); svg.setAttribute("height", H);
  const line = (x1, y1, x2, y2, dashed) => {
    const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
    const my = (y1 + y2) / 2;
    p.setAttribute("d", `M${x1},${y1} C${x1},${my} ${x2},${my} ${x2},${y2}`);
    p.setAttribute("class", dashed ? "dashed" : "");
    svg.append(p);
  };
  const NW = NW0, cx = W / 2;
  c.style.setProperty("--tnode-w", NW + "px");
  if (t.show_claude) {
    line(cx, yClaude + 70, cx, yDir, true);
    c.append(teamNode("ext", "Claude Code", "director externo (MCP)", "puede delegar en G3", { icon: "terminal", style: `left:${cx - NW / 2}px;top:${yClaude}px`,
      selected: TEAM.sel === "claude", onclick: () => { TEAM.sel = "claude"; drawTeam(); } }));
  }
  c.append(teamNode("dir", "G3", "director · el modelo del chat", t.enabled ? `${members.length} miembro(s)` + (t.name ? ` · ${t.name}` : "") : "equipo desactivado",
    { icon: "spark", dim: !t.enabled, style: `left:${cx - NW / 2}px;top:${yDir}px`, selected: TEAM.sel === "dir", onclick: () => { TEAM.sel = "dir"; drawTeam(); } }));
  rows.forEach((row, r) => {
    const gap = W / (row.length + 1), y = yMem + r * 150;
    row.forEach((m, i) => {
      const x = gap * (i + 1), bad = teamProblem(m.model);
      line(cx, yDir + 78, x, y, false);
      c.append(teamNode("mem", m.name, modelLabel(m.model), bad ? bad : (m.role || "sin papel").slice(0, 70) + ((m.role || "").length > 70 ? "…" : ""),
        { icon: modelKind(m.model), dim: !t.enabled, bad: !!bad, title: bad || null,
          style: `left:${x - NW / 2}px;top:${y}px`, selected: TEAM.sel === m.id,
          onclick: () => { TEAM.sel = m.id; drawTeam(); } }));
    });
  });
  if (!members.length) c.append(h("div", { class: "empty-box team-empty", style: `top:${yMem + 20}px` }, ico("users", "empty-ico"),
    h("p", {}, "Aún no hay miembros: añade uno con los botones de arriba y el director le delegará su trabajo."),
    h("button", { class: "primary small", onclick: () => addMember("Nuevo miembro", "", "none") }, ico("plus"), "Añadir miembro")));
  c.prepend(svg);
  if (withEditor) drawTeamEditor();
}
function drawTeamEditor() {
  const ed = $("#team-editor"); ed.innerHTML = "";
  const t = TEAM.data;
  if (!TEAM.sel) { ed.classList.add("hidden"); return; }
  ed.classList.remove("hidden");
  const close = h("button", { class: "icon-btn", "aria-label": "Cerrar", onclick: () => { TEAM.sel = null; drawTeam(); } }, ico("x"));
  if (TEAM.sel === "claude") {
    const cmd = `claude mcp add --transport http g3g3ai http://127.0.0.1:${S.settings?.port || 8800}/mcp`;
    ed.append(h("div", { class: "dialog-head" }, h("b", {}, "Claude Code dirige a G3"), close),
      h("p", { class: "muted" }, "Al revés: Claude Code puede usar G3 como subagente (para tu modelo local, otros proveedores, tus archivos o tu correo). Ejecuta una vez:"),
      h("code", { class: "access-url" }, cmd), h("button", { class: "ghost small", onclick: () => copyText(cmd, "Orden copiada") }, ico("copy"), "Copiar"),
      h("label", { class: "check" }, h("input", { type: "checkbox", checked: t.show_claude, onchange: (e) => { t.show_claude = e.target.checked; TEAM.dirty = true; TEAM.sel = null; drawTeam(); } }), " Mostrar en el esquema"));
    return;
  }
  if (TEAM.sel === "dir") {
    ed.append(h("div", { class: "dialog-head" }, h("b", {}, "G3 (director)"), close),
      h("p", { class: "muted" }, "El director es el modelo que elijas en el chat. Cuando el equipo está activo, conoce a sus miembros y les delega lo que encaje con su papel (puede encargar varias tareas a la vez), revisa lo que le devuelven y te responde."),
      h("p", { class: "muted" }, "Consejo: un director potente (Claude, GPT, DeepSeek…) reparte mejor; los miembros pueden ser modelos más baratos o el local."));
    return;
  }
  const m = t.members.find((x) => x.id === TEAM.sel);
  if (!m) { TEAM.sel = null; drawTeam(); return; }
  const set = (k) => (e) => { m[k] = e.target.value; TEAM.dirty = true; drawTeamSoon(); };
  const sel = h("select", { onchange: set("model") });
  const groups = {};
  for (const o of MS.catalog) (groups[o.group] ||= []).push(o);
  for (const [g, opts] of Object.entries(groups)) sel.append(h("optgroup", { label: g }, opts.map((o) => h("option", { value: o.value }, o.label))));
  if (m.model && ![...sel.options].some((o) => o.value === m.model)) sel.append(h("option", { value: m.model }, modelLabel(m.model) + " (no disponible ahora)"));
  sel.value = m.model;
  ed.append(h("div", { class: "dialog-head" }, h("b", {}, m.name), close),
    h("label", {}, "Nombre", h("input", { value: m.name, oninput: set("name") })),
    h("label", {}, "Papel (qué hace y cuándo delegarle)", h("textarea", { rows: 4, oninput: set("role") }, m.role || "")),
    h("label", {}, "Modelo", sel),
    teamProblem(m.model) ? h("p", { class: "team-model-warn" }, teamProblem(m.model)
      + ". Elige otro modelo: si no, al delegarle se usará su respaldo o el del director y se avisará en el informe.") : null,
    h("label", {}, "Respaldo (fallback)", h("input", {
      value: fallbackText(m.fallback),
      placeholder: "opencode-go::muse-ember-1.1-free, local::local",
      oninput: (e) => { m.fallback = fallbackList(e.target.value); TEAM.dirty = true; } })),
    h("label", {}, "Puede…", (() => { const t2 = selectEl("", m.tools, [["none", "Solo responder (sin herramientas)"],
      ["read", "Leer archivos, web y correo (sin modificar nada)"],
      ["mail", "Correo privado: leer correo, archivos y web (nunca enviar)"]]);
      t2.onchange = (e) => { m.tools = e.target.value; TEAM.dirty = true; }; return t2; })()),
    h("label", {}, "Escritura", (() => { const t4 = selectEl("", m.write_mode === "diff" ? "diff" : "none",
      [["none", "Solo lectura (informes)"], ["diff", "Escribe en copia aislada (propuesta de diff)"]]);
      t4.onchange = (e) => { m.write_mode = e.target.value; TEAM.dirty = true; }; return t4; })()),
    // Subdirector: coordina a otros miembros en vez de hacerlo todo él. Los subordinados usan SU propio modelo
    // y SU propia cuota; el director sólo paga su turno y el informe consolidado.
    h("label", { class: "check" }, h("input", { type: "checkbox", checked: !!m.can_delegate,
      onchange: (e) => { m.can_delegate = e.target.checked; if (!e.target.checked) m.delegates = []; TEAM.dirty = true; drawTeamSoon(); } }),
      " Coordina y delega en otros miembros (subdirector)"),
    m.can_delegate ? h("label", {}, "En quién puede delegar", (() => {
      const box = h("div", { class: "team-subs" });
      const others = t.members.filter((x) => x !== m);
      if (!others.length) box.append(h("span", { class: "muted small" }, "Añade más miembros para poder repartir el trabajo."));
      for (const o of others) {
        const on = (m.delegates || []).some((d) => d.toLowerCase() === o.name.toLowerCase());
        box.append(h("label", { class: "check" }, h("input", { type: "checkbox", checked: on,
          onchange: (e) => {
            const cur = (m.delegates || []).filter((d) => d.toLowerCase() !== o.name.toLowerCase());
            m.delegates = e.target.checked ? [...cur, o.name] : cur;
            TEAM.dirty = true;
          } }), " " + o.name));
      }
      return box;
    })()) : null,
    h("label", {}, "Tiempo máximo (minutos)", (() => {
      // Select (y no un campo numérico): el editor tiene un único input, el del nombre.
      const t3 = selectEl("", String(m.timeout_min || 5), Array.from({ length: 30 }, (_, i) => [String(i + 1), String(i + 1)]));
      t3.onchange = (e) => { m.timeout_min = parseInt(e.target.value, 10) || 5; TEAM.dirty = true; };
      return t3;
    })()),
    h("div", { class: "row" }, h("button", { class: "danger small", onclick: () => { t.members = t.members.filter((x) => x !== m); TEAM.sel = null; TEAM.dirty = true; drawTeam(); } }, ico("trash"), "Quitar del equipo")));
}
let teamTimer = 0;
function drawTeamSoon() { clearTimeout(teamTimer); teamTimer = setTimeout(() => drawTeam(false), 200); }  // sólo el esquema: el editor conserva el foco

// --- Equipo de ESTA conversación (menú «+» del chat) -------------------------------------------
// Un chat puede usar un equipo guardado distinto del de su proyecto. Se guarda en la conversación
// (columna team_id) y el servidor lo aplica en cada turno. En un chat nuevo se manda al crear.
function syncConvTeam(teamId) {
  const sel = $("#conv-team-select");
  if (!sel) return;
  S.convTeam = teamId || "";
  sel.value = S.convTeam;
  const hint = $("#conv-team-hint");
  if (hint) {
    const t = (TEAM.all?.saved || []).find((x) => x.id === S.convTeam);
    hint.textContent = t ? `${t.name} · ${t.members.length} miembro(s)` : "El del proyecto o el general";
  }
}
async function fillConvTeamSelect() {
  const sel = $("#conv-team-select");
  if (!sel) return;
  let all = TEAM.all;
  if (!all) { try { all = TEAM.all = await api("/api/teams"); } catch { return; } }
  sel.replaceChildren(
    h("option", { value: "" }, "El del proyecto o el general"),
    h("option", { value: "none" }, "Sin equipo"),
    all.saved.length ? h("optgroup", { label: "Equipos guardados" },
      all.saved.map((t) => h("option", { value: t.id }, `${t.name} · ${t.members.length} miembro(s)`))) : null);
  syncConvTeam(S.conv?.team_id || "");
}
$("#conv-team-select")?.addEventListener("change", async (e) => {
  const v = e.target.value;
  S.convTeam = v;
  if (!S.convId) { syncConvTeam(v); toast(v ? "El equipo se aplicará al enviar el primer mensaje" : "Este chat usará el equipo de su proyecto", 4000); return; }
  try {
    S.conv = await api(`/api/conversations/${S.convId}`, { method: "PATCH", body: { team_id: v || null } });
    syncConvTeam(S.conv.team_id || "");
    toast(v ? "Equipo de este chat cambiado" : "Este chat vuelve al equipo de su proyecto", 3000);
  } catch (err) { toast(err.message, 6000); syncConvTeam(S.conv?.team_id || ""); }
});
$("#plus-btn")?.addEventListener("click", () => { fillConvTeamSelect(); });

// --- Razonamiento solo para el próximo mensaje (menú «+») --------------------------------------------
// Como «Pensar»: vale para un envío y vuelve a «Según ajustes» al enviar (si el envío falla antes de
// salir, chat.js lo restaura). El servidor lo valida (low/medium/high/auto) y gana al ajuste global.
function syncReasoningSelect() {
  const sel = $("#reasoning-select");
  if (sel) sel.value = S.reasoningOnce || "";
}
$("#reasoning-select")?.addEventListener("change", (e) => { S.reasoningOnce = e.target.value || ""; });

$("#team-enabled").addEventListener("change", (e) => { if (TEAM.data) { TEAM.data.enabled = e.target.checked; TEAM.dirty = true; drawTeam(); } });
$("#team-save").addEventListener("click", async () => {
  const bad = TEAM.data.members.filter((m) => teamProblem(m.model));
  if (bad.length && !(await uiConfirm("Estos miembros tienen un modelo que ya no está disponible:\n\n"
    + bad.map((m) => `• ${m.name}: ${m.model.split("::").pop()} (${teamProblem(m.model)})`).join("\n")
    + "\n\nSi guardas así, al delegarles se usará el modelo del director y se avisará en el informe. ¿Guardar igual?", { aceptar: "Guardar igual" }))) return;
  try {
    if (TEAM.cur === "general") {
      await api("/api/team", { method: "PUT", body: TEAM.data });
      TEAM.all = await api("/api/teams");
    } else {
      if (!(TEAM.data.name || "").trim()) { toast("Ponle un nombre al equipo"); $(".team-name")?.focus(); return; }
      TEAM.all = await api(`/api/teams/${TEAM.data.id}`, { method: "PUT", body: { name: TEAM.data.name, members: TEAM.data.members, show_claude: TEAM.data.show_claude } });
      TEAM.cur = TEAM.data.id;
    }
    TEAM.dirty = false; selectTeam(TEAM.cur, true); toast("Equipo guardado", 2500);
  } catch (e) { toast(e.message, 6000); }
});
window.addEventListener("resize", () => { if (S.view === "team" && TEAM.data) drawTeam(); });

// --- «Comprobar todo» ---------------------------------------------------------------------------
const DIAG_ICON = { ok: "check", warn: "alert", error: "x", info: "info", skip: "minus" };
function diagAction(a) {
  if (!a) return null;
  if (a.startsWith("copy:")) return h("button", { class: "ghost small", onclick: () => copyText(a.slice(5), "Orden copiada") }, ico("copy"), "Copiar orden");
  const go = { providers: ["settings", "models"], agent: ["settings", "perms"], mail: ["settings", "data"], general: ["settings", "general"], models: ["models"] }[a];
  if (!go) return null;
  return h("button", { class: "ghost small", onclick: () => { $$("dialog[open]").forEach((d) => d.close()); setView(go[0]); if (go[1]) setTimeout(() => showSettingsTab(go[1]), 300); } },
    { providers: "Abrir proveedores", agent: "Abrir permisos", mail: "Abrir correo", general: "Abrir ajustes", models: "Abrir modelos" }[a]);
}
// Ajustes de un clic del modelo local (menos contexto, menos capas en la gráfica, probar Vulkan).
function tuneButton(a, box) {
  return h("button", { class: "ghost small", onclick: async (ev) => {
    const b = ev.target; b.disabled = true;
    try {
      const path = S.status?.llama?.model_path;
      if (a.id === "vulkan") { toast("Probando procesador y gráfica con una generación corta…", 6000); const r = await api("/api/llama/vulkan-test", { method: "POST" }); toast(r.message, 9000); }
      else if (path) {
        await api("/api/llama/load", { method: "POST", body: { path, exclusive: true, ...(a.ctx ? { ctx: a.ctx } : {}), ...(a.gpu_layers != null ? { gpu_layers: a.gpu_layers } : {}) } });
        toast("Recargando el modelo con el ajuste…");
      }
      await refreshStatus();
    } catch (e) { toast(e.message, 8000); }
    b.disabled = false;
  } }, a.label);
}
async function renderDiagnostics(box) {
  box.innerHTML = "";
  box.append(h("p", { class: "muted diag-wait" }, h("span", { class: "spinner" }), " Comprobando todo… (puede tardar hasta un minuto si hay modelos o proveedores lentos)"));
  let d;
  try { d = await api("/api/diagnostics"); } catch (e) { box.innerHTML = ""; box.append(h("p", { class: "error" }, e.message)); return null; }
  box.innerHTML = "";
  const s = d.summary;
  box.append(h("p", { class: "diag-summary" }, s.error ? `${s.error} cosa(s) por arreglar` : s.warn ? "Todo funciona, con algún aviso" : "Todo funciona",
    h("span", { class: "muted" }, ` · ${s.ok} correctas` + (s.warn ? ` · ${s.warn} avisos` : "") + (s.error ? ` · ${s.error} errores` : ""))));
  const list = h("div", { class: "diag-list" });
  for (const c of d.checks) list.append(h("div", { class: "diag " + c.status },
    h("span", { class: "diag-ico" }, ico(DIAG_ICON[c.status] || "info")),
    h("div", { class: "grow" }, h("b", {}, c.title), h("div", { class: "muted" }, c.detail), c.fix ? h("div", { class: "diag-fix" }, c.fix) : null,
      c.tuning?.length ? h("div", { class: "row wrap" }, c.tuning.map((a) => tuneButton(a, box))) : null,
      c.backups?.length ? h("div", { class: "diag-fix" }, h("b", {}, "Copias automáticas: "),
        c.backups.map((b) => h("div", { class: "row" },
          h("span", { class: "muted" }, `${b.name.replace("g3g3ai.db.bak-", "")} · ${fmtSize(b.size)} · ${new Date(b.when * 1000).toLocaleString()}`),
          h("button", { class: "ghost small", onclick: async () => {
            if (!(await uiConfirm("¿Restaurar esta copia de la base de datos?\n\nAntes se guarda otra copia de la actual. Al terminar hay que reiniciar G3.", { aceptar: "Restaurar copia", peligro: true }))) return;
            try {
              const r = await api("/api/diagnostics/restore-db", { method: "POST", body: { name: b.name } });
              toast(r.detail || "Copia restaurada", 8000);
              if (await uiConfirm("Copia restaurada. G3 debe reiniciarse para usarla.\n\n¿Apagar el servidor ahora?", { aceptar: "Apagar para reiniciar" })) {
                await api("/api/shutdown", { method: "POST" }).then(() => toast("Apagando… G3 se reiniciará al abrirlo de nuevo.")).catch((e) => toast(e.message));
              }
            } catch (e) { toast(e.message, 7000); }
          } }, "Restaurar esta copia")))) : null),
    diagAction(c.action)));
  box.append(list);
  return d;
}
async function downloadDiagnostics(btn = null) {
  const old = btn ? btn.textContent : "";
  if (btn) { btn.disabled = true; btn.textContent = "Generando…"; }
  try {
    const r = await fetch("/api/diagnostics/export");
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
    const a = h("a", { href: URL.createObjectURL(await r.blob()),
      download: `g3g3ai-diagnostico-${new Date().toISOString().slice(0, 10)}.zip` });
    document.body.append(a); a.click(); a.remove();
    toast("Diagnóstico descargado. No incluye contraseñas ni claves.");
  } catch (e) { toast("No se pudo generar el diagnóstico: " + e.message, 6000); }
  finally { if (btn) { btn.disabled = false; btn.textContent = old; } }
}
async function openDiagnostics() {
  let dlg = $("#diag-dialog");
  if (!dlg) { dlg = h("dialog", { id: "diag-dialog" }); document.body.append(dlg); }
  dlg.innerHTML = "";
  const box = h("div");
  dlg.append(h("div", { class: "dialog-head" }, h("b", {}, "Comprobar todo"),
    h("span", {}, h("button", { class: "ghost small", onclick: (ev) => downloadDiagnostics(ev.currentTarget) },
      ico("download"), "Exportar diagnóstico"),
      h("button", { class: "ghost small", onclick: () => renderDiagnostics(box) }, ico("retry"), "Repetir"),
      h("button", { class: "icon-btn", "aria-label": "Cerrar", onclick: () => dlg.close() }, ico("x")))), box);
  dlg.showModal();
  renderDiagnostics(box);
}
$("#open-diag").addEventListener("click", openDiagnostics);
$("#config-diag")?.addEventListener("click", openDiagnostics);   // pestaña «Comprobar todo» de Configuración

// --- Asistente de primer arranque --------------------------------------------------------------
async function openWizard() {
  let dlg = $("#wizard");
  if (!dlg) { dlg = h("dialog", { id: "wizard" }); document.body.append(dlg); }
  let ob = await api("/api/onboarding");
  let step = 0;
  const steps = ["ai", "folder", "mail", "check"];
  const finish = async () => { await api("/api/onboarding/done", { method: "POST" }).catch(() => {}); dlg.close(); loadProviders(); };
  const draw = async () => {
    dlg.innerHTML = "";
    const body = h("div", { class: "wiz-body" });
    const dots = h("div", { class: "wiz-dots" }, steps.map((_, i) => h("span", { class: i === step ? "on" : i < step ? "done" : "" })));
    const back = h("button", { class: "ghost", onclick: () => { step = Math.max(0, step - 1); draw(); } }, "Atrás");
    const next = h("button", { class: "primary", onclick: () => { if (step === steps.length - 1) finish(); else { step++; draw(); } } }, step === steps.length - 1 ? "Empezar" : "Siguiente");
    dlg.append(h("div", { class: "dialog-head" }, h("b", {}, "Configurar G3"), h("button", { class: "ghost small", onclick: finish }, "Saltar")), dots, body,
      h("div", { class: "row end wiz-nav" }, step ? back : null, next));
    const kind = steps[step];
    if (kind === "ai") {
      ob = await api("/api/onboarding");
      body.append(h("h2", {}, "¿Con qué IA quieres trabajar?"),
        h("p", { class: "muted" }, "Puedes usar las dos: un modelo en tu ordenador (privado y gratis, pero más lento) y un proveedor en la nube (rápido y potente)."),
        h("div", { class: "wiz-cards" },
          h("div", { class: "wiz-card" + (ob.has_provider ? " done" : "") }, h("b", {}, ico("globe"), " En la nube"),
            h("p", { class: "muted" }, "OpenCode Go, OpenRouter, DeepSeek, Claude, Gemini… Solo necesitas una clave."),
            ob.has_provider ? h("p", { class: "ok" }, ico("check"), " Ya tienes un proveedor configurado") : null,
            h("button", { class: ob.has_provider ? "ghost small" : "primary small", onclick: async () => { await providerDialog(); $("#provider-dialog").addEventListener("close", () => draw(), { once: true }); } },
              ob.has_provider ? "Añadir otro" : "Elegir proveedor")),
          h("div", { class: "wiz-card" + (ob.has_local ? " done" : "") }, h("b", {}, ico("cpu"), " En este ordenador"),
            h("p", { class: "muted" }, ob.recommendation ? `Para tu ordenador (${ob.recommendation.ram_gb} GB de RAM, ${/^ninguna$/i.test(ob.recommendation.gpu) ? "sin gráfica dedicada" : ob.recommendation.gpu}) encaja un modelo ${ob.recommendation.tier}.` : "Descarga un modelo y se ejecuta sin internet."),
            ob.has_local ? h("p", { class: "ok" }, ico("check"), " Modelo local cargado") : null,
            h("button", { class: "ghost small", onclick: () => { dlg.close(); setView("models"); toast("Descarga y carga un modelo; luego vuelve a Ajustes → Asistente inicial", 6000); } }, "Ir a Modelos"))));
    } else if (kind === "folder") {
      const inp = h("input", { value: ob.write_roots[0] || ob.suggested_folder });
      const out = h("p", { class: "muted" });
      body.append(h("h2", {}, "¿Dónde puede trabajar?"),
        h("p", { class: "muted" }, "La IA solo podrá crear y modificar archivos dentro de las carpetas que elijas (y siempre se puede deshacer). Puede leer más carpetas si se lo permites en Ajustes."),
        h("div", { class: "row" }, inp, h("button", { class: "ghost small", onclick: async () => {
          try { const r = await api("/api/onboarding/folder", { method: "POST", body: { path: inp.value } }); out.className = "ok"; out.textContent = "Listo: " + r.path; ob = await api("/api/onboarding"); }
          catch (e) { out.className = "error"; out.textContent = e.message; }
        } }, "Usar esta carpeta")), out,
        ob.write_roots.length ? h("p", { class: "muted small" }, "Ya puede trabajar en: " + ob.write_roots.join(", ")) : null);
    } else if (kind === "mail") {
      body.append(h("h2", {}, "¿Quieres que busque en tu correo?"));
      if (!ob.thunderbird) body.append(h("p", { class: "muted" }, "No he encontrado Thunderbird en este ordenador. Si usas otro programa, puedes indicar la carpeta del correo más tarde en Ajustes → Correo e integraciones."));
      else {
        const sw = h("input", { type: "checkbox", checked: ob.mail_enabled, onchange: async (e) => {
          await api("/api/settings", { method: "PUT", body: { ...(await api("/api/settings")), mail_enabled: e.target.checked } }).catch((er) => toast(er.message));
          if (e.target.checked) await api("/api/mail/index", { method: "POST", body: {} }).catch(() => {});
          ob = await api("/api/onboarding");
        } });
        body.append(h("p", { class: "muted" }, "He encontrado Thunderbird. Si lo activas, podrás pedir cosas como «¿qué me mandó jmoreno esta semana?» o «guarda sus adjuntos en una carpeta». Es solo lectura y cada búsqueda te pide permiso; con un modelo en la nube, lo que lea se envía a ese servicio."),
          h("label", { class: "check big" }, sw, " Sí, la IA puede buscar en mi correo"));
      }
    } else {
      body.append(h("h2", {}, "Comprobación final"));
      const box = h("div"); body.append(box);
      renderDiagnostics(box);
    }
  };
  dlg.showModal();
  draw();
}
$("#open-wizard").addEventListener("click", openWizard);

// --- Medidor de contexto y /compact ----------------------------------------------------------
// Indicador discreto (anillo pequeño): el detalle está al pasar el ratón (title) o al pulsarlo.
function ctxRingSvg(pct) {
  const r = 7, c = 2 * Math.PI * r, on = (c * Math.min(100, pct)) / 100;
  return `<svg viewBox="0 0 20 20" width="20" height="20" aria-hidden="true">`
    + `<circle cx="10" cy="10" r="${r}" fill="none" stroke="currentColor" stroke-opacity=".22" stroke-width="2.6"></circle>`
    + `<circle cx="10" cy="10" r="${r}" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" `
    + `stroke-dasharray="${on.toFixed(2)} ${c.toFixed(2)}" transform="rotate(-90 10 10)"></circle></svg>`;
}
async function refreshContext() {
  const m = $("#ctx-meter");
  if (!S.convId || !S.conv?.messages?.length) { m.classList.add("hidden"); return; }
  try {
    const { provider, model } = currentModel();
    const c = await api(`/api/conversations/${S.convId}/context?` + qs({ provider, model,
      agent: $("#tools-toggle")?.checked ? 1 : 0, mode: $("#mode-select")?.value || "normal" }));
    const pct = Math.min(100, Math.round(100 * c.used / Math.max(1, c.budget)));
    const k = (n) => n >= 1000 ? (n / 1000).toFixed(n >= 10000 ? 0 : 1) + "k" : n;
    S.ctxInfo = { pct, used: c.used, budget: c.budget, summarized: c.summarized };
    m.innerHTML = ctxRingSvg(pct);
    const tip = `Contexto usado (estimado): ${pct} % · ${c.used} de ${c.budget} tokens`
      + (c.summarized ? ". Ya se resumió una parte antigua." : ". Al llenarse, lo antiguo se resume solo; /compact lo resume ahora.");
    m.title = tip;
    m.setAttribute("aria-label", tip);
    m.classList.toggle("warn", pct >= 70 && pct < 90); m.classList.toggle("full", pct >= 90);
    m.classList.remove("hidden");
  } catch { m.classList.add("hidden"); }
}
// Detalle del anillo: contexto, velocidad de la última respuesta y resumen (/compact).
function openContextPanel() {
  $("#ctx-pop")?.remove();
  const info = S.ctxInfo; if (!info) return;
  const msgs = S.conv?.messages || [];
  const last = [...msgs].reverse().find((x) => x.role === "assistant" && x.meta?.stats?.tokens_per_second);
  const k = (n) => n >= 1000 ? (n / 1000).toFixed(n >= 10000 ? 0 : 1) + "k" : n;
  const pop = h("div", { id: "ctx-pop", class: "usage-pop", role: "dialog", "aria-label": "Contexto y velocidad" },
    h("div", { class: "dialog-head" }, h("b", {}, "Contexto y velocidad"),
      h("button", { class: "icon-btn", title: "Cerrar", "aria-label": "Cerrar", onclick: () => pop.remove() }, ico("x"))),
    h("div", { class: "meter" },
      h("div", { class: "meter-head" }, h("span", {}, "Contexto usado (estimado)"), h("b", {}, info.pct + " %")),
      h("div", { class: "meter-bar", "data-level": info.pct >= 90 ? "full" : info.pct >= 70 ? "high" : "ok" },
        h("span", { style: `width:${info.pct}%` })),
      h("small", { class: "muted" }, `${k(info.used)} de ${k(info.budget)} tokens`
        + (info.summarized ? " · ya se resumió una parte antigua" : " · al llenarse, lo antiguo se resume solo"))),
    last ? h("div", { class: "meter-head" }, h("span", {}, "Velocidad de la última respuesta"),
      h("b", {}, last.meta.stats.tokens_per_second.toFixed(1) + " tok/s")) : null,
    h("div", { class: "row end" }, h("button", { class: "ghost small", onclick: () => { pop.remove(); compactNow(); } }, "Resumir ahora (/compact)")));
  $(".composer").append(pop); fitPicker(pop);
  const close = (ev) => { if (!pop.contains(ev.target) && ev.target !== $("#ctx-meter")) { pop.remove(); document.removeEventListener("pointerup", close, true); } };
  setTimeout(() => document.addEventListener("pointerup", close, true), 0);
}
$("#ctx-meter").addEventListener("click", (e) => {
  e.stopPropagation();
  if ($("#ctx-pop")) $("#ctx-pop").remove(); else openContextPanel();
});
async function compactNow() {
  if (!S.convId) { toast("No hay conversación que resumir"); return; }
  toast("Resumiendo…", 4000);
  try {
    const { provider, model } = currentModel();
    const r = await api(`/api/conversations/${S.convId}/compact`, { method: "POST", body: { provider, model } });
    toast(`Resumida: ${r.before} → ${r.used} tokens`, 5000);
    await openConversation(S.convId);
  } catch (e) { toast(e.message, 6000); }
}

// --- Conectores: GitHub, servidores MCP (catálogo, remotos) y plugins -----------------------------------
async function loadConnectors(refresh = false) {
  drawGithub();
  drawBrowserExt();
  const mine0 = $("#conn-mine"), cat0 = $("#conn-catalog");
  if (mine0 && !mine0.children.length) mine0.replaceChildren(skeleton(3));
  if (cat0 && !cat0.children.length) cat0.replaceChildren(skeleton(3));
  let d;
  try { d = await api("/api/connectors" + (refresh ? "?refresh=true" : "")); } catch (e) { toast(e.message); $("#conn-mine")?.replaceChildren(); $("#conn-catalog")?.replaceChildren(); return; }
  const mine = $("#conn-mine"); mine.innerHTML = "";
  if (!d.mine.length && !d.plugin_servers.length) mine.append(h("div", { class: "empty-box" }, ico("plug", "empty-ico"),
    h("p", {}, "Aún no tienes conectores. Añade uno del catálogo y la IA usará sus herramientas (siempre pidiendo permiso la primera vez)."),
    h("button", { class: "primary small", onclick: () => $("#conn-catalog")?.scrollIntoView({ behavior: "smooth", block: "start" }) }, ico("plus"), "Ver el catálogo")));
  for (const c of d.mine) {
    const state = !c.enabled ? ["off", "Apagado"] : c.ok ? ["ok", `Conectado · ${c.tools} herramienta${c.tools === 1 ? "" : "s"}`] : c.error ? ["err", c.error] : ["idle", "Se conecta al usarlo (o pulsa «Comprobar todos»)"];
    mine.append(h("div", { class: "conn-row" },
      h("span", { class: "conn-dot", "data-state": state[0] }),
      h("div", { class: "grow conn-info" }, h("b", {}, c.name), h("small", { class: "muted", title: c.summary }, (c.remote ? "Remoto · " : "") + c.summary),
        h("small", { class: "conn-state", "data-state": state[0] }, state[1])),
      h("label", { class: "check", title: c.enabled ? "Apagar" : "Encender" }, h("input", { type: "checkbox", class: "switch", checked: c.enabled,
        onchange: async (e) => { try { await api(`/api/connectors/${encodeURIComponent(c.name)}`, { method: "PATCH", body: { enabled: e.target.checked } }); loadConnectors(); } catch (er) { toast(er.message); } } })),
      h("button", { class: "icon-btn", title: "Quitar", "aria-label": `Quitar ${c.name}`, onclick: async () => {
        if (!(await uiConfirm(`¿Quitar el conector «${c.name}»?`, { aceptar: "Quitar", peligro: true }))) return;
        await api(`/api/connectors/${encodeURIComponent(c.name)}`, { method: "DELETE" }); loadConnectors();
      } }, ico("trash"))));
  }
  for (const c of d.plugin_servers) mine.append(h("div", { class: "conn-row" }, h("span", { class: "conn-dot", "data-state": c.ok ? "ok" : c.error ? "err" : "idle" }),
    h("div", { class: "grow conn-info" }, h("b", {}, c.name), h("small", { class: "muted" }, "De un plugin" + (c.ok ? ` · ${c.tools} herramientas` : c.error ? ` · ${c.error}` : "")))));
  const cat = $("#conn-catalog"); cat.innerHTML = "";
  const have = new Set(d.mine.map((c) => c.name));
  for (const it of d.catalog) {
    const needsNode = it.kind === "npx" && !d.node;
    cat.append(h("div", { class: "conn-card" },
      h("div", { class: "row" }, h("span", { class: "conn-ico" }, ico(it.icon)), h("b", { class: "grow" }, it.name),
        h("small", { class: "muted" }, it.kind === "remote" ? "Remoto" : "Local")),
      h("p", { class: "muted small" }, it.desc),
      needsNode ? h("p", { class: "small warn-text" }, "Este conector necesita Node.js. Instálalo desde nodejs.org (versión LTS) y reinicia G3. ",
        h("a", { class: "btn-link", href: "https://nodejs.org", target: "_blank", rel: "noopener" }, "Abrir nodejs.org ", ico("external"))) : null,
      h("button", { class: "ghost small", onclick: () => connectorDialog(it) }, ico("plus"), "Conectar")));
  }
  loadPlugins();
}
function connectorDialog(it) {
  const inputs = {};
  const dlg = h("dialog", { class: "export-dialog" },
    h("h3", {}, `Conectar ${it.name}`), h("p", { class: "muted" }, it.desc),
    ...it.fields.map((f) => h("label", {}, f.label, inputs[f.key] = h("input", { type: f.type === "password" ? "password" : "text", autocomplete: "off",
      placeholder: it.uses_github_token && f.key === "token" ? "Vacío = usar el token de GitHub de arriba" : "" }), h("small", { class: "muted" }, f.help))),
    h("p", { class: "muted small" }, "Por defecto, «Automático»: la IA usa sus herramientas sin preguntar. Siempre preguntan, "
      + "también en «Automático» y en «Control total»: rutas protegidas, la configuración de G3 (bloqueada) y las "
      + "acciones sensibles del navegador (enviar, comprar, pagar, borrar…). Si prefieres que pregunte, pon «Preguntar» "
      + "en Ajustes → Permisos (aquí puedes marcar «permitir siempre aquí» para una conversación)."),
    h("div", { class: "row end" },
      h("button", { class: "ghost", onclick: () => dlg.close() }, "Cancelar"),
      h("button", { class: "primary", onclick: async (e) => {
        const b = e.currentTarget; b.disabled = true; b.textContent = "Conectando…";
        const values = Object.fromEntries(Object.entries(inputs).map(([k, el]) => [k, el.value]));
        try {
          const r = await api("/api/connectors", { method: "POST", body: { id: it.id, values } });
          dlg.close();
          toast(r.ok ? `«${r.name}» conectado: ${r.tools} herramientas` : `«${r.name}» añadido` + (r.error ? `, pero no responde: ${r.error}` : ""), 7000);
          loadConnectors();
        } catch (er) {
          // Sin Node.js el servidor rechaza el conector: el aviso lleva enlace para instalarlo
          toast(/Node\.js/.test(er.message)
            ? h("span", {}, er.message + " ", h("a", { href: "https://nodejs.org", target: "_blank", rel: "noopener" }, "Abrir nodejs.org"))
            : er.message, 6000);
          b.disabled = false; b.textContent = "Conectar";
        }
      } }, "Conectar")));
  dlg.addEventListener("close", () => dlg.remove());
  document.body.append(dlg); dlg.showModal();
  inputs[it.fields[0]?.key]?.focus();
}
async function drawBrowserExt() {
  const box = $("#conn-browser-ext"); if (!box) return;
  let s = {}; try { s = await api("/api/browser/status"); } catch (e) { toast(e.message); return; }
  const path = $("#ext-path"); if (path) path.textContent = s.extension_dir || "";
  const btn = $("#ext-open-folder");
  if (btn) btn.onclick = async () => {
    try { await api("/api/browser/extension/open", { method: "POST" }); }
    catch (e) { toast(e.message, 6000); }
  };
}
async function drawGithub() {
  const box = $("#conn-github"); box.innerHTML = "";
  box.append(h("div", { class: "row" }, h("span", { class: "conn-ico" }, ico("git")), h("b", { class: "grow" }, "GitHub"), h("small", { class: "muted" }, "Comprobando…")));
  let s = {}; try { s = await api("/api/github/status"); } catch { /* */ }
  box.innerHTML = "";
  const tok = h("input", { type: "password", placeholder: "github_pat_… o ghp_…", autocomplete: "off", "aria-label": "Token de GitHub" });
  const save = async (value) => {
    try { const r = await api("/api/github/token", { method: "PUT", body: { token: value } }); toast(r.connected ? `Conectado como ${r.login}` : (value ? r.error || "No se pudo conectar" : "GitHub desconectado"), 5000); drawGithub(); }
    catch (e) { toast(e.message); }
  };
  box.append(h("div", { class: "row" }, h("span", { class: "conn-ico" }, ico("git")), h("b", { class: "grow" }, "GitHub"),
    s.connected ? h("span", { class: "conn-state", "data-state": "ok" }, `Conectado como ${s.login}`) : h("span", { class: "conn-state", "data-state": s.error ? "err" : "off" }, s.error || "Sin conectar")));
  box.append(h("p", { class: "muted small" }, "La IA puede leer tus repositorios, issues, pull requests y el estado de las Actions, y —pidiéndote permiso— crear issues, comentar y abrir pull requests. En Code, además, clona y sube cambios con git."));
  if (s.connected && s.from_env) box.append(h("p", { class: "muted small" }, "El token viene de la variable de entorno GITHUB_TOKEN/GH_TOKEN."));
  box.append(h("div", { class: "row" }, tok,
    h("button", { class: "primary small", onclick: () => tok.value.trim() && save(tok.value.trim()) }, s.connected ? "Cambiar token" : "Conectar"),
    s.connected && !s.from_env ? h("button", { class: "ghost small", onclick: async () => { if (await uiConfirm("¿Desconectar GitHub?", { aceptar: "Desconectar" })) save(""); } }, "Desconectar") : null,
    h("a", { class: "ghost small btn-link", href: "https://github.com/settings/personal-access-tokens/new", target: "_blank", rel: "noopener" }, "Crear un token ", ico("external"))));
  box.append(h("p", { class: "muted small" }, "Al crear el token elige los repositorios y da permiso de lectura y escritura a «Contents», «Issues» y «Pull requests» (y lectura de «Actions»)."));
}
async function loadPlugins() {
  let d; try { d = await api("/api/plugins"); } catch { return; }
  drawPlugins(d.plugins);
}
function drawPlugins(list) {
  const box = $("#plugin-list"); box.innerHTML = "";
  if (!list.length) { box.append(h("p", { class: "muted" }, "No hay plugins instalados.")); return; }
  for (const p of list) {
    const parts = [p.skills.length ? `${p.skills.length} habilidad${p.skills.length > 1 ? "es" : ""}` : null,
      p.commands.length ? `${p.commands.length} comando${p.commands.length > 1 ? "s" : ""}` : null,
      p.mcp.length ? `${p.mcp.length} conector${p.mcp.length > 1 ? "es" : ""}` : null].filter(Boolean).join(" · ");
    const det = h("details", { class: "plugin-det" }, h("summary", {}, "Ver contenido"),
      ...p.skills.map((s) => h("div", { class: "small" }, h("b", {}, "Habilidad · " + s.name), " — ", s.description || "")),
      ...p.commands.map((c) => h("div", { class: "small" }, h("code", {}, "/" + c.name + (c.hint ? " " + c.hint : "")), " — ", c.description || "")),
      ...p.mcp.map((m) => h("div", { class: "small" }, h("b", {}, "Conector · " + m))));
    box.append(h("div", { class: "plugin-row" + (p.enabled ? "" : " off") },
      h("div", { class: "grow" }, h("b", {}, p.name), p.version ? h("small", { class: "muted" }, " v" + p.version) : null,
        h("div", { class: "muted small" }, p.description || ""), h("div", { class: "small" }, parts || "vacío"), det),
      h("label", { class: "check", title: p.enabled ? "Apagar" : "Encender" }, h("input", { type: "checkbox", class: "switch", checked: p.enabled,
        onchange: async (e) => { const r = await api(`/api/plugins/${encodeURIComponent(p.id)}`, { method: "PATCH", body: { enabled: e.target.checked } }); drawPlugins(r.plugins); loadPluginCommands(); } })),
      h("button", { class: "icon-btn", title: "Desinstalar", "aria-label": `Desinstalar ${p.name}`, onclick: async () => {
        if (!(await uiConfirm(`¿Desinstalar «${p.name}»?`, { aceptar: "Desinstalar", peligro: true }))) return;
        const r = await api(`/api/plugins/${encodeURIComponent(p.id)}`, { method: "DELETE" }); drawPlugins(r.plugins); loadPluginCommands();
      } }, ico("trash"))));
  }
}
$("#plugin-install").addEventListener("submit", async (e) => {
  e.preventDefault();
  const src = $("#plugin-source").value.trim(); if (!src) return;
  const b = e.target.querySelector("button"); b.disabled = true; b.textContent = "Instalando…";
  try {
    const r = await api("/api/plugins/install", { method: "POST", body: { source: src } });
    $("#plugin-source").value = ""; drawPlugins(r.plugins); loadPluginCommands();
    toast(`Instalado: ${r.installed.join(", ")}`, 5000);
  } catch (er) { toast(er.message, 7000); }
  finally { b.disabled = false; b.textContent = "Instalar"; }
});
$("#conn-refresh").addEventListener("click", async (e) => {
  const b = e.currentTarget; b.disabled = true; b.textContent = "Comprobando…";
  try { await loadConnectors(true); } finally { b.disabled = false; b.textContent = "Comprobar todos"; }
});
