// G3 · Organización de conversaciones (etiquetas y archivadas), tarjeta del resumen diario y citas.
// Se carga después de chat.js: usa sus funciones (openConversation, renderConvList…) sólo al ejecutarse.
let ARCHIVED_VIEW = store.get("archived_view", false);
let TAG_FILTER = store.get("tag_filter", "");
const CITE_MAP = {};

function convTags(c) {
  return Array.isArray(c?.tags) ? c.tags : [];
}

function convVisible(c) {
  if (!!c.archived !== !!ARCHIVED_VIEW) return false;
  return !TAG_FILTER || convTags(c).some((t) => String(t).toLowerCase() === TAG_FILTER.toLowerCase());
}

function fillTagFilter() {
  const sel = $("#tag-filter");
  if (!sel) return;
  const tags = new Map();
  for (const c of convCache || []) for (const t of convTags(c)) {
    const k = String(t).trim();
    if (k) tags.set(k.toLowerCase(), (tags.get(k.toLowerCase()) || k));
  }
  const cur = TAG_FILTER || sel.value || "";
  sel.replaceChildren(h("option", { value: "" }, "Todas las etiquetas"),
    ...[...tags.values()].sort((a, b) => a.localeCompare(b, "es")).map((t) => h("option", { value: t }, t)));
  sel.value = tags.has(cur.toLowerCase()) ? tags.get(cur.toLowerCase()) : "";
  TAG_FILTER = sel.value ? sel.value.toLowerCase() : "";
  sel.classList.toggle("hidden", !tags.size);
}

function syncArchivedButton() {
  const b = $("#archived-btn");
  if (!b) return;
  b.classList.toggle("on", ARCHIVED_VIEW);
  b.setAttribute("aria-pressed", String(ARCHIVED_VIEW));
  b.title = ARCHIVED_VIEW ? "Volver a las conversaciones" : "Ver conversaciones archivadas";
}

function toggleArchivedView() {
  ARCHIVED_VIEW = !ARCHIVED_VIEW;
  store.set("archived_view", ARCHIVED_VIEW);
  syncArchivedButton();
  renderConvList();
}

async function archiveConv(c, archived) {
  Object.assign(c, { archived: archived ? Date.now() / 1000 : null });
  renderConvList();
  try { await api(`/api/conversations/${c.id}`, { method: "PATCH", body: { archived: !!archived } }); }
  catch (e) { toast(e.message, 5000); loadConversations(); }
}

$("#tag-filter")?.addEventListener("change", (e) => {
  TAG_FILTER = String(e.target.value || "").toLowerCase();
  store.set("tag_filter", TAG_FILTER);
  renderConvList();
});
$("#archived-btn")?.addEventListener("click", toggleArchivedView);
syncArchivedButton();

// --- Citas: chips [1], [2]… con título, origen y fragmento ---------------------------------
function citeChipHtml(n, src) {
  const id = "c" + Math.random().toString(36).slice(2, 9);
  CITE_MAP[id] = src;
  const label = `${src.title || "Fuente"}${src.url ? " — " + src.url : src.path ? " — " + src.path : ""}`;
  return `<a href="#" class="cite" data-cite-id="${id}" title="${esc(label)}">${n}</a>`;
}

function citeTipEl() {
  let tip = $("#cite-tip");
  if (!tip) {
    tip = h("div", { id: "cite-tip", class: "cite-tip hidden", role: "tooltip" });
    document.body.append(tip);
  }
  return tip;
}

