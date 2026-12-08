// G3 · Modelos locales, Ollama, buscador de Hugging Face y explorador de archivos.
// Parte 6/8 de la interfaz: se cargan en orden y comparten el ámbito global.
// --- Modelos -----------------------------------------------------------------------------
// Etiqueta «cabe» de un modelo local: la calcula el servidor (hardware.model_fit, una sola regla para la lista local,
// el buscador y el recomendador). Sin ese dato (p. ej. Ollama) se usa la proporción sobre la RAM total.
function fitBadge(size, m) {
  if (m?.fit) {
    const cls = { fits: "ok", tight: "warn", slow_moe: "warn", too_big: "bad" }[m.fit_code] || "warn";
    return h("span", { class: "badge " + cls, title: m.fit_detail || "" }, m.fit);
  }
  const total = S.status?.memory?.total || 0;
  if (!total) return null;
  const ratio = size / total;
  if (ratio < 0.5) return h("span", { class: "badge ok" }, "cabe bien");
  if (ratio < 0.7) return h("span", { class: "badge warn" }, "justo");
  return h("span", { class: "badge bad" }, "demasiado grande");
}
// Ajustes propios de un modelo descargado (lote 20c): temperatura, contexto, gráfica e instrucciones.
async function openModelSettings(m) {
  const cur = m.settings || {};
  const v = await uiForm(`Ajustes de ${m.name}`, [
    { key: "temperature", label: "Temperatura", value: cur.temperature ?? "", placeholder: "auto",
      help: "Más baja = respuestas más sobrias; más alta = más creativas. Vacío = la de siempre." },
    { key: "ctx", label: "Contexto (tokens)", value: cur.ctx ?? "", placeholder: "auto",
      help: "Cuánto texto recuerda el modelo. «auto» lo calcula según tu memoria." },
    { key: "gpu_layers", label: "Capas en la gráfica", value: cur.gpu_layers ?? "",
      placeholder: cur.gpu_layers ? "" : `auto (usa el general: ${S.settings?.llama_gpu_layers ?? "auto"})`,
      help: cur.gpu_layers ? `propio de este modelo: ${cur.gpu_layers} manda sobre el general. «auto» vuelve a usar el general.`
        : "0 = solo procesador. «auto» usa el ajuste general. El cambio se aplica al recargar el modelo." },
    { key: "vision", label: "Visión (ver imágenes)", type: "checkbox", value: cur.vision !== false,
      help: "Activada, el modelo carga su proyector de visión (--mmproj, ~1 GB de memoria) y puede ver imágenes. "
        + "Desactivada ahorra memoria; el modelo no verá imágenes. Se aplica al recargar el modelo." },
    ...(m.mtp ? [{ key: "mtp", label: "Acelerar con MTP (predicción de varias palabras)", type: "select",
      value: cur.mtp === true ? "on" : cur.mtp === false ? "off" : "",
      options: [["", "Automático"], ["on", "Activado"], ["off", "Desactivado"]],
      help: "El modelo trae una capa MTP dentro: el motor propone varias palabras y las comprueba, sin modelo borrador aparte. "
        + "«Automático» decide al medir la velocidad (solo se activa si va un 10 % más rápido). Excluyente con el modelo borrador." }] : []),
    { key: "system_prompt", label: "Instrucciones para este modelo", type: "textarea", rows: 4, value: cur.system_prompt || "",
      help: "Se añaden a las instrucciones de la conversación, solo cuando uses este modelo." },
  ], { aceptar: "Guardar" });
  if (!v) return;
  try {
    const r = await api("/api/models/local/settings?" + qs({ name: m.name }), { method: "PUT", body: v });
    // Contexto y capas sólo valen con el modelo recargado: se ofrece hacerlo en el momento
    const afecta = ["ctx", "gpu_layers"].some((k) => String(v[k] ?? "") !== String(cur[k] ?? ""));
    if (r.loaded && afecta) {
      const recargar = await uiConfirm("Se aplica al recargar el modelo.\n\n¿Recargar " + m.name + " ahora?", { aceptar: "Recargar ahora", cancelar: "Más tarde" });
      if (recargar) {
        await api("/api/llama/load", { method: "POST", body: { path: m.path, exclusive: true } });
        toast("Recargando " + m.name + " con los ajustes nuevos…", 6000);
      }
    } else toast(r.message || "Guardado");
    refreshModels();
  } catch (e) { toast(e.message, 7000); }
}
// «responde a X tok/s · lee a Y tok/s» (escritura y lectura de contexto medidas).
function speedText(s) {
  const read = s.prefill_tps || s.prompt_tps;
  return `responde a ${Number(s.tps).toFixed(1)} tok/s` + (read ? ` · lee a ${Number(read).toFixed(1)} tok/s` : "");
}
async function measureModelSpeed(m, btn) {
  btn.disabled = true; const old = btn.textContent; btn.textContent = "Midiendo…";
  try {
    toast("Midiendo la velocidad de " + m.name + " (puede cargarlo antes)…", 6000);
    const r = await api("/api/models/local/speed", { method: "POST", body: { name: m.name } });
    toast(`${m.name}: ${speedText(r)}` + (r.mtp?.message ? `. ${r.mtp.message}` : ""), 9000); refreshModels();
  } catch (e) { toast(e.message, 8000); btn.disabled = false; btn.textContent = old; }
}
// Comparación procesador/gráfica con el modelo cargado (el mismo endpoint de «Comprobar todo»).
async function probarConGrafica(btn) {
  btn.disabled = true; const old = btn.textContent; btn.textContent = "Probando…";
  try {
    toast("Probando procesador y gráfica con una generación corta… (tarda un rato)", 8000);
    const r = await api("/api/llama/vulkan-test", { method: "POST" });
    const f = (x) => x != null ? `${Number(x).toFixed(1)} tok/s` : "—";
    toast(`procesador ${f(r.cpu?.tokens_per_second)} · gráfica ${f(r.vulkan?.tokens_per_second)}. ${r.message}`, 12000);
    refreshModels(); refreshStatus();
  } catch (e) { toast(e.message, 8000); }
  btn.disabled = false; btn.textContent = old;
}
async function openDraftDialog(m) {
  let info;
  try { info = await api("/api/models/local/draft?" + qs({ name: m.name })); } catch (e) { toast(e.message, 7000); return; }
  if (!info.supported) { await uiAlert("El motor llama.cpp instalado no admite modelo borrador. Actualízalo en Modelos → Motor."); return; }
  if (!info.candidates.length) {
    await uiAlert("Para acelerar este modelo hace falta otro más pequeño de la misma familia (" + info.family + "). Descarga uno y vuelve aquí.");
    return;
  }
  const v = await uiForm("Acelerar con modelo borrador", [
    { key: "draft", label: "Modelo borrador", type: "select", value: info.current || info.candidates[0],
      options: [["", "Sin borrador"], ...info.candidates.map((n) => [n, n])],
      help: "Un modelo pequeño propone el texto y este lo comprueba. Se mide sin y con borrador y solo se activa si va un 10 % más rápido (tarda un par de minutos)." },
  ], { aceptar: "Probar" });
  if (!v) return;
  toast("Midiendo con y sin borrador…", 8000);
  try {
    const r = await api("/api/models/local/draft", { method: "POST", body: { name: m.name, draft: v.draft } });
    await uiAlert(r.message); refreshModels();
  } catch (e) { toast(e.message, 8000); }
}
// MTP (lote 25): la capa de predicción que el propio modelo trae dentro, sin modelo borrador aparte.
// Mide con y sin MTP y lo deja activo sólo si mejora un 10 % o más.
async function probarMtp(m, btn) {
  btn.disabled = true; const old = btn.textContent; btn.textContent = "Midiendo…";
  try {
    toast("Midiendo con y sin MTP… (puede tardar un rato, recarga el modelo dos veces)", 10000);
    const r = await api("/api/models/local/mtp", { method: "POST", body: { name: m.name } });
    await uiAlert(r.message); refreshModels();
  } catch (e) { toast(e.message, 8000); }
  btn.disabled = false; btn.textContent = old;
}
function renderLlamaStatus() {
  const l = S.status.llama, box = $("#llama-status"); box.innerHTML = "";
  const mem = S.status.memory;
  const prog = l.progress;
  box.append(h("div", { class: "row" },
    h("span", { class: "grow" }, h("b", {}, { ready: "Listo", loading: "Cargando…", error: "Error", stopped: "Ningún modelo cargado" }[l.state]),
      l.state === "stopped" ? h("span", { class: "sub muted" }, " — se carga solo al escribir" + (S.status.last_model?.path ? ` (${baseName(S.status.last_model.path)}${S.status.last_model.size ? " · " + fmtSize(S.status.last_model.size) : ""})` : "")) : null,
      l.model ? ` — ${l.model}` : "", l.params?.ctx ? h("span", { class: "sub muted", title: l.params.ctx_reason || "Contexto del modelo" },
        ` (${l.params.ctx_reason || `ctx ${l.params.ctx} tokens`} · ${l.params.threads} hilos)`) : null),
    l.state === "ready" ? h("button", { class: "ghost", title: "Comprueba si el modelo sabe usar herramientas y a qué velocidad va", onclick: async (ev) => {
      const b = ev.currentTarget; b.disabled = true; b.textContent = "Probando…";
      try {
        const r = await api("/api/llama/selftest", { method: "POST" });
        const icon = { ok: "Todo correcto", text: "Aviso", none: "Sin herramientas", error: "Error" }[r.verdict];
        await uiAlert(`${icon}: ${r.message}\n\nTiempo: ${r.seconds} s` + (r.tokens_per_second ? ` · ${r.tokens_per_second.toFixed(1)} tok/s` : "")
          + `\nPerfil: ${r.profile} · ${r.tools_sent} herramientas · contexto ${r.context}`);
      } catch (e) { await uiAlert("No se pudo probar: " + e.message); }
      b.disabled = false; b.replaceChildren(ico("flask"), " Probar con el agente");
    } }, ico("flask"), " Probar con el agente") : null,
    l.state === "ready" || l.state === "loading" ? h("button", { class: "ghost", title: "Cierra el modelo y libera la memoria que ocupa (no lo borra del disco)", onclick: async () => { await api("/api/llama/unload", { method: "POST" }); refreshStatus(); refreshModels(); loadProviders(); } }, "Liberar memoria") : null));
  if (l.state === "loading") {
    const pct = prog?.pct || 3;
    box.append(h("div", { class: "progress", title: prog?.text || "Cargando el modelo…" }, h("div", { style: `width:${pct}%` })));
    box.append(h("p", { class: "muted small-text" }, (prog?.text || "Cargando el modelo…") + ` · ${pct} %`));
  }
  if (l.notice) box.append(h("p", { class: "muted" }, l.notice));
  if (l.memory_warning) {   // poca RAM con el modelo cargado: aviso visible con sugerencias, sin bloquear nada
    box.append(h("div", { class: "notice warn", role: "status" }, h("b", {}, "Poca memoria libre. "), l.memory_warning.message,
      h("ul", {}, ...(l.memory_warning.suggestions || []).map((t) => h("li", {}, t)))));
  }
  if (l.error) box.append(h("pre", { class: "logs error" }, l.error));
  if (!l.binary) box.append(engineBox());
  if (mem?.total) box.append(h("p", { class: "muted" }, `RAM disponible: ${fmtSize(mem.available)} de ${fmtSize(mem.total)}`));
  $("#disk-free").textContent = S.status.disk_free ? `· ${fmtSize(S.status.disk_free)} libres` : "";
}
let hwShown = false;
async function renderHardware(refresh = false) {
  const box = $("#hw-box"); if (!box || (hwShown && !refresh)) return;
  let d, locals = [];
  try { d = await api("/api/hardware" + (refresh ? "?refresh=true" : "")); } catch (e) { box.textContent = e.message; return; }
  try { locals = await api("/api/models/local"); } catch { locals = []; }
  hwShown = true;
  const r = d.recommendation, sm = r.summary;
  // Si ya hay un modelo de la misma familia y tamaño, se ofrece el descargado en vez de proponer otro.
  const famSize = (name) => {
    const n = String(name || "").toLowerCase();
    const size = n.match(/(\d+(?:\.\d+)?)\s*b(?=[-_ .]|$)/), fam = n.match(/^[a-z]+/);
    return size && fam ? fam[0] + size[1] : null;
  };
  const downloaded = locals.filter((m) => !m.mmproj && !isNonChatModel(m.name) && !isImageModel(m.name));
  const sameAsDownloaded = (pk) => {
    const k = famSize(String(pk.repo || "").split("/").pop() || pk.name);
    return k ? downloaded.find((m) => famSize(m.name) === k) : null;
  };
  const where = { gpu: "entero en la gráfica (rápido)", cpu: "en el procesador", mixto: "repartido entre gráfica y procesador" }[r.main.where];
  box.innerHTML = "";
  box.append(h("p", { class: "muted" }, `Tu ordenador: ${sm.ram_gb} GB de RAM · ` + (sm.vram_gb ? `gráfica ${sm.gpu} (${sm.vram_gb} GB)` : "sin gráfica dedicada")
    + ` → modelos de hasta ${r.main.tier}.`));
  // Modelos concretos, con un clic: descargar (si hace falta) y cargar
  const list = h("div", { class: "picks" });
  (r.picks || []).forEach((pk, i) => {
    if (!pk.path) {
      const eq = sameAsDownloaded(pk);
      if (eq) { pk.path = eq.path; pk.name = eq.name.replace(/\.gguf$/i, ""); pk.why = "Ya lo tienes descargado: " + eq.name; }
    }
    const btn = h("button", { class: i === 0 ? "primary small" : "ghost small" }, pk.path ? "Usar" : "Descargar y usar");
    btn.onclick = () => quickModel(pk, btn);
    list.append(h("div", { class: "pick" + (i === 0 ? " best" : "") },
      h("div", { class: "pick-info" }, h("b", {}, pk.name, i === 0 ? h("span", { class: "badge ok" }, "Recomendado") : null),
        h("span", { class: "muted" }, pk.why), h("small", { class: "muted" }, pk.path ? "Descargado" : `~${pk.gb} GB`)),
      btn));
  });
  box.append(list);
  if (r.notes.length) box.append(h("ul", { class: "warnings-list" }, r.notes.map((n) => h("li", {}, n))));
  // Lo técnico, plegado
  const st = r.settings;
  const searchBtn = (q, label) => h("button", { class: "ghost small", onclick: () => { $("#hub-q").value = q; hubSearch(q); $("#hub-q").scrollIntoView({ behavior: "smooth", block: "center" }); } }, label);
  box.append(h("details", { class: "tech" }, h("summary", {}, "Detalles técnicos"),
    h("p", { class: "muted" }, `${sm.cpu} · ${sm.cores} núcleos · ${sm.ram_gb} GB de RAM · gráfica: ${sm.gpu}` + (sm.vram_gb ? ` (${sm.vram_gb} GB)` : "")),
    h("p", {}, "Tamaño ideal: ", h("b", {}, r.main.tier), ` en ${r.quant}, ${where}. Motor: `, h("b", {}, r.engine === "vulkan" ? "Vulkan (gráfica)" : "CPU"), "."),
    h("p", { class: "muted" }, `Ajustes sugeridos: contexto ${st.llama_ctx ? st.llama_ctx : "automático (metadatos del modelo)"} · hilos ${st.llama_threads} · capas GPU ${st.llama_gpu_layers}` + (st.llama_extra_args ? ` · ${st.llama_extra_args}` : "")),
    r.images ? h("p", { class: "muted" }, ico("image"), " " + r.images) : null,
    h("div", { class: "row" },
      h("button", { class: "ghost small", onclick: async () => {
        await api("/api/hardware/apply", { method: "POST" }); S.settings = null;
        $("#p-ctx").value = st.llama_ctx; $("#p-threads").value = st.llama_threads; $("#p-ngl").value = st.llama_gpu_layers;
        toast("Ajustes aplicados (se usan al cargar el próximo modelo)");
      } }, "Aplicar ajustes sugeridos"),
      r.main.searches.map((q) => searchBtn(q, [ico("search"), " " + q])),
      h("button", { class: "ghost small", onclick: () => renderHardware(true) }, "Volver a analizar"))));
}
// «Descargar y usar»: descarga el archivo adecuado (con su visión si la tiene), lo carga y lleva al chat
async function quickModel(pk, btn) {
  const label = btn.textContent; btn.disabled = true;
  const load = async (path) => {
    btn.textContent = "Cargando…";
    await api("/api/llama/load", { method: "POST", body: { path, exclusive: true } });
    S.ms = null; await loadProviders(); refreshStatus(); refreshModels();
    const sel = $("#model-select"); if ([...sel.options].some((o) => o.value === "local::local")) { sel.value = "local::local"; sel.dispatchEvent(new Event("change")); }
    toast(`${pk.name} se está cargando. Ya puedes escribir en el chat.`, 5000);
    btn.textContent = "En uso"; renderHardware(true);
  };
  try {
    if (pk.path) return await load(pk.path);
    btn.textContent = "Preparando…";
    const d = await api("/api/models/quick", { method: "POST", body: { repo: pk.repo, vision: pk.vision } });
    if (!d.id) return await load(d.dest);
    let misses = 0;
    const tick = setInterval(async () => {
      let x;
      try { x = (await api("/api/hub/downloads")).find((y) => y.id === d.id); }
      catch { x = undefined; }
      if (!x) {
        if (++misses >= 20) {  // la tarea desapareció (reinicio o cancelación): no dejar el botón bloqueado
          clearInterval(tick);
          btn.disabled = false; btn.textContent = label;
          toast("La descarga se interrumpió; vuelve a pulsar para continuarla.", 7000);
        }
        return;
      }
      misses = 0;
      if (x.status === "downloading" || x.status === "retrying") {
        btn.textContent = `Descargando ${x.total ? Math.round(100 * x.done / x.total) : 0} %`;
        if (x.status === "retrying") btn.textContent += " (reintentando)";
      }
      if (["done", "error", "cancelled"].includes(x.status)) {
        clearInterval(tick);
        if (x.status === "done") await load(d.dest);
        else { toast("No se pudo descargar: " + (x.error || x.status), 7000); btn.disabled = false; btn.textContent = label; }
      }
    }, 1000);
  } catch (e) { toast(e.message, 7000); btn.disabled = false; btn.textContent = label; }
}
// --- Ollama -----------------------------------------------------------------------------------
let ollamaTimer = null;
async function renderOllama() {
  const box = $("#ollama-box"); if (!box) return;
  let d;
  try { d = await api("/api/ollama"); } catch (e) { box.textContent = e.message; return; }
  box.innerHTML = "";
  const job = d.job;
  const post = (url, body) => api(url, { method: "POST", body: body || {} });
  box.append(h("p", { class: "muted" }, "Motor alternativo a llama.cpp: descarga modelos por su nombre (p.ej. qwen3:8b) y usa la gráfica automáticamente. Cómodo en el PC."));
  if (!d.installed) {
    box.append(h("p", {}, "Ollama no está instalado en este ordenador."));
    if (d.can_install) box.append(h("button", { class: "primary small", disabled: job.status === "running",
      onclick: async () => { await post("/api/ollama/install"); renderOllama(); } }, ico("download"), " Instalar Ollama"));
    else if (d.linux_command) box.append(h("p", {}, "En Linux se instala desde una terminal (pide la contraseña de administrador):", h("code", { class: "access-url" }, d.linux_command)));
  } else if (!d.running) {
    box.append(h("p", {}, "Ollama está instalado pero no está en marcha."),
      h("button", { class: "primary small", onclick: async () => {
        try { await post("/api/ollama/start"); toast("Iniciando Ollama…"); setTimeout(renderOllama, 2500); } catch (e) { toast(e.message); }
      } }, "▶ Iniciar Ollama"));
  } else {
    box.append(h("div", { class: "row" },
      h("span", { class: "grow" }, h("b", {}, ico("check"), " Ollama en marcha"), h("span", { class: "muted" }, ` · versión ${d.version || "?"} · ${d.url}`)),
      h("label", { class: "toggle", title: "Muestra los modelos de Ollama en el selector del chat" },
        h("input", { type: "checkbox", checked: d.provider_enabled, onchange: async (e) => {
          await post("/api/ollama/enable", { enabled: e.target.checked }); S.models = {}; await loadProviders();
          toast(e.target.checked ? "Ollama aparece ahora en el selector de modelos" : "Ollama oculto del selector");
        } }), "Usar en el chat")));
    const ul = h("ul", { class: "list" });
    if (!d.models.length) ul.append(h("li", { class: "muted" }, "Aún no hay modelos. Descarga uno abajo."));
    for (const m of d.models) ul.append(h("li", {},
      h("div", { class: "name" }, m.name, h("div", { class: "sub" }, [m.params, m.quant, fmtSize(m.size)].filter(Boolean).join(" · "))),
      fitBadge(m.size),
      h("button", { class: "ghost small", title: "Borrar", onclick: async () => {
        if (!(await uiConfirm(`¿Borrar ${m.name} de Ollama?`, { aceptar: "Borrar", peligro: true }))) return;
        await api("/api/ollama/models?" + qs({ name: m.name }), { method: "DELETE" }).catch((e) => toast(e.message)); renderOllama();
      } }, ico("trash"))));
    box.append(ul);
    const inp = h("input", { class: "grow", placeholder: "Nombre del modelo, p.ej. qwen3:8b" });
    const pull = async (name) => { if (!name) return; await post("/api/ollama/pull", { name }); toast("Descargando " + name + "…"); renderOllama(); };
    box.append(h("form", { class: "row", onsubmit: (e) => { e.preventDefault(); pull(inp.value.trim()); } },
      inp, h("button", { class: "primary small", disabled: job.status === "running" }, "Descargar")));
    box.append(h("div", { class: "suggestions" }, `Recomendados para este ordenador (${d.tier}): `,
      d.suggestions.models.map((n) => h("button", { class: "link", onclick: () => pull(n) }, n)),
      " · con visión: ", h("button", { class: "link", onclick: () => pull(d.suggestions.vision) }, d.suggestions.vision),
      " · ", h("a", { href: "https://ollama.com/library", target: "_blank", rel: "noopener" }, "ver todos")));
  }
  if (job.status !== "idle") {
    const pct = job.total ? Math.round(100 * job.completed / job.total) : null;
    box.append(h("p", {}, job.status === "running" ? `${job.what}…` + (pct != null ? ` ${pct}%` : "")
      : job.status === "done" ? `${job.what}: hecho`
      : job.status === "cancelled" ? `${job.what}: cancelado` : `No se pudo: ${job.what}: ${job.error}`));
    if (pct != null && job.status === "running") box.append(h("div", { class: "progress" }, h("div", { style: `width:${pct}%` })));
    if (job.status === "running") box.append(h("div", { class: "row" }, h("button", { class: "ghost small", onclick: async () => {
      await post("/api/ollama/cancel").catch((e) => toast(e.message)); renderOllama();
    } }, "Cancelar")));
    if (job.log.length) box.append(h("details", { open: job.status === "error" }, h("summary", {}, "Registro"), h("pre", { class: "logs" }, job.log.join("\n"))));
  }
  clearTimeout(ollamaTimer);
  // Sondeo adaptativo: 5 s mientras hay un trabajo en curso; sin trabajo no se consulta solo.
  if (job.status === "running" && S.view === "models") ollamaTimer = setTimeout(renderOllama, 5000);
}
async function renderImageEngine() {
  const box = $("#image-engine"); box.innerHTML = "";
  const st = await api("/api/images/status");
  box.append(h("p", {}, "Proveedor actual: ", h("b", {}, st.provider || "desactivado"),
    st.provider && st.provider !== "local" ? ` (${st.model || "sin modelo"})` : ""));
  box.append(h("p", { class: "muted" }, "Para generar en local: instala el motor, descarga un modelo de imagen GGUF (p.ej. «sd-turbo») y pulsa «Para imágenes» en él. Por API se configura en Ajustes."));
  if (st.sd_binary) box.append(h("p", {}, ico("check"), " stable-diffusion.cpp instalado", h("span", { class: "sub muted" }, " " + st.sd_binary)));
  else box.append(engineBox("sd"));
  box.append(h("p", { class: "muted" }, "Imágenes guardadas en ", h("code", {}, st.dir)));
}
function engineBox(kind = "llama") {
  const box = h("div", { class: "engine" },
    kind === "sd"
      ? h("p", {}, h("b", {}, "Motor de imágenes (stable-diffusion.cpp)."), " En Linux: ./install.sh --with-sd. En Windows puedes descargarlo ya compilado:")
      : h("p", {}, h("b", {}, "Falta el motor llama.cpp."), " En Linux se instala con ./install.sh (compilado para tu CPU). En Windows puedes descargarlo ya compilado:"));
  const list = h("div", {}, h("span", { class: "muted" }, "Consultando versiones…"));
  box.append(list);
  api("/api/engine/assets?kind=" + kind).then((r) => {
    list.innerHTML = "";
    if (r.note) list.append(h("p", { class: "muted" }, r.note));
    for (const a of r.assets) list.append(h("div", { class: "row" },
      h("span", { class: "grow" }, h("b", {}, a.variant.toUpperCase()), " — ", a.description, h("span", { class: "sub muted" }, ` (${fmtSize(a.size)}, ${r.release})`)),
      h("button", { class: "primary small", onclick: () => installEngine(a, kind) }, "Instalar")));
  }).catch((e) => { list.innerHTML = ""; list.append(h("p", { class: "error" }, e.message)); });
  return box;
}
async function installEngine(a, kind = "llama") {
  await api("/api/engine/install", { method: "POST", body: { url: a.url, name: a.name, kind } });
  toast("Descargando motor…");
  const t = setInterval(async () => {
    const st = await api("/api/engine/status?kind=" + kind);
    const pill = $("#status-pill");
    if (st.status === "downloading") pill.textContent = `motor ${st.total ? Math.round(100 * st.done / st.total) : 0}%`;
    if (st.status === "extracting") pill.textContent = "motor: descomprimiendo";
    if (st.status === "done" || st.status === "error") {
      clearInterval(t);
      toast(st.status === "done" ? "Motor instalado" : "Error: " + st.error, 6000);
      refreshModels();
    }
  }, 1000);
}
async function refreshModels() {
  await refreshStatus();
  if (!S.settings) S.settings = await api("/api/settings");
  if (!$("#p-ctx").value) {
    $("#p-ctx").value = S.settings.llama_ctx; $("#p-threads").value = S.settings.llama_threads || "";
    $("#p-ngl").value = S.settings.llama_gpu_layers;
  }
  const ul = $("#local-models"); ul.replaceChildren(skeleton(3));   // esqueleto mientras carga la lista
  const models = await api("/api/models/local"); ul.innerHTML = "";
  if (!models.length) ul.append(h("li", { class: "muted" }, "Aún no hay modelos. Busca y descarga uno abajo."));
  const loaded = S.status.llama.model_path;
  // Voz, embeddings y proyectores no son de chat: no se ofrecen con «Cargar». Las imágenes, aparte.
  // Los DSpark son borradores para acelerar otro modelo: «Otros archivos», con el modelo al que sirven.
  const dsparkBase = (name) => String(name || "").replace(/\.gguf$/i, "").replace(/^dspark[-_]/i, "")
    .replace(/[-_.](?:i?q\d|f\d{1,2}|bf16).*$/i, "");
  const kindOf = (m) => m.mmproj ? "proyector" : m.dspark ? "borrador"
    : isImageModel(m.name) ? "imagen" : isNonChatModel(m.name) ? "otro" : "chat";
  const otherBadge = (kind, name) => kind === "proyector" ? "proyector visión"
    : kind === "borrador" ? `borrador para acelerar ${dsparkBase(name) || "su modelo"}`
    : kind === "imagen" ? "modelo de imagen"
    : isEmbeddingModel(name) ? "embeddings"
    : /(^|[-_./:])(asr|whisper|tts|vad|voice|parakeet|sensevoice)([-_./:]|$)/i.test(String(name)) ? "voz"
    : "no es de chat";
  const drawModel = (m) => {
    const kind = kindOf(m);
    const chat = kind === "chat" && !m.partial && !m.incomplete, image = kind === "imagen";
    return h("li", {},
      h("div", { class: "name" }, m.name, h("div", { class: "sub" }, [m.repo, m.quant, fmtSize(m.size)].filter(Boolean).join(" · ")),
        m.incomplete ? h("div", { class: "sub" }, m.incomplete) : null),
      m.partial ? h("span", { class: "badge warn", title: "La descarga se interrumpió; puedes continuarla" }, "a medias")
        : m.incomplete ? h("span", { class: "badge bad", title: m.incomplete }, "incompleto")
        : chat ? fitBadge(m.size, m) : h("span", { class: "badge" }, otherBadge(kind, m.name)),
      m.vision ? h("span", { class: "badge ok", title: "Tiene proyector de visión: podrá ver imágenes" }, ico("eye"), " visión") : null,
      m.partial ? h("button", { class: "primary small", onclick: async (ev) => {
        ev.target.disabled = true;
        try {
          await api("/api/hub/download", { method: "POST", body: { repo: m.repo, files: [m.name] } });
          toast("Continuando la descarga de " + m.name); refreshModels(); refreshDownloads();
        } catch (e) { toast(e.message, 7000); ev.target.disabled = false; }
      } }, "Continuar") : chat ? (loaded === m.path
        ? h("span", { class: "badge ok" }, "cargado")
        : h("button", { class: "primary small", onclick: () => loadModel(m.path) }, "Cargar")) : null,
      chat && m.speed?.tps ? h("span", { class: "badge", title: "Medido el " + (m.speed.date || "") + (m.speed.engine ? " · " + m.speed.engine : "") },
        speedText(m.speed)) : null,
      chat ? h("button", { class: "ghost small", title: "Temperatura, contexto, gráfica e instrucciones solo para este modelo",
        onclick: () => openModelSettings(m) }, "Ajustes de este modelo") : null,
      chat ? h("button", { class: "ghost small", title: "Mide cuántas palabras por segundo escribe este modelo",
        onclick: (ev) => measureModelSpeed(m, ev.currentTarget) }, "Medir velocidad") : null,
      chat && loaded === m.path ? h("button", { class: "ghost small",
        title: "Compara procesador y gráfica (Vulkan) con una generación corta y deja el más rápido",
        onclick: (ev) => probarConGrafica(ev.currentTarget) }, "Probar con la gráfica") : null,
      chat ? h("button", { class: "ghost small", title: "Usa un modelo pequeño de la misma familia para escribir más rápido",
        onclick: () => openDraftDialog(m) }, m.settings?.draft ? "Borrador: sí" : "Acelerar con modelo borrador") : null,
      m.mtp && chat ? h("button", { class: "ghost small",
        title: "El modelo trae una capa MTP dentro: mide con y sin ella y la activa si va un 10 % más rápido",
        onclick: (ev) => probarMtp(m, ev.currentTarget) }, "Acelerar con MTP") : null,
      m.mtp && chat && m.settings?.mtp === true ? h("span", { class: "badge ok" }, "MTP activo") : null,
      m.mtp && chat && m.settings?.mtp === false ? h("span", { class: "badge", title: "Medido: no llega a mejorar un 10 %" }, "MTP probado: no mejora") : null,
      image ? h("button", { class: "ghost small", title: "Usar este modelo para generar imágenes en local (stable-diffusion.cpp)",
        onclick: async () => {
          const st = await api("/api/settings");
          await api("/api/settings", { method: "PUT", body: { ...st, sd_model: m.path, image_provider: "local" } });
          S.settings = null; toast(m.name + " se usará para generar imágenes"); refreshModels();
        } }, S.settings?.sd_model === m.path ? [ico("image"), " ", ico("check")] : ico("image")) : null,
      h("button", { class: "ghost small", title: "Borrar del disco", onclick: async () => {
        if (!(await uiConfirm(`¿Borrar ${m.name} (${fmtSize(m.size)}) del disco?`, { aceptar: "Borrar", peligro: true }))) return;
        await api("/api/models/local?" + qs({ path: m.path }), { method: "DELETE" }); refreshModels();
      } }, ico("trash")));
  };
  const chatModels = models.filter((m) => kindOf(m) === "chat");
  const otherModels = models.filter((m) => kindOf(m) !== "chat");
  chatModels.forEach((m) => ul.append(drawModel(m)));
  if (otherModels.length) {
    ul.append(h("li", { class: "muted small list-head" }, "Otros archivos (no son modelos de chat)"));
    otherModels.forEach((m) => ul.append(drawModel(m)));
  }
  renderImageEngine();
  renderHardware();
  renderOllama();
  const logs = await api("/api/llama/logs");
  $("#llama-logs").textContent = logs.lines.join("\n");
  refreshDownloads();
  // Al abrir Modelos: catálogo de recomendados al día y una búsqueda sin texto con los filtros guardados.
  if (!HUB.started) { HUB.started = true; hubCatalogInfo(); hubSearch(""); }
}
async function loadModel(path) {
  const body = { path, ctx: +$("#p-ctx").value || null, threads: +$("#p-threads").value || null, gpu_layers: +$("#p-ngl").value || 0, exclusive: true };
  await api("/api/llama/load", { method: "POST", body });
  toast("Cargando modelo…");
  await refreshModels();
  const t = setInterval(async () => {
    await refreshStatus();
    const st = S.status.llama.state;
    if (st !== "loading") {
      clearInterval(t);
      if (st === "ready") { toast("Modelo listo"); store.set("model", "local::local"); loadProviders(); }
      if (S.view === "models") refreshModels();
    }
  }, 1500);
}
// --- Buscador de modelos (Hugging Face) ------------------------------------------------------
const HUB = { results: [], cursor: null, hasMore: false, budget: null, seen: 0, loading: false };
const HUB_STORE = "hub-filters";
const fmtNum = (n) => n >= 1e6 ? (n / 1e6).toFixed(1).replace(/\.0$/, "") + " M" : n >= 1e3 ? Math.round(n / 1e3) + " k" : String(n || 0);
function ago(iso) {
  if (!iso) return "";
  const d = (Date.now() - new Date(iso).getTime()) / 86400000;
  if (d < 1) return "hoy";
  if (d < 2) return "ayer";
  if (d < 31) return `hace ${Math.round(d)} días`;
  if (d < 365) return `hace ${Math.round(d / 30)} meses`;
  return `hace ${(d / 365).toFixed(1).replace(".0", "")} años`;
}
const fmtDate = (iso) => {
  if (!iso) return "";
  try { return new Date(iso).toLocaleDateString("es-ES", { day: "numeric", month: "long", year: "numeric" }); }
  catch { return iso; }
};
async function hubBudget() {
  if (HUB.budget == null) {
    try { HUB.budget = (await api("/api/hardware")).recommendation.summary.budget_gb; } catch { HUB.budget = 0; }
  }
  return HUB.budget;
}
async function hubCatalogInfo() {
  try {
    const d = await api("/api/models/catalog");
    if (d.updated) {
      $("#hub-updated").textContent = `Recomendaciones actualizadas el ${fmtDate(d.updated)}`;
      return d;
    }
  } catch { /* sin red se queda la copia incluida */ }
  return null;
}
function fitInfo(gb, fit) {
  if (fit?.label) {   // lo calcula el servidor con la misma regla que la lista local (MoE, tabla n-gram…)
    const cls = { fits: "ok", tight: "warn", slow_moe: "warn", too_big: "bad" }[fit.code] || "warn";
    return h("span", { class: "badge " + cls, title: `~${gb} GB de ${HUB.budget} GB disponibles` }, fit.label.toLowerCase());
  }
  if (!gb || !HUB.budget) return null;
  if (gb <= HUB.budget * 0.75) return h("span", { class: "badge ok", title: `~${gb} GB de ${HUB.budget} GB disponibles` }, "cabe bien");
  if (gb <= HUB.budget) return h("span", { class: "badge warn", title: `~${gb} GB de ${HUB.budget} GB disponibles` }, "justo");
  return h("span", { class: "badge bad", title: `~${gb} GB; este ordenador tiene ~${HUB.budget} GB disponibles` }, "no cabe");
}
const CAP_BADGE = { vision: "visión", code: "código", reasoning: "razonamiento", image: "imágenes",
  chat: "chat", tools: "herramientas", embeddings: "embeddings", voice: "voz" };

