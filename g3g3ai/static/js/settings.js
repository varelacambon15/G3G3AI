// G3 · Ajustes, sincronización, proveedores y nube.
// Parte 7/8 de la interfaz: se cargan en orden y comparten el ámbito global.
// --- Ajustes ---------------------------------------------------------------------------
const FIELDS = [
  ["memory_enabled", "Usar la memoria entre conversaciones", "checkbox"],
  ["memory_auto", "La IA puede guardar recuerdos por su cuenta", "checkbox", "Cada recuerdo nuevo aparece en el chat. También puedes decirle «recuerda que…» u «olvida…»."],
  ["memory_api", "Enviar la memoria también a modelos por API", "checkbox", "Si lo desactivas, sólo el modelo local conoce tus recuerdos."],
  ["close_to_tray", "Cerrar la ventana la oculta en la bandeja", "checkbox", "Sigue funcionando en segundo plano: los atajos y las tareas programadas continúan."],
  ["desktop_open_at_login", "Abrir G3 al iniciar Windows", "checkbox", "Se abre minimizado en la bandeja del sistema."],
  ["desktop_notifications", "Avisos de Windows al terminar", "checkbox", "Respuestas largas, aprobaciones pendientes, tareas programadas y descargas de modelos."],
  ["desktop_quick_hotkey", "Atajo: pregunta rápida", "text", "Por defecto ctrl+alt+space. Vacío = desactivado."],
  ["desktop_actions_hotkey", "Atajo: acciones sobre el texto seleccionado", "text", "Por defecto ctrl+alt+r. Vacío = desactivado."],
  ["desktop_capture_hotkey", "Atajo: preguntar sobre la pantalla", "text", "Por defecto ctrl+alt+p. Vacío = desactivado."],
  ["quick_actions", "Acciones del menú de selección (una por línea)", "lines", "Formato: «Etiqueta = instrucción». Se muestran al pulsar el atajo de acciones."],
  ["vision_fallback", "Modelo para describir imágenes (visión)", "model", "Cuando el modelo elegido no ve imágenes (p.ej. DeepSeek), éste las describe. Vacío = el local si tiene visión."],
  ["context_budget", "Contexto máximo para APIs (tokens)", "number", "Por encima, lo más antiguo de la conversación se resume automáticamente."],
  ["image_provider", "Imágenes: proveedor", "imgprov", "Escribe «/imagen descripción» en el chat o pide a la IA que dibuje algo."],
  ["image_model", "Imágenes: modelo (API)", "text", "OpenAI: gpt-image-1 · Gemini: imagen-3.0-generate-002 · OpenRouter: google/gemini-2.5-flash-image"],
  ["image_mode", "Imágenes: tipo de API", "imgmode"],
  ["image_size", "Imágenes: tamaño", "imgsize"],
  ["image_dir", "Carpeta de imágenes", "text", "Vacío = ~/G3G3AI-imagenes"],
  ["sd_steps", "Local: pasos", "number", "1–4 para modelos «turbo»; 20–30 para modelos normales."],
  ["sd_cfg", "Local: CFG", "number", "1.0 para «turbo»; ~7 para modelos normales."],
  ["sd_max_side", "Local: tamaño máximo (px)", "number", "En equipos modestos, 512 es razonable; más grande tarda mucho más."],
  ["music_provider", "Música: proveedor", "mediaprov", "Replicate y fal.ai alojan muchos modelos de música (necesitan su clave, abajo). «Local» usa un comando tuyo. Pide a la IA «hazme una música…»."],
  ["music_model", "Música: modelo", "text", "Replicate: propietario/nombre (p. ej. meta/musicgen) · fal.ai: como en su web (p. ej. fal-ai/stable-audio)."],
  ["music_command", "Música local: comando", "text", "Sólo con «Local». Debe escribir el archivo en {output}; también puede usar {prompt} y {duration}. Se ejecuta sin consola de comandos."],
  ["music_input", "Música: parámetros extra (JSON)", "text", "Opcional, p. ej. {\"model_version\": \"stereo-large\"}. Se añaden a la petición."],
  ["music_dir", "Carpeta de música", "text", "Vacío = carpeta de imágenes\musica"],
  ["video_provider", "Vídeo: proveedor", "mediaprov", "Generar vídeo con IA suele costar dinero y tardar minutos. El montaje local (imágenes + audio → vídeo) lo hace la IA con FFmpeg desde «Programas del PC»."],
  ["video_model", "Vídeo: modelo", "text", "Replicate: propietario/nombre (p. ej. minimax/video-01) · fal.ai: como en su web."],
  ["video_confirm", "Pedir confirmación antes de generar un vídeo", "checkbox", "Con «Control total» no se pregunta."],
  ["video_input", "Vídeo: parámetros extra (JSON)", "text", "Opcional. Se añaden a la petición."],
  ["video_dir", "Carpeta de vídeos", "text", "Vacío = carpeta de imágenes\videos"],
  ["replicate_api_key", "Clave de Replicate", "password", "replicate.com → Account settings → API tokens."],
  ["fal_api_key", "Clave de fal.ai", "password", "fal.ai → Dashboard → Keys."],
  ["media_timeout_min", "Música y vídeo: tiempo máximo (min)", "number", "Si el proveedor tarda más, se cancela el trabajo."],
  ["router_mode", "Modo Auto: estrategia", "router"],
  ["router_fast", "Modo Auto: modelo rápido", "model", "Normalmente el local (gratis, privado)."],
  ["router_strong", "Modo Auto: modelo potente", "model", "Normalmente una API (DeepSeek, Claude…). Se usa para código, análisis, documentos largos y el modo agente."],
  ["default_system_prompt", "Instrucciones del sistema", "textarea"],
  ["temperature", "Temperatura", "number", "0 = preciso · 1 = creativo"],
  ["max_tokens", "Máx. tokens por respuesta", "number"],
  ["models_dir", "Carpeta de modelos", "text"],
  ["llama_server_path", "Ruta de llama-server", "text", "Vacío = autodetectar (motor incluido en la edición completa o descargado en la carpeta de datos de G3)."],
  ["llama_ctx", "Contexto por defecto", "number", "0 = automático: se calcula con la memoria libre y el tamaño del modelo. Más contexto = más RAM."],
  ["llama_threads", "Hilos (0 = auto)", "number"],
  ["llama_gpu_layers", "Capas en GPU", "number", "0 = sólo procesador. >0 usa el motor Vulkan (Intel, AMD o NVIDIA); 99 = todas las capas. También acepta «auto». El cambio se aplica al recargar el modelo."],
  ["llama_idle_unload", "Liberar el modelo tras inactividad (min)", "number", "0 = nunca. Pasado ese tiempo sin usarlo se cierra para dejar libre la memoria, avisando en Modelos."],
  ["local_max_loaded", "Modelos locales cargados a la vez (0 = auto)", "number", "1 = uno (de toda la vida). 2 = dos a la vez: el del chat y un segundo que queda residente si caben en memoria; si no caben, se libera el que llevase más tiempo sin usarse. 0 = automático: uno a la vez."],
  ["local_helper_for_small", "Usar el segundo modelo en tareas pequeñas", "checkbox", "Si tienes dos modelos cargados, el segundo (el más pequeño, normalmente) se encarga de los títulos de las conversaciones y otras tareillas, sin molestar al que responde el chat. Desactivado = nunca se usa sin pedirlo."],
  ["llama_extra_args", "Argumentos extra de llama-server", "text", "p.ej. --flash-attn on --cache-type-k q8_0"],
  ["autoload_last_model", "Cargar el último modelo al arrancar", "checkbox"],
  ["full_control", "Control total del ordenador", "checkbox", "La IA puede leer, mover y modificar archivos en cualquier carpeta y ejecutar cualquier comando (SSH, scripts, programas) sin preguntar. Salvaguardas: lo destructivo (formatear, borrar el sistema) sigue bloqueado; tocar claves, contraseñas o correo siempre te pide confirmación; los cambios de archivos se pueden deshacer. Las tareas programadas no se ven afectadas."],
  ["file_roots", "Carpetas visibles (una por línea)", "lines", "La interfaz y la IA sólo pueden ver (leer) estas carpetas."],
  ["ai_write", "Agente: escribir/editar archivos", "perm"],
  ["publish_confirm", "Preguntar antes de publicar fuera de tu ordenador", "checkbox", "git push, crear o fusionar pull requests, releases y publicar paquetes (npm, PyPI, Docker…) piden confirmación aunque los permisos estén en «Automático» o en «Control total». Desactívalo para que la IA los haga sola."],
  ["ai_commands", "Agente: ejecutar comandos", "perm", "«Preguntar» muestra cada acción para que la apruebes (también desde el móvil); «Automático» las ejecuta sin preguntar. Los comandos peligrosos (borrar el sistema, formatear…) se bloquean siempre, y en Linux el aislamiento sigue activo."],
  ["ai_email", "Agente: buscar y leer tu correo", "perm", "«Preguntar» pide permiso en cada búsqueda o lectura (puedes marcar «permitir siempre» en esa conversación); «Automático» no pregunta. Sólo lectura: nunca envía nada."],
  ["ai_mcp", "Agente: herramientas MCP externas", "perm", "Herramientas de los servidores MCP que configures. «Preguntar» pide permiso cada vez; «Automático» las ejecuta sin preguntar."],
  ["agent_max_steps", "Pasos máximos del agente por respuesta", "number", "Cada llamada a una herramienta es un paso. Si se agota, escribe «continúa»."],
  ["agent_workdir", "Carpeta de trabajo del agente", "text", "Debe estar dentro de las carpetas que la IA puede modificar."],
  ["ai_game_write", "La IA puede trabajar con los juegos de Steam", "checkbox", "Lee y, pidiendo permiso cada vez, modifica las carpetas de los juegos y sus prefijos de Proton. Antes de cambiar un archivo guarda una copia «.g3g3ai-original»."],
  ["budget_monthly", "Tope de gasto mensual ($)", "number", "Total estimado del mes. 0 = sin tope. Avisa al 80 % y al 100 %."],
  ["budget_hard_stop", "Parar los proveedores de pago al llegar al tope", "checkbox", "Los modelos locales y gratuitos siguen funcionando. Podrás seguir este mes desde el aviso, sin cambiar el ajuste."],
  ["model_prices", "Precios por modelo ($ por millón de tokens, uno por línea)", "lines", "Formato: «modelo = entrada, salida», p.ej. «deepseek-chat = 0.27, 1.10». Sobrescribe los precios orientativos."],
  ["mcp_servers", "Servidores MCP (uno por línea)", "lines", "Formato: nombre = [VAR=valor] comando args. Se guardan solos al salir del cuadro; luego usa «Probar servidores»."],
  ["mcp_default_model", "Modelo para Claude (MCP)", "model", "El que usa Claude Code al delegar en G3 sin indicar uno. Vacío = el modelo local cargado."],
  ["mail_paths", "Correo: rutas extra (una por línea)", "lines", "Carpetas con buzones mbox o archivos .eml, además del perfil de Thunderbird detectado."],
  ["commands_trusted", "Confiar en mis carpetas (menos permisos)", "checkbox", "Sin preguntar: crear y editar archivos en tus carpetas modificables (deshacible), python/pytest sobre scripts de esas carpetas, git de solo lectura (status, diff, log…), npm test/build, dir/ls de carpetas visibles y filtros como «| more» o «2>&1». Nunca: pip install, git push, python -c, comandos encadenados (; & |) ni nada fuera de tus carpetas. Un script de Python puede hacer cualquier cosa que tú puedas, así que actívalo solo si confías en lo que escribe la IA."],
  ["command_allow", "Comandos permitidos sin preguntar (uno por línea)", "lines", "Se ejecutan sin pedir confirmación (salvo los peligrosos). Puedes usar * como comodín, p.ej. «npm test*» o «git status». Un comando encadenado (con ; & | >) sólo se admite si coincide exactamente."],
  ["write_roots", "Carpetas que la IA puede modificar (una por línea)", "lines", "Añade aquí tus proyectos. Fuera de estas carpetas la IA sólo puede leer."],
  ["blocked_paths", "Rutas protegidas (una por línea)", "lines", "Nadie puede verlas desde G3, ni la IA ni la interfaz. Sin barra = patrón de nombre (p.ej. .env, *.pem)."],
  ["command_sandbox", "Aislamiento de comandos", "sandbox"],
  ["web_mode", "Búsqueda en internet", "webmode", "Automática: la IA busca cuando se lo pides o cuando la respuesta necesita datos actuales (noticias, precios, versiones…). Desactivada: nunca busca."],
  ["web_provider", "Búsqueda web: proveedor", "webprov", "DuckDuckGo no necesita clave pero a veces bloquea. Brave y Tavily tienen plan gratuito y son más fiables."],
  ["web_api_key", "Búsqueda web: clave API", "password", "Sólo para Brave o Tavily."],
  ["hf_token", "Token de Hugging Face (opcional)", "password", "Sólo para modelos restringidos."],
  ["voice_engine", "Dictado por voz", "voiceeng", "Automático: whisper.cpp en este ordenador si tienes el modelo de voz; si no, Groq u OpenAI si los has añadido; si no, el del navegador. Pulsa el micrófono para configurarlo."],
  ["voice_language", "Idioma del dictado", "text", "auto = detectarlo. O un código: es, en, ca, gl, eu, fr…"],
  ["voice_binary", "Ruta de whisper-cli", "text", "Vacío = autodetectar (edición completa, ~/.local/share/g3g3ai/whisper o el PATH)."],
  ["github_token", "Token de GitHub (opcional)", "password", "Permite a la IA leer issues, PR y CI, y —pidiendo permiso— crear issues y pull requests. Crea uno en github.com/settings/tokens con acceso a los repos que quieras."],
  ["agent_temperature", "Modelos locales: temperatura con herramientas", "number", "Más baja = llamadas a herramientas más fiables. 0.2–0.4 suele ir bien."],
  ["local_only", "Solo modelos locales (sin nube)", "checkbox", "Oculta los proveedores de la nube y el servidor se niega a usarlos en chat, tareas, equipo y comparar. Si falla la conexión con un proveedor, se puede cambiar a un modelo local con un botón."],
  ["local_thinking", "Modelos locales: dejarles «pensar»", "checkbox", "Qwen3 y similares razonan antes de responder: mejor en problemas difíciles pero mucho más lento. Desactivado = respuestas directas."],
  ["local_kv_q8", "Memoria de contexto comprimida (8 bits)", "checkbox", "Ocupa la mitad de RAM con el mismo contexto y lee más rápido; pierde un poco de precisión. Se aplica al volver a cargar el modelo."],
  ["agent_profile", "Exigencia del agente según el modelo", "profile", "Automático ajusta herramientas y reglas a la potencia del modelo (pequeño, mediano, grande). Fuérzalo si un modelo local rinde mejor o peor de lo esperado."],
  ["localhost_without_token", "Este mismo ordenador entra sin contraseña", "checkbox"],
  ["archive_after_days", "Archivar solas las conversaciones sin actividad en N días", "number", "0 = desactivado. Las archivadas desaparecen de la lista principal y siguen en «Archivadas»."],
  ["port", "Puerto", "number", "Requiere reiniciar el servicio."],
  ["host", "Dirección de escucha", "text", "0.0.0.0 = accesible desde el móvil y otros equipos de la red; 127.0.0.1 = sólo este ordenador. Requiere reiniciar."],
  ["llama_port", "Puerto de llama-server", "number", "Puerto interno del motor local (por defecto 8801). Cámbialo sólo si hay un conflicto."],
  ["upload_max_mb", "Tope de subida desde el móvil (MB)", "number", "0 = sin límite. Se aplica a los archivos que subes desde la interfaz o el móvil."],
  ["undo_max_mb", "Tope del historial de deshacer (MB)", "number", "0 = sin límite. Al superarlo se borran las copias más antiguas primero."],
  ["undo_max_days", "Conservar el historial de deshacer (días)", "number", "0 = sin límite. Pasados esos días, las copias de deshacer se eliminan."],
];
$("#bk-export").addEventListener("click", async () => {
  const password = $("#bk-pass").value;
  try {
    const r = await fetch("/api/backup/export", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password, conversations: $("#bk-convs").checked }) });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
    const a = h("a", { href: URL.createObjectURL(await r.blob()), download: `g3g3ai-${new Date().toISOString().slice(0, 10)}.g3bak` });
    document.body.append(a); a.click(); a.remove();
    toast("Copia exportada. Guarda la contraseña: sin ella no se puede abrir.", 6000);
  } catch (e) { toast(e.message, 6000); }
});
$("#bk-import").addEventListener("click", () => { if ($("#bk-pass").value) $("#bk-file").click(); else toast("Escribe primero la contraseña de la copia"); });
$("#bk-file").addEventListener("change", async (e) => {
  const f = e.target.files[0]; e.target.value = "";
  if (!f) return;
  try {
    const buf = new Uint8Array(await f.arrayBuffer());
    let bin = ""; for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode(...buf.subarray(i, i + 0x8000));
    const data = btoa(bin);
    const password = $("#bk-pass").value;
    let preview;
    try { preview = await api("/api/backup/inspect", { method: "POST", body: { data, password } }); }
    catch (er) { toast(er.message, 7000); return; }
    const parts = [];
    if (preview.settings) parts.push(`${preview.settings} ajustes`);
    if (preview.conversations) parts.push(`${preview.conversations} conversaciones`);
    if (preview.memories) parts.push(`${preview.memories} recuerdos`);
    if (preview.projects) parts.push(`${preview.projects} proyectos`);
    const resumen = parts.length ? parts.join(", ") : "ningún dato";
    if (!(await uiConfirm(`La copia contiene: ${resumen}.\n\nAl restaurar se importarán esos datos y los ajustes (incluidas las claves API) sustituirán a los actuales. ¿Continuar?`, { aceptar: "Restaurar", peligro: true }))) return;
    const r = await api("/api/backup/import", { method: "POST", body: { data, password } });
    const got = [`${r.memories} recuerdos`, `${r.conversations} conversaciones`];
    if (r.settings) got.push(`${r.settings_applied || 1} ajustes aplicados`);
    toast(`Restaurado: ${got.join(", ")}.`, 7000);
    $("#bk-pass").value = ""; loadSettings();
  } catch (er) { toast(er.message, 6000); }
});
function renderClaude() {
  const box = $("#claude-box"); if (!box) return; box.innerHTML = "";
  const st = S.status || {};
  const port = S.settings?.port || 8800;
  const url = `http://127.0.0.1:${port}/mcp`;
  const needsToken = !S.settings?.localhost_without_token;
  const cmd = `claude mcp add --transport http g3g3ai ${url}` + (needsToken && st.token ? ` --header "Authorization: Bearer ${st.token}"` : "");
  box.append(h("p", { class: "muted" }, "Claude Code puede delegar en G3 consultas para tu modelo local (privado y gratis) u otro proveedor, o tareas sobre tus archivos y tu correo. Ejecuta esto una vez en una terminal:"),
    h("div", { class: "row" }, h("code", { class: "access-url grow" }, cmd), h("button", { class: "ghost small", onclick: () => copyText(cmd, "Orden copiada") }, ico("copy"), "Copiar")),
    h("p", { class: "muted" }, "Después, en Claude Code, pide por ejemplo: «pregúntale a g3g3ai con el modelo local…». Las tareas con herramientas se hacen sin supervisión: lo que pediría permiso se deniega. Cada consulta queda como conversación en G3."));
}
async function renderMail() {
  const box = $("#mail-box"); box.innerHTML = "";
  box.append(h("p", { class: "muted" }, "Deja que la IA busque en tu correo (solo lectura): «mensajes de esta semana de Pérez», «qué me pidió Ana sobre la nómina»… Usa los buzones de Thunderbird (si el mismo correo está también en Outlook, Thunderbird basta) o carpetas con archivos .eml. El correo original no se modifica; se crea un índice local. ",
    h("b", {}, "Privacidad:"), " cada búsqueda te pide permiso, y si usas un modelo en la nube (OpenRouter, DeepSeek…) los mensajes que lea se envían a ese servicio. Con un modelo local no sale nada de tu ordenador."));
  try {
    const st = await api("/api/mail/status");
    box.append(h("label", { class: "check" }, h("input", { type: "checkbox", checked: st.enabled, onchange: async (e) => {
      await api("/api/settings", { method: "PUT", body: { ...(await api("/api/settings")), mail_enabled: e.target.checked } }).catch((er) => toast(er.message));
      if (e.target.checked) await api("/api/mail/index", { method: "POST", body: {} }).catch(() => {});
      renderMail();
    } }), " La IA puede buscar en mi correo"));
    box.append(h("p", { class: "muted" }, st.profiles.length ? "Perfil de Thunderbird detectado: " + st.profiles[0] : "No se encontró Thunderbird. Añade la carpeta de tu correo en «Correo: rutas extra» más abajo."));
    if (st.enabled) {
      const fmt = (t) => t ? new Date(t * 1000).toLocaleDateString() : "—";
      box.append(h("p", {}, st.running ? h("span", {}, ico("hourglass"), ` Indexando… ${st.files_done}/${st.files_total} buzones · ${st.messages} mensajes`) :
        `${st.messages} mensajes indexados de ${st.files} buzones/archivos (${fmt(st.oldest)} → ${fmt(st.newest)})` + (st.error ? " · aviso: " + st.error : "") + (st.fts ? "" : " · sin búsqueda de texto rápida (FTS5 no disponible)")));
      box.append(h("div", { class: "row" },
        h("button", { class: "ghost small", disabled: st.running, onclick: async () => { await api("/api/mail/index", { method: "POST", body: {} }); setTimeout(renderMail, 500); } }, "Actualizar índice"),
        h("button", { class: "ghost small", disabled: st.running, onclick: async () => { if (await uiConfirm("¿Reconstruir el índice desde cero? Puede tardar.", { aceptar: "Reconstruir" })) { await api("/api/mail/index", { method: "POST", body: { rebuild: true } }); setTimeout(renderMail, 500); } } }, "Reconstruir"),
        h("button", { class: "ghost small", onclick: () => renderMail() }, "Refrescar")));
      if (st.running) setTimeout(renderMail, 3000);
    }
  } catch (e) { box.append(h("p", { class: "muted" }, e.message)); }
}
async function renderMcp(refresh = false) {
  const box = $("#mcp-box"); box.innerHTML = "";
  box.append(h("p", { class: "muted" }, "Conecta herramientas externas (archivos, bases de datos, Jira, navegador…) con el estándar MCP. Añade una línea por servidor en «Servidores MCP» más abajo, p. ej. ",
    h("code", {}, "archivos = npx -y @modelcontextprotocol/server-filesystem C:\\Proyectos"), ". Cada llamada te pide permiso."));
  try {
    const { servers } = await api("/api/mcp?refresh=" + refresh);
    if (!servers.length) box.append(h("p", { class: "muted" }, "No hay servidores configurados."));
    for (const s of servers) box.append(h("div", { class: "mcp-server" },
      h("b", { class: s.ok ? "ok-text" : "err-text" }, "● " + s.name), " ", h("code", {}, s.command),
      s.error ? h("div", { class: "muted" }, "Aviso: " + s.error) : null,
      s.tools.length ? h("ul", { class: "mcp-tools" }, s.tools.map((t) => h("li", { title: t.description }, t.name))) : null));
  } catch (e) { box.append(h("p", { class: "muted" }, e.message)); }
  box.append(h("button", { class: "ghost small", onclick: async (ev) => { ev.target.disabled = true; ev.target.textContent = "Comprobando…"; await renderMcp(true); } }, "Probar servidores"));
}
function usageMonthOptions(current) {
  const out = [], now = new Date();
  for (let i = 0; i < 12; i++) {
    const d = new Date(now.getFullYear(), now.getMonth() - i, 1);
    out.push(`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`);
  }
  if (!out.includes(current)) out.unshift(current);
  return out;
}
function usageChart(days) {
  const w = 620, h = 120, gap = 2, bw = Math.max(3, (w - gap * days.length) / days.length);
  const max = Math.max(...days.map((d) => d.cost || 0), 0.000001);
  const bars = days.map((d, i) => {
    const bh = Math.round((d.cost / max) * (h - 18));
    const x = i * (bw + gap);
    return `<rect x="${x.toFixed(1)}" y="${h - bh}" width="${bw.toFixed(1)}" height="${Math.max(0, bh)}" rx="2"><title>Día ${d.date}: ${d.cost.toFixed(3)} $ · ${d.calls} respuesta(s)</title></rect>`;
  }).join("");
  return `<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="Gasto por día" preserveAspectRatio="none">${bars}</svg>`;
}
async function renderUsage() {
  const box = $("#usage-box"); if (!box) return; box.innerHTML = "";
  const month = S.usageMonth || new Date().toISOString().slice(0, 7);
  try {
    const u = await api("/api/usage?month=" + encodeURIComponent(month));
    const money = (v) => (v < 1 ? v.toFixed(3) : v.toFixed(2)) + " $";
    const k = (n) => n >= 1e6 ? (n / 1e6).toFixed(2) + "M" : n >= 1000 ? (n / 1000).toFixed(1) + "k" : n;
    const sel = h("select", { class: "usage-month", "aria-label": "Mes" },
      usageMonthOptions(month).map((m) => h("option", { value: m, selected: m === month }, m)));
    sel.addEventListener("change", () => { S.usageMonth = sel.value; renderUsage(); });
    const prev = u.previous || { cost: 0 };
    const diff = prev.cost ? u.delta_pct : null;
    box.append(h("div", { class: "row usage-head" }, h("b", { class: "grow" }, "Gasto del mes"), sel));
    box.append(h("div", { class: "usage-total" },
      h("b", {}, money(u.total.cost)), h("span", { class: "muted" }, ` · ${u.total.calls} respuesta(s) · ${k(u.total.input)} entrada · ${k(u.total.output)} salida`)));
    box.append(h("p", { class: "muted small" },
      `Mes anterior (${u.previous_month}): ${money(prev.cost)}` +
      (diff == null ? "" : ` · ${diff > 0 ? "+" : ""}${diff} %`)));
    const chart = h("div", { class: "usage-chart" });
    chart.innerHTML = usageChart(u.days || []);
    box.append(chart);
    box.append(h("p", { class: "muted small" }, "Gasto estimado por día. Pasa el ratón por una barra para ver el detalle."));
    const limit = Number(u.budget || 0);
    if (limit) {
      const pct = u.budget_pct || 0;
      box.append(h("div", { class: "meter usage-budget" },
        h("div", { class: "meter-head" }, h("span", {}, "Tope mensual"), h("b", {}, `${money(u.total.cost)} de ${money(limit)} (${pct} %)`)),
        h("div", { class: "meter-bar", "data-level": pct >= 100 ? "full" : pct >= 80 ? "high" : "ok" },
          h("span", { style: `width:${Math.min(100, pct)}%` }))));
      if (u.blocked) box.append(h("p", { class: "warn-text" }, "Tope alcanzado: los proveedores de pago están parados; los modelos locales y gratuitos siguen funcionando."));
      if (u.budget_hard_stop && u.total.cost >= limit && !u.override) {
        box.append(h("button", { class: "ghost small", onclick: async () => {
          await api("/api/usage/override", { method: "POST" }).then(() => { toast("Seguirás este mes; el tope vuelve el mes que viene."); renderUsage(); })
            .catch((e) => toast(e.message));
        } }, "Seguir este mes de todos modos"));
      }
    } else {
      box.append(h("p", { class: "muted small" }, "Sin tope mensual. Puedes poner uno en «Tope de gasto mensual» más abajo."));
    }
    const provs = Object.entries(u.providers || {}).sort((a, b) => b[1].cost - a[1].cost);
    if (provs.length) box.append(h("table", { class: "usage-table" },
      h("tr", {}, ["Proveedor", "Respuestas", "Coste"].map((t) => h("th", {}, t))),
      provs.map(([name, p]) => h("tr", {}, h("td", {}, name), h("td", {}, p.calls), h("td", {}, money(p.cost))))));
    const rows = Object.entries(u.models || {}).sort((a, b) => b[1].cost - a[1].cost);
    if (!rows.length) box.append(h("p", { class: "muted" }, "Todavía no hay uso registrado este mes."));
    else box.append(h("table", { class: "usage-table" }, h("tr", {}, ["Modelo", "Respuestas", "Entrada", "Salida", "Coste"].map((t) => h("th", {}, t))),
      rows.map(([name, m]) => h("tr", {}, h("td", {}, name), h("td", {}, m.calls), h("td", {}, k(m.input)), h("td", {}, k(m.output)),
        h("td", {}, m.unpriced ? "sin precio" : money(m.cost))))));
    box.append(h("p", { class: "muted" }, "Los precios son orientativos; ajústalos en «Precios por modelo». Los modelos locales cuestan 0."));
  } catch (e) { box.append(h("p", { class: "muted" }, "No se pudo cargar el uso: " + e.message)); }
}
async function renderLock() {
  const box = $("#lock-box"); if (!box) return; box.innerHTML = "";
  try {
    const st = await api("/api/lock/state");
    LOCK.state = st;
    if (!st.enabled) {
      box.append(h("p", { class: "muted" }, "Ahora mismo G3 se abre sin PIN."));
      box.append(h("button", { class: "primary small", onclick: async () => {
        const v = await uiForm("Activar bloqueo", [
          { key: "pin", label: "PIN (4–8 dígitos)", type: "password", placeholder: "••••" },
          { key: "pin2", label: "Repite el PIN", type: "password" },
          { key: "min", label: "Bloquear tras N minutos sin usarlo (0 = nunca)", type: "number", value: 10 },
        ], { aceptar: "Activar bloqueo" });
        if (!v) return;
        if (!/^\d{4,8}$/.test(v.pin || "")) return toast("El PIN debe tener de 4 a 8 dígitos.");
        if (v.pin !== v.pin2) return toast("Los dos PIN no coinciden.");
        try { await api("/api/lock/setup", { method: "POST", body: { pin: v.pin, after_minutes: Number(v.min) || 0 } });
          toast("Bloqueo activado."); renderLock(); } catch (e) { toast(e.message, 6000); }
      } }, "Activar bloqueo con PIN"));
      return;
    }
    box.append(h("p", {}, st.locked ? "🔒 Bloqueado ahora." : "🔓 Desbloqueado.",
      st.after_minutes ? ` Se bloquea solo tras ${st.after_minutes} min sin usarlo.` : " No se bloquea solo."));
    box.append(h("div", { class: "row wrap" },
      h("button", { class: "ghost small", onclick: async () => {
        if (!(await uiConfirm("¿Bloquear G3 ahora? Dejarás de ver las conversaciones hasta escribir el PIN.", { aceptar: "Bloquear" }))) return;
        await api("/api/lock/lock", { method: "POST" }).then(() => showLockScreen()).catch((e) => toast(e.message));
      } }, "Bloquear ahora"),
      h("button", { class: "ghost small", onclick: async () => {
        const v = await uiForm("Cambiar PIN", [
          { key: "current", label: "PIN actual", type: "password" },
          { key: "pin", label: "PIN nuevo (4–8 dígitos)", type: "password" },
          { key: "min", label: "Bloquear tras N minutos (0 = nunca)", type: "number", value: st.after_minutes || 0 },
        ], { aceptar: "Cambiar" });
        if (!v) return;
        if (!/^\d{4,8}$/.test(v.pin || "")) return toast("El PIN debe tener de 4 a 8 dígitos.");
        try { await api("/api/lock/setup", { method: "POST", body: { current_pin: v.current, pin: v.pin, after_minutes: Number(v.min) || 0 } });
          toast("PIN cambiado."); renderLock(); } catch (e) { toast(e.message, 6000); }
      } }, "Cambiar PIN"),
      h("button", { class: "ghost small", onclick: async () => {
        const v = await uiPrompt("Quitar el bloqueo", { ayuda: "Escribe el PIN actual.", aceptar: "Quitar bloqueo" });
        if (v == null) return;
        try { await api("/api/lock/disable", { method: "POST", body: { pin: v } }); toast("Bloqueo quitado."); renderLock(); }
        catch (e) { toast(e.message, 6000); }
      } }, "Quitar bloqueo"),
      (IS_LOCAL && window.PublicKeyCredential) ? h("button", { class: "ghost small", onclick: () => registerHello() },
        st.webauthn ? "Volver a vincular Windows Hello" : "Vincular Windows Hello") : null));
    if (st.webauthn) box.append(h("p", { class: "muted small" }, "Windows Hello está vinculado en este ordenador; también puedes desbloquear con el PIN."));
    else if (!IS_LOCAL) box.append(h("p", { class: "muted small" }, "Windows Hello sólo se puede vincular desde el propio ordenador."));
  } catch (e) { box.append(h("p", { class: "muted" }, e.message)); }
}
// Preajuste «Libertad amplia» (Permisos): valores normales y editables, no un modo aparte. Convive con el
// checkbox «Control total», que sigue funcionando igual. «Volver a lo seguro» restaura los valores por defecto.
function scrollableParent(el) {
  for (let n = el?.parentElement; n; n = n.parentElement) {
    const oy = getComputedStyle(n).overflowY;
    if ((oy === "auto" || oy === "scroll") && n.scrollHeight > n.clientHeight) return n;
  }
  return document.scrollingElement;
}
async function aplicarPreset(nombre) {
  const sc = scrollableParent($(".perms-presets")), y = sc ? sc.scrollTop : 0;   // al repintar no se vuelve arriba
  clearTimeout(autosaveTimer);   // un guardado automático pendiente no debe pisar el preajuste con valores viejos
  try {
    S.settings = await api("/api/settings/preset", { method: "POST", body: { name: nombre } });
    toast(nombre === "seguro" ? "Valores de Permisos restaurados a los de siempre." :
      "Libertad amplia activada: la IA ve y edita toda tu carpeta de usuario, pidiendo confirmación en cada cambio.", 6000);
    await loadSettings();   // repinta los campos con los valores nuevos (se pueden ajustar a mano)
    if (sc) sc.scrollTop = y;
    document.querySelector(".perms-presets .preset-state")?.scrollIntoView({ block: "nearest" });
  } catch (e) { toast(e.message, 6000); }
}
// Estado a la vista junto a los botones: así se ve si el preajuste está aplicado sin buscar los campos.
function presetStatus() {
  const s = S.settings || {}, etq = { off: "desactivado", ask: "preguntar cada vez", auto: "automático" };
  if (s.full_control) return { cls: "warn", text: "Ahora mismo: Control total activo. Mientras esté marcado, este preajuste no cambia nada." };
  const fr = s.file_roots || [], wr = s.write_roots || [];
  const ancha = fr.length === 1 && wr.length === 1 && fr[0] === wr[0] && s.ai_write === "ask" && s.ai_commands === "ask";
  if (ancha) return { cls: "ok", text: `Ahora mismo: Libertad amplia ACTIVA ✓ — ver y editar ${fr[0]}, preguntando cada vez.` };
  return { cls: "", text: `Ahora mismo: permisos a medida (escribir archivos: ${etq[s.ai_write] || s.ai_write}; comandos: ${etq[s.ai_commands] || s.ai_commands}). `
    + "Pulsa «Activar libertad amplia» para aplicarla." };
}
function permsPreset() {
  return h("div", { class: "preset-card perms-presets", "data-stab": "perms" },
    h("b", {}, "Libertad amplia"),
    h("div", { class: "hint" }, "La IA puede ver y editar toda tu carpeta de usuario. Cada escritura y cada comando te piden confirmación, con «permitir en esta conversación» para no repetir el aviso. Siguen protegidos tus secretos: se añade a las rutas protegidas AppData, .ssh, los .env y la carpeta de datos de G3, y cada archivo editado se copia antes, para que puedas deshacer."),
    h("div", { class: "hint" }, "Qué cambia: «Carpetas visibles» y «Carpetas que la IA puede modificar» pasan a tu carpeta de usuario; «escribir/editar archivos» y «ejecutar comandos» pasan a «Preguntar cada vez». Para volver atrás usa «Volver a lo seguro» o edita los campos de esta pestaña."),
    (() => { const st = presetStatus(); return h("div", { class: "hint preset-state " + st.cls, role: "status" }, h("b", {}, st.text)); })(),
    h("div", { class: "row" },
      h("button", { class: "primary small", onclick: () => aplicarPreset("libertad_amplia") }, "Activar libertad amplia"),
      h("button", { class: "ghost small", title: "Restaura los valores por defecto de Permisos", onclick: () => aplicarPreset("seguro") }, "Volver a lo seguro")));
}
async function loadSettings() {
  const form0 = $("#settings-form");
  if (form0) form0.replaceChildren(skeleton(6));      // esqueleto mientras se cargan los ajustes
  S.settings = await api("/api/settings");
  await refreshStatus();
  if (typeof updateBudgetChip === "function") updateBudgetChip();
  if (S.status?.is_local !== false) drawPair(false); else $("#pair-box").replaceChildren(h("p", { class: "muted" }, "Genera el código desde el propio PC."));
  const st = S.status, acc = $("#access-info"); acc.innerHTML = "";
  if (st.config_warning) acc.append(h("p", { class: "warn-text" }, st.config_warning));
  acc.append(h("p", {}, "Conecta el móvil o portátil a la misma red Wi-Fi y abre:"));
  for (const u of st.urls) acc.append(h("code", { class: "access-url" }, st.token ? `${u}/?token=${st.token}` : u));
  if (!st.urls.length) acc.append(h("p", { class: "muted" }, "No se detectó ninguna IP de red local."));
  const ts = (st.net?.tailscale) || [];
  if (ts.length) {
    const url = `http://${ts[0]}:${st.net.port || S.settings.port}`;
    acc.append(h("p", {}, "Enlace para fuera de casa: ", h("code", { class: "access-url" }, url),
      h("button", { class: "ghost small", onclick: () => copyText(url, "Enlace copiado") }, ico("copy"), "Copiar")));
  } else {
    acc.append(h("p", { class: "muted" }, "Para acceder fuera de casa instala Tailscale en el PC y en el móvil, inicia sesión en ambos con la misma cuenta y vuelve aquí: aparecerá tu enlace 100.x automáticamente."));
  }
  acc.append(h("p", {}, "Contraseña: ", st.token ? h("code", {}, st.token) : h("span", { class: "muted" }, "(sólo visible desde este ordenador)")));
  acc.append(h("p", { class: "muted" }, "Consejo: en el móvil usa «Añadir a pantalla de inicio» para tenerla como app. Para acceder fuera de casa, instala Tailscale en ambos dispositivos. ",
    "Otras apps compatibles con OpenAI pueden usar ", h("code", {}, `${st.urls[0] || "http://IP:" + S.settings.port}/v1`), " con la contraseña como API key."));

  acc.append(h("p", { class: "muted" }, `Este ordenador: ${st.hostname} · ${st.platform} · G3 ${st.version}`));
  if (st.is_local) acc.append(h("div", { class: "row end" },
    h("button", { class: "ghost small", onclick: async () => {
      if (!(await uiConfirm("¿Cambiar la contraseña de acceso?\n\nLos dispositivos que ya están conectados (móvil, portátil) tendrán que introducir la nueva.", { aceptar: "Cambiar contraseña", peligro: true }))) return;
      try {
        const r = await api("/api/access/token", { method: "POST" });
        await uiPrompt("Contraseña nueva", { valor: r.token, ayuda: "Cópiala en los dispositivos que quieras reconectar. Esta sesión sigue abierta." });
        await refreshStatus();
      } catch (e) { toast(e.message, 6000); }
    } }, "Cambiar contraseña de acceso")));
  if (st.is_local) acc.append(h("button", { class: "danger small", onclick: async () => {
    if (!(await uiConfirm("¿Apagar el servidor de G3? Dejarás de poder conectarte desde otros dispositivos.", { aceptar: "Apagar", peligro: true }))) return;
    await api("/api/shutdown", { method: "POST" }).then(() => toast("Apagando…")).catch((e) => toast(e.message));
  } }, "⏻ Apagar servidor"));

  const pe = $("#providers-edit"); pe.innerHTML = "";
  S.settings.providers.forEach((p, idx) => pe.append(providerBox(p, idx)));
  loadMemory();
  renderSync();
  renderDevtools();
  renderPcApps();
  renderMediaTest();
  renderUsage(); renderCloud();
  renderLock();
  renderMcp();
  renderMail();
  renderClaude();
  if (typeof renderProfilesSettings === "function") renderProfilesSettings();

  const f = $("#settings-form"); f.innerHTML = "";
  const routerBox = $("#router-box"); if (routerBox) routerBox.innerHTML = "";
  const desktopWin = /windows/i.test(S.status?.platform || "");
  const firstWrite = (S.settings.write_roots || [])[0] || "";
  const normPath = (s) => String(s || "").replace(/\\/g, "/").replace(/\/+$/, "").toLowerCase();
  for (let [key, label, type, hint] of FIELDS) {
    if (!desktopWin && (key.startsWith("desktop_") || key === "close_to_tray" || key === "quick_actions")) continue;
    if (key === "agent_workdir" && normPath(S.settings[key]) === normPath(firstWrite)) continue;  // se deriva
    if (key === "llama_server_path") {
      hint = desktopWin ? "Vacío = autodetectar (motor incluido en la edición completa o descargado en la carpeta de datos de G3)."
        : /mac/i.test(S.status?.platform || "") ? "Vacío = autodetectar (Homebrew o la edición completa)."
        : "Vacío = autodetectar (~/.local/share/g3g3ai/llama.cpp o el PATH).";
    }
    const v = S.settings[key];
    let inp;
    if (type === "textarea") inp = h("textarea", { name: key, rows: 3 }, v || "");
    else if (type === "lines") inp = h("textarea", { name: key, rows: 2 }, (v || []).join("\n"));
    else if (type === "checkbox") {
      inp = h("input", { type: "checkbox", name: key, checked: !!v });
      if (key === "full_control") inp.addEventListener("change", async (e) => {
        // «Control total»: confirmación en español antes de guardar; si cancelas, no se guarda.
        // Se corta el autoguardado general para que no guarde el valor mientras el diálogo está abierto.
        e.stopPropagation();
        if (!e.target.checked) return autosaveSettings();
        const ok = await uiConfirm("¿Activar el Control total del ordenador?\n\nLa IA podrá leer, mover y modificar archivos en cualquier carpeta y ejecutar cualquier comando (SSH, scripts, programas) sin preguntar.\n\nSalvaguardas: lo destructivo (formatear, borrar el sistema) sigue bloqueado; tocar claves, contraseñas o correo siempre te pide confirmación; los cambios de archivos se pueden deshacer. Las tareas programadas no se ven afectadas.", { aceptar: "Activar control total", peligro: true });
        if (!ok) { e.target.checked = false; return; }
        autosaveSettings();
      });
    }
    else if (type === "perm") inp = selectEl(key, v, [["off", "Desactivado"], ["ask", "Preguntar cada vez"], ["auto", "Automático (sin preguntar)"]]);
    else if (type === "sandbox") {
      const sb = S.status?.sandbox || {};
      inp = selectEl(key, v, [["auto", "Usar si está disponible (recomendado)"], ["off", "Desactivado"]]);
      hint = !sb.supported ? "No disponible en este sistema: los comandos piden siempre confirmación."
        : sb.available ? (sb.active ? "Activo: los comandos sólo pueden escribir en las carpetas modificables." : "Disponible pero desactivado.")
        : "Falta bubblewrap (bwrap). En SteamOS viene con Flatpak; en otras distros instala el paquete «bubblewrap».";
    }
    else if (type === "imgprov") {
      const opts = [["", "Desactivado"], ["local", "Local (stable-diffusion.cpp)"]];
      for (const p of S.settings.providers.filter((p) => p.enabled && p.type !== "anthropic")) opts.push([p.id, p.name]);
      inp = selectEl(key, v || "", opts);
    }
    else if (type === "mediaprov") {
      const opts = [["", "Desactivado"], ["replicate", "Replicate (clave)"], ["fal", "fal.ai (clave)"]];
      if (key === "music_provider") opts.push(["local", "Local (un comando de este equipo)"]);
      inp = selectEl(key, v || "", opts);
    }
    else if (type === "imgmode") inp = selectEl(key, v, [["auto", "Automático"], ["images", "/images/generations (OpenAI, Gemini…)"], ["chat", "Chat con imágenes (OpenRouter)"]]);
    else if (type === "imgsize") inp = selectEl(key, v, [["1024x1024", "Cuadrada 1024×1024"], ["1024x1536", "Vertical 1024×1536"], ["1536x1024", "Horizontal 1536×1024"], ["512x512", "Pequeña 512×512"]]);
    else if (type === "profile") inp = selectEl(key, v || "auto", [["auto", "Automático (según el modelo)"], ["small", "Modelo pequeño: pocas herramientas, un paso a la vez"], ["standard", "Mediano: método completo"], ["full", "Grande: método completo + trabajo en profundidad"]]);
    else if (type === "voiceeng") inp = selectEl(key, v, [["auto", "Automático"], ["local", "Sólo en este ordenador (whisper.cpp)"], ["cloud", "Sólo en la nube (Groq / OpenAI)"], ["browser", "El del navegador"]]);
    else if (type === "webmode") inp = selectEl(key, v || "auto", [["auto", "Automática — la usa cuando la pides o necesita datos actuales"], ["off", "Desactivada"]]);
    else if (type === "webprov") inp = selectEl(key, v, [["duckduckgo", "DuckDuckGo (sin clave)"], ["brave", "Brave Search (clave)"], ["tavily", "Tavily (clave)"]]);
    else if (type === "router") inp = selectEl(key, v, [["smart", "Inteligente (según la tarea)"], ["local_first", "Local primero"], ["api_first", "API primero"]]);
    else if (type === "model") {
      const opts = MS.catalog.map((m) => [m.value, `${m.label} · ${m.group}`]);  // todos, también los ocultos
      if (key === "vision_fallback") opts.unshift(["", "Automático (el modelo local si tiene visión)"]);
      if (key === "mcp_default_model") opts.unshift(["", "El modelo local cargado"]);
      if (v && !opts.some((o) => o[0] === v)) opts.push([v, v + " (no disponible ahora)"]);
      inp = selectEl(key, v, opts);
    }
    else inp = h("input", { type, name: key, value: v ?? "", step: type === "number" ? "any" : null });
    const sec = SETTINGS_SECTION[key] || "general";
    const router = key === "router_mode" || key === "router_fast" || key === "router_strong";
    const adv = !router && ADVANCED_KEYS.has(key) ? "1" : "";
    const lab = h("label", {}, String(label).replace(/^[^\p{L}\p{N}]+\s*/u, "")); lab.dataset.stab = sec; inp.dataset.stab = sec;
    lab.dataset.adv = inp.dataset.adv = adv;
    lab.dataset.key = inp.dataset.key = key;
    lab.dataset.find = `${label} ${hint || ""} ${key.replace(/_/g, " ")}`.toLowerCase();
    const box = router && routerBox ? routerBox : f;
    if (key === "full_control") box.append(permsPreset());   // «Libertad amplia», junto a «Control total»
    box.append(lab, inp);
    if (hint) { const hd = h("div", { class: "hint" }, hint); hd.dataset.stab = sec; hd.dataset.adv = adv; hd.dataset.key = key; box.append(hd); }
    if (key === "llama_gpu_layers") {
      // Aviso bajo «Capas en GPU»: si algún modelo tiene un valor propio, ese manda y este general no se usa.
      const warn = h("div", { class: "hint warn-text" });
      warn.dataset.stab = sec; warn.dataset.adv = adv; warn.dataset.key = key;
      box.append(warn);
      api("/api/models/local").then((models) => {
        const own = (models || []).filter((m) => m.settings?.gpu_layers != null && String(m.settings.gpu_layers).trim() !== "");
        if (own.length) warn.textContent = "Ojo: " + own.map((m) => m.name).join(", ")
          + (own.length > 1 ? " tienen su propio valor de capas en GPU" : " tiene su propio valor de capas en GPU")
          + " y no usa este general. Se cambia en Modelos → «Ajustes de este modelo».";
      }).catch(() => { /* sin lista de modelos: sin aviso */ });
    }
  }
  showSettingsTab(store.get("settings_tab", "general"));
  if ($("#settings-search").value.trim()) searchSettings();
}
// Lo esencial a la vista; lo técnico, plegado (la IA también puede cambiarlo si se lo pides)
const ADVANCED_KEYS = new Set(("context_budget vision_fallback memory_api image_mode image_dir " +
  "sd_steps sd_cfg sd_max_side llama_server_path llama_extra_args llama_gpu_layers llama_threads llama_idle_unload models_dir agent_max_steps " +
  "agent_workdir ai_game_write blocked_paths command_sandbox agent_profile command_allow model_prices localhost_without_token " +
  "port host llama_port hf_token agent_temperature image_model web_api_key voice_binary desktop_quick_hotkey " +
  "desktop_actions_hotkey desktop_capture_hotkey quick_actions music_input music_dir video_input video_dir media_timeout_min").split(" "));
