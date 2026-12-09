// G3 · Perfiles de uso («personas»): selector junto al modelo y gestión en Ajustes.
// Se carga después de settings.js y comparte el ámbito global.
let PERSONAS = [];
let PERSONA_MODEL_CHANGED = false;

async function loadProfiles() {
  try { PERSONAS = await api("/api/profiles") || []; } catch { PERSONAS = []; }
  renderProfileSelect();
  renderProfilesSettings();
}

function profileValue() {
  return $("#profile-select")?.value || "";
}

function renderProfileSelect() {
  const sel = $("#profile-select");
  if (!sel) return;
  const cur = sel.value || "";
  sel.replaceChildren(h("option", { value: "" }, "Sin perfil"),
    ...PERSONAS.map((p) => h("option", { value: p.id }, `${p.emoji ? p.emoji + " " : ""}${p.name}`)));
  sel.value = PERSONAS.some((p) => p.id === cur) ? cur : "";
  sel.classList.toggle("hidden", !PERSONAS.length);
}

function syncProfileSelect(pid) {
  const sel = $("#profile-select");
  if (!sel) return;
  if (pid && PERSONAS.some((p) => p.id === pid)) sel.value = pid;
  else if (!pid) sel.value = "";
  const p = PERSONAS.find((x) => x.id === sel.value);
  if (!p) return;
  const mode = $("#mode-select");
  if (mode && p.permissions) mode.value = p.permissions;
  const tools = $("#tools-toggle");
  if (tools && p.mode === "agent") { tools.checked = true; tools.dispatchEvent(new Event("change")); }
}

// Ajusta los controles del cuadro de texto al elegir un perfil (modelo, agente, permisos).
function applyProfileControls() {
  const p = PERSONAS.find((x) => x.id === profileValue());
  if (!p) { if (typeof renderActiveTools === "function") renderActiveTools(); return; }
  if (p.model) {
    const opt = [...($("#model-select")?.options || [])].find((o) => o.value === p.model);
    if (opt) { $("#model-select").value = p.model; if (typeof updateFavButton === "function") updateFavButton(); }
  }
  const tools = $("#tools-toggle");
  if (tools && p.mode === "agent") { tools.checked = true; tools.dispatchEvent(new Event("change")); }
  const mode = $("#mode-select");
  if (mode && p.permissions) { mode.value = p.permissions; mode.dispatchEvent(new Event("change")); }
  if (typeof renderActiveTools === "function") renderActiveTools();   // el chip de perfil se pinta al momento
}

$("#profile-select")?.addEventListener("change", applyProfileControls);

// --- Gestión en Ajustes ------------------------------------------------------------------
function profileModelName(v) {
  if (!v) return "el modelo actual";
  const m = (typeof MS !== "undefined" && MS.catalog || []).find((x) => x.value === v);
  return m ? m.label : v;
}

function profileFields(p = {}) {
  const models = [["", "El modelo actual del chat"]].concat(
    (typeof MS !== "undefined" && MS.catalog || []).map((m) => [m.value, `${m.label} · ${m.group}`]));
  if (p.model && !models.some((m) => m[0] === p.model)) models.push([p.model, p.model + " (no disponible ahora)"]);
  const teams = [["", "Ninguno"]].concat(((S.settings?.teams || [])).map((t) => [t.id, t.name]));
  return [
    { key: "name", label: "Nombre", value: p.name || "", required: true },
    { key: "emoji", label: "Icono (emoji)", value: p.emoji || "", placeholder: "😀" },
    { key: "model", label: "Modelo", type: "select", value: p.model || "", options: models },
    { key: "instructions", label: "Instrucciones", type: "textarea", rows: 4, value: p.instructions || "" },
    { key: "temperature", label: "Temperatura", type: "number", value: p.temperature ?? 0.7, help: "0 = preciso · 1 = creativo" },
    { key: "mode", label: "Modo", type: "select", value: p.mode || "chat",
      options: [["chat", "Chat (sin herramientas por defecto)"], ["agent", "Agente (archivos y comandos)"]] },
    { key: "permissions", label: "Permisos del agente", type: "select", value: p.permissions || "normal",
      options: [["normal", "Normal (según Ajustes)"], ["plan", "Plan (sólo leer)"], ["edits", "Aceptar ediciones"]] },
    { key: "web", label: "Puede buscar en internet", type: "select", value: p.web ? "si" : "no", options: [["no", "No"], ["si", "Sí"]] },
    { key: "mail", label: "Puede leer el correo", type: "select", value: p.mail ? "si" : "no", options: [["no", "No"], ["si", "Sí"]] },
    { key: "folders", label: "Carpetas propias (una por línea)", type: "textarea", rows: 2,
      value: (p.folders || []).join("\n"), help: "Se añaden a las que ya puede leer y modificar." },
    { key: "team", label: "Equipo", type: "select", value: p.team || "", options: teams },
  ];
}