// Filtros: se leen de los controles, se guardan y se convierten en chips quitables.
function hubFilters() {
  const v = (id) => ($("#" + id)?.value || "");
  return {
    size: v("f-size"), type: v("f-type"), family: v("f-family"), author: v("f-author"),
    quant: v("f-quant"), license: v("f-license"), language: v("f-lang"), updated: v("f-updated"),
    fits: !!$("#f-fits")?.checked, gb_min: v("f-gb-min"), gb_max: v("f-gb-max"),
    capabilities: $$(".f-cap").filter((c) => c.checked).map((c) => c.dataset.cap),
  };
}
function hubApplyFilters(f) {
  if (!f) return;
  for (const key of ["size", "type", "family", "author", "quant", "license", "language", "updated"]) {
    const id = { language: "f-lang" }[key] || "f-" + key;
    if ($("#" + id)) $("#" + id).value = f[key] || "";
  }
  if ($("#f-fits")) $("#f-fits").checked = !!f.fits;
  if ($("#f-gb-min")) $("#f-gb-min").value = f.gb_min || "";
  if ($("#f-gb-max")) $("#f-gb-max").value = f.gb_max || "";
  const caps = new Set(f.capabilities || []);
  $$(".f-cap").forEach((c) => { c.checked = caps.has(c.dataset.cap); });
}
function hubSaveFilters() { store.set(HUB_STORE, hubFilters()); }
function hubClearFilters() {
  ["f-size", "f-type", "f-family", "f-author", "f-quant", "f-license", "f-lang", "f-updated"].forEach((id) => {
    if ($("#" + id)) $("#" + id).value = "";
  });
  if ($("#f-fits")) $("#f-fits").checked = false;
  if ($("#f-gb-min")) $("#f-gb-min").value = "";
  if ($("#f-gb-max")) $("#f-gb-max").value = "";
  $$(".f-cap").forEach((c) => { c.checked = false; });
  hubSaveFilters();
}
function renderHubChips() {
  const box = $("#hub-chips"); if (!box) return;
  box.innerHTML = "";
  const f = hubFilters();
  const labels = {
    size: { xs: "≤ 2B", s: "3–4B", m: "7–9B", l: "12–14B", xl: "20–35B", xxl: "> 35B" },
    type: { dense: "Denso", moe: "MoE" },
    author: { official: "Oficiales", unsloth: "unsloth", bartowski: "bartowski", "ggml-org": "ggml-org" },
    quant: { Q4_K_M: "Q4_K_M", Q5Q6: "Q5/Q6", Q8: "Q8", IQ: "IQ" },
    license: { open: "Licencia abierta", conditional: "Con condiciones" },
    language: { es: "Español", multilingual: "Multilingüe" },
    updated: { week: "Última semana", month: "Último mes", "3months": "Últimos 3 meses", year: "Último año" },
  };
  const chip = (text, clear) => box.append(h("span", { class: "chip" }, text,
    h("button", { type: "button", title: "Quitar filtro", "aria-label": "Quitar filtro", onclick: () => { clear(); hubSaveFilters(); hubSearch(); } }, "×")));
  if (f.fits) chip("Cabe en este equipo", () => { $("#f-fits").checked = false; });
  for (const key of ["size", "type", "family", "author", "quant", "license", "language", "updated"]) {
    if (!f[key]) continue;
    const text = labels[key]?.[f[key]] || f[key];
    chip(text, () => { const id = key === "language" ? "f-lang" : "f-" + key; $("#" + id).value = ""; });
  }
  for (const cap of f.capabilities) chip(CAP_BADGE[cap] || cap, () => {
    const box2 = $$(".f-cap").find((c) => c.dataset.cap === cap); if (box2) box2.checked = false;
  });
  if (f.gb_min || f.gb_max) chip(`GB: ${f.gb_min || "0"}–${f.gb_max || "∞"}`, () => {
    if ($("#f-gb-min")) $("#f-gb-min").value = ""; if ($("#f-gb-max")) $("#f-gb-max").value = "";
  });
}

