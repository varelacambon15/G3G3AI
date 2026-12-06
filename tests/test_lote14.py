"""Lote 14: agente, equipo, tareas y navegador — correcciones de la auditoría.

Cubre: M1 (rutas protegidas en MCP), M2 (cancelar delegaciones paralelas), M3 (tareas: excepción de
chat_attempt y efectos contados al llegar), M4 (palabras sensibles del navegador, con páginas locales),
B1 (borrar tarea con sus conversaciones), B2 («permitir siempre aquí» persistente), B4 (aprobaciones en el
historial), B5 (plazo en search_files), B8 (instancia única) y las comprobaciones de fuente de UX-1, UX-4,
UX-5, B3 y A2.
"""
from __future__ import annotations

import asyncio
import subprocess
import sys
import time
from pathlib import Path

import pytest

from test_app import auth, env, load_model, sse  # noqa: F401  (fixture y ayudantes compartidos)
from test_browser import bw  # noqa: F401  (navegador con Playwright en modo cabeza; se omite si no está)

JS_DIR = Path(__file__).resolve().parent.parent / "g3g3ai" / "static" / "js"
STATIC_DIR = Path(__file__).resolve().parent.parent / "g3g3ai" / "static"


# --- M1: las herramientas MCP barren SIEMPRE los argumentos de rutas protegidas ------------------
def test_m1_mcp_barra_rutas_protegidas(env):
    client, cfg, home, tmp = env
    from g3g3ai.config import CONFIG_DIR
    from g3g3ai.files import Files
    from g3g3ai.tools import PROTECTED_REASON, ToolContext
    cfg.data.update(ai_mcp="auto", full_control=False)   # permisos por defecto y SIN «Control total»

    ctx = ToolContext(Files(cfg), cfg)
    assert not ctx.full_control

    # Argumento con clave de ruta…
    _, strong, _ = ctx.precheck("mcp__archivos__leer", {"path": str(CONFIG_DIR / "config.json")})
    assert any(w.startswith(PROTECTED_REASON) for w in strong), strong
    # …y valor de texto suelto (un mensaje o una ruta pegada en cualquier argumento)
    _, strong, _ = ctx.precheck("mcp__db__consulta",
                                {"query": f"mira {CONFIG_DIR} y su config.json"})
    assert any(w.startswith(PROTECTED_REASON) for w in strong), strong
    # También en una lista de argumentos
    _, strong, _ = ctx.precheck("mcp__archivos__buscar", {"paths": [str(CONFIG_DIR)]})
    assert any(w.startswith(PROTECTED_REASON) for w in strong), strong
    # Un argumento inofensivo no levanta aviso (sin falsos positivos)
    err, strong, soft = ctx.precheck("mcp__db__consulta", {"query": "cuántos clientes hay"})
    assert err is None and not strong and not soft


def test_m1_mcp_protectido_obliga_a_preguntar(env):
    """El aviso fuerte de MCP anula el «Automático»: la herramienta pide aprobación (y si se deniega, no va)."""
    import asyncio
    client, cfg, home, tmp = env
    from g3g3ai import tools as T
    from g3g3ai.config import CONFIG_DIR
    from g3g3ai.files import Files
    cfg.data.update(ai_mcp="auto", full_control=False)
    ctx = T.ToolContext(Files(cfg), cfg)
    ctx.names = lambda: ["mcp__archivos__leer"]       # el conector está conectado
    evs, sink = [], []

    async def main():
        async def denier():
            while not T.PENDING:
                await asyncio.sleep(0.01)
            T.resolve_approval(next(iter(T.PENDING)), "no")

        t = asyncio.create_task(denier())
        async for ev in T.tool_events(ctx, "mcp__archivos__leer", {"path": str(CONFIG_DIR / "config.json")}, sink):
            evs.append(ev)
        t.cancel()

    asyncio.run(main())
    ap = next(e for e in evs if e["type"] == "approval")
    assert ap["dangerous"] and not ap["can_always"]
    assert any("toca rutas protegidas" in w for w in ap["warnings"])
    assert sink[0].startswith("El usuario ha denegado")