// Las 5 pestañas de Ajustes (lote 17): General · Modelos y proveedores · Permisos · Datos y dispositivos · Avanzado.
// Cada campo va a la suya; las claves de configuración no cambian.
const SETTINGS_SECTION = {};
for (const [sec, keys] of Object.entries({
  models: "context_budget vision_fallback temperature max_tokens router_mode router_fast router_strong models_dir llama_server_path llama_ctx llama_threads llama_gpu_layers llama_idle_unload llama_extra_args autoload_last_model local_max_loaded local_helper_for_small local_only agent_temperature local_thinking local_kv_q8 hf_token",
  media: "image_provider image_model image_mode image_size image_dir sd_steps sd_cfg sd_max_side voice_engine voice_language voice_binary music_provider music_model music_command music_input music_dir video_provider video_model video_confirm video_input video_dir replicate_api_key fal_api_key media_timeout_min",
  perms: "full_control file_roots ai_write publish_confirm ai_commands ai_email ai_mcp agent_max_steps agent_workdir ai_game_write commands_trusted command_allow write_roots blocked_paths command_sandbox agent_profile",
  data: "monthly_budget_usd budget_monthly budget_hard_stop model_prices upload_max_mb undo_max_mb undo_max_days mail_paths mcp_servers mcp_default_model github_token web_mode web_provider web_api_key localhost_without_token port host llama_port",
  advanced: "memory_api desktop_quick_hotkey desktop_actions_hotkey desktop_capture_hotkey quick_actions",
})) for (const k of keys.split(" ")) SETTINGS_SECTION[k] = sec;
const SETTINGS_TITLES = { general: "General", models: "Modelos y proveedores", perms: "Permisos", data: "Datos y dispositivos", media: "Multimedia", advanced: "Avanzado" };
// Compatibilidad: los nombres antiguos de pestaña siguen funcionando (atajos, diagnóstico, app Android…).
const STAB_ALIAS = { providers: "models", local: "models", agent: "perms", mail: "data", access: "data", multimedia: "media",
  profiles: "advanced", general: "general", models: "models", perms: "perms", data: "data", media: "media", advanced: "advanced" };