$("#hub-search").addEventListener("submit", (e) => { e.preventDefault(); hubSearch(); });
$("#hub-sort").addEventListener("change", () => hubSearch());
$$("#hub-filters select, #hub-filters input, #f-caps input").forEach((el) =>
  el.addEventListener("change", () => { hubSaveFilters(); hubSearch(); }));
$("#hub-clear").addEventListener("click", () => { hubClearFilters(); hubSearch(); });
$$(".hub-explore [data-cap], .hub-explore [data-size], .hub-explore [data-type]").forEach((b) => b.addEventListener("click", () => {
  hubClearFilters();
  if ($("#hub-q")) $("#hub-q").value = "";
  if (b.dataset.cap) { const c = $$(".f-cap").find((x) => x.dataset.cap === b.dataset.cap); if (c) c.checked = true; }
  if (b.dataset.size && $("#f-size")) $("#f-size").value = b.dataset.size;
  if (b.dataset.type && $("#f-type")) $("#f-type").value = b.dataset.type;
  hubSaveFilters(); hubSearch();
}));
hubApplyFilters(store.get(HUB_STORE, null));

async function hubSearch(q, more = false) {
  if (HUB.loading) return;
  const query = q === undefined ? ($("#hub-q").value || "").trim() : String(q || "").trim();
  const ul = $("#hub-results");
  if (!more) {
    HUB.results = []; HUB.cursor = null; HUB.hasMore = false;
    ul.innerHTML = ""; ul.append(h("li", {}, skeleton(4)));
    $("#hub-count").textContent = "";
  }
  HUB.loading = true;
  await hubBudget();
  const f = hubFilters();
  const params = {
    q: query, sort: $("#hub-sort").value, author: f.author, family: f.family,
    size: f.size, type: f.type, cap: f.capabilities.join(","), quant: f.quant,
    license: f.license, language: f.language, updated: f.updated,
    fits: f.fits ? "1" : "", gb_min: f.gb_min, gb_max: f.gb_max,
    budget_gb: HUB.budget || "", limit: 40,
  };
  if (more && HUB.cursor) params.cursor = HUB.cursor;
  try {
    const r = await api("/api/hub/search/filtered?" + qs(params));
    HUB.results = more ? [...HUB.results, ...r.results] : r.results;
    HUB.cursor = r.cursor; HUB.hasMore = r.has_more; HUB.seen = r.seen || HUB.results.length;
    renderHub();
  } catch (e) {
    if (!more) { ul.innerHTML = ""; ul.append(h("li", { class: "error" }, e.message)); }
    else toast(e.message, 7000);
  } finally {
    HUB.loading = false;
  }
}