# --- M2: al cancelar el turno se cancelan las llamadas paralelas -------------------------------
def test_m2_run_batch_cancela_las_paralelas(monkeypatch):
    from g3g3ai import tools as T
    started, cancelled = [], []
    async def fake_events(ctx, name, args, sink):
        started.append(name)
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            cancelled.append(name)      # la tarea se canceló de verdad, no se descartó su resultado
            raise
        yield {"type": "tool_result", "name": name, "result": "nunca llega"}

    monkeypatch.setattr(T, "tool_events", fake_events)
    calls = [("read_file", {"path": "a"}), ("list_dir", {"path": "."})]

    async def main():
        gen = T.run_batch(object(), calls, [[], []])

        async def consume():
            async for _ in gen:
                pass

        task = asyncio.ensure_future(consume())
        for _ in range(300):
            if len(started) == 2:
                break
            await asyncio.sleep(0.01)
        assert len(started) == 2, started
        task.cancel()                     # así cancela el servidor el turno (■ o mensaje nuevo)
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.sleep(0.05)

    asyncio.run(main())
    assert set(cancelled) == {"read_file", "list_dir"}, cancelled


# --- M3a: una excepción de chat_attempt para la generación interna de la tarea -----------------
def test_m3_run_task_para_su_generacion_si_el_chat_falla(env, monkeypatch):
    client, cfg, home, tmp = env
    from g3g3ai import tasks as TK
    h = auth(cfg)
    load_model(client, h)                 # para que run_task no se corte antes por «sin modelo local»

    async def boom(*args, **kwargs):
        raise RuntimeError("ReadTimeout: el stream se cayó")

    monkeypatch.setattr(TK, "chat_attempt", boom)
    store = client.app.state.task_store
    t = store.create("Tarea rota", "haz algo", {"kind": "daily", "time": "03:00"},
                     None, None, None, "plan", None, None, False)
    task = store.get(t["id"])
    res = asyncio.run(client.app.state.scheduler.runner(task))
    assert res["status"] == "error" and res["summary"].startswith("Falló"), res
    # y no se queda «running» ni se propaga la excepción al planificador


def test_m3b_chat_attempt_cuenta_efectos_al_llegar():
    """Si el stream se corta tras una herramienta con efecto, el recuento ya la incluye (no se reintenta)."""
    from g3g3ai import tasks as TK

    def make_app(lines: list[str]):
        async def app(scope, receive, send):
            await send({"type": "http.response.start", "status": 200,
                        "headers": [(b"content-type", b"text/event-stream")]})
            for i, line in enumerate(lines):
                await send({"type": "http.response.body", "body": line.encode("utf-8"),
                            "more_body": i < len(lines) - 1})
        return app

    # El stream muere tras una herramienta con efecto y sin «done»…
    cortado = make_app([
        'data: {"type": "start", "conversation_id": "c-1"}\n\n',
        'data: {"type": "content", "text": "voy a ello"}\n\n',
        'data: {"type": "tool_call", "id": "x1", "name": "run_command"}\n\n',
        'data: {"type": "tool_result", "id": "x1", "name": "run_command", "result": "salida: 0"}\n\n',
        'data: {"type": "content", "text": " y se corta"}\n\n',
    ])
    res = asyncio.run(TK.chat_attempt(cortado, "tok", {"message": "hola"}))
    assert res["code"] == 200 and res["text"] == "voy a ello y se corta"
    assert (res["effect_total"], res["effect_ok"], res["effect_denied"]) == (1, 1, 0), res

    # …sólo una herramienta de lectura: no cuenta como efecto…
    res2 = asyncio.run(TK.chat_attempt(make_app([
        'data: {"type": "tool_call", "id": "x2", "name": "list_dir"}\n\n']), "tok", {"message": "hola"}))
    assert res2["effect_total"] == 0 and res2["effect_ok"] == 0, res2

    # …y una denegada se cuenta como denegada
    res3 = asyncio.run(TK.chat_attempt(make_app([
        'data: {"type": "tool_call", "id": "x3", "name": "write_file"}\n\n',
        'data: {"type": "tool_result", "id": "x3", "name": "write_file", "result": "Denegado: sin permiso"}\n\n',
    ]), "tok", {"message": "hola"}))
    assert (res3["effect_total"], res3["effect_ok"], res3["effect_denied"]) == (1, 0, 1), res3

    # El «done» del servidor sigue mandando (es el recuento oficial)
    res4 = asyncio.run(TK.chat_attempt(make_app([
        'data: {"type": "done", "effect_ok": 4, "effect_total": 9, "effect_denied": 0, "tools_ok": 7}\n\n']),
        "tok", {"message": "hola"}))
    assert (res4["effect_total"], res4["effect_ok"], res4["tools_ok"]) == (9, 4, 7), res4