// Buscar entre todas las opciones (de cualquier pestaña, también las avanzadas)
const norm = (s) => String(s || "").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
// Resaltado de la coincidencia dentro de los textos de las opciones (nunca dentro de controles)
const clearSettingMarks = () => $$("#view-settings mark[data-hl]").forEach((m) => m.replaceWith(...m.childNodes));
function highlightSettingMatches(words) {
  const markWords = (node) => {
    const text = node.textContent, low = norm(text);
    if (!words.some((w) => low.includes(w))) return;
    const frag = document.createDocumentFragment();
    let pos = 0;
    while (pos < text.length) {
      let hit = -1, len = 0;
      for (const w of words) {
        const p = low.indexOf(w, pos);
        if (p >= 0 && (hit < 0 || p < hit || (p === hit && w.length > len))) { hit = p; len = w.length; }
      }
      if (hit < 0) { frag.append(text.slice(pos)); break; }
      if (hit > pos) frag.append(text.slice(pos, hit));
      frag.append(h("mark", { "data-hl": "" }, text.slice(hit, hit + len)));
      pos = hit + len;
    }
    node.replaceWith(frag);
  };
  $$("#settings-form label[data-key], #router-box label[data-key]").forEach((l) => {
    if (l.classList.contains("hidden")) return;
    const walker = document.createTreeWalker(l, NodeFilter.SHOW_TEXT, {
      acceptNode: (n) => (n.parentElement.closest("input, select, textarea, button") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT),
    });
    const nodes = []; while (walker.nextNode()) nodes.push(walker.currentNode);
    nodes.forEach(markWords);
  });
}
function searchSettings() {
  const q = norm($("#settings-search").value.trim());
  clearSettingMarks();
  if (!q) { $("#settings-noresults").classList.add("hidden"); showSettingsTab(store.get("settings_tab", "general")); return; }
  const words = q.split(/\s+/);
  const hit = (text) => { const t = norm(text); return words.every((w) => t.includes(w)); };
  $$("#settings-tabs [data-stab]").forEach((b) => b.classList.remove("active"));
  let found = 0;
  const keys = new Set();
  $$("#settings-form label[data-key], #router-box label[data-key]").forEach((l) => { if (hit(l.dataset.find)) keys.add(l.dataset.key); });
  $$("#settings-form [data-key], #router-box [data-key]").forEach((el) => el.classList.toggle("hidden", !keys.has(el.dataset.key)));
  found += keys.size;
  const formCard = $("#settings-form").closest(".card");
  formCard.classList.toggle("hidden", !keys.size);
  $("#settings-form-title").textContent = "Opciones";
  $("#adv-toggle")?.classList.add("hidden");
  $$("#view-settings .card[data-stab]").forEach((c) => {
    if (c === formCard) return;
    const ok = hit(c.textContent + " " + [...c.querySelectorAll("input,textarea")].map((i) => i.placeholder || "").join(" "));
    c.classList.toggle("hidden", !ok);
    if (ok) found++;
  });
  if (found) highlightSettingMatches(words);
  $("#settings-noresults").classList.toggle("hidden", found > 0);
}
$("#settings-search").addEventListener("input", searchSettings);
$("#settings-search").addEventListener("keydown", (e) => { if (e.key === "Escape") { e.target.value = ""; searchSettings(); } });
function showSettingsTab(tab) {
  tab = STAB_ALIAS[tab] || "general";           // los nombres antiguos siguen funcionando
  store.set("settings_tab", tab);
  $$("#settings-tabs [data-stab]").forEach((b) => b.classList.toggle("active", b.dataset.stab === tab));
  $$("#view-settings .card[data-stab]").forEach((c) => { if (c.dataset.stab !== "all") c.classList.toggle("hidden", c.dataset.stab !== tab); });
  let any = false, advCount = 0;
  const showAdv = !!S.showAdvanced;
  $$("#settings-form [data-stab]").forEach((el) => {
    const inTab = el.dataset.stab === tab, adv = el.dataset.adv === "1";
    if (inTab && adv && el.tagName === "LABEL") advCount++;
    const on = inTab && (!adv || showAdv);
    el.classList.toggle("hidden", !on); any = any || on;
  });
  let btn = $("#adv-toggle");
  if (!btn) { btn = h("button", { id: "adv-toggle", type: "button", class: "ghost small", onclick: () => { S.showAdvanced = !S.showAdvanced; showSettingsTab(store.get("settings_tab", "general")); } }); $("#settings-form").after(btn); }
  btn.textContent = showAdv ? "Ocultar opciones avanzadas" : `Mostrar opciones avanzadas (${advCount})`;
  btn.classList.toggle("hidden", !advCount);
  any = any || advCount > 0;
  const formCard = $("#settings-form").closest(".card");
  formCard.classList.toggle("hidden", !any);
  $("#settings-form-title").textContent = SETTINGS_TITLES[tab] || "Opciones";
}
$$("#settings-tabs [data-stab]").forEach((b) => b.addEventListener("click", () => {
  $("#settings-search").value = ""; $("#settings-noresults").classList.add("hidden");
  showSettingsTab(b.dataset.stab);
}));
// --- Herramientas de programación --------------------------------------------------------------
let devTimer = null;
async function renderDevtools(refresh = false) {
  const box = $("#devtools-box"); if (!box) return;
  const d = await api("/api/devtools" + (refresh ? "?refresh=true" : ""));
  box.innerHTML = "";
  const win = d.tools.platform === "win32";
  box.append(h("p", { class: "muted" }, "Con el modo Agente, la IA puede escribir programas y compilarlos. "
    + (win ? "Para crear .exe necesita el entorno de compilación (Python + PyInstaller, aparte del sistema)."
           : "En este ordenador crea ejecutables de Linux; los .exe de Windows se crean en el PC con Windows.")));
  const names = [["pyinstaller", "Entorno para crear ejecutables (PyInstaller)"], ["python", "Python"], ["git", "Git"],
    ["node", "Node.js"], ["dotnet", ".NET SDK"], ["gcc", "GCC (C/C++)"], ["cl", "MSVC (C/C++)"], ["cargo", "Rust"]];
  const ul = h("ul", { class: "list" });
  for (const [k, label] of names) {
    if (k === "cl" && !win) continue;
    const v = d.tools[k];
    const canInstall = !v && (k === "pyinstaller" || d.installable.includes(k));
    ul.append(h("li", {},
      h("span", { class: "name" }, label),
      h("span", { class: "badge " + (v ? "ok" : "") }, v ? [ico("check"), " " + v] : "no instalado"),
      canInstall ? h("button", { class: k === "pyinstaller" ? "primary small" : "ghost small", disabled: d.state.status === "running",
        onclick: async () => { await api("/api/devtools/install", { method: "POST", body: { what: k } }); renderDevtools(); } },
        k === "pyinstaller" ? "Preparar" : "Instalar") : null));
  }
  box.append(ul);
  const st = d.state;
  if (st.status !== "idle") {
    box.append(h("p", {}, st.status === "running" ? `Instalando ${st.what}…` : st.status === "done" ? `${st.what} instalado` : `Error: ${st.error}`));
    box.append(h("details", { open: st.status !== "done" }, h("summary", {}, "Registro"), h("pre", { class: "logs" }, (st.log || []).join("\n"))));
  }
  box.append(h("div", { class: "row end" }, h("button", { class: "ghost small", onclick: () => renderDevtools(true) }, "Volver a comprobar")));
  clearTimeout(devTimer);
  if (st.status === "running" && S.view === "settings") devTimer = setTimeout(() => renderDevtools(true), 2500);
}

