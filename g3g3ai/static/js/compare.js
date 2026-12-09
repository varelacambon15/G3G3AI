// G3 · Comparar dos modelos con la misma pregunta, en paralelo.
// Cada panel tiene su propia petición SSE: se pinta en cuanto llega texto y se puede cancelar sin esperar al otro.
async function openCompareDialog() {
  if (!S.convId || !S.conv?.messages?.some((m) => m.role === "user")) {
    toast("Abre una conversación con al menos un mensaje para poder comparar", 5000);
    return;
  }
  const models = (typeof MS !== "undefined" ? MS.catalog : []).filter((m) => !m.disabled);
  if (models.length < 2) {
    toast("Necesitas al menos dos modelos disponibles (local o con clave API)", 6000);
    return;
  }
  const opts = models.map((m) => [m.value, `${m.label} · ${m.group}`]);
  const cur = $("#model-select")?.value;
  const first = store.get("compare_a", models.some((m) => m.value === cur) ? cur : methodsDefault(models, 0));
  const second = store.get("compare_b", methodsDefault(models, 1));
  const res = await uiDialog({
    title: "Comparar dos modelos",
    text: "Se pedirá la misma respuesta a los dos modelos, con el mismo historial. Después podrás quedarte con la mejor; la otra quedará guardada como versión.",
    fields: [
      { key: "a", label: "Primer modelo", type: "select", options: opts, value: first },
      { key: "b", label: "Segundo modelo", type: "select", options: opts, value: second },
    ],
    accept: "Comparar",
  });
  if (res === null) return;
  if (res.a === res.b) { toast("Elige dos modelos distintos", 4000); return; }
  store.set("compare_a", res.a); store.set("compare_b", res.b);
  await runCompare([res.a, res.b]);
}
function methodsDefault(models, i) {
  const v = models[Math.min(i, models.length - 1)];
  return v ? v.value : "";
}
function cmpModelLabel(value) {
  const m = (typeof MS !== "undefined" ? MS.catalog : []).find((x) => x.value === value);
  return m ? `${m.label} · ${m.group}` : value;
}
// Un SSE de /api/chat/compare/one: va actualizando su panel y termina con el resultado completo.
async function compareOne(value, onDelta, ctrl) {
  const r = await fetch("/api/chat/compare/one", {
    method: "POST", headers: { "Content-Type": "application/json" }, signal: ctrl.signal,
    body: JSON.stringify({ conversation_id: S.convId, model: value }),
  });
  if (!r.ok) { let d = r.statusText; try { d = (await r.json()).detail; } catch { /* */ } throw new Error(d); }
  const reader = r.body.getReader(), dec = new TextDecoder();
  let buf = "", result = null;
  for (;;) {
    const { value: chunk, done } = await reader.read();
    if (done) break;
    buf += dec.decode(chunk, { stream: true });
    let idx;
    while ((idx = buf.indexOf("\n\n")) >= 0) {
      const block = buf.slice(0, idx); buf = buf.slice(idx + 2);
      const line = block.split("\n").find((l) => l.startsWith("data:"));
      if (!line) continue;
      const ev = JSON.parse(line.slice(5));
      if (ev.type === "delta") onDelta(ev.text || "");
      else if (ev.type === "done") result = ev.result;
      else if (ev.type === "error") throw new Error(ev.message || "Error del proveedor");
    }
  }
  if (!result) throw new Error("El modelo no terminó la respuesta");
  return result;
}

async function runCompare(pairs) {
  document.querySelector(".compare-dialog")?.remove();
  const grid = h("div", { class: "cmp-grid" });
  const status = h("div", { class: "cmp-status muted" }, "Cada respuesta aparece en su panel en cuanto empieza.");
  const dlg = h("dialog", { class: "compare-dialog" },
    h("div", { class: "row" },
      h("h3", { class: "grow" }, "Comparar respuestas"),
      h("button", { class: "icon-btn", title: "Cerrar", "aria-label": "Cerrar", onclick: () => dlg.close() }, ico("x"))),
    status, grid);
  const ctrls = [];
  dlg.addEventListener("close", () => { ctrls.forEach((c) => c.abort()); dlg.remove(); });
  document.body.append(dlg);
  grid.replaceChildren(...pairs.map(() => h("div", { class: "cmp-pane" })));
  dlg.showModal();
  await Promise.all(pairs.map((value, i) => {
    const ctrl = new AbortController(); ctrls.push(ctrl);
    return drawComparePane(grid.children[i], value, ctrl, ctrls);
  }));
}