# --- B5: search_files con plazo, como grep_files -----------------------------------------------
def test_b5_search_files_con_plazo(env, monkeypatch):
    client, cfg, home, tmp = env
    from g3g3ai import files as F
    from g3g3ai.files import Files
    (home / "otro.txt").write_text("x")
    f = Files(cfg)
    r = f.search("otro")
    assert [Path(x["path"]).name for x in r["results"]] == ["otro.txt"] and not r["truncated"]

    monkeypatch.setattr(F, "SEARCH_DEADLINE", 0)   # plazo ya agotado: se corta y se explica
    r = f.search("otro")
    assert r["truncated"] and "límite de tiempo" in r["reason"]

    # Y el aviso llega al modelo en la propia herramienta
    from g3g3ai.tools import ToolContext
    ctx = ToolContext(f, cfg)
    out = asyncio.run(ctx.run("search_files", {"query": "otro"}))
    assert "INCOMPLETA" in out and "límite de tiempo" in out


# --- B8: instancia única por carpeta de datos --------------------------------------------------
def test_b8_bloqueo_de_instancia_unica(tmp_path, monkeypatch):
    from g3g3ai import tasks as TK
    lock = tmp_path / "scheduler.lock"
    monkeypatch.setattr(TK, "instance_lock_path", lambda: lock)
    monkeypatch.setattr(TK, "_LOCK_HELD", None)
    try:
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        try:
            lock.write_text(str(other.pid), encoding="utf-8")
            assert TK.acquire_instance_lock() is False, "otra instancia viva no debe poder arrancar"
        finally:
            other.kill()
            other.wait(timeout=30)
        # Caducado (el proceso ya no existe): se toma
        assert TK.acquire_instance_lock() is True
        # A un proceso vivo le sigue pareciendo ocupado…
        assert lock.read_text(encoding="utf-8") == str(__import__("os").getpid())
        TK.release_instance_lock()
        assert not lock.exists()
        # …y recién liberado vuelve a estar libre
        assert TK.acquire_instance_lock() is True
        TK.release_instance_lock()
    finally:
        TK.release_instance_lock()


# --- B1: borrar una tarea con sus conversaciones ------------------------------------------------
def test_b1_borrar_tarea_con_sus_conversaciones(env):
    client, cfg, home, tmp = env
    h = auth(cfg)
    db, store = client.app.state.db, client.app.state.task_store
    sch = {"kind": "daily", "time": "03:00"}
    a = store.create("Tarea A", "una cosa", sch, None, None, None, "plan", None, None, False)
    b = store.create("Tarea B", "otra cosa", sch, None, None, None, "plan", None, None, False)

    convs_a = []
    for i in range(2):
        c = db.create_conversation(title=f"🕒 A {i}")
        convs_a.append(c["id"])
        db._q("INSERT INTO task_runs (task_id, started, finished, status, conv_id) VALUES (?,?,?,?,?)",
              (a["id"], time.time() - 60, time.time(), "ok", c["id"]))
    conv_b = db.create_conversation(title="🕒 B")["id"]
    db._q("INSERT INTO task_runs (task_id, started, finished, status, conv_id) VALUES (?,?,?,?,?)",
          (b["id"], time.time() - 60, time.time(), "ok", conv_b))
    db.add_conv_allow(conv_b, "run_command")        # «permitir siempre aquí» de esa conversación

    # La lista dice cuántas conversaciones tiene cada tarea
    tasks = {t["id"]: t for t in client.get("/api/tasks", headers=h).json()["tasks"]}
    assert tasks[a["id"]]["convs"] == 2 and tasks[b["id"]]["convs"] == 1

    # Sin la casilla: sólo se borra la tarea (las conversaciones se quedan)
    assert client.delete(f"/api/tasks/{a['id']}", headers=h).status_code == 200
    assert all(db.get_conversation(c) for c in convs_a)
    assert store.get(a["id"]) is None

    # Con «borrar también sus conversaciones»: desaparecen
    r = client.delete(f"/api/tasks/{b['id']}", headers=h, params={"with_convs": "1"})
    assert r.status_code == 200 and r.json()["ok"] is True
    assert db.get_conversation(conv_b) is None and store.get(b["id"]) is None
    # …y sus permisos «siempre aquí» también
    assert not db.conv_allow(conv_b)