// --- Probar música y vídeo (Multimedia) ------------------------------------------------------------
const MEDIA_SAMPLES = { music: ["Música", "calm lo-fi piano loop, warm and relaxed", 8], video: ["Vídeo", "a paper boat floating on a calm lake at sunset, gentle camera pan", 4] };
async function renderMediaTest() {
  const box = $("#media-test-box"); if (!box) return;
  let st = {};
  try { st = await api("/api/media/status"); } catch { box.replaceChildren(h("p", { class: "muted" }, "No se pudo leer el estado.")); return; }
  box.replaceChildren(...Object.entries(MEDIA_SAMPLES).map(([kind, [label, prompt, secs]]) => {
    const s = st[kind] || {};
    const b = h("button", { class: "ghost small", disabled: !s.available,
      title: s.available ? `${s.provider} · ${s.model || "comando local"}` : "Elige proveedor, modelo y clave abajo y guarda" },
      s.available ? `Probar ${label.toLowerCase()} (${s.provider})` : `${label}: sin configurar`);
    b.onclick = async () => {
      if (kind === "video" && !(await uiConfirm("Generar un vídeo de prueba suele costar dinero en el proveedor. ¿Seguir?"))) return;
      const out = $("#media-test-out");
      b.disabled = true; out.replaceChildren(h("p", { class: "muted" }, `Generando ${label.toLowerCase()}… puede tardar unos minutos.`));
      try {
        const r = await api("/api/media/generate", { method: "POST", body: { kind, prompt, duration: secs } });
        out.replaceChildren(mediaPlayer(r.path, kind === "music" ? "audio" : "video"));
      } catch (e) { out.replaceChildren(h("p", { class: "muted" }, "Error: " + e.message)); }
      b.disabled = false;
    };
    return b;
  }));
}

