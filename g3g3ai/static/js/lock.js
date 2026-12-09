// G3 · Bloqueo con PIN / Windows Hello y chip de gasto.
// Se carga justo después de core.js; comparte el ámbito global de la interfaz.
let LOCK = { state: null, tick: 0, lastActivity: Date.now(), timer: null };

const b64u = (buf) => btoa(String.fromCharCode(...new Uint8Array(buf)))
  .replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const unb64u = (text) => {
  const raw = String(text || "").replace(/-/g, "+").replace(/_/g, "/");
  const s = atob(raw + "=".repeat((4 - (raw.length % 4)) % 4));
  return Uint8Array.from(s, (c) => c.charCodeAt(0));
};

async function showLockScreen() {
  const el = $("#lock-screen"); if (!el) return;
  // Si la interfaz ya tenía datos (conversaciones, contraseña de la API), se recarga: el arranque se detiene en
  // checkLock() y nada queda en memoria detrás de la capa. La marca evita un bucle de recargas.
  const hasData = typeof S !== "undefined" && !!(S.convId || S.conv || S.status?.token);
  if (hasData && sessionStorage.getItem("g3-lock-reload") !== "1") {
    sessionStorage.setItem("g3-lock-reload", "1");
    $$("dialog[open]").forEach((d) => d.close());
    location.reload();
    return;
  }
  sessionStorage.removeItem("g3-lock-reload");
  try { LOCK.state = await api("/api/lock/state"); } catch { LOCK.state = LOCK.state || {}; }
  el.classList.remove("hidden");
  document.body.classList.add("locked");
  const hello = $("#lock-hello");
  if (hello) {
    const local = ["127.0.0.1", "localhost", "[::1]"].includes(location.hostname);
    hello.hidden = !(local && LOCK.state.webauthn && window.PublicKeyCredential);
  }
  setTimeout(() => $("#lock-pin")?.focus(), 50);
}

function hideLockScreen() {
  $("#lock-screen")?.classList.add("hidden");
  document.body.classList.remove("locked");
  const pin = $("#lock-pin"); if (pin) pin.value = "";
  const err = $("#lock-error"); if (err) err.textContent = "";
}

async function checkLock() {
  try {
    const st = await api("/api/status");
    LOCK.state = st.lock || LOCK.state;
    if (st.locked) { await showLockScreen(); return true; }
    hideLockScreen();
    updateBudgetChip(st);
    return false;
  } catch { return false; }
}

// Al desbloquear se recarga: así ninguna conversación queda a la vista ni en memoria del DOM.
$("#lock-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const pin = $("#lock-pin").value.trim();
  const err = $("#lock-error"); err.textContent = "";
  try {
    await api("/api/lock/unlock", { method: "POST", body: { pin } });
    location.reload();
  } catch (ex) { err.textContent = ex.message; }
});

$("#lock-hello")?.addEventListener("click", async () => {
  const err = $("#lock-error"); err.textContent = "";
  try {
    const opt = await api("/api/lock/webauthn/options?mode=login");
    const pk = opt.publicKey;
    pk.challenge = unb64u(pk.challenge);
    pk.allowCredentials = (pk.allowCredentials || []).map((c) => ({ ...c, id: unb64u(c.id) }));
    const cred = await navigator.credentials.get({ publicKey: pk });
    const body = {
      id: cred.id, rawId: b64u(cred.rawId),
      response: { clientDataJSON: b64u(cred.response.clientDataJSON), authenticatorData: b64u(cred.response.authenticatorData),
        signature: b64u(cred.response.signature), userHandle: cred.response.userHandle ? b64u(cred.response.userHandle) : null },
    };
    await api("/api/lock/webauthn/login", { method: "POST", body });
    location.reload();
  } catch (ex) { err.textContent = "No se pudo usar Windows Hello: " + (ex.message || ex.name); }
});

async function registerHello() {
  if (!window.PublicKeyCredential) { toast("Este navegador no admite Windows Hello"); return; }
  try {
    const opt = await api("/api/lock/webauthn/options?mode=register");
    const pk = opt.publicKey;
    pk.challenge = unb64u(pk.challenge);
    pk.user.id = unb64u(pk.user.id);
    const cred = await navigator.credentials.create({ publicKey: pk });
    const body = {
      id: cred.id, rawId: b64u(cred.rawId),
      response: { clientDataJSON: b64u(cred.response.clientDataJSON),
        attestationObject: b64u(cred.response.attestationObject),
        transports: cred.response.getTransports ? cred.response.getTransports() : [] },
    };
    await api("/api/lock/webauthn/register", { method: "POST", body });
    toast("Windows Hello vinculado. Ya puedes desbloquear sin escribir el PIN.");
    if (typeof renderLock === "function") renderLock();
  } catch (ex) { toast("No se pudo vincular Windows Hello: " + (ex.message || ex.name), 6000); }
}

// Inactividad: el servidor también bloquea, pero la interfaz manda porque mantiene la sesión viva con sus consultas.
function lockActivityTick() {
  const st = LOCK.state || {};
  const minutes = Number(st.after_minutes || 0);
  if (!st.enabled || st.locked || !minutes) return;
  if (document.hidden) return;   // una pestaña en segundo plano no bloquea la app mientras se usa otra (el servidor cuenta todas)
  if (Date.now() - LOCK.lastActivity > minutes * 60000) {
    api("/api/lock/lock", { method: "POST" }).catch(() => {});
    showLockScreen();
  }
}
["pointerdown", "keydown", "touchstart", "wheel"].forEach((ev) =>
  document.addEventListener(ev, () => { LOCK.lastActivity = Date.now(); }, { passive: true }));
setInterval(lockActivityTick, 15000);

// --- Chip de gasto ------------------------------------------------------------------
async function updateBudgetChip(st = null) {
  const chip = $("#budget-chip"); if (!chip) return;
  const limit = Number(st?.budget_monthly || S.status?.budget_monthly || S.settings?.budget_monthly || 0);
  if (!limit) { chip.classList.add("hidden"); return; }
  try {
    const u = await api("/api/usage");
    const spent = u.total?.cost || 0;
    const pct = Math.round(100 * spent / limit);
    chip.textContent = `${spent < 1 ? spent.toFixed(3) : spent.toFixed(2)} / ${limit.toFixed(2)} $`;
    chip.dataset.level = pct >= 100 ? "full" : pct >= 80 ? "high" : "ok";
    chip.title = `Gasto de este mes: ${spent.toFixed(2)} $ de ${limit.toFixed(2)} (${pct} %)`;
    chip.classList.remove("hidden");
  } catch { chip.classList.add("hidden"); }
}
$("#budget-chip")?.addEventListener("click", () => { setView("settings"); document.querySelector('[data-stab="data"]')?.click(); });
setInterval(() => { if (!document.hidden) updateBudgetChip(); }, 120000);

// Aviso de tope duro: mensaje claro con el botón para seguir este mes.
async function budgetStopDialog(message) {
  const seguir = await uiConfirm(message + "\n\n¿Seguir usando proveedores de pago este mes de todos modos?",
    { aceptar: "Seguir este mes de todos modos", cancelar: "No, gracias" });
  if (!seguir) return false;
  try {
    await api("/api/usage/override", { method: "POST" });
    toast("Tope desactivado hasta el mes que viene. Los proveedores de pago vuelven a funcionar.");
    return true;
  } catch (e) { toast(e.message, 6000); return false; }
}