# --- B2: «Permitir siempre aquí» persiste por conversación -------------------------------------
def test_b2_permitir_siempre_persiste(env):
    import threading
    client, cfg, home, tmp = env
    h = auth(cfg)
    load_model(client, h)
    cfg.data.update(ai_commands="ask", agent_workdir=str(home))
    answers = []

    def approver():
        from g3g3ai.tools import PENDING
        for _ in range(200):
            if PENDING:
                aid = next(iter(PENDING))
                answers.append(client.post("/api/chat/approve", headers=h,
                                          json={"id": aid, "answer": "always"}).status_code)
                return
            time.sleep(0.05)

    threading.Thread(target=approver).start()
    evs = sse(client.post("/api/chat", headers=h, json={"message": "ejecuta un comando", "use_tools": True}))
    assert answers == [200]
    cid = next(e["conversation_id"] for e in evs if e["type"] == "start")
    db = client.app.state.db
    assert db.conv_allow(cid) == {"run_command"}

    # Simula un reinicio: se vacía lo que había en memoria; lo recarga de la conversación
    client.app.state.session_allow.clear()
    evs2 = sse(client.post("/api/chat", headers=h,
                            json={"conversation_id": cid, "message": "ejecuta otra vez", "use_tools": True}))
    assert not any(e["type"] == "approval" for e in evs2), "no debería volver a preguntar tras «siempre aquí»"

    # Y persiste de verdad en la base de datos (otra instancia sobre el mismo fichero)
    from g3g3ai.db import DB
    db2 = DB(tmp / "data" / "g3g3ai.db")
    assert db2.conv_allow(cid) == {"run_command"}

    # Nunca ampara rutas protegidas: el comando que toca la configuración sigue preguntando
    from g3g3ai import tools as T
    from g3g3ai.files import Files
    protected = tmp / "privado"
    protected.mkdir(exist_ok=True)
    cfg.data["blocked_paths"] = [str(protected)]
    ctx = T.ToolContext(Files(cfg), cfg, session_allow={"run_command"})
    evs3, sink = [], []

    async def main():
        async def denier():
            while not T.PENDING:
                await asyncio.sleep(0.01)
            T.resolve_approval(next(iter(T.PENDING)), "no")

        t = asyncio.create_task(denier())
        async for ev in T.tool_events(ctx, "run_command", {"command": f"cat {protected}/claves.txt"}, sink):
            evs3.append(ev)
        t.cancel()

    asyncio.run(main())
    ap = next(e for e in evs3 if e["type"] == "approval")
    assert ap["dangerous"] and any("toca rutas protegidas" in w for w in ap["warnings"])
    assert sink[0].startswith("El usuario ha denegado")