// --- Programas del PC (Multimedia) ---------------------------------------------------------------
async function renderPcApps(refresh = false) {
  const box = $("#pcapps-box"); if (!box) return;
  let d;
  try { d = await api("/api/pcapps" + (refresh ? "?refresh=true" : "")); }
  catch (e) { box.textContent = e.message; return; }
  box.innerHTML = "";
  const manuales = d.paths || {};
  const ul = h("ul", { class: "list" });
  for (const app of d.apps) {
    const ruta = app.path || manuales[app.id] || "";
    const inp = h("input", { type: "text", class: "grow", value: ruta, "data-app": app.id,
      placeholder: app.path ? "" : "No detectado: escribe aquí la ruta completa del ejecutable", "aria-label": "Ruta de " + app.name });
    ul.append(h("li", {},
      h("span", { class: "name", title: app.desc || "" }, app.name),
      h("span", { class: "badge " + (app.path ? "ok" : "") },
        app.path ? [ico("check"), " " + (app.version ? "v" + app.version : "detectado")] : "no detectado"),
      inp));
  }
  box.append(ul,
    h("div", { class: "row end" },
      h("button", { class: "ghost small", onclick: () => { box.innerHTML = ""; box.append(h("p", { class: "muted" }, "Buscando programas…")); renderPcApps(true); } }, ico("retry"), "Volver a buscar"),
      h("button", { class: "primary small", onclick: savePcApps }, "Guardar rutas")),
    h("p", { class: "hint" }, "La IA usa estos programas en segundo plano para renderizar, convertir o exportar (p. ej. Blender con «run_app»). El resultado se muestra en el chat. Las rutas que escribas aquí se guardan en este equipo y no viajan a tus otros dispositivos."));
}