function renderHub() {
  const ul = $("#hub-results"); ul.innerHTML = "";
  renderHubChips();
  const list = HUB.results;
  $("#hub-count").textContent = list.length
    ? `${list.length} resultados` + (HUB.hasMore ? " (hay más)" : "")
      + (HUB.budget ? ` · memoria disponible en este ordenador: ~${HUB.budget} GB` : "")
    : "";
  if (!list.length) {
    const f = hubFilters();
    const anyFilter = f.fits || f.size || f.type || f.family || f.author || f.quant || f.license
      || f.language || f.updated || f.gb_min || f.gb_max || f.capabilities.length;
    ul.append(h("li", { class: "muted" }, anyFilter
      ? "Ningún resultado con estos filtros. Prueba a quitar alguno o pulsa «Limpiar filtros»."
      : "Sin resultados. Prueba con otro nombre (p.ej. «qwen», «gemma», «llama»)."));
    return;
  }
  for (const r of list) {
    const files = h("div", { class: "repo-files hidden" });
    const sizeLabel = r.params ? (r.moe && r.active ? `${r.params}B (${r.active}B activos)` : `${r.params}B`) : null;
    ul.append(h("li", { class: "hub-item" },
      h("div", { class: "name" },
        h("div", { class: "hub-title" }, h("b", {}, r.name), h("span", { class: "muted" }, " · " + r.author)),
        h("div", { class: "hub-badges" },
          sizeLabel ? h("span", { class: "badge" }, sizeLabel) : null,
          r.moe ? h("span", { class: "badge", title: "Mezcla de expertos: rápido para su tamaño" }, ico("bolt"), " MoE") : null,
          r.caps.map((c) => h("span", { class: "badge" }, CAP_BADGE[c] || c)),
          r.license ? h("span", { class: "badge", title: "Licencia" }, r.license) : null,
          r.est_gb ? h("span", { class: "badge", title: "Tamaño aproximado en Q4_K_M" }, `~${r.est_gb} GB`) : null,
          fitInfo(r.file_gb || r.est_gb, r.fit),
          r.downloaded ? h("span", { class: "badge ok" }, ico("check"), " descargado") : null),
        h("div", { class: "sub" }, `${fmtNum(r.downloads)} descargas · ${fmtNum(r.likes)} favoritos`
          + (r.released ? ` · publicado ${ago(r.released)}` : r.updated ? ` · actualizado ${ago(r.updated)}` : ""))),
      h("div", { class: "hub-actions" },
        h("button", { class: "ghost small", onclick: (e) => toggleRepo(r, files, e.target) }, "Ver archivos"),
        h("a", { class: "ghost small btn-like", href: r.url, target: "_blank", rel: "noopener", title: "Abrir en Hugging Face", "aria-label": "Abrir en Hugging Face" }, ico("external"))),
      files));
  }
  if (HUB.hasMore) ul.append(h("li", { class: "hub-more" },
    h("button", { class: "ghost", onclick: () => hubSearch(undefined, true) }, "Cargar más")));
}