# --- B4: las aprobaciones quedan en el historial con su resultado ------------------------------
def test_b4_aprobaciones_en_el_historial(env):
    import threading
    client, cfg, home, tmp = env
    h = auth(cfg)
    load_model(client, h)
    cfg.data.update(ai_commands="ask", agent_workdir=str(home))

    def approver():
        from g3g3ai.tools import PENDING
        for _ in range(200):
            if PENDING:
                client.post("/api/chat/approve", headers=h, json={"id": next(iter(PENDING)), "approved": True})
                return
            time.sleep(0.05)

    threading.Thread(target=approver).start()
    evs = sse(client.post("/api/chat", headers=h, json={"message": "ejecuta un comando", "use_tools": True}))
    cid = next(e["conversation_id"] for e in evs if e["type"] == "start")
    conv = client.get(f"/api/conversations/{cid}", headers=h).json()
    meta = conv["messages"][-1].get("meta") or {}
    tools = meta.get("tools") or []
    ap = next((t for t in tools if t.get("type") == "approval"), None)
    assert ap, f"la aprobación no se guardó: {[t.get('type') for t in tools]}"
    assert ap["state"] == "approved" and ap["name"] == "run_command" and ap["args"]["command"] == "echo hola-g3"
    assert ap.get("ts") and ap.get("timeout")
    assert not any(t.get("type") == "approval_result" for t in tools)   # se guarda con su estado final


# --- M4: la lista de palabras sensibles del navegador ------------------------------------------
def test_m4_palabras_sensibles_del_navegador(env):
    from g3g3ai import browser as B
    for txt in ["Finalizar compra", "Realizar pedido", "Aceptar términos", "Suscribirse ahora",
                "Donar", "Place order", "Buy now", "Pagar", "Enviar"]:
        assert B._matches_danger(txt), txt
    assert not B._matches_danger("Más información")


def test_m4_precheck_select_y_intro(env, monkeypatch):
    from g3g3ai import browser as B

    class Sess:
        refs = {}
        page_title = "Pago"
        page_url = "https://tienda.test/paso2"
        page_danger = ""
        page_forms = ""

    monkeypatch.setattr(B, "SESSION", Sess())
    # select: se mira también el texto de la OPCIÓN elegida, no sólo la etiqueta del campo
    _, strong, _ = B.precheck({"action": "select", "ref": "e1", "value": "Finalizar compra"})
    assert any(w.startswith("acción sensible") for w in strong), strong
    # Intro con formulario en la página: puede enviarlo aunque ningún botón diga nada peligroso
    Sess.page_forms = "Nombre Correo Continuar"
    _, strong, _ = B.precheck({"action": "press", "key": "Enter"})
    assert any(w.startswith("acción sensible") for w in strong), strong
    # En una página limpia y sin formularios, Intro no es sensible
    Sess.page_forms = ""
    _, strong, _ = B.precheck({"action": "press", "key": "Escape"})
    assert not strong


# --- UX-1 / B3 / UX-4 / UX-5 / A2: comprobaciones de la interfaz y de la documentación ----------
def test_fuente_interfaz_y_documentacion():
    chat = (JS_DIR / "chat.js").read_text(encoding="utf-8")
    panels = (JS_DIR / "panels.js").read_text(encoding="utf-8")
    models = (JS_DIR / "models-ui.js").read_text(encoding="utf-8")
    core = (JS_DIR / "core.js").read_text(encoding="utf-8")
    readme = (STATIC_DIR.parent.parent / "README.md").read_text(encoding="utf-8")

    # UX-1: cuenta atrás en la tarjeta de aprobación y texto claro al caducar
    # (lote 17: el reloj de arena es ahora icono SVG, no el carácter ⌛)
    assert "Quedan ${" in chat and "si no respondes se deniega sola" in chat
    assert 'ico("hourglass"), " Caducó: "' in chat and "caducó y se deniega sola" in chat
    # B3: aviso global cuando la aprobación es de otra conversación, con botón «Ir»
    assert "notifyApproval(ev, live.conv" in chat and '"Ir"' in chat
    # B4: el estado de la aprobación se lee del historial
    assert 'ev.type === "approval_result"' in chat
    # UX-4: chip con el modo de permisos actual y selector reutilizado
    assert "permModeLabel" in models and '"Control total"' in models and '"Automático"' in models
    assert "permMenu(chip)" in models
    # UX-5: botón «Reintentar» junto a una ejecución fallida; B1: borrar también sus conversaciones
    assert '"Reintentar"' in panels and "with_convs=1" in panels and "Borrar también sus" in panels
    # No se introducen diálogos nativos
    import re
    assert not re.search(r"(?<![\w.])(prompt|confirm|alert)\s*\(", panels + chat + models)
    assert "uiForm" in core and "uiConfirm" in core

    # A2: la documentación cuenta el comportamiento real (permisos «Automático» por defecto)
    assert "Por defecto, Automático: la IA actúa sin preguntar" in readme
    assert "Preguntar* (por defecto)" not in readme
    assert "por defecto 100" in readme
    assert "Cada llamada te pide permiso" not in readme
    # …y la ayuda de MCP en la interfaz
    assert "Por defecto, «Automático»" in panels