async function savePcApps() {
  const paths = {};
  $$("#pcapps-box input[data-app]").forEach((i) => { paths[i.dataset.app] = i.value.trim(); });
  try {
    const d = await api("/api/pcapps", { method: "PUT", body: { paths } });
    S.settings.pc_apps_paths = d.paths;
    await renderPcApps();
    toast("Rutas guardadas");
  } catch (e) { toast(e.message, 6000); }
}

// --- Sincronización entre equipos -------------------------------------------------------------
async function renderSync() {
  const box = $("#sync-box"); box.innerHTML = "";
  const st = await api("/api/sync/status");
  box.append(h("p", { class: "muted" }, "Pon la misma clave en todos tus dispositivos con G3 (PC, portátil…) y añade la dirección del otro. "
    + "Se sincronizan conversaciones, memoria y proveedores API (con sus claves). Cada dispositivo conserva sus carpetas, modelos locales y contraseña. "
    + `Todo viaja cifrado con la clave. Se sincroniza cada ${Math.round(st.interval / 60)} min.`));
  const keyRow = h("div", { class: "row" });
  if (st.has_key) {
    const shown = h("span", { class: "sync-key" }, "••••-••••-••••-••••-••••-••••");
    keyRow.append(h("b", {}, "Clave:"), shown,
      h("button", { class: "ghost small", onclick: async (e) => {
        const { key } = await api("/api/sync/key"); shown.textContent = key; e.target.remove();
      } }, "Mostrar"),
      h("button", { class: "ghost small", onclick: () => { keyRow.replaceWith(keyEditor()); } }, "Cambiar"));
    box.append(keyRow);
  } else box.append(keyEditor());

  box.append(h("h3", { style: "font-size:15px;margin:16px 0 6px" }, "Dispositivos"));
  const ul = h("ul", { class: "list" });
  const peers = st.peers || [];
  if (!peers.length) ul.append(h("li", { class: "muted" }, "Ninguno todavía. Añade la dirección del otro dispositivo (la ves en su Ajustes → Acceso remoto)."));
  for (const p of peers) {
    const s2 = st.status[p.url];
    ul.append(h("li", {},
      h("div", { class: "name" }, p.name || "Dispositivo (aún sin sincronizar)", h("div", { class: "sub" }, p.url)),
      s2 ? h("span", { class: "badge " + (s2.ok ? "ok" : "bad"), title: s2.message || "" },
        s2.ok ? `${new Date(s2.when * 1000).toLocaleTimeString()} · ↓${s2.received} ↑${s2.sent}` : s2.message)
        : h("span", { class: "badge" }, "pendiente"),
      h("button", { class: "ghost small", onclick: async () => {
        await api("/api/settings", { method: "PUT", body: { sync_peers: peers.filter((x) => x.url !== p.url) } }); renderSync();
      } }, "Quitar")));
  }
  box.append(ul);
  const add = h("input", { class: "grow", placeholder: "http://192.168.1.50:8800" });
  box.append(h("form", { class: "row", onsubmit: async (e) => {
    e.preventDefault();
    let url = add.value.trim(); if (!url) return;
    if (!/^https?:\/\//.test(url)) url = "http://" + url;
    if (!/:\d+(\/|$)/.test(url.replace(/^https?:\/\//, ""))) url = url.replace(/\/$/, "") + ":8800";
    await api("/api/settings", { method: "PUT", body: { sync_peers: [...peers, { url: url.replace(/\/$/, "") }] } });
    renderSync();
  } }, add, h("button", { class: "ghost small" }, "Añadir dispositivo")));
  for (const [label, s2] of Object.entries(st.status).filter(([k]) => k.startsWith("recibido de")))
    box.append(h("p", { class: "muted", style: "font-size:13px" }, `↔ ${label}: ${new Date(s2.when * 1000).toLocaleString()}`));
  box.append(h("div", { class: "row end" }, h("button", { class: "primary small", disabled: !st.has_key || !peers.length, onclick: async (e) => {
    e.target.disabled = true; e.target.textContent = "Sincronizando…";
    try { await api("/api/sync/now", { method: "POST" }); toast("Sincronización terminada"); S.models = {}; await loadProviders(); loadConversations(); }
    catch (err) { toast(err.message); }
    renderSync();
  } }, ico("retry"), " Sincronizar ahora")));
}
function keyEditor() {
  const inp = h("input", { class: "grow sync-key", placeholder: "Pega aquí la clave del otro dispositivo" });
  return h("div", {},
    h("div", { class: "row" },
      h("button", { class: "primary small", onclick: async () => {
        if (!(await uiConfirm("¿Generar una clave nueva? Tendrás que ponerla también en tus otros dispositivos.", { aceptar: "Generar" }))) return;
        const { key } = await api("/api/sync/new-key", { method: "POST" });
        await uiPrompt("Clave nueva", { valor: key, ayuda: "Cópiala y pégala en Ajustes → Sincronización entre dispositivos." });
        renderSync();
      } }, "Generar clave nueva"),
      h("span", { class: "muted" }, "o")),
    h("form", { class: "row", style: "margin-top:8px", onsubmit: async (e) => {
      e.preventDefault(); if (!inp.value.trim()) return;
      await api("/api/settings", { method: "PUT", body: { sync_key: inp.value.trim().toUpperCase() } });
      toast("Clave guardada"); renderSync();
    } }, inp, h("button", { class: "ghost small" }, "Guardar clave")));
}

async function loadMemory() {
  const box = $("#memory-list"); box.innerHTML = "";
  const items = await api("/api/memory");
  if (!items.length) box.append(h("li", { class: "muted" }, "Todavía no hay recuerdos."));
  for (const m of items) {
    box.append(h("li", {},
      h("span", { class: "name" }, m.content, h("div", { class: "sub" }, (m.source === "manual" ? "añadido a mano · " : "guardado por la IA · ") + new Date(m.updated * 1000).toLocaleString())),
      h("button", { class: "ghost small", onclick: async () => {
        const t = await uiPrompt("Editar recuerdo", { valor: m.content }); if (t == null) return;
        await api(`/api/memory/${m.id}`, { method: "PUT", body: { content: t } }).catch((e) => toast(e.message)); loadMemory();
      } }, ico("pencil")),
      h("button", { class: "ghost small", onclick: async () => { await api(`/api/memory/${m.id}`, { method: "DELETE" }); loadMemory(); } }, ico("trash"))));
  }
}
$("#memory-add").addEventListener("submit", async (e) => {
  e.preventDefault(); const inp = $("#memory-new"); if (!inp.value.trim()) return;
  try { await api("/api/memory", { method: "POST", body: { content: inp.value } }); inp.value = ""; loadMemory(); }
  catch (err) { toast(err.message); }
});
$("#memory-clear").addEventListener("click", async () => {
  if (!(await uiConfirm("¿Borrar todos los recuerdos?", { aceptar: "Borrar todo", peligro: true }))) return;
  await api("/api/memory", { method: "DELETE" }); loadMemory();
});
function selectEl(name, value, options) {
  const s = h("select", { name });
  for (const [v, label] of options) s.append(h("option", { value: v, selected: v === value }, label));
  return s;
}
function providerBox(p, idx) {
  const set = (k) => (e) => { S.settings.providers[idx][k] = e.target.type === "checkbox" ? e.target.checked : e.target.value; };
  return h("div", { class: "provider-box" },
    h("div", { class: "row" },
      h("label", { class: "toggle grow" }, h("input", { type: "checkbox", checked: !!p.enabled, onchange: set("enabled") }), h("b", {}, p.name), h("span", { class: "badge" }, p.type)),
      h("button", { class: "ghost small", onclick: () => { S.settings.providers.splice(idx, 1); loadSettingsProvidersOnly(); autosaveSettings(); } }, "Quitar")),
    h("details", { open: !!p.enabled }, h("summary", { class: "muted" }, p.api_key ? "Configurado" : "Configurar"),
      h("div", { class: "form-grid" },
        h("label", {}, "Nombre"), h("input", { value: p.name, oninput: set("name") }),
        h("label", {}, "URL base"), h("input", { value: p.base_url, oninput: set("base_url") }),
        h("label", {}, "Clave API"), h("input", { type: "password", value: p.api_key || "", placeholder: "sk-…", oninput: set("api_key") }),
        h("label", {}, "¿Ve imágenes?"), (() => {
          const sel = selectEl("", p.vision === true ? "yes" : p.vision === false ? "no" : "auto",
            [["auto", "Automático"], ["yes", "Sí"], ["no", "No (describirlas con otro modelo)"]]);
          sel.onchange = (e) => { S.settings.providers[idx].vision = { yes: true, no: false, auto: null }[e.target.value]; };
          return sel;
        })())));
}
function loadSettingsProvidersOnly() {
  const pe = $("#providers-edit"); pe.innerHTML = "";
  S.settings.providers.forEach((p, idx) => pe.append(providerBox(p, idx)));
}
// --- Añadir proveedor: catálogo con búsqueda, clave y prueba de conexión ------------------------
async function providerDialog(focusId) {
  let dlg = $("#provider-dialog");
  if (!dlg) { dlg = h("dialog", { id: "provider-dialog" }); document.body.append(dlg); }
  dlg.innerHTML = "";
  const list = await api("/api/providers/catalog");
  const search = h("input", { type: "search", placeholder: "Buscar proveedor…", class: "grow" });
  const grid = h("div", { class: "prov-grid" });
  const detail = h("div", { class: "prov-detail hidden" });
  dlg.append(h("div", { class: "dialog-head" }, h("b", {}, "Añadir un proveedor de IA"),
    h("button", { class: "icon-btn", onclick: () => dlg.close(), "aria-label": "Cerrar" }, ico("x"))),
    h("div", { class: "row" }, search), grid, detail);
  const draw = () => {
    const q = search.value.trim().toLowerCase();
    grid.innerHTML = "";
    for (const c of list.filter((c) => !q || (c.name + " " + c.description + " " + c.tags.join(" ")).toLowerCase().includes(q)))
      grid.append(h("button", { class: "prov-card" + (c.configured ? " added" : ""), onclick: () => open(c) },
        h("b", {}, c.name), h("span", { class: "muted" }, c.description),
        h("span", { class: "prov-tags" }, c.configured ? h("span", { class: "tag ok" }, "Configurado") : null, c.tags.map((t) => h("span", { class: "tag" }, t)))));
    grid.append(h("button", { class: "prov-card", onclick: () => open({ id: "", name: "", type: "openai", base_url: "", key_url: "", description: "", tags: [], needs_key: false, custom: true }) },
      h("b", {}, "Otro (compatible con OpenAI)"), h("span", { class: "muted" }, "Cualquier servidor con API de OpenAI: otro dispositivo con G3, vLLM, LiteLLM…")));
  };
  const open = (c) => {
    grid.classList.add("hidden"); search.closest(".row").classList.add("hidden"); detail.classList.remove("hidden"); detail.innerHTML = "";
    const name = h("input", { value: c.name, placeholder: "Nombre" });
    const url = h("input", { value: c.base_url, placeholder: "https://…/v1" });
    const key = h("input", { type: "password", placeholder: c.needs_key ? "Pega aquí tu clave API" : "Clave (si hace falta)", autocomplete: "off" });
    const type = selectEl("", c.type, [["openai", "Compatible con OpenAI"], ["anthropic", "Anthropic"]]);
    const out = h("div", { class: "prov-result muted" });
    const body = () => ({ preset: c.custom ? "" : c.id, id: c.custom ? "" : c.id, name: name.value.trim(), base_url: url.value.trim(), api_key: key.value.trim(), type: type.value });
    detail.append(
      h("button", { class: "ghost small", onclick: () => { detail.classList.add("hidden"); grid.classList.remove("hidden"); search.closest(".row").classList.remove("hidden"); } }, "← Volver"),
      h("h3", {}, c.name || "Proveedor personalizado"), c.description ? h("p", { class: "muted" }, c.description) : null,
      c.key_url ? h("p", {}, h("a", { href: c.key_url, target: "_blank", rel: "noopener" }, c.needs_key ? "Conseguir una clave " : "Descargar / documentación ", ico("external"))) : null,
      h("div", { class: "form-grid" },
        c.custom ? h("label", {}, "Nombre") : null, c.custom ? name : null,
        h("label", {}, "Clave API"), key,
        h("label", {}, "URL base"), url,
        c.custom ? h("label", {}, "Tipo") : null, c.custom ? type : null),
      out,
      h("div", { class: "row end" },
        h("button", { class: "ghost small", onclick: async () => {
          out.textContent = "Probando…";
          const show = (raw, ok = false) => {
            const pe = providerError(raw);
            out.className = "prov-result " + (ok ? "ok" : "err");
            out.textContent = pe.short;
            if (!ok && pe.detail && pe.detail !== pe.short) {
              out.append(h("details", { class: "tech" }, h("summary", {}, "Detalles"),
                h("pre", {}, pe.detail)));
            }
          };
          try {
            const r = await api("/api/providers/test", { method: "POST", body: body() });
            if (r.ok) {
              out.className = "prov-result ok";
              out.textContent = `Conectado: ${r.count} modelos (${r.sample.slice(0, 4).join(", ")}${r.count > 4 ? "…" : ""})`;
            } else show(r.error, false);
          } catch (e) { show(e.message, false); }
        } }, "Probar conexión"),
        h("button", { class: "primary small", onclick: async () => {
          try {
            await api("/api/providers/add", { method: "POST", body: body() });
            dlg.close(); toast(`${c.name || name.value} añadido`, 3000);
            S.settings = await api("/api/settings"); loadSettingsProvidersOnly(); loadProviders();
          } catch (e) { out.textContent = e.message; out.className = "prov-result err"; }
        } }, "Añadir")));
    (c.needs_key ? key : url).focus();
  };
  search.oninput = draw;
  draw();
  dlg.showModal();
  if (focusId) { const c = list.find((x) => x.id === focusId); if (c) open(c); } else search.focus();
}
$("#add-provider").addEventListener("click", () => providerDialog());
$("#add-provider-legacy")?.addEventListener("click", async () => {
  // Un solo formulario en vez de encadenar preguntas (que en el móvil y en la app no funcionan bien).
  const v = await uiForm("Añadir dispositivo o proveedor", [
    { key: "kind", label: "¿Qué quieres añadir?", type: "select", value: "g3g3ai", options: [
      ["g3g3ai", "Otro dispositivo con G3 (PC ↔ portátil)"],
      ["openai", "Ollama / LM Studio / servidor compatible con OpenAI"],
    ] },
    { key: "ip", label: "IP o nombre del otro dispositivo", placeholder: "192.168.1.50 o mi-portatil.local", required: true,
      help: "Lo ves en el otro dispositivo en Ajustes → Acceso remoto.", when: (x) => x.kind === "g3g3ai" },
    { key: "name_g3", label: "Nombre (opcional)", placeholder: "G3 en el portátil", when: (x) => x.kind === "g3g3ai" },
    { key: "pass", label: "Contraseña de G3 en ese dispositivo", type: "password",
      help: "La de Ajustes → Acceso remoto. Se guarda con el resto de claves.", when: (x) => x.kind === "g3g3ai" },
    { key: "name", label: "Nombre", placeholder: "Ollama del portátil", required: true, when: (x) => x.kind === "openai" },
    { key: "url", label: "URL base compatible con OpenAI", placeholder: "http://192.168.1.10:11434/v1",
      value: "http://192.168.1.10:11434/v1", required: true, help: "Termina en /v1. Ollama usa el puerto 11434; LM Studio, 1234.",
      when: (x) => x.kind === "openai" },
    { key: "key", label: "Clave API (vacía si no hace falta)", type: "password", when: (x) => x.kind === "openai" },
  ], { aceptar: "Añadir" });
  if (!v) return;
  let name, url, key = "";
  if (v.kind === "g3g3ai") {
    const ip = v.ip.trim();
    const host = ip.replace(/^https?:\/\//, "").replace(/\/.*$/, "");
    name = (v.name_g3 || "").trim() || "G3 en " + ip;
    url = `http://${host}${/:\d+$/.test(host) ? "" : ":8800"}/v1`;
    key = v.pass || "";
  } else {
    name = v.name.trim();
    url = v.url.trim();
    key = v.key || "";
  }
  S.settings.providers.push({ id: name.toLowerCase().replace(/[^a-z0-9]+/g, "-").slice(0, 24) + "-" + Date.now().toString(36).slice(-4),
    name, type: "openai", base_url: url, api_key: key, enabled: true });
  loadSettingsProvidersOnly(); autosaveSettings(); toast("Añadido");
});
// Los ajustes se guardan solos al cambiar algo (como en cualquier app moderna): nada se pierde por olvidar un botón
function setSaveState(st, msg) {
  const el = $("#save-state"); if (!el) return;
  el.dataset.state = st;
  el.textContent = { saving: "Guardando…", saved: "Guardado", error: "No se pudo guardar: " + (msg || ""), idle: "Los cambios se guardan solos" }[st];
}
let autosaveTimer = null;
function autosaveSettings() {
  if (!S.settings) return;
  setSaveState("saving"); clearTimeout(autosaveTimer);
  autosaveTimer = setTimeout(() => saveSettings(true), 350);
}
$("#view-settings").addEventListener("change", (e) => {
  if (e.target.id === "settings-search" || e.target.id?.startsWith("bk-") || e.target.closest("dialog, .no-autosave")) return;
  autosaveSettings();
});
$("#save-settings")?.addEventListener("click", () => saveSettings(false));
async function saveSettings(quiet = false) {
  const f = $("#settings-form"), out = { providers: S.settings.providers };
  for (const [key, , type] of FIELDS) {
    const el = f.elements[key] || document.querySelector(`#router-box [name="${key}"]`);
    if (!el) continue;   // campos que esta plataforma no pinta (p. ej. bandeja fuera de Windows): no se envían
    if (type === "checkbox") out[key] = el.checked;
    else if (["perm", "router", "model", "sandbox", "profile", "webmode", "webprov", "voiceeng", "imgprov", "imgmode", "imgsize", "mediaprov"].includes(type)) out[key] = el.value;
    else if (type === "number") out[key] = el.value === "" ? 0 : Number(el.value);
    else if (type === "lines") out[key] = el.value.split("\n").map((s) => s.trim()).filter(Boolean);
    else out[key] = el.value;
  }
  try {
    S.settings = await api("/api/settings", { method: "PUT", body: out });
    setSaveState("saved");
    S.models = {}; refreshStatus(); loadProviders();
    if (typeof syncThinkBtn === "function") syncThinkBtn();   // «Pensar» arranca del ajuste general, que puede cambiar aquí
    if (!quiet) loadSettings();
  } catch (e) { setSaveState("error", e.message); toast(e.message, 6000); }
}
$("#logout").addEventListener("click", async () => {
  await api("/api/logout", { method: "POST" });
  if (window.G3Native?.forgetToken) { try { window.G3Native.forgetToken(); } catch { /* navegador */ } }   // app Android: olvida el token
  location.href = "/";
});


// --- Tus datos en la nube: carpeta de OneDrive / Google Drive + contraseña ---------------------------
async function renderCloud() {
  const box = $("#cloud-box"); if (!box) return;
  let st; try { st = await api("/api/cloud"); } catch (e) { box.textContent = e.message; return; }
  box.innerHTML = "";
  const when = (t) => t ? new Date(t * 1000).toLocaleString([], { dateStyle: "short", timeStyle: "short" }) : "nunca";
  const whats = (sm) => {
    if (!sm) return "";
    const parts = [];
    if (sm.conversations) parts.push(`${sm.conversations} conversaciones`);
    if (sm.memories) parts.push(`${sm.memories} recuerdos`);
    if (sm.settings) parts.push(`ajustes${sm.providers ? ` (${sm.providers} proveedores)` : ""}`);
    return parts.join(", ");
  };
  if (st.enabled) {
    const kind = st.candidates.find((c) => st.dir.startsWith(c.path))?.kind || "la nube";
    box.append(
      h("p", {}, h("b", { class: "ok-text" }, "Activada"), ` · ${kind}: `, h("code", {}, st.dir)),
      h("p", { class: "muted" }, `Tus claves, ajustes, proyectos${st.conversations ? ", conversaciones" : ""} y recuerdos se guardan cifrados y se ponen al día solos cada pocos minutos. `
        + `Última subida: ${when(st.last_push)} · última bajada: ${when(st.last_pull)}.`),
      whats(st.last_summary) ? h("p", { class: "muted" }, `Lo último que llegó de la nube: ${whats(st.last_summary)}.`) : null,
      st.damaged ? h("p", { class: "err-text" }, "La copia de la nube está dañada. No se subirá nada automáticamente para no perder la del otro equipo. "
        + "Si quieres reemplazarla con lo de este equipo, pulsa «Sincronizar ahora» (se pide confirmación).") : null,
      st.error ? h("p", { class: "err-text" }, st.error) : null,
      h("div", { class: "row" },
        h("button", { class: "ghost small", onclick: async (e) => {
          if (st.damaged && !(await uiConfirm("La copia de la nube está dañada. Si sigues, se reemplazará con los datos de este equipo (la copia dañada se pierde). ¿Continuar?", { aceptar: "Reemplazar", peligro: true }))) return;
          e.target.disabled = true;
          try {
            const r = await api("/api/cloud/now", { method: "POST" });
            const got = whats(r.last_summary);
            toast(got ? `Se trajo de la nube: ${got}` : "Todo al día"); S.settings = null;
          } catch (err) { toast(err.message, 6000); }
          renderCloud();
        } }, "Sincronizar ahora"),
        h("button", { class: "ghost small", onclick: async (e) => {
          if (!(await uiConfirm("¿Traer los ajustes de la nube a este ordenador? Se sustituirán los ajustes de aquí por los de la nube "
            + "(las claves API que ya haya aquí no se borran).", { aceptar: "Traer ajustes" }))) return;
          e.target.disabled = true;
          try {
            const r = await api("/api/cloud/pull-settings", { method: "POST" });
            const got = whats(r.last_summary);
            toast(got ? `Ajustes traídos de la nube: ${got}` : "Ajustes de la nube aplicados", 6000);
            S.settings = null; loadSettings(); loadProviders();
          } catch (err) { toast(err.message, 7000); }
          renderCloud();
        } }, "Traer los ajustes de la nube"),
        h("button", { class: "ghost small", onclick: async () => {
          if (!(await uiConfirm("¿Dejar de usar la copia en la nube en este ordenador? El archivo de la nube no se borra.", { aceptar: "Desactivar" }))) return;
          await api("/api/cloud/disable", { method: "POST" }); renderCloud();
        } }, "Desactivar")));
    return;
  }
  box.append(h("p", { class: "muted" }, "Guarda tus claves API, ajustes, proyectos y conversaciones en tu OneDrive o Google Drive, cifrados con una contraseña. "
    + "En otro dispositivo eliges la misma carpeta y contraseña y lo tienes todo. Microsoft y Google sólo ven un archivo ilegible."));
  let dir = st.candidates[0]?.path || "";
  const pass = h("input", { type: "password", class: "grow", placeholder: "Contraseña (la misma en todos tus dispositivos, mín. 6)", autocomplete: "new-password" });
  const convs = h("input", { type: "checkbox", checked: true });
  const hint = h("p", { class: "muted small" });
  const opts = h("div", { class: "cloud-opts" });
  const drawOpts = () => {
    opts.innerHTML = "";
    for (const c of st.candidates) opts.append(h("button", { class: "cloud-opt" + (c.path === dir ? " sel" : ""), onclick: () => { dir = c.path; drawOpts(); } },
      h("b", {}, c.kind), h("small", { class: "muted" }, c.path), c.has_copy ? h("span", { class: "badge ok" }, "ya hay copia") : null));
    if (dir && !st.candidates.some((c) => c.path === dir)) opts.append(h("button", { class: "cloud-opt sel" }, h("b", {}, "Otra carpeta"), h("small", { class: "muted" }, dir)));
    opts.append(h("button", { class: "cloud-opt", onclick: () => pickFolder("Carpeta de la nube", (p) => { dir = p; drawOpts(); }) }, h("b", {}, "Elegir otra carpeta…"),
      h("small", { class: "muted" }, st.candidates.length ? "Cualquier carpeta que sincronice tu nube" : "No encontré OneDrive ni Google Drive: elige su carpeta")));
    const has = st.candidates.find((c) => c.path === dir)?.has_copy;
    hint.textContent = has ? "Ya hay una copia de otro dispositivo en esa carpeta: escribe su misma contraseña y se juntará con lo de aquí." : "";
  };
  drawOpts();
  box.append(opts, hint,
    h("label", { class: "check" }, convs, " Incluir las conversaciones"),
    h("div", { class: "row" }, pass, h("button", { class: "primary small", onclick: async (e) => {
      if (!dir) return toast("Elige la carpeta de tu OneDrive o Google Drive");
      e.target.disabled = true; e.target.textContent = "Activando…";
      try {
        const r = await api("/api/cloud/setup", { method: "POST", body: { dir, password: pass.value, conversations: convs.checked } });
        const got = whats(r.last_summary);
        toast(got ? `Activada: se trajo de la nube ${got}` : "Activada. Tus datos ya están en la nube", 6000);
        S.settings = null; loadProviders(); loadConversations(); loadProjects();
        renderCloud();
      } catch (err) { toast(err.message, 7000); e.target.disabled = false; e.target.textContent = "Activar"; }
    } }, "Activar")));
}

// --- Actualizar G3 a la última versión publicada -----------------------------------------------
const UPD = { info: null };
async function checkUpdate(force = false, quiet = true) {
  try { UPD.info = await api("/api/update/check" + (force ? "?force=true" : "")); }
  catch (e) { if (!quiet) toast(e.message, 7000); UPD.error = e.message; drawUpdateCard(); return null; }
  UPD.error = null;
  const i = UPD.info, btn = $("#update-btn");
  btn.classList.toggle("hidden", !i.newer);
  if (i.newer) {
    btn.querySelector(".ub-text").textContent = `Actualizar a ${i.latest}`;
    if (quiet && store.get("update_seen") !== i.latest) {
      store.set("update_seen", i.latest);
      toast(`Hay una versión nueva de G3 (${i.latest}). Pulsa «Actualizar» abajo a la izquierda.`, 8000);
    }
  }
  drawUpdateCard();
  return i;
}
function drawUpdateCard() {
  const box = $("#update-card"); if (!box) return;
  box.innerHTML = "";
  const i = UPD.info;
  const head = h("div", { class: "row" }, h("span", { class: "conn-ico" }, ico("spark")),
    h("div", { class: "grow" }, h("b", {}, `G3 ${S.status?.version || i?.current || ""}`),
      h("div", { class: "muted small" }, UPD.error ? UPD.error : !i ? "Comprobando si hay versión nueva…" : i.newer ? `Disponible la versión ${i.latest}` : "Tienes la última versión")),
    i?.newer ? h("button", { class: "primary small", onclick: openUpdateDialog }, ico("download"), `Actualizar a ${i.latest}`)
      : h("button", { class: "ghost small", onclick: async (e) => { e.currentTarget.disabled = true; await checkUpdate(true, false); } }, "Buscar actualizaciones"));
  box.append(head);
}
function openUpdateDialog() {
  const i = UPD.info; if (!i) return;
  const notes = h("div", { class: "md update-notes" }); notes.innerHTML = md(i.notes || "Sin notas.");
  const bar = h("div", { class: "meter-bar hidden" }, h("span", { style: "width:0%" }));
  const state = h("p", { class: "muted small" }, i.can_install ? `Se descargará ${i.asset.name} (${(i.asset.size / 1048576).toFixed(0)} MB), se comprobará su huella y G3 se reiniciará solo. Tus conversaciones y ajustes se conservan.`
    : (i.reason || "No se puede actualizar automáticamente."));
  const go = h("button", { class: "primary", disabled: !i.can_install }, ico("download"), "Actualizar y reiniciar");
  const dlg = h("dialog", { class: "export-dialog update-dialog" },
    h("h3", {}, `${i.name}`), h("p", { class: "muted small" }, `Tienes la ${i.current}` + (i.published ? ` · publicada el ${new Date(i.published).toLocaleDateString()}` : "")),
    notes, bar, state,
    h("div", { class: "row end" },
      i.url ? h("a", { class: "ghost small btn-link", href: i.url, target: "_blank", rel: "noopener" }, "Ver en GitHub ", ico("external")) : null,
      h("button", { class: "ghost", onclick: () => dlg.close() }, "Ahora no"), go));
  go.onclick = async () => {
    go.disabled = true; go.textContent = "Descargando…"; bar.classList.remove("hidden");
    try { await api("/api/update/install", { method: "POST" }); } catch (e) { state.textContent = e.message; go.disabled = false; go.textContent = "Reintentar"; return; }
    const poll = setInterval(async () => {
      let st; try { st = await api("/api/update/status"); } catch { st = { phase: "restarting" }; }
      if (st.total) bar.firstChild.style.width = Math.round(100 * st.done / st.total) + "%";
      if (st.phase === "downloading") state.textContent = `Descargando… ${(st.done / 1048576).toFixed(0)} de ${(st.total / 1048576).toFixed(0)} MB`;
      else if (st.phase === "installing") state.textContent = "Comprobando la descarga…";
      else if (st.phase === "error") { clearInterval(poll); state.textContent = st.error; go.disabled = false; go.textContent = "Reintentar"; }
      else if (st.phase === "restarting") { clearInterval(poll); dlg.close(); waitForRestart(i.latest); }
    }, 700);
  };
  dlg.addEventListener("close", () => dlg.remove());
  document.body.append(dlg); dlg.showModal();
}
function waitForRestart(version) {
  document.body.append(h("div", { class: "restart-veil" }, h("div", {}, h("span", { class: "dots" }, h("i"), h("i"), h("i")),
    h("b", {}, `Instalando G3 ${version}…`), h("small", { class: "muted" }, "La aplicación se cerrará y se volverá a abrir sola en unos segundos."))));
  let tries = 0;
  const t = setInterval(async () => {
    tries++;
    try {
      const s = await (await fetch("/api/status", { cache: "no-store" })).json();
      if (s.version === version) { clearInterval(t); location.reload(); }
    } catch { /* aún reiniciando */ }
    if (tries > 120) { clearInterval(t); location.reload(); }
  }, 1500);
}
$("#update-btn").addEventListener("click", () => (UPD.info ? openUpdateDialog() : checkUpdate(true, false).then((i) => i?.newer && openUpdateDialog())));
setTimeout(() => checkUpdate(false, true), 4000);
setInterval(() => checkUpdate(false, true), 6 * 3600 * 1000);

// --- Conectar el móvil: QR y código de emparejamiento --------------------------------------------------
const PAIR = { timer: null, data: null };
async function drawPair(fresh = true) {
  const box = $("#pair-box"); if (!box) return;
  clearInterval(PAIR.timer);
  if (fresh || !PAIR.data || PAIR.data.expires * 1000 < Date.now()) {
    box.replaceChildren(h("p", { class: "muted" }, "Generando código…"));
    try { PAIR.data = await api("/api/pair/new", { method: "POST" }); } catch (e) { box.replaceChildren(h("p", { class: "warn-text" }, e.message)); return; }
  }
  const d = PAIR.data, left = h("small", { class: "muted" });
  const tick = () => {
    const s = Math.max(0, Math.round(d.expires - Date.now() / 1000));
    left.textContent = s ? `Vale ${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")} min más` : "Caducado";
    if (!s) { clearInterval(PAIR.timer); box.classList.add("expired"); }
  };
  box.classList.remove("expired");
  const qr = h("div", { class: "pair-qr" }); qr.innerHTML = d.qr || "";
  box.replaceChildren(
    d.qr ? qr : h("p", { class: "warn-text" }, "No se detectó ninguna dirección de red local: conecta el PC a la Wi-Fi."),
    h("div", { class: "pair-info" },
      h("ol", { class: "pair-steps" },
        h("li", {}, "En el móvil abre la cámara y ", h("b", {}, "escanea el QR"), " (o abre la app G3 → ", h("b", {}, "Buscar equipos"), ")."),
        h("li", {}, "Elige «Abrir en la app» y listo."),
        h("li", {}, "Si la app te pide un código, escribe:")),
      h("div", { class: "pair-code", title: "Código de un solo uso" }, `${d.code.slice(0, 3)} ${d.code.slice(3)}`),
      left,
      h("div", { class: "row" }, h("button", { class: "ghost small", onclick: () => drawPair(true) }, ico("retry"), "Código nuevo"),
        d.link ? h("button", { class: "ghost small", onclick: () => copyText(d.link, "Enlace copiado") }, ico("copy"), "Copiar enlace") : null),
      h("small", { class: "muted" }, `Dispositivo: ${d.name} · ${(d.urls || []).join(" · ")}`)));
  tick(); PAIR.timer = setInterval(tick, 1000);
}

// Diagnóstico para soporte: descarga el .zip (sin secretos) también desde Ajustes → Datos.
$("#diag-export")?.addEventListener("click", async (ev) => {
  const b = ev.currentTarget; b.disabled = true; b.textContent = "Generando…";
  try {
    const r = await fetch("/api/diagnostics/export");
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
    const a = h("a", { href: URL.createObjectURL(await r.blob()),
      download: `g3g3ai-diagnostico-${new Date().toISOString().slice(0, 10)}.zip` });
    document.body.append(a); a.click(); a.remove();
    toast("Diagnóstico descargado. No incluye contraseñas ni claves.");
  } catch (e) { toast("No se pudo generar el diagnóstico: " + e.message, 6000); }
  finally { b.disabled = false; b.textContent = "Exportar diagnóstico (.zip)"; }
});