async function toggleRepo(r, box, btn) {
  const repo = r.id;
  if (!box.classList.contains("hidden")) { box.classList.add("hidden"); btn.textContent = "Ver archivos"; return; }
  box.classList.remove("hidden"); btn.textContent = "Ocultar"; box.innerHTML = "Cargando archivos…";
  try {
    const groups = await api("/api/hub/files?" + qs({ repo, budget_gb: HUB.budget || "" }));
    box.innerHTML = "";
    const projs = groups.filter((g) => g.mmproj);
    const proj = projs.find((g) => /f16/i.test(g.name)) || projs[0];
    const models = groups.filter((g) => !g.mmproj);
    // Recomendado: Q4_K_M si cabe; si no, la mejor calidad que quepa
    const budget = HUB.budget ? HUB.budget * 1024 ** 3 : null;
    const fits = (g) => !budget || (g.fit ? g.fit.code === "fits" : g.size <= budget);
    let best = models.find((g) => g.quant === "Q4_K_M" && fits(g));
    if (!best) best = [...models].filter(fits).sort((a, b) => b.level - a.level || b.size - a.size)[0];
    if (proj) box.append(h("p", { class: "muted" }, "Tiene visión: al descargar un modelo se añade también su proyector (" + proj.name + ")."));
    if (!models.length) { box.append(h("p", { class: "muted" }, "Este repositorio no tiene archivos GGUF de modelo.")); return; }
    const ul = h("ul", { class: "list files-table" });
    for (const g of models) {
      const gb = Math.round(g.size / 1024 ** 3 * 10) / 10;
      ul.append(h("li", { class: g === best ? "recommended" : "" },
        h("div", { class: "name" },
          h("b", {}, g.quant || g.name), g === best ? h("span", { class: "badge ok" }, ico("star"), " recomendado para este ordenador") : null,
          h("div", { class: "sub" }, [g.quality, fmtSize(g.size), g.files.length > 1 ? `${g.files.length} partes` : "", g.name].filter(Boolean).join(" · "))),
        fitInfo(g.size_effective_gb || gb, g.fit),
        g.incomplete ? h("span", { class: "badge bad", title: (g.incomplete_hint || "").trim() }, "incompleto: " + g.incomplete.replace(/^incompleto:\s*/, "")) : null,
        g.missing_parts?.length && !g.incomplete ? h("span", { class: "badge warn", title: "El repositorio no incluye todas las partes en esta carpeta" },
          "falta la parte " + g.missing_parts.join(", ")) : null,
        g.downloaded ? h("span", { class: "badge ok" }, ico("check"), " descargado")
          : h("button", { class: g === best ? "primary small" : "ghost small", onclick: async (e) => {
            const b = e.target; b.disabled = true;
            try {
              await api("/api/hub/download", { method: "POST", body: { repo, files: g.files } });
              if (proj && !proj.downloaded) await api("/api/hub/download", { method: "POST", body: { repo, files: proj.files } }).catch(() => {});
              toast("Descarga iniciada: " + (g.quant || g.name)); refreshDownloads();
            } catch (err) {
              toast(err.message, 7000);
              if (!/en curso/i.test(err.message || "")) b.disabled = false;
            }
          } }, g.partial ? "Continuar" : "Descargar")));
    }
    box.append(ul);
    box.append(h("p", { class: "muted small-text" }, "Guía: Q4_K_M = equilibrio · Q5/Q6 = más calidad y más memoria · Q8 = casi sin pérdida · Q3/Q2 = cuando no cabe otra cosa."));
  } catch (e) { box.textContent = e.message; }
}
let dlTimer = null;
const seenDone = new Set();
async function refreshDownloads() {
  const list = await api("/api/hub/downloads"), box = $("#downloads"); box.innerHTML = "";
  for (const d of list) {
    const pct = d.total ? (100 * d.done / d.total) : 0;
    const kindLabel = { voz: "voz · ", "modelo con visión": "visión · " }[d.kind] || "";
    const stateText = d.status === "downloading" ? `${fmtSize(d.done)} / ${fmtSize(d.total)} · ${fmtSize(d.speed)}/s`
      : d.status === "retrying" ? `${d.error || "fallo"} — reintentando en ${d.retry_in || 5} s`
      : { done: "completado", error: "Error: " + d.error, cancelled: "cancelado", pending: "preparando…" }[d.status];
    box.append(h("div", { class: "card" },
      h("div", { class: "row" }, h("b", { class: "grow" }, kindLabel + baseName(d.dest)),
        h("span", { class: "sub muted" }, stateText),
        h("button", { class: "ghost small", onclick: async () => { await api(`/api/hub/downloads/${d.id}`, { method: "DELETE" }); refreshDownloads(); } }, d.status === "downloading" || d.status === "retrying" ? "Cancelar" : "Quitar")),
      d.status === "error" ? h("div", { class: "row" }, h("button", { class: "ghost small", onclick: async (ev) => {
        ev.target.disabled = true;
        try { await api("/api/hub/download", { method: "POST", body: { repo: d.repo, files: d.files } }); toast("Reintentando…"); refreshDownloads(); }
        catch (e) { toast(e.message); ev.target.disabled = false; }
      } }, "Reintentar")) : null,
      h("div", { class: "progress" }, h("div", { style: `width:${pct.toFixed(1)}%` }))));
  }
  const active = list.some((d) => ["downloading", "pending", "retrying"].includes(d.status));
  clearTimeout(dlTimer);
  if (active && S.view === "models") dlTimer = setTimeout(refreshDownloads, 1500);
  const fresh = list.filter((d) => d.status === "done" && !seenDone.has(d.id));
  if (fresh.length) {
    fresh.forEach((d) => seenDone.add(d.id));
    toast("Descarga completada"); refreshModels();
  }
}