# --- M4 con páginas locales reales (Playwright; se omite si no está instalado) ------------------
CHECKOUT_PAGE = """<!doctype html><html lang="es"><head><meta charset="utf-8"><title>Paso 2 de pago</title></head>
<body><h1>Carrito</h1><p>Subtotal 20 €</p>
<button id="finalizar">Finalizar compra</button>
<script>document.getElementById('finalizar').onclick = function(){ document.title = 'Compra realizada'; };</script>
</body></html>"""

SEND_FORM_PAGE = """<!doctype html><html lang="es"><head><meta charset="utf-8"><title>Datos de envío</title></head>
<body><h1>Datos</h1>
<form id="f"><label>Nombre <input id="nombre" type="text" name="nombre"></label>
<input type="submit" id="continuar" value="Continuar"></form>
<p id="ok"></p>
<script>document.getElementById('f').addEventListener('submit', function(e){ e.preventDefault();
 document.getElementById('ok').textContent = 'Enviado: ' + document.getElementById('nombre').value; });</script>
</body></html>"""


@pytest.fixture(scope="module")
def site_local():
    """Página de compra y formulario sencillo servidos desde el propio test (páginas locales)."""
    import threading as th
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            body = (CHECKOUT_PAGE if "/compra" in self.path else SEND_FORM_PAGE).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    th.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def test_m4_pagina_de_compra_local_pide_permiso(bw, site_local):
    """Una página de checkout cuyo botón es «Finalizar compra» pide permiso con aviso fuerte."""
    cfg, browser, T, Files = bw.cfg, bw.browser, bw.tools, bw.Files

    async def call(ctx, args, answer=None):
        evs, sink = [], []

        async def responder():
            while not T.PENDING:
                await asyncio.sleep(0.01)
            T.resolve_approval(next(iter(T.PENDING)), answer)

        t = asyncio.create_task(responder()) if answer else None
        async for ev in T.tool_events(ctx, "browser", args, sink):
            evs.append(ev)
        if t:
            t.cancel()
        return evs, sink[0]

    async def main():
        cfg.data.update(ai_write="auto", full_control=False, agent_workdir=str(bw.tmp / "work"))
        ctx = T.ToolContext(Files(cfg), cfg)
        await call(ctx, {"action": "open", "url": site_local + "/compra"})
        evs, res = await call(ctx, {"action": "snapshot"})
        ref = next(l.split(" ")[0] for l in res.splitlines() if "Finalizar compra" in l)
        evs, res = await call(ctx, {"action": "click", "ref": ref}, answer="no")
        ap = next(e for e in evs if e["type"] == "approval")
        assert ap["dangerous"] and any("acción sensible" in w for w in ap["warnings"])
        assert res.startswith("El usuario ha denegado")

        # Un formulario sin ninguna palabra peligrosa: Intro puede enviarlo → pide permiso; el clic no
        await call(ctx, {"action": "open", "url": site_local + "/envio"})
        evs, res = await call(ctx, {"action": "snapshot"})
        evs, res = await call(ctx, {"action": "press", "key": "Enter"}, answer="no")
        ap = next(e for e in evs if e["type"] == "approval")
        assert ap["dangerous"] and any("Intro puede enviar" in w for w in ap["warnings"])
        # En cambio, pulsar un botón inofensivo de la misma página no pide nada
        evs, res = await call(ctx, {"action": "snapshot"})
        ref = next(l.split(" ")[0] for l in res.splitlines() if "Continuar" in l)
        evs, res = await call(ctx, {"action": "click", "ref": ref})
        assert not any(e["type"] == "approval" for e in evs), res

    asyncio.run(main())