async function drawComparePane(slot, value, ctrl, ctrls = []) {
  const retry = () => {
    const again = new AbortController(); ctrls.push(again);
    drawComparePane(slot, value, again, ctrls);
  };
  const body = h("div", { class: "cmp-body md muted" }, "Generando…");
  const foot = h("div", { class: "cmp-foot" });
  const head = h("div", { class: "cmp-head" }, h("b", { class: "grow", title: value }, cmpModelLabel(value)),
    h("small", { class: "muted cmp-state" }, "Generando…"));
  slot.replaceChildren(head, body, foot);
  let text = "", frame = 0;
  const paint = () => {
    frame = 0;
    body.classList.toggle("muted", !text);
    body.innerHTML = text ? md(text) : "Generando…";
  };
  const onDelta = (t) => {
    text += t;
    head.querySelector(".cmp-state").textContent = "";
    if (!frame) frame = setTimeout(paint, 120);               // como mucho ~8 repintados/s
  };
  foot.append(h("button", { class: "ghost small", onclick: () => ctrl.abort() }, ico("x"), "Cancelar"));
  try {
    const r = await compareOne(value, onDelta, ctrl);
    if (frame) { clearTimeout(frame); paint(); }
    slot.replaceChildren(...cmpPane(r).childNodes);
  } catch (e) {
    if (e.name === "AbortError") {
      body.classList.add("muted");
      body.textContent = text ? "Cancelado. Se conserva lo que ya había llegado." : "Cancelado";
      foot.replaceChildren(h("button", { class: "ghost small", onclick: retry }, ico("retry"), "Reintentar"));
      head.querySelector(".cmp-state").textContent = "Cancelado";
      return;
    }
    body.classList.remove("muted");
    body.replaceChildren(h("div", { class: "error" }, providerErrorText(e.message)));
    head.querySelector(".cmp-state").textContent = "";
    foot.replaceChildren(h("button", { class: "ghost small", onclick: retry }, ico("retry"), "Reintentar"));
  }
}

function cmpPane(r) {
  const value = r.provider && r.model ? `${r.provider}::${r.model}` : r.model;
  const body = h("div", { class: "cmp-body md" });
  const foot = h("div", { class: "cmp-foot" });
  if (r.pending) {
    body.classList.add("muted");
    body.append("Generando…");
  } else if (r.error) {
    body.append(h("div", { class: "error" }, providerErrorText(r.error)));
  } else if (!String(r.text || "").trim()) {
    body.classList.add("muted");
    body.append("El modelo no devolvió texto.");
  } else {
    body.innerHTML = md(r.text);
    foot.append(h("button", { class: "primary small", onclick: () => useComparedAnswer(r) }, ico("check"), "Quedarme con esta"));
  }
  const u = r.usage || {};
  return h("div", { class: "cmp-pane" },
    h("div", { class: "cmp-head" },
      h("b", { class: "grow", title: value }, cmpModelLabel(value)),
      r.elapsed ? h("small", { class: "muted" }, `${r.elapsed} s`) : null),
    body,
    h("div", { class: "cmp-meta muted small" },
      u.in || u.out ? `↑${u.in || 0} ↓${u.out || 0} tokens` : "",
      u.cost ? ` · ~$${Number(u.cost).toFixed(Number(u.cost) < 0.01 ? 4 : 3)}` : ""),
    foot);
}

async function useComparedAnswer(r) {
  if (!S.convId) return;
  try {
    const conv = await api(`/api/conversations/${S.convId}/use-answer`, { method: "POST",
      body: { content: r.text, provider: r.provider, model: r.model, usage: r.usage, elapsed: r.elapsed } });
    document.querySelector(".compare-dialog")?.close();
    S.conv = conv;
    renderMessages(); refreshContext(); loadConversations();
    toast("Respuesta guardada en la conversación", 2500);
  } catch (e) { toast(e.message, 6000); }
}
