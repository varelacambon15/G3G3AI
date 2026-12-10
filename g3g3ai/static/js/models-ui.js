// G3 · Iconos, estado, proveedores, selector de modelos, menús y permisos.
// Parte 2/8 de la interfaz: se cargan en orden y comparten el ámbito global.
// --- Iconos (línea, monocromos, como en Claude) ---------------------------------------------------
const ICON_PATHS = {
  chat: '<path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.4A8 8 0 1 1 21 12Z"/>',
  code: '<path d="m8 9-4 3 4 3M16 9l4 3-4 3M13.5 5l-3 14"/>',
  cube: '<path d="M12 3 4 7.5v9L12 21l8-4.5v-9L12 3Z"/><path d="M4 7.5 12 12l8-4.5M12 12v9"/>',
  project: '<path d="M4 7.5V18a1.5 1.5 0 0 0 1.5 1.5h13A1.5 1.5 0 0 0 20 18V9.5A1.5 1.5 0 0 0 18.5 8h-6L10.5 5.5h-5A1.5 1.5 0 0 0 4 7Z"/><path d="M8.5 13h7M8.5 16h4"/>',
  share: '<circle cx="6" cy="12" r="2.2"/><circle cx="18" cy="6" r="2.2"/><circle cx="18" cy="18" r="2.2"/><path d="M8 11l8-4M8 13l8 4"/>',
  clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
  folder: '<path d="M3.5 7.5A1.5 1.5 0 0 1 5 6h4l2 2h8a1.5 1.5 0 0 1 1.5 1.5v8A1.5 1.5 0 0 1 19 19H5a1.5 1.5 0 0 1-1.5-1.5v-10Z"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1Z"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  sliders: '<path d="M4 7h10M18 7h2M4 17h4M12 17h8"/><circle cx="16" cy="7" r="2"/><circle cx="10" cy="17" r="2"/>',
  sidebar: '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M9.5 4.5v15"/>',
  menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
  panelRight: '<rect x="3.5" y="4.5" width="17" height="15" rx="2.5"/><path d="M15 4.5v15"/>',
  new: '<path d="M12 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-6"/><path d="M18.4 3.6a2 2 0 0 1 2.9 2.9L12 15.8 8 17l1.2-4 9.2-9.4Z"/>',
  copy: '<rect x="8.5" y="8.5" width="11" height="11" rx="2"/><path d="M15.5 8.5V6a1.5 1.5 0 0 0-1.5-1.5H6A1.5 1.5 0 0 0 4.5 6v8A1.5 1.5 0 0 0 6 15.5h2.5"/>',
  retry: '<path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 5v6h-6"/>',
  pencil: '<path d="M16.5 3.8a2 2 0 0 1 2.8 2.8L8 18l-4 1 1-4L16.5 3.8Z"/>',
  rewind: '<path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11"/>',
  play: '<path d="m7 5 12 7-12 7V5Z"/>',
  file: '<path d="M14 3.5H7A1.5 1.5 0 0 0 5.5 5v14A1.5 1.5 0 0 0 7 20.5h10a1.5 1.5 0 0 0 1.5-1.5V8L14 3.5Z"/><path d="M14 3.5V8h4.5"/>',
  download: '<path d="M12 4v11M7.5 10.5 12 15l4.5-4.5M5 19.5h14"/>',
  doc: '<path d="M14 3.5H7A1.5 1.5 0 0 0 5.5 5v14A1.5 1.5 0 0 0 7 20.5h10a1.5 1.5 0 0 0 1.5-1.5V8L14 3.5Z"/><path d="M14 3.5V8h4.5M9 12.5h6M9 16h6"/>',
  search: '<circle cx="11" cy="11" r="6.5"/><path d="m20 20-4.4-4.4"/>',
  terminal: '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="m7.5 9.5 3 2.5-3 2.5M12.5 15h4"/>',
  globe: '<circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17M12 3.5c2.5 2.4 3.5 5.3 3.5 8.5s-1 6.1-3.5 8.5c-2.5-2.4-3.5-5.3-3.5-8.5s1-6.1 3.5-8.5Z"/>',
  mail: '<rect x="3.5" y="5.5" width="17" height="13" rx="2"/><path d="m4 7 8 6 8-6"/>',
  git: '<circle cx="6" cy="6" r="2"/><circle cx="6" cy="18" r="2"/><circle cx="18" cy="9" r="2"/><path d="M6 8v8M18 11c0 4-6 3-11 6"/>',
  cpu: '<rect x="6.5" y="6.5" width="11" height="11" rx="1.5"/><path d="M9.5 3.5v3M14.5 3.5v3M9.5 17.5v3M14.5 17.5v3M3.5 9.5h3M3.5 14.5h3M17.5 9.5h3M17.5 14.5h3"/>',
  users: '<circle cx="9" cy="8" r="3.5"/><path d="M3 20c.5-3.5 3-5.5 6-5.5s5.5 2 6 5.5M16 4.5a3.5 3.5 0 0 1 0 7M18 14.8c1.7.7 2.8 2.5 3 5.2"/>',
  lock: '<rect x="5" y="10.5" width="14" height="10" rx="2"/><path d="M8 10.5V7.5a4 4 0 0 1 8 0v3"/>',
  clip: '<path d="m20 11.5-8.2 8.2a5 5 0 0 1-7.1-7.1l8.6-8.6a3.4 3.4 0 0 1 4.8 4.8l-8.6 8.6a1.7 1.7 0 0 1-2.4-2.4l7.9-7.9"/>',
  camera: '<path d="M4 8.5A1.5 1.5 0 0 1 5.5 7H8l1.5-2h5L16 7h2.5A1.5 1.5 0 0 1 20 8.5v9a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 17.5v-9Z"/><circle cx="12" cy="13" r="3.5"/>',
  image: '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><circle cx="9" cy="10" r="1.8"/><path d="m20.5 16-5-5-9 8.5"/>',
  check: '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
  x: '<path d="M6 6l12 12M18 6 6 18"/>',
  chevron: '<path d="m9 6 6 6-6 6"/>',
  arrowUp: '<path d="M12 19V5M6 11l6-6 6 6"/>',
  mic: '<rect x="9" y="3.5" width="6" height="11" rx="3"/><path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v2.5"/>',
  speaker: '<path d="M4.5 9.5h3l4.5-4v13l-4.5-4h-3z"/><path d="M15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11"/>',
  stop: '<rect x="7" y="7" width="10" height="10" rx="1.5" fill="currentColor" stroke="none"/>',
  spark: '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M5.6 5.6l2.8 2.8M15.6 15.6l2.8 2.8M5.6 18.4l2.8-2.8M15.6 8.4l2.8-2.8"/>',
  brain: '<path d="M9 4.5A2.5 2.5 0 0 0 6.5 7v.3A3 3 0 0 0 4.5 10c0 .9.4 1.7 1 2.2A3 3 0 0 0 7 17.5 2.5 2.5 0 0 0 12 18V6.5A2 2 0 0 0 9 4.5ZM15 4.5A2.5 2.5 0 0 1 17.5 7v.3a3 3 0 0 1 2 2.7c0 .9-.4 1.7-1 2.2a3 3 0 0 1-1.5 5.3A2.5 2.5 0 0 1 12 18"/>',
  alert: '<path d="M12 4 2.8 19.5h18.4L12 4Z"/><path d="M12 10v4.5M12 17.2v.1"/>',
  info: '<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5M12 8v.1"/>',
  minus: '<path d="M6 12h12"/>',
  trash: '<path d="M4 7h16M9 7V4.5h6V7M6.5 7l1 13h9l1-13"/>',
  pin: '<path d="M9 4h6l-1 6 3 3H7l3-3-1-6zM12 13v7"/>',
  star: '<path d="m12 4 2.4 5 5.4.6-4 3.7 1.1 5.4L12 16l-4.9 2.7 1.1-5.4-4-3.7 5.4-.6z"/>',
  plug: '<path d="M9 3v5M15 3v5M7 8h10v3a5 5 0 0 1-10 0zM12 16v5"/>',
  key: '<circle cx="8" cy="15" r="3.5"/><path d="m10.5 12.5 8-8M16 7l2.5 2.5M14 9l2 2"/>',
  bolt: '<path d="M13 3 5 13.5h5.5L10 21l8-10.5h-5.5L13 3Z"/>',
  eye: '<path d="M2.5 12S6 6 12 6s9.5 6 9.5 6-3.5 6-9.5 6-9.5-6-9.5-6Z"/><circle cx="12" cy="12" r="2.8"/>',
  eyeOff: '<path d="M4 4l16 16"/><path d="M9.5 6.4A9.6 9.6 0 0 1 12 6c6 0 9.5 6 9.5 6a16 16 0 0 1-2.7 3.4M6.2 8.3A15.7 15.7 0 0 0 2.5 12S6 18 12 18a9.8 9.8 0 0 0 3.3-.6"/><path d="M9.9 9.9a2.8 2.8 0 0 0 3.9 3.9"/>',
  library: '<path d="M4 19.5V6a1.5 1.5 0 0 1 1.5-1.5H10v15H5.5A1.5 1.5 0 0 1 4 19.5Z"/><path d="M10 4.5h4.5A1.5 1.5 0 0 1 16 6v13.5H10"/><path d="m17.8 8 2.7 10.6"/><path d="M6.8 9h1.4M6.8 12h1.4"/>',
  external: '<path d="M14 4h6v6"/><path d="m20 4-8.5 8.5"/><path d="M18 14v4.5A1.5 1.5 0 0 1 16.5 20h-11A1.5 1.5 0 0 1 4 18.5v-11A1.5 1.5 0 0 1 5.5 6H10"/>',
  shield: '<path d="M12 3.5 5 6v5.5c0 4.4 2.8 7.6 7 9 4.2-1.4 7-4.6 7-9V6l-7-2.5Z"/><path d="m9 12 2 2 4-4"/>',
  flask: '<path d="M9.5 3h5M10.5 3v5.2L5.2 17.4A2 2 0 0 0 7 20.5h10a2 2 0 0 0 1.8-3.1L13.5 8.2V3"/><path d="M7.5 14.5h9"/>',
  skip: '<path d="M5 5.5v13l9-6.5-9-6.5Z"/><path d="M18 5.5v13"/>',
  // Iconos añadidos para lote 17 (reemplazan emojis)
  starOutline: '<path d="m12 4 2.4 5 5.4.6-4 3.7 1.1 5.4L12 16l-4.9 2.7 1.1-5.4-4-3.7 5.4-.6z" fill="none" stroke="currentColor" stroke-width="1.7"/>',
  hourglass: '<path d="M6 4h12M6 4v16M6 20h12M10 8v8M14 8v8"/>',
};
function ico(name, cls = "") {
  const s = document.createElement("span");
  s.className = "ico" + (cls ? " " + cls : "");
  s.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICON_PATHS[name] || ICON_PATHS.file}</svg>`;
  return s;
}
function paintIcons(root = document) {
  root.querySelectorAll("[data-icon]").forEach((el) => {
    if (el.dataset.painted) return;
    el.dataset.painted = "1";
    el.prepend(ico(el.dataset.icon));
    if (el.classList.contains("ico") || el.classList.contains("logo") || el.classList.contains("plus")) el.replaceWith(...el.childNodes);
  });
}
paintIcons();

// Herramientas en lenguaje normal (como Claude Code): «Leyó app.py», «Ejecutó `pytest`»
const TOOL_UI = {
  list_dir: ["folder", "Listó", "Listando", "path"], read_file: ["file", "Leyó", "Leyendo", "path"],
  read_table: ["file", "Leyó la tabla", "Leyendo la tabla", "path"],
  grep_files: ["search", "Buscó", "Buscando", "pattern"], search_files: ["search", "Buscó archivos", "Buscando archivos", "query"],
  write_file: ["doc", "Escribió", "Escribiendo", "path"], edit_file: ["pencil", "Editó", "Editando", "path"],
  create_document: ["doc", "Creó", "Creando", "path"], run_command: ["terminal", "Ejecutó", "Ejecutando", "command"],
  build_exe: ["terminal", "Compiló", "Compilando", "script"], web_search: ["globe", "Buscó en la web", "Buscando en la web", "query"],
  fetch_url: ["globe", "Abrió", "Abriendo", "url"], mail_search: ["mail", "Buscó en el correo", "Buscando en el correo", "query"],
  mail_read: ["mail", "Leyó el correo", "Leyendo el correo", "id"], mail_save_attachments: ["clip", "Guardó adjuntos en", "Guardando adjuntos en", "folder"],
  compare_dirs: ["folder", "Comparó carpetas", "Comparando carpetas", "a"], system_info: ["cpu", "Consultó este ordenador", "Consultando este ordenador", null],
  delegate: ["users", "Ayudante", "Ayudante trabajando", "task"], delegate_edit: ["users", "Ayudante (copia aislada)", "Ayudante trabajando", "task"],
  apply_patch: ["check", "Aplicó la propuesta", "Aplicando la propuesta", "id"], github: ["git", "GitHub", "GitHub", "action"],
  request_folder_access: ["lock", "Pidió acceso a", "Pidiendo acceso a", "path"], app_settings: ["gear", "Ajustes", "Ajustes", "action"], team_delegate: ["users", "Delegó en", "Delegando en", "member"], diagnose: ["check", "Comprobó G3", "Comprobando G3", null], steam_games: ["cube", "Juegos de Steam", "Juegos de Steam", "query"],
  game_diagnostics: ["cube", "Diagnosticó", "Diagnosticando", "game"], generate_image: ["image", "Generó una imagen", "Generando una imagen", null], generate_music: ["mic", "Generó música", "Generando música", "prompt"], generate_video: ["play", "Generó un vídeo", "Generando un vídeo", "prompt"],
  ask_local_model: ["cpu", "Consultó el modelo local", "Consultando el modelo local", null],
  manage_models: ["cube", "Gestionó modelos", "Gestionando modelos", "action"],
  propose_options: ["flask", "Propuso opciones", "Preparando opciones", null],
  browser: ["globe", "Navegador", "Navegador", null],
};

// --- Estado general ----------------------------------------------------------------------
async function refreshStatus() {
  try {
    S.status = await api("/api/status");
    const l = S.status.llama, pill = $("#status-pill");
    pill.className = "pill " + l.state;
    const prog = l.state === "loading" && l.progress?.pct ? ` ${l.progress.pct} %` : "";
    const loadingName = l.state === "loading" && l.model ? " " + l.model.replace(/\.gguf$/i, "") : "";
    pill.textContent = { ready: "● " + l.model, loading: `◌ cargando${loadingName}…${prog}`, error: "✕ error", stopped: "○ sin modelo local" }[l.state];
    pill.title = l.error || l.model_path || "";
    if (S.view === "models") renderLlamaStatus();
    updateModelBtn();
    // El modelo local cargado sale el primero del selector: se reordena al cambiar el estado, sin recargar la página.
    const sig = loadedSignature();
    if (MS.catalog.length && MS.loadedSig !== undefined && sig !== MS.loadedSig) {
      MS.loadedSig = sig;
      renderModelSelect();
      $("#model-picker input")?.dispatchEvent(new Event("input"));
    }
    MS.loadedSig = sig;
  } catch { /* */ }
}

// --- Proveedores y selector de modelo -------------------------------------------------------
// Favoritos y ocultos del selector (se guardan en el servidor y se sincronizan entre equipos)
const MS = { favs: [], hidden: [], catalog: [] };  // catalog: [{value, label, group, pid}]
// Modelos que no sirven para chatear (embeddings): fuera de los dos selectores.
const EMBEDDING_RE = /(^|[-_./:])(embedding|embeddings|embed)([-_./:]|$)/i;
const isEmbeddingModel = (name) => EMBEDDING_RE.test(String(name || ""));
// Modelos que no son de conversación (voz, proyectores) y modelos de imagen: se muestran aparte.
const NONCHAT_RE = /(^|[-_./:])(asr|whisper|embedding|embeddings|embed|mmproj|tts|vad|parakeet|sensevoice|kokoro|piper|xtts|bark|vocoder)([-_./:]|$)/i;
const isNonChatModel = (name) => NONCHAT_RE.test(String(name || ""));
const IMAGE_MODEL_RE = /(^|[-_.])(sd|sdxl|flux|stable-diffusion|z-image|qwen-image|wan)([-_.\d]|$)/i;
const isImageModel = (name) => IMAGE_MODEL_RE.test(String(name || ""));
// ¿Hay motor y algún modelo de chat descargado? Si no, «Modelo local» no debe parecer disponible.
async function localModelInfo() {
  const l = S.status?.llama;
  if (!l) return { ok: true };   // aún no hay estado: no marcarlo como roto por error
  if (!l.binary) return { ok: false, reason: "sin motor — instálalo en Modelos" };
  if (l.model) return { ok: true };
  try {
    const files = await api("/api/models/local");
    const chat = files.filter((m) => !m.mmproj && !m.dspark && !isNonChatModel(m.name) && !isImageModel(m.name));
    if (chat.length) return { ok: true };
  } catch { /* sin lista: se marca como no disponible */ }
  return { ok: false, reason: "sin modelo — carga uno en Modelos" };
}
// Agrupación común al selector del chat y al de Tareas: Favoritos primero y luego un grupo por proveedor.
// Los ocultos no salen, salvo el valor ya elegido (para no perderlo al editarlo).
function modelMenuGroups(prev) {
  const groups = [];
  const cargado = MS.catalog.filter(isLoadedModel);   // el local cargado va el primero, antes que favoritos y APIs
  if (cargado.length) groups.push(["Cargado ahora", cargado]);
  const favs = MS.catalog.filter((m) => MS.favs.includes(m.value) && !cargado.includes(m));
  if (favs.length) groups.push(["Favoritos", favs]);
  const byGroup = new Map();
  for (const m of MS.catalog) {
    if (MS.favs.includes(m.value) || cargado.includes(m)) continue;
    if (MS.hidden.includes(m.value) && m.value !== prev) continue;
    if (!byGroup.has(m.group)) byGroup.set(m.group, []);
    byGroup.get(m.group).push(m);
  }
  for (const [group, items] of byGroup) groups.push([group, items]);
  return groups;
}
// Etiqueta con proveedor cuando el mismo nombre aparece en varios proveedores.
function repeatedModelLabels() {
  const seen = new Map();
  for (const m of MS.catalog) seen.set(m.label, (seen.get(m.label) || 0) + 1);
  return seen;
}
async function loadModelPrefs() {
  if (!S.settings) { try { S.settings = await api("/api/settings"); } catch { S.settings = null; } }
  MS.favs = S.settings?.model_favorites || []; MS.hidden = S.settings?.model_hidden || [];
}
async function saveModelPrefs() {
  try {
    S.settings = await api("/api/settings", { method: "PUT", body: { model_favorites: MS.favs, model_hidden: MS.hidden } });
  } catch (e) { toast(e.message); }
}
async function loadProviders() {
  S.providers = await api("/api/providers");
  await loadModelPrefs();
  const prev = store.get("model", "local::local");
  updateAutoTitle();
  const local = await localModelInfo();
  // «En este equipo»: TODOS los GGUF descargados, con tamaño, si cabe en memoria y tok/s medidos (lote 20).
  const entries = [];
  let files = [];
  try { files = await api("/api/models/local"); } catch { /* sin lista: sólo la entrada genérica */ }
  // DSpark: borradores para acelerar (no son modelos de chat); los otros filtros, igual que en el panel.
  const chat = files.filter((m) => !m.mmproj && !m.dspark && !m.partial && !isNonChatModel(m.name) && !isImageModel(m.name) && !isEmbeddingModel(m.name));
  for (const f of chat) {
    entries.push({ value: `local::${f.path}`, path: f.path, label: f.label || f.name.replace(/\.gguf$/i, ""),
      group: "En este equipo", pid: "local", size: f.size, fit: f.fit || "", fitDetail: f.fit_detail || "",
      tps: f.tps || null, loaded: !!f.loaded, disabled: !local.ok, note: local.ok ? "" : local.reason });
  }
  // El modelo cargado fuera de la carpeta de modelos (o sin lista) no se pierde: entrada genérica.
  const lm = S.status?.llama?.model;
  const known = chat.some((f) => f.name === lm) || lm && entries.some((e) => e.label === lm.replace(/\.gguf$/i, ""));
  if (!chat.length || (lm && !known)) {
    const localLabel = lm ? `${lm}` : local.ok ? "Modelo local (cárgalo en Modelos)" : `Modelo local — ${local.reason}`;
    entries.unshift({ value: "local::local", label: localLabel, group: "En este equipo", pid: "local",
      disabled: !local.ok, note: local.ok ? "" : local.reason });
  }
  MS.catalog = entries;
  const empty = [];
  // «Solo modelos locales»: el selector no ofrece proveedores de la nube (el servidor además los rechaza).
  if (!S.settings) { try { S.settings = await api("/api/settings"); } catch { /* sin ajustes: se muestran todos */ } }
  const localOnly = !!S.settings?.local_only;
  for (const p of S.providers.filter((p) => !["local", "auto"].includes(p.id) && p.enabled && !localOnly)) {
    let models = S.models[p.id];
    if (!models) {
      try { models = S.models[p.id] = await api(`/api/providers/${p.id}/models`); }
      catch (e) { models = []; toast(`${p.name}: ${providerErrorText(e.message)}`); }
    }
    if (!models.length) empty.push(p.name);
    for (const m of models) {
      if (isEmbeddingModel(m)) continue;   // embeddings: no sirven para conversar y no deben aparecer
      MS.catalog.push({ value: `${p.id}::${m}`, label: `${m}`, group: p.name, pid: p.id });
    }
  }
  renderModelSelect(prev, empty);
  renderTaskModelSelect();
}
// ¿Está este modelo local cargado (o cargándose) ahora mismo? Se mira el estado vivo de las ranuras.
function isLoadedModel(m) {
  if (!m || m.pid !== "local") return false;
  const slots = (S.status?.llama?.slots || []).filter((x) => x.state === "ready" || x.state === "loading");
  if (!S.status?.llama?.slots) return !!m.loaded;
  if (m.path) return slots.some((x) => x.model === m.path.split(/[\\/]/).pop());
  const lm = S.status.llama.model;   // entrada genérica «local::local»
  return !!lm && slots.length > 0 && m.label === lm;
}
const loadedSignature = () => (S.status?.llama?.slots || [])
  .filter((x) => x.state === "ready" || x.state === "loading").map((x) => `${x.model}:${x.state}`).sort().join("|");
// Insignia de los modelos locales en el selector: cargado · si cabe · velocidad medida (lote 20).
function localNote(m) {
  if (m.pid !== "local") return "";
  const bits = [];
  if (isLoadedModel(m)) bits.push(S.loadWatch?.value === m.value ? `Cargando${loadPct()}` : "Cargado");
  if (m.fit) bits.push(m.fit);
  if (m.tps) bits.push(`${Math.round(m.tps)} tok/s`);
  return bits.join(" · ");
}
const loadPct = () => { const p = S.status?.llama?.progress?.pct; return p ? ` ${p} %` : "…"; };
const fmtGB = (b) => b ? `${(b / 1024 ** 3).toFixed(1).replace(".", ",")} GB` : "";
function renderModelSelect(prev, empty = []) {
  const sel = $("#model-select");
  prev = prev || sel.value || store.get("model", "local::local");
  sel.innerHTML = "";
  for (const [group, items] of modelMenuGroups(prev)) {
    const g = h("optgroup", { label: group });
    for (const m of items) {
      // En «Favoritos» se añade siempre el proveedor; en el resto sólo si el nombre se repite.
      const label = group === "Favoritos" ? `${m.label.replace(/^(💻|☁) /, "")} · ${m.group}` : m.label;
      g.append(h("option", { value: m.value, disabled: m.disabled || null },
        label + (isLoadedModel(m) ? " · cargado" : "") + (MS.hidden.includes(m.value) ? " (oculto)" : "")));
    }
    sel.append(g);
  }
  for (const name of empty) sel.append(h("optgroup", { label: name }, h("option", { disabled: true }, "(sin modelos — revisa la clave API)")));
  const nHidden = MS.catalog.filter((m) => MS.hidden.includes(m.value)).length;
  sel.append(h("optgroup", { label: "──────" }, h("option", { value: "__manage__" }, "Gestionar modelos…" + (nHidden ? ` (${nHidden} ocultos)` : ""))));
  if ([...sel.options].some((o) => o.value === prev)) sel.value = prev;
  updateFavButton();
}
function renderTaskModelSelect() {
  const sel = document.querySelector("#task-form select[name=model], #task-form [name=model]");
  if (!sel) return;
  const prev = sel.value;
  sel.innerHTML = "";
  sel.append(h("option", { value: "" }, "Modelo del chat actual"));
  // Las mismas opciones que el selector principal: favoritos, ocultos respetados y un grupo por proveedor.
  const repeated = repeatedModelLabels();
  for (const [group, items] of modelMenuGroups(prev)) {
    const g = h("optgroup", { label: group });
    for (const m of items) {
      const label = m.label + (repeated.get(m.label) > 1 ? ` · ${m.group}` : "") +
        (MS.hidden.includes(m.value) ? " (oculto)" : "");
      g.append(h("option", { value: m.value }, label));
    }
    sel.append(g);
  }
  if (prev && [...sel.options].some((o) => o.value === prev)) sel.value = prev;
}
// --- Selector de modelos con buscador ---------------------------------------------------------
const shortModel = (m) => {
  if (!m) return "Elige un modelo";
  if (m.pid === "local") {
    if (m.value && m.value !== "local::local" && m.label) return m.label;   // cada GGUF con su nombre
    return m.note ? `Modelo local · ${m.note}`
      : S.status?.llama?.model ? S.status.llama.model.replace(/\.gguf$/i, "") : "Modelo local";
  }
  return m.label.split("/").pop();
};
function updateModelBtn() {
  const b = $("#model-btn"); if (!b) return;
  const auto = $("#auto-toggle").checked;
  const m = MS.catalog.find((x) => x.value === $("#model-select").value);
  const loading = !auto && S.loadWatch && S.loadWatch.value === m?.value ? ` · cargando${loadPct()}` : "";
  b.querySelector(".mb-name").textContent = auto ? "Auto (local ↔ API)" : shortModel(m) + loading;
  b.title = auto ? "En modo Auto el modelo se elige solo; desactívalo en el menú «+» para elegir" : (m ? `${m.label} · ${m.group} — Ctrl+Mayús+M` : "Elegir modelo");
  b.disabled = auto;
}
function pickModel(value) {
  const item = MS.catalog.find((x) => x.value === value);
  if (item?.disabled) { toast(item.note || "Ese modelo no está disponible", 5000); return; }
  const retry = !!S.retryAfterModel;
  const prevValue = $("#model-select").value;
  S.retryAfterModel = false;
  setTimeout(() => refreshUsage(), 0);
  const sel = $("#model-select");
  if (![...sel.options].some((o) => o.value === value)) renderModelSelect(value);   // un modelo oculto también se puede elegir
  sel.value = value; sel.dispatchEvent(new Event("change"));
  const rec = [value, ...store.get("recent_models", []).filter((x) => x !== value)].slice(0, 5);
  store.set("recent_models", rec);
  updateModelBtn(); closeModelPicker();
  // Elegir un modelo local no cargado = cargarlo ya (lote 22): se libera el que hubiera cargado (uno solo a la vez).
  // Elegir uno de API no toca el local. Si se está respondiendo con el local, la carga espera al siguiente envío.
  if (item?.pid !== "local") S.loadWatch = null;
  else if (item.path && !S.streaming && !(typeof localRunning === "function" && localRunning()) && !isLoadedModel(item)) loadLocalFromPicker(item, prevValue);
  else if (isLoadedModel(item) && S.loadWatch && S.loadWatch.value !== value) S.loadWatch = null;
  if (retry && !S.streaming) setTimeout(() => send("", [], true), 0);   // desde la tarjeta de error: reintentar con el nuevo
}
async function loadLocalFromPicker(item, prevValue) {
  const file = item.path.split(/[\\/]/).pop(), name = shortModel(item);
  const watch = S.loadWatch = { value: item.value, file };
  const fail = (msg) => {
    if (S.loadWatch !== watch) return;
    S.loadWatch = null;
    toast(`No se pudo cargar ${name}: ${String(msg || "error desconocido").slice(0, 300)}`, 9000);
    const prev = MS.catalog.find((m) => m.value === prevValue);
    // Vuelve al modelo anterior si sigue disponible (uno de API, o un local que siga cargado).
    if (prev && !prev.disabled && (prev.pid !== "local" || isLoadedModel(prev))) {
      const sel = $("#model-select"); sel.value = prevValue; sel.dispatchEvent(new Event("change"));
    }
    renderModelSelect(); updateModelBtn();
  };
  try { await api("/api/llama/load", { method: "POST", body: { path: item.path, exclusive: true } }); }
  catch (e) { fail(e.message); return; }
  toast(`Cargando ${name}… puedes escribir ya el mensaje`);
  while (S.loadWatch === watch) {
    await refreshStatus();
    if (S.loadWatch !== watch) return;
    const slot = (S.status?.llama?.slots || []).find((x) => x.model === file);
    if (slot?.state === "ready") { S.loadWatch = null; toast(`${name}: listo`); updateModelBtn(); renderModelSelect();
      if (!S.convId && typeof schedulePrewarm === "function") schedulePrewarm();   // ya va leyendo instrucciones y herramientas
      return; }
    if (!slot || slot.state === "error" || slot.state === "stopped") { fail(slot?.error || S.status?.llama?.error); return; }
    await new Promise((r) => setTimeout(r, 1000));
  }
}
function closeModelPicker() { const c = $("#mp-card"); if (c) c.remove(); $("#model-picker")?.remove(); document.removeEventListener("pointerup", pickerOutside, true); S.retryAfterModel = false; }
function pickerOutside(e) { if (!e.target.closest("#model-picker") && !e.target.closest("#model-btn")) closeModelPicker(); }
function openModelPicker() {
  if ($("#model-picker")) { closeModelPicker(); return; }
  if ($("#auto-toggle").checked) { toast("Estás en modo Auto: desactívalo en el menú «+» para elegir modelo"); return; }
  const cur = $("#model-select").value;
  const search = h("input", { type: "search", placeholder: "Buscar modelo o proveedor…", autocomplete: "off" });
  const list = h("div", { class: "mp-list", role: "listbox" });
  const pop = h("div", { id: "model-picker", class: "model-picker" }, search, list,
    h("div", { class: "mp-foot" },
      h("button", { class: "ghost small", onclick: () => { closeModelPicker(); openModelsDialog(); } }, "Gestionar modelos"),
      h("button", { class: "ghost small", onclick: () => { closeModelPicker(); providerDialog(); } }, ico("plus"), "Añadir proveedor")));
  let rows = [], hi = 0;
  const row = (m) => {
    const fav = MS.favs.includes(m.value);
    const note = localNote(m);
    const el = h("div", { class: "mp-row" + (m.value === cur ? " cur" : ""), role: "option", onclick: () => pickModel(m.value),
      onmouseenter: () => showModelInfo(m, el, pop), onpointerdown: () => showModelInfo(m, el, pop) },
      h("span", { class: "mp-ico" }, ico(m.pid === "local" ? "cpu" : "globe")),
      h("span", { class: "mp-name" }, h("b", {}, shortModel(m)),
        h("small", {}, note ? `${m.group} · ${note}${m.size ? " · " + fmtGB(m.size) : ""}` : m.group)),
      m.value === cur ? h("span", { class: "mp-check" }, ico("check")) : null,
      h("button", { class: "mp-star" + (fav ? " on" : ""), title: fav ? "Quitar de favoritos" : "Añadir a favoritos", onclick: async (e) => {
        e.stopPropagation();
        MS.favs = fav ? MS.favs.filter((x) => x !== m.value) : [...MS.favs, m.value];
        MS.hidden = MS.hidden.filter((x) => x !== m.value);
        renderModelSelect(); draw(); await saveModelPrefs();
      } }, ico("star")));
    rows.push({ el, value: m.value });
    return el;
  };
  const draw = () => {
    list.innerHTML = ""; rows = [];
    const q = search.value.trim().toLowerCase();
    const words = q.split(/\s+/).filter(Boolean);
    const match = (m) => words.every((w) => (m.label + " " + m.group + " " + m.value).toLowerCase().includes(w));
    const section = (title, items) => { if (items.length) list.append(h("div", { class: "mp-sec" }, title), ...items.map(row)); };
    if (q) section("Resultados", MS.catalog.filter(match).slice(0, 80));
    else {
      const cargado = MS.catalog.filter(isLoadedModel);
      const favs = MS.catalog.filter((m) => MS.favs.includes(m.value) && !cargado.includes(m));
      const rec = store.get("recent_models", []).map((v) => MS.catalog.find((m) => m.value === v)).filter((m) => m && !MS.favs.includes(m.value) && !cargado.includes(m));
      section("Cargado ahora", cargado); section("Favoritos", favs); section("Recientes", rec);
      const seen = new Set([...cargado, ...favs, ...rec].map((m) => m.value));
      const groups = new Map();
      for (const m of MS.catalog) {
        if (seen.has(m.value) || MS.hidden.includes(m.value)) continue;
        if (!groups.has(m.group)) groups.set(m.group, []);
        groups.get(m.group).push(m);
      }
      for (const [g, items] of groups) section(g, items);
    }
    if (!rows.length) list.append(h("p", { class: "muted mp-empty" }, q ? "Ningún modelo coincide." : "No hay modelos: añade un proveedor o carga uno local."));
    hi = Math.max(0, rows.findIndex((r) => r.value === cur)); if (q) hi = 0;
    mark();
  };
  const mark = () => rows.forEach((r, i) => {
    r.el.classList.toggle("hi", i === hi);
    if (i === hi) { r.el.scrollIntoView({ block: "nearest" }); const m = MS.catalog.find((x) => x.value === r.value); if (m) showModelInfo(m, r.el, pop); }
  });
  loadModelInfo().then(() => { if ($("#model-picker") === pop) mark(); });
  search.addEventListener("input", draw);
  search.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); hi = Math.min(rows.length - 1, hi + 1); mark(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); hi = Math.max(0, hi - 1); mark(); }
    else if (e.key === "Enter") { e.preventDefault(); if (rows[hi]) pickModel(rows[hi].value); }
    else if (e.key === "Escape") { e.preventDefault(); closeModelPicker(); $("#input").focus(); }
  });
  $(".composer").append(pop);
  fitPicker(pop);
  draw();
  search.focus();
  setTimeout(() => document.addEventListener("pointerup", pickerOutside, true), 0);
}
// Que el selector quepa siempre en la ventana: hacia arriba si hay sitio; si no, hacia abajo; y nunca más alto que el hueco
function fitPicker(pop) {
  const r = $(".composer").getBoundingClientRect(), margin = 12;
  const above = r.top - margin - 8, below = innerHeight - r.bottom - margin - 8;
  const down = above < 320 && below > above;
  pop.classList.toggle("down", down);
  pop.style.maxHeight = Math.max(160, Math.min(520, down ? below : above)) + "px";
}
window.addEventListener("resize", () => { const p = $("#model-picker"); if (p) fitPicker(p); });
$("#model-btn").addEventListener("click", openModelPicker);
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === "m") { e.preventDefault(); openModelPicker(); }
});

function updateFavButton() {
  updateModelBtn();
  if (typeof syncThinkBtn === "function") syncThinkBtn();   // el botón «Pensar» depende del modelo (sólo local)
  const v = $("#model-select").value, on = MS.favs.includes(v);
  const b = $("#fav-btn");
  b.replaceChildren(ico("star")); b.classList.toggle("on", on);
  b.title = on ? "Quitar de favoritos" : "Marcar este modelo como favorito";
  b.disabled = !v || v === "__manage__" || $("#auto-toggle").checked;
}
$("#fav-btn").addEventListener("click", async () => {
  const v = $("#model-select").value;
  if (!v || v === "__manage__") return;
  MS.favs = MS.favs.includes(v) ? MS.favs.filter((x) => x !== v) : [...MS.favs, v];
  MS.hidden = MS.hidden.filter((x) => x !== v);
  renderModelSelect(v); await saveModelPrefs();
  toast(MS.favs.includes(v) ? "Añadido a favoritos" : "Quitado de favoritos");
});
// Ventana «Gestionar modelos»
function openModelsDialog() { $("#md-search").value = ""; renderModelsDialog(); $("#models-dialog").showModal(); $("#md-search").focus(); }
$("#md-search").addEventListener("input", renderModelsDialog);
$("#md-filter").addEventListener("change", renderModelsDialog);
function renderModelsDialog() {
  const box = $("#md-list"); box.innerHTML = "";
  const q = $("#md-search").value.trim().toLowerCase(), f = $("#md-filter").value;
  const list = MS.catalog.filter((m) => (!q || m.value.toLowerCase().includes(q) || m.label.toLowerCase().includes(q)) &&
    (f !== "fav" || MS.favs.includes(m.value)) && (f !== "hidden" || MS.hidden.includes(m.value)) &&
    (f !== "visible" || !MS.hidden.includes(m.value)));
  if (!list.length) { box.append(h("p", { class: "muted" }, "Ningún modelo coincide.")); return; }
  const byGroup = new Map();
  list.forEach((m) => { if (!byGroup.has(m.group)) byGroup.set(m.group, []); byGroup.get(m.group).push(m); });
  const update = async (fn) => { fn(); renderModelsDialog(); renderModelSelect(); await saveModelPrefs(); };
  for (const [group, models] of byGroup) {
    const values = models.map((m) => m.value);
    box.append(h("div", { class: "md-group" },
      h("b", { class: "grow" }, `${group} `, h("span", { class: "muted" }, `(${models.length})`)),
      h("button", { class: "ghost small", title: "Oculta todos menos los favoritos",
        onclick: () => update(() => { MS.hidden = [...new Set([...MS.hidden, ...values.filter((v) => !MS.favs.includes(v))])]; }) }, ico("eyeOff"), " Ocultar todos"),
      h("button", { class: "ghost small", title: "Vuelve a mostrarlos en el selector",
        onclick: () => update(() => { MS.hidden = MS.hidden.filter((x) => !values.includes(x)); }) }, ico("eye"), " Mostrar todos")));
    for (const m of models) {
      const fav = MS.favs.includes(m.value), hid = MS.hidden.includes(m.value);
      box.append(h("div", { class: "md-row" + (hid ? " hidden-model" : "") },
        h("span", { class: "grow md-name" }, m.label.replace(/^(💻|☁) /, "")),
        h("button", { class: "icon-btn" + (fav ? " star-on" : ""), title: fav ? "Quitar de favoritos" : "Añadir a favoritos",
          "aria-label": fav ? "Quitar de favoritos" : "Añadir a favoritos",
          onclick: () => update(() => { MS.favs = fav ? MS.favs.filter((x) => x !== m.value) : [...MS.favs, m.value]; if (!fav) MS.hidden = MS.hidden.filter((x) => x !== m.value); }) }, ico("star")),
        h("button", { class: "icon-btn", title: hid ? "Mostrar en el selector" : "Ocultar del selector",
          "aria-label": hid ? "Mostrar en el selector" : "Ocultar del selector",
          onclick: () => update(() => { MS.hidden = hid ? MS.hidden.filter((x) => x !== m.value) : [...MS.hidden, m.value]; if (!hid) MS.favs = MS.favs.filter((x) => x !== m.value); }) }, ico(hid ? "eyeOff" : "eye"))));
    }
  }
}
let lastModel = null;
$("#model-select").addEventListener("focus", (e) => { lastModel = e.target.value; });
$("#model-select").addEventListener("change", (e) => {
  if (e.target.value === "__manage__") {  // no es un modelo: abre la ventana y vuelve al anterior
    e.target.value = lastModel || store.get("model", "local::local"); updateFavButton(); openModelsDialog(); return;
  }
  lastModel = e.target.value; store.set("model", e.target.value); updateFavButton();
  setTimeout(() => { if (typeof refreshContext === "function") refreshContext(); }, 0);  // el medidor depende del modelo
});
function currentModel() {
  if ($("#auto-toggle").checked) return { provider: "auto", model: "auto" };
  const [provider, ...rest] = $("#model-select").value.split("::");
  return { provider, model: rest.join("::") };
}
// Casilla Auto: desactivada por defecto; si se activa, el modelo se elige solo en cada mensaje.
function updateAutoTitle() {
  const r = S.status?.router, on = $("#auto-toggle").checked;
  $("#model-select").disabled = on;
  $("#auto-label").title = r
    ? `Elige solo entre ${r.fast.split("::").pop()} (${r.fast_ok ? "disponible" : "no disponible"}) y ${r.strong.split("::").pop()} (${r.strong_ok ? "disponible" : "no disponible"}). Se configura en Ajustes.`
    : "Elige automáticamente entre el modelo local y la API en cada mensaje";
}
$("#auto-toggle").checked = store.get("auto", false);
$("#auto-toggle").addEventListener("change", (e) => { store.set("auto", e.target.checked); updateAutoTitle(); updateFavButton(); });
$("#tools-toggle").checked = store.get("tools", true);   // el agente viene activado: sin él el modelo no puede ver nada del equipo
$("#tools-toggle").addEventListener("change", (e) => store.set("tools", e.target.checked));

// --- Menús «+» y herramientas --------------------------------------------------------------
function togglePopover(menu, btn) {
  const open = menu.classList.contains("hidden");
  $$(".popover").forEach((p) => p.classList.add("hidden"));
  $$(".round-btn").forEach((b) => b.classList.remove("open"));
  if (open) {
    menu.classList.remove("hidden"); btn.classList.add("open");
    // Los menús altos (el «+», con dos secciones) nunca deben salirse por arriba de la ventana
    if (menu.classList.contains("pop-menu")) {
      const top = btn.getBoundingClientRect().top;
      menu.style.maxHeight = Math.max(180, Math.round(top - 16)) + "px";
    }
  }
}
$("#plus-btn").addEventListener("click", (e) => { e.stopPropagation(); togglePopover($("#plus-menu"), e.currentTarget); });
$$(".popover").forEach((p) => p.addEventListener("click", (e) => e.stopPropagation()));
$$("#plus-menu > button, #top-menu > button").forEach((b) => b.addEventListener("click", () => {
  $$(".popover").forEach((p) => p.classList.add("hidden")); $$(".round-btn").forEach((x) => x.classList.remove("open"));
}));
document.addEventListener("click", () => { $$(".popover").forEach((p) => p.classList.add("hidden")); $$(".round-btn").forEach((b) => b.classList.remove("open")); });
const MODE_HINT = { normal: "Pregunta según Ajustes", plan: "Sólo lee y propone un plan; no cambia nada", edits: "Edita archivos sin preguntar; los comandos sí preguntan" };
$("#mode-select").value = store.get("mode", "normal");
$("#mode-select").addEventListener("change", (e) => { store.set("mode", e.target.value); renderActiveTools(); });
// Chips junto al cuadro de mensaje: SOLO aparecen cuando algo no está en su valor normal y el × lo devuelve a él.
function stateChip(label, title, clear) {
  return h("button", { class: "state-chip", title, onclick: clear },
    h("span", { class: "chip-label" }, label), h("span", { class: "chip-x", "aria-hidden": "true" }, ico("x")));
}
function renderActiveTools() {
  const box = $("#active-tools"); if (!box) return;
  box.innerHTML = "";
  const mode = $("#mode-select").value;
  $("#mode-hint").textContent = MODE_HINT[mode];
  const toolsOn = $("#tools-toggle").checked;
  const th = $("#tools-hint");
  if (th) th.textContent = toolsOn ? "Archivos y comandos (con tu permiso)" : "Desactivado: sólo conversación";
  // El valor actual de los permisos vive en el menú «+», sección «Cómo trabaja»
  const slot = $("#perm-slot");
  if (slot) { slot.innerHTML = ""; if (toolsOn) slot.append(permChip()); }
  if (S.temp || S.conv?.kind === "temp") {
    box.append(stateChip("Chat temporal", "No se guarda en el historial, la memoria ni la sincronización. Pulsa × para salir",
      () => { setView(S.code ? "code" : "chat", true); newChat(); }));
  }
  if (mode !== "normal" && toolsOn) {
    box.append(stateChip(mode === "plan" ? "Modo Plan" : "Aceptar ediciones",
      mode === "plan" ? "Sólo lee y propone un plan. Pulsa × para volver al modo normal" : "Edita archivos sin preguntar. Pulsa × para volver al modo normal",
      () => { $("#mode-select").value = "normal"; $("#mode-select").dispatchEvent(new Event("change")); }));
  }
  if ($("#auto-toggle").checked) {
    box.append(stateChip("Auto", "El modelo se elige solo en cada mensaje. Pulsa × para desactivarlo",
      () => { $("#auto-toggle").checked = false; $("#auto-toggle").dispatchEvent(new Event("change")); }));
  }
  if (!toolsOn) {
    box.append(stateChip("Agente desactivado", "La IA no puede ver archivos ni ejecutar comandos. Pulsa × para activarlo",
      () => { $("#tools-toggle").checked = true; $("#tools-toggle").dispatchEvent(new Event("change")); }));
  }
  const pv = typeof profileValue === "function" ? profileValue() : "";
  if (pv) {
    const p = (typeof PERSONAS !== "undefined" ? PERSONAS : []).find((x) => x.id === pv);
    box.append(stateChip("Perfil: " + (p ? p.name : pv), "Este chat usa un perfil de uso. Pulsa ✕ para quitarlo",
      () => { const sel = $("#profile-select"); if (sel) { sel.value = ""; sel.dispatchEvent(new Event("change")); } renderActiveTools(); }));
  }
  if (S.settings?.full_control) {
    box.append(stateChip("Control total", "La IA puede trabajar en todo el ordenador. Pulsa ✕ para desactivarlo",
      async () => {
        try { S.settings = await api("/api/settings", { method: "PUT", body: { full_control: false } }); toast("Control total desactivado"); }
        catch (e) { toast(e.message, 6000); }
        renderActiveTools();
      }));
  }
}
// --- Nivel de permisos en el propio chat: Manual / Semi-auto / Auto ----------------------------------
const PERM_LEVELS = {
  manual: { label: "Manual", icon: "lock", desc: "Te pregunta antes de cada comando y de cada cambio en tus archivos.",
            set: { ai_write: "ask", ai_commands: "ask", commands_trusted: false } },
  semi: { label: "Semi-auto", icon: "users", desc: "Crea y edita en tus carpetas y ejecuta lo habitual (python, pruebas, git de lectura) sin preguntar; pregunta ante lo nuevo o arriesgado.",
          set: { ai_write: "ask", ai_commands: "ask", commands_trusted: true } },
  auto: { label: "Auto", icon: "bolt", desc: "Hace lo que haga falta sin preguntar (siempre dentro de tus carpetas; lo peligroso se sigue bloqueando).",
          set: { ai_write: "auto", ai_commands: "auto", commands_trusted: true } },
};
function permLevel(st) {
  if (!st) return null;
  if (st.ai_write === "auto" && st.ai_commands === "auto") return "auto";
  return st.commands_trusted ? "semi" : "manual";
}
// Modo de permisos ACTUAL, en el lenguaje de Ajustes: lo muestra el chip de la barra del chat.
function permModeLabel(st = S.settings) {
  if (($("#mode-select")?.value || "normal") === "plan") return "Plan";   // modo Plan: sólo lectura
  if (!st) return null;
  if (st.full_control) return "Control total";
  const w = st.ai_write, c = st.ai_commands;
  if (w === "ask" || c === "ask") return "Preguntar";
  if (w === "auto" && c === "auto") return "Automático";
  return "Desactivado";
}
function permChip() {
  const lvl = permLevel(S.settings) || "manual", L = PERM_LEVELS[lvl];
  const mode = permModeLabel() || "Permisos";
  const chip = h("span", { class: "perm-chip perm-" + lvl,
    title: `Permisos actuales: ${mode}. Pulsa para cambiarlos (Ajustes → Permisos). ${L.desc}`,
    onclick: (e) => { e.stopPropagation(); permMenu(chip); } }, ico(L.icon), h("span", {}, " " + mode + " ▾"));
  if (!S.settings) api("/api/settings").then((st) => { S.settings = st; renderActiveTools(); }).catch(() => {});
  return chip;
}
function permMenu(anchor) {
  $("#perm-menu")?.remove();
  const cur = permLevel(S.settings);
  const menu = h("div", { id: "perm-menu", class: "file-menu perm-menu" },
    h("div", { class: "pm-title" }, "¿Cuánta libertad tiene el agente?"),
    Object.entries(PERM_LEVELS).map(([k, L]) => h("button", { class: k === cur ? "on" : "", onclick: async () => {
      menu.remove();
      try { S.settings = await api("/api/settings", { method: "PUT", body: L.set }); toast(`Permisos: ${L.label}`); }
      catch (e) { toast(e.message, 6000); }
      renderActiveTools();
    } }, h("span", { class: "pm-ico" }, ico(L.icon)), h("span", { class: "pm-text" }, h("b", {}, L.label), h("small", {}, L.desc)))));
  document.body.append(menu);
  const r = anchor.getBoundingClientRect();
  menu.style.left = Math.max(8, Math.min(innerWidth - menu.offsetWidth - 8, r.left)) + "px";
  menu.style.top = Math.max(8, r.top - menu.offsetHeight - 6) + "px";
  setTimeout(() => document.addEventListener("pointerup", function off(e) { if (!menu.contains(e.target)) { menu.remove(); document.removeEventListener("pointerup", off); } }), 0);
}
["auto-toggle", "tools-toggle"].forEach((id) => $("#" + id).addEventListener("change", renderActiveTools));

// --- Deshacer los cambios que la IA hizo en archivos ------------------------------------------
async function refreshChanges() {
  const b = $("#undo-btn");
  if (!S.convId) { b.classList.add("hidden"); S.changes = []; if (S.code) renderCodeChanges(); return; }
  if (!(S.view === "chat" || S.view === "code")) { b.classList.add("hidden"); return; }   // fuera de la conversación: oculto
  try {
    const { files } = await api(`/api/conversations/${S.convId}/changes`);
    S.changes = files;
    b.classList.toggle("hidden", !files.length);
    b.replaceChildren(ico("rewind"), ` Deshacer cambios de la IA (${files.length})`);
  } catch { b.classList.add("hidden"); S.changes = []; }
  codeState.diffs = {};
  if (S.code) renderCodeChanges();
}
$("#undo-btn").addEventListener("click", async () => {
  const list = (S.changes || []).map((c) => (c.created ? "Se borrará: " : "Se restaurará: ") + c.path).join("\n");
  if (!(await uiConfirm(`Los archivos que la IA tocó en esta conversación volverán a como estaban antes:\n\n${list}\n\n(No se pueden deshacer los comandos que haya ejecutado.) ¿Continuar?`, { aceptar: "Deshacer", peligro: true }))) return;
  try {
    const r = await api(`/api/conversations/${S.convId}/undo`, { method: "POST" });
    toast(`Deshecho: ${r.restored.length} restaurados, ${r.deleted.length} borrados` + (r.failed.length ? `, ${r.failed.length} con problemas` : ""), 5000);
    if (r.failed.length) console.warn(r.failed);
  } catch (e) { toast(e.message); }
  refreshChanges();
});

// --- Uso del plan y gasto (OpenCode Go, OpenRouter, DeepSeek…) -------------------------------------------
// Junto al selector de modelo: lo consumido del plan (5 h, semana, mes) o el saldo, según lo que diga el proveedor.
const USAGE = { pid: null, data: null, ticket: 0 };
const until = (iso) => {
  if (!iso) return "";
  const ms = new Date(iso) - Date.now(); if (!(ms > 0)) return "ya";
  const m = Math.round(ms / 60000), hh = Math.floor(m / 60), dd = Math.floor(hh / 24);
  return dd >= 1 ? `en ${dd} d ${hh % 24} h` : hh >= 1 ? `en ${hh} h ${m % 60} min` : `en ${m} min`;
};
const money = (v) => v == null ? "—" : v < 0.01 && v > 0 ? `$${v.toFixed(4)}` : `$${v.toFixed(2)}`;
// Lo que queda (o lo gastado) de un proveedor, en corto y en una línea: lo usan el indicador, el panel y la lista de todos.
function limitSummary(d) {
  if (!d || !d.kind) return null;
  const k = (n) => n >= 1e6 ? `${(n / 1e6).toFixed(1)} M` : n >= 1000 ? `${Math.round(n / 1000)} k` : String(n);
  if (d.meters?.length) {
    const top = d.meters.reduce((a, b) => (b.percent > a.percent ? b : a));
    return { short: `${top.percent} %`, level: top.status === "rate-limited" || top.percent >= 90 ? "full" : top.percent >= 70 ? "high" : "ok",
      title: d.meters.map((m) => `${m.name}: ${m.percent} % (se reinicia ${until(m.resets_at)})`).join("\n"),
      line: `${top.percent} % usado (${top.name}) · se reinicia ${until(top.resets_at)}` };
  }
  if (d.credits) {
    const c = d.credits;
    const txt = c.remaining != null ? money(c.remaining) : money(c.used);
    return { short: txt, level: c.remaining != null && c.remaining < 1 ? "high" : "ok",
      title: c.remaining != null ? `Saldo que queda: ${money(c.remaining)}` : `Gastado: ${money(c.used)}`,
      line: c.remaining != null ? `Saldo: ${money(c.remaining)}` : `Gastado: ${money(c.used)}` };
  }
  if (d.kind === "spend" && d.spend) {
    const sp = d.spend, pct = sp.budget ? sp.remaining / sp.budget : null;
    const gastado = `${money(sp.cost)}${sp.unpriced ? " + modelos sin precio" : ""}`;
    const tokens = sp.input + sp.output;
    return { short: sp.remaining != null ? money(sp.remaining) : sp.cost > 0 ? money(sp.cost) : tokens ? `${k(tokens)} tok` : "0 $",
      level: pct != null && pct < 0.1 ? "full" : pct != null && pct < 0.3 ? "high" : "ok",
      title: sp.remaining != null ? `Te quedan ${money(sp.remaining)} de tu límite de ${money(sp.budget)} este mes (gasto estimado por G3)`
        : `Gastado este mes desde G3: ${gastado}. Este proveedor no informa de su saldo: pon un límite en el panel para ver cuánto te queda.`,
      line: sp.remaining != null ? `Te quedan ${money(sp.remaining)} de ${money(sp.budget)} · gastado ${gastado}` : `Gastado este mes: ${gastado} (sin límite puesto)` };
  }
  return null;
}
async function refreshUsage(fresh = false) {
  const chip = $("#usage-chip"); if (!chip) return;
  const { provider } = currentModel();
  if (!provider || provider === "local" || provider === "auto") { chip.classList.add("hidden"); USAGE.pid = null; return; }
  const t = ++USAGE.ticket;
  let d = null;
  try { d = await api(`/api/providers/${encodeURIComponent(provider)}/limits` + (fresh ? "?fresh=true" : "")); } catch { d = null; }
  if (t !== USAGE.ticket) return;
  USAGE.pid = provider; USAGE.data = d;
  const sm = limitSummary(d);
  if (!sm) { chip.classList.add("hidden"); return; }
  chip.classList.remove("hidden");
  chip.textContent = sm.short; chip.dataset.level = sm.level; chip.title = sm.title;
}
function closeUsagePanel() { const p = document.querySelector(".usage-pop"); if (p) p.remove(); }
async function openUsagePanel() {
  closeUsagePanel();
  const { provider } = currentModel();
  const pop = h("div", { class: "usage-pop", role: "dialog", "aria-label": "Uso y gasto" }, h("p", { class: "muted" }, "Consultando…"));
  $(".composer").append(pop); fitPicker(pop);
  const close = (ev) => { if (!pop.contains(ev.target) && ev.target !== $("#usage-chip")) { closeUsagePanel(); document.removeEventListener("pointerup", close, true); } };
  setTimeout(() => document.addEventListener("pointerup", close, true), 0);
  let lim = null, err = null, month = null;
  try { lim = await api(`/api/providers/${encodeURIComponent(provider)}/limits?fresh=true`); } catch (e) { err = e.message; }
  try { month = await api("/api/usage"); } catch { /* */ }
  const pname = (S.providers || []).find((p) => p.id === provider)?.name || provider;
  pop.innerHTML = "";
  pop.append(h("div", { class: "dialog-head" }, h("b", {}, `Uso · ${pname}`),
    h("button", { class: "icon-btn", "aria-label": "Cerrar", onclick: closeUsagePanel }, ico("x"))));
  if (err) pop.append(h("p", { class: "warn-text" }, err));
  if (lim?.error) pop.append(h("p", { class: "warn-text" }, lim.error));
  if (lim?.kind === "spend" && lim.spend) {
    const sp = lim.spend, sm = limitSummary(lim);
    pop.append(h("div", { class: "meter" },
      h("div", { class: "meter-head" }, h("span", {}, "Gastado este mes (estimado por G3)"), h("b", {}, money(sp.cost))),
      sp.remaining != null ? h("div", { class: "meter-head" }, h("span", {}, "Te queda de tu límite"), h("b", {}, money(sp.remaining))) : null,
      h("div", { class: "meter-head" }, h("span", {}, "Tokens"), h("span", {}, `${sp.input} entrada · ${sp.output} salida`)),
      h("small", { class: "muted" }, "Este proveedor no informa de su saldo: G3 cuenta lo que gasta desde aquí. Pon un límite mensual para ver cuánto te queda.")));
    const inp = h("input", { type: "number", min: "0", step: "1", placeholder: "USD al mes", value: sp.budget || "", "aria-label": "Límite mensual en dólares" });
    pop.append(h("div", { class: "meter-head" }, h("span", {}, "Mi límite mensual"), inp,
      h("button", { class: "ghost small", onclick: async () => {
        try { await api(`/api/providers/${encodeURIComponent(provider)}/budget`, { method: "PUT", body: { usd: Number(inp.value) || 0 } }); toast("Límite guardado"); openUsagePanel(); }
        catch (e) { toast(e.message, 5000); } } }, "Guardar")));
    void sm;
  }
  for (const m of lim?.meters || []) {
    const lvl = m.status === "rate-limited" || m.percent >= 90 ? "full" : m.percent >= 70 ? "high" : "ok";
    pop.append(h("div", { class: "meter" },
      h("div", { class: "meter-head" }, h("span", {}, m.name), h("b", {}, m.status === "rate-limited" ? "Agotado" : `${m.percent} %`)),
      h("div", { class: "meter-bar", "data-level": lvl }, h("span", { style: `width:${Math.min(100, m.percent)}%` })),
      h("small", { class: "muted" }, `Se reinicia ${until(m.resets_at)}` + (m.resets_at ? ` (${new Date(m.resets_at).toLocaleString()})` : ""))));
  }
  if (lim?.kind === "opencode-go") pop.append(h("p", { class: "muted small" },
    "El límite de 5 horas es el 20 % del cupo mensual y el semanal el 50 % (se reinicia los lunes a las 00:00 UTC). Todos los modelos de Go comparten el mismo cupo; los gratuitos no lo gastan."));
  if (lim?.credits) {
    const c = lim.credits;
    pop.append(h("div", { class: "meter" }, ...[
      c.remaining != null ? h("div", { class: "meter-head" }, h("span", {}, "Saldo disponible"), h("b", {}, money(c.remaining))) : null,
      c.used != null ? h("div", { class: "meter-head" }, h("span", {}, "Gastado en la cuenta"), h("b", {}, money(c.used))) : null,
      c.limit != null ? h("div", { class: "meter-head" }, h("span", {}, "Límite de la clave"), h("b", {}, money(c.limit))) : null].filter(Boolean)));
  }
  const pm = month?.providers?.[provider];
  if (pm) {
    const rows = [["Respuestas este mes", String(pm.calls)]];
    if (pm.allowance) rows.push(["Descontado del cupo del plan", money(pm.allowance)]);
    rows.push(["Cobrado (fuera del plan)", money(pm.cost)]);
    if (pm.list_cost) rows.push(["Valor a precio normal", money(pm.list_cost)]);
    pop.append(h("div", { class: "usage-month" }, h("b", {}, "Desde G3 este mes"),
      ...rows.map(([k, v]) => h("div", { class: "meter-head" }, h("span", {}, k), h("span", {}, v)))));
  }
  if (month?.budget) pop.append(h("p", { class: "muted small" }, `Gasto total del mes: ${money(month.total.cost)} de tu límite de ${money(month.budget)}.`));
  const all = h("div", { class: "usage-month" });
  const btnAll = h("button", { class: "ghost small", onclick: async () => {
    btnAll.disabled = true; btnAll.textContent = "Consultando todos…";
    try {
      const r = await api("/api/limits/all?fresh=true");
      all.replaceChildren(h("b", {}, "Todos tus proveedores"), ...(r.providers || []).map((x) => {
        const sm = limitSummary(x.limits);
        return h("div", { class: "meter-head" }, h("span", {}, x.name),
          h("span", { class: sm ? "" : "muted", title: x.limits?.error || "" }, sm ? sm.line : (x.limits?.error || "Sin datos")));
      }));
    } catch (e) { all.replaceChildren(h("p", { class: "warn-text" }, e.message)); }
    btnAll.remove();
  } }, "Ver todos los proveedores");
  pop.append(all, btnAll);
  fitPicker(pop);
  refreshUsage();
}
$("#usage-chip").addEventListener("click", openUsagePanel);
$("#model-select").addEventListener("change", () => refreshUsage());
setInterval(() => { if (!document.hidden && USAGE.pid) refreshUsage(); }, 120000);

// --- Ficha de cada modelo (descripción, precios, contexto, cupo del plan) ----------------------------
MS.info = MS.info || null;
let modelInfoLoading = null;
function loadModelInfo() {
  if (MS.info) return Promise.resolve(MS.info);
  if (!modelInfoLoading) modelInfoLoading = api("/api/models/info").then((d) => (MS.info = d || {})).catch(() => (MS.info = {}));
  return modelInfoLoading;
}
const fmtTokM = (n) => n >= 1e6 ? `${+(n / 1e6).toFixed(n % 1e6 ? 1 : 0)} M` : n >= 1000 ? `${Math.round(n / 1000)} k` : String(n);  // P9: renombrado; «fmtTok» ya existia en chat.js y chocaba
const fmtPrice = (v) => v == null ? "?" : v === 0 ? "gratis" : `$${v < 0.1 ? v.toFixed(3) : v < 10 ? v.toFixed(2) : v.toFixed(0)}`;
function modelInfoCard(m) {
  const i = (MS.info || {})[m.value] || {};
  const card = h("div", { class: "mp-card-in" });
  card.append(h("b", {}, i.name || shortModel(m)), h("small", { class: "muted" }, m.group));
  if (m.pid === "local") {
    card.append(h("p", {}, "Se ejecuta en tu ordenador con llama.cpp: gratis, sin Internet y privado (nada sale del ordenador)."),
      h("p", { class: "muted small" }, "Más lento y menos capaz que los grandes modelos por API; ideal para lo privado o sin conexión. Se cambia en «Modelos»."));
    const facts = [];
    if (m.size) facts.push(["Tamaño", fmtGB(m.size)]);
    if (m.fit) facts.push(["Memoria", m.fit + (m.fitDetail ? ` — ${m.fitDetail}` : "")]);
    if (m.tps) facts.push(["Velocidad medida", `${Math.round(m.tps)} tok/s`]);
    if (m.loaded) facts.push(["Estado", "Cargado ahora"]);
    if (facts.length) card.append(h("dl", { class: "mp-facts" }, ...facts.flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v)])));
    return card;
  }
  if (i.desc) card.append(h("p", {}, i.desc));
  const facts = [];
  if (i.in != null || i.out != null) {
    facts.push(["Precio", i.in === 0 && i.out === 0 ? "Gratis" : `${fmtPrice(i.in)} entrada · ${fmtPrice(i.out)} salida (por millón de tokens)`]);
    if (i.cache_read != null) facts.push(["Caché", `${fmtPrice(i.cache_read)} por millón al releer contexto repetido`]);
    if (i.peak) facts.push(["Horas punta", "puede costar más en ciertas franjas"]);
  }
  if (i.ctx) facts.push(["Contexto", `${fmtTokM(i.ctx)} tokens` + (i.out_max ? ` · respuesta hasta ${fmtTokM(i.out_max)}` : "")]);
  const can = [i.vision ? "imágenes" : null, i.pdf ? "PDF" : null, i.tools ? "herramientas" : null, i.reasoning ? "razona" : null].filter(Boolean);
  if (can.length) facts.push(["Admite", can.join(" · ")]);
  if (i.go) {
    const mu = i.go.monthly;
    const val = typeof mu === "number" ? mu : mu && typeof mu === "object" ? (mu.go ?? Object.values(mu)[0]) : null;
    if (typeof val === "number") facts.push(["Cupo en Go", `$${val}/mes si sólo usas este modelo (≈ $${(val / 5).toFixed(0)} cada 5 h)` + (mu && typeof mu === "object" && mu["go-plus"] ? ` · Go Plus $${mu["go-plus"]}` : "")]);
    if (i.go.training) facts.push(["Privacidad (atención)", "entrena con tus peticiones"]);
    else if (i.go.zdr) facts.push(["Privacidad", "no guarda tus datos"]);
    if (i.go.limited_regions) facts.push(["Regiones", "no disponible en algunos países"]);
  }
  if (i.knowledge) facts.push(["Conocimiento hasta", i.knowledge]);
  if (i.open_weights) facts.push(["Pesos abiertos", "sí"]);
  if (facts.length) card.append(h("dl", { class: "mp-facts" }, ...facts.flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v)])));
  if (!i.desc && !facts.length) card.append(h("p", { class: "muted small" }, MS.info ? "Este proveedor no publica descripción ni precios de sus modelos." : "Cargando información…"));
  return card;
}
function showModelInfo(m, row, pop) {
  if (!pop || !pop.isConnected) return;
  let card = $("#mp-card");
  if (!card) { card = h("div", { id: "mp-card", class: "mp-card", role: "tooltip" }); document.body.append(card); }
  card.replaceChildren(modelInfoCard(m));
  const pr = pop.getBoundingClientRect(), rr = row.getBoundingClientRect(), w = 300;
  card.style.width = w + "px";
  if (pr.left > w + 16) {                         // a la izquierda del selector, a la altura de la fila
    card.style.left = (pr.left - w - 10) + "px";
    card.style.top = Math.max(8, Math.min(rr.top - 8, innerHeight - card.offsetHeight - 8)) + "px";
  } else {                                        // pantalla estrecha: encima o debajo del selector
    card.style.left = Math.max(8, pr.left) + "px";
    card.style.width = Math.min(w, innerWidth - 16) + "px";
    const above = pr.top - card.offsetHeight - 8;
    card.style.top = (above > 8 ? above : Math.min(innerHeight - card.offsetHeight - 8, pr.bottom + 8)) + "px";
  }
}