// --- Explorador de archivos ----------------------------------------------------------------
async function loadFiles(path) {
  try {
    const d = await api("/api/files/list?" + qs({ path: path || "", hidden: $("#files-hidden").checked }));
    S.filesPath = d.path; $("#files-path").value = d.path; $("#files-up").disabled = !d.parent;
    $("#files-up").onclick = () => loadFiles(d.parent);
    renderFileList(d.entries);
  } catch (e) { toast(e.message); }
}
function renderFileList(entries) {
  const ul = $("#files-list"); ul.innerHTML = "";
  if (!entries.length) ul.append(h("li", {}, h("div", { class: "empty-box" }, ico("folder", "empty-ico"),
    h("p", {}, "Esta carpeta está vacía."),
    h("label", { class: "primary small btn-like" }, "Subir archivos aquí", h("input", { type: "file", multiple: true, hidden: true,
      onchange: async (e) => { await uploadFiles(e.target.files, S.filesPath); e.target.value = ""; loadFiles(S.filesPath); } })))));
  for (const e of entries) {
    const actions = e.ai_write ? [
      h("button", { class: "icon-btn", title: "Renombrar", onclick: async (ev) => {
        ev.stopPropagation();
        const n = await uiPrompt("Renombrar", { valor: e.name || baseName(e.path), ayuda: "Sólo cambia el nombre, no la carpeta." });
        if (!n || !n.trim() || n.trim() === e.name) return;
        try { await api("/api/files/rename", { method: "POST", body: { path: e.path, name: n.trim() } }); loadFiles(S.filesPath); }
        catch (err) { toast(err.message, 6000); }
      } }, ico("pencil")),
      h("button", { class: "icon-btn", title: "Borrar (a la papelera)", "aria-label": "Borrar (a la papelera)", onclick: async (ev) => {
        ev.stopPropagation();
        if (!(await uiConfirm(`¿Borrar «${e.name || baseName(e.path)}»?\n\nSe mueve a la papelera «G3G3AI-papelera» de la misma carpeta, desde donde puedes recuperarlo.`, { aceptar: "Borrar", peligro: true }))) return;
        try {
          const r = await api("/api/files/delete", { method: "POST", body: { path: e.path } });
          toast(r.detail || "Movido a la papelera", 5000); loadFiles(S.filesPath);
        } catch (err) { toast(err.message, 6000); }
      } }, ico("trash"))] : [];
    ul.append(h("li", { onclick: () => (e.is_dir ? loadFiles(e.path) : previewFile(e.path)) },
      h("span", { class: "name" }, ico(e.is_dir ? "folder" : "file"), " " + (e.name || e.path)),
      e.is_dir && e.ai_write ? h("span", { class: "badge ok", title: "La IA puede modificar esta carpeta" }, "IA ", ico("pencil")) : null,
      e.is_dir ? null : h("span", { class: "sub" }, fmtSize(e.size)),
      e.mtime ? h("span", { class: "sub" }, new Date(e.mtime * 1000).toLocaleDateString()) : null, ...actions));
  }
}
$("#files-go").addEventListener("click", () => loadFiles($("#files-path").value));
$("#files-path").addEventListener("keydown", (e) => { if (e.key === "Enter") loadFiles(e.target.value); });
$("#files-hidden").addEventListener("change", () => loadFiles(S.filesPath));
$("#files-upload").addEventListener("change", async (e) => {
  const res = await uploadFiles(e.target.files, S.filesPath); e.target.value = "";
  if (res.length) toast(`${res.length} archivo(s) subido(s)`); loadFiles(S.filesPath);
});
$("#files-mkdir").addEventListener("click", async () => {
  const n = await uiPrompt("Nueva carpeta", { placeholder: "Nombre de la carpeta" }); if (!n?.trim()) return;
  await api("/api/files/mkdir", { method: "POST", body: { path: joinPath(S.filesPath, n.trim()) } }).catch((e) => toast(e.message));
  loadFiles(S.filesPath);
});
$("#files-search-form").addEventListener("submit", async (e) => {
  e.preventDefault(); const q = $("#files-search").value.trim(); if (!q) return loadFiles(S.filesPath);
  const res = await api("/api/files/search?" + qs({ q, path: S.filesPath }));
  const items = Array.isArray(res) ? res : res.results || [];   // con plazo: puede venir recortada
  if (!Array.isArray(res) && res.truncated) toast(`Búsqueda incompleta: se cortó por ${res.reason}. Afina la consulta.`, 6000);
  renderFileList(items.map((r) => ({ ...r, name: r.path })));
});
const IMG = /\.(png|jpe?g|gif|webp|svg|bmp)$/i, VID = /\.(mp4|webm|mov|mkv)$/i, AUD = /\.(mp3|ogg|wav|flac|m4a)$/i;
async function previewFile(path) {
  const name = baseName(path), body = $("#preview-body"), url = "/api/files/download?" + qs({ path });
  $("#preview-title").textContent = name; $("#preview-download").href = url;
  $("#preview-attach").onclick = () => { addAttachment(path); $("#preview").close(); setView("chat"); toast("Adjuntado al chat"); };
  body.innerHTML = "Cargando…"; $("#preview").showModal();
  const inline = url + "&inline=true";
  if (IMG.test(name)) { body.innerHTML = ""; body.append(h("img", { src: inline, alt: name })); return; }
  if (VID.test(name)) { body.innerHTML = ""; body.append(h("video", { src: inline, controls: true })); return; }
  if (AUD.test(name)) { body.innerHTML = ""; body.append(h("audio", { src: inline, controls: true })); return; }
  try {
    const f = await api("/api/files/read?" + qs({ path }));
    body.innerHTML = ""; body.append(h("pre", {}, f.content + (f.truncated ? "\n\n[… truncado …]" : "")));
  } catch (e) { body.innerHTML = ""; body.append(h("p", { class: "muted" }, e.message + " — puedes descargarlo.")); }
}