async function editProfile(p = null) {
  const v = await uiForm(p ? `Editar perfil «${p.name}»` : "Nuevo perfil", profileFields(p || {}));
  if (!v) return;
  const body = {
    name: v.name, emoji: v.emoji, model: v.model, instructions: v.instructions,
    temperature: parseFloat(v.temperature) || 0, mode: v.mode, permissions: v.permissions,
    web: v.web === "si", mail: v.mail === "si",
    folders: String(v.folders || "").split(/\n+/).map((s) => s.trim()).filter(Boolean),
    team: v.team || "",
  };
  try {
    if (p) await api(`/api/profiles/${encodeURIComponent(p.id)}`, { method: "PATCH", body });
    else await api("/api/profiles", { method: "POST", body });
    await loadProfiles();
    toast(p ? "Perfil actualizado" : "Perfil creado");
  } catch (e) { toast(e.message, 6000); }
}

function renderProfilesSettings() {
  const box = $("#profiles-box");
  if (!box) return;
  box.replaceChildren(skeleton(3));
  box.innerHTML = "";
  if (!PERSONAS.length) {
    box.append(h("div", { class: "empty-box" }, ico("users", "empty-ico"),
      h("p", { class: "muted" }, "Aún no hay perfiles. Un perfil cambia de una vez el modelo, las instrucciones, el modo y los permisos."),
      h("button", { class: "primary small", onclick: () => editProfile(null) }, ico("plus"), "Crear perfil")));
    return;
  }
  for (const p of PERSONAS) {
    box.append(h("div", { class: "profile-row" },
      h("span", { class: "profile-emoji" }, p.emoji || "👤"),
      h("div", { class: "grow" },
        h("b", {}, p.name),
        h("div", { class: "muted small" },
          [profileModelName(p.model), p.mode === "agent" ? "agente" : "chat",
           p.permissions === "edits" ? "acepta ediciones" : p.permissions === "plan" ? "sólo leer" : null,
           p.web ? "web" : null, p.mail ? "correo" : null,
           (p.folders || []).length ? `${p.folders.length} carpeta(s)` : null,
           p.team ? "equipo" : null].filter(Boolean).join(" · ")),
        p.instructions ? h("div", { class: "muted small profile-desc" }, p.instructions) : null),
      h("div", { class: "row" },
        h("button", { class: "ghost small", onclick: () => editProfile(p) }, "Editar"),
        h("button", { class: "ghost small", onclick: async () => {
          try { await api(`/api/profiles/${encodeURIComponent(p.id)}/duplicate`, { method: "POST" }); await loadProfiles(); }
          catch (e) { toast(e.message); }
        } }, "Duplicar"),
        h("button", { class: "danger small", onclick: async () => {
          if (!(await uiConfirm(`¿Borrar el perfil «${p.name}»?`, { aceptar: "Borrar", peligro: true }))) return;
          try { await api(`/api/profiles/${encodeURIComponent(p.id)}`, { method: "DELETE" }); await loadProfiles(); }
          catch (e) { toast(e.message); }
        } }, "Borrar"))));
  }
  box.append(h("button", { class: "ghost small", onclick: () => editProfile(null) }, "+ Nuevo perfil"));
}

loadProfiles();