function showCiteTip(a) {
  const src = CITE_MAP[a.dataset.citeId];
  if (!src) return;
  const tip = citeTipEl();
  tip.replaceChildren(
    h("b", {}, src.title || "Fuente"),
    h("div", { class: "cite-origin" }, src.url || (src.path ? src.path + (src.page ? ` · pág. ${src.page}` : "") +
      (src.lines ? ` · líneas ${src.lines}` : "") : src.mail_id != null ? `correo #${src.mail_id}` : "")),
    src.snippet ? h("div", { class: "cite-snippet" }, src.snippet) : null,
    h("div", { class: "muted small" }, src.url ? "Pulsa para abrir el enlace" : "Pulsa para abrir el archivo"));
  tip.classList.remove("hidden");
  const r = a.getBoundingClientRect();
  const w = Math.min(420, innerWidth - 16);
  tip.style.width = w + "px";
  tip.style.left = Math.max(8, Math.min(innerWidth - w - 8, r.left - 12)) + "px";
  const below = r.bottom + 8 + tip.offsetHeight < innerHeight;
  tip.style.top = (below ? r.bottom + 6 : Math.max(8, r.top - tip.offsetHeight - 6)) + "px";
}

function hideCiteTip() { $("#cite-tip")?.classList.add("hidden"); }

document.addEventListener("mouseover", (e) => {
  const a = e.target.closest?.(".cite");
  if (a) showCiteTip(a);
});
document.addEventListener("mouseout", (e) => {
  if (e.target.closest?.(".cite")) hideCiteTip();
});
document.addEventListener("click", (e) => {
  const a = e.target.closest?.("#messages .cite");
  if (!a) return;
  e.preventDefault();
  hideCiteTip();
  const src = CITE_MAP[a.dataset.citeId];
  if (!src) return;
  if (src.url) window.open(src.url, "_blank", "noopener");
  else if (src.path) openPath(src.path);
});

function sourcesBlock(sources) {
  if (!sources?.length) return null;
  const box = h("div", { class: "sources" }, h("b", {}, "Fuentes"));
  for (const s of sources) {
    const label = s.title || s.url || s.path || `Fuente ${s.n}`;
    const origin = s.url || (s.path ? s.path + (s.page ? ` · pág. ${s.page}` : "") + (s.lines ? ` · líneas ${s.lines}` : "") :
      s.mail_id != null ? `correo #${s.mail_id}` : "");
    const a = h("a", { href: "#", class: "source", title: origin || label },
      h("span", { class: "src-n" }, String(s.n)),
      h("span", { class: "src-t" }, label, origin ? h("small", {}, origin) : null));
    a.addEventListener("click", (e) => {
      e.preventDefault();
      if (s.url) window.open(s.url, "_blank", "noopener");
      else if (s.path) openPath(s.path);
    });
    box.append(a);
  }
  return box;
}

// --- Tarjeta del «Resumen de mi día» -------------------------------------------------------
const BRIEF_KEY = "daily_brief_ts";
async function renderDailyCard(box) {
  const hr = new Date().getHours();
  if (hr < 4 || hr > 14) return;                 // sólo por la mañana
  let b = S.dailyBrief;
  if (b === undefined) {
    try { b = await api("/api/daily-brief"); } catch { b = { available: false }; }
    S.dailyBrief = b;
    setTimeout(() => { S.dailyBrief = undefined; }, 5 * 60 * 1000);
  }
  if (!b?.available || b.seen) return;
  const dismissed = store.get("brief_dismissed", null);
  if (dismissed === b.run_id) return;
  const card = h("div", { class: "daily-brief" },
    h("div", { class: "db-head" }, h("span", { class: "db-ico" }, ico("spark")),
      h("div", { class: "grow" }, h("b", {}, "Resumen de mi día"),
        h("small", { class: "muted" }, new Date((b.started || 0) * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }))),
      h("button", { class: "icon-btn", title: "Ocultar este resumen", "aria-label": "Ocultar",
        onclick: (e) => { e.stopPropagation(); store.set("brief_dismissed", b.run_id); card.remove(); } }, ico("x"))),
    b.summary ? h("p", { class: "db-sum" }, b.summary) : null,
    h("button", { class: "ghost small", onclick: async () => {
      store.set("brief_dismissed", b.run_id);
      api("/api/daily-brief/seen", { method: "POST", body: { run_id: b.run_id } }).catch(() => {});
      setView("chat"); await openConversation(b.conversation_id);
    } }, "Leer el resumen completo"));
  box.append(card);
}
