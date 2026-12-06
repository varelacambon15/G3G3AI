// G3 — Opciones de la extensión: URL, contraseña y emparejamiento por código (igual que la app de Android).
const $ = (s) => document.querySelector(s);
const DEFAULT_URL = "http://127.0.0.1:8800";

function say(text, ok) {
  const el = $("#state");
  el.textContent = text;
  el.className = ok ? "ok" : "err";
}
function base() {
  return ($("#url").value.trim() || DEFAULT_URL).replace(/\/+$/, "");
}

async function load() {
  const d = await chrome.storage.local.get(["url", "token"]);
  $("#url").value = d.url || DEFAULT_URL;
  $("#token").value = d.token || "";
  if (d.token) say("Contraseña guardada.", true);
}

async function save(extra = {}) {
  await chrome.storage.local.set({ url: base(), token: $("#token").value.trim(), ...extra });
}

$("#save").addEventListener("click", async () => {
  await save();
  say("Guardado. Ya puedes usar el panel lateral.", true);
});

$("#test").addEventListener("click", async () => {
  await save();
  try {
    const r = await fetch(base() + "/api/status", {
      headers: $("#token").value.trim() ? { Authorization: "Bearer " + $("#token").value.trim() } : {},
    });
    if (!r.ok) throw new Error(r.status === 401 ? "la contraseña no es válida" : `el servidor respondió ${r.status}`);
    const s = await r.json();
    say(`Conectado con «${s.name || "G3"}» (versión ${s.version || "?"}).`, true);
  } catch (e) {
    say("No se pudo conectar: " + e.message + ". ¿Está G3 en marcha en este equipo?", false);
  }
});

$("#pair").addEventListener("click", async () => {
  const code = $("#code").value.trim();
  if (!/^\d{6}$/.test(code)) { say("El código son 6 cifras.", false); return; }
  try {
    const r = await fetch(base() + "/api/pair", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code }),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || `el servidor respondió ${r.status}`);
    $("#token").value = d.token || "";
    await save({ conv: null });
    say(`Emparejado con «${d.name || "tu equipo"}». Contraseña guardada: ya puedes chatear.`, true);
  } catch (e) {
    say("No se pudo emparejar: " + e.message, false);
  }
});

load();
