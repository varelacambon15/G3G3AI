"""Navegador del agente (Playwright) y extensión del navegador (CORS y manifest).

Las pruebas del navegador real usan el Chromium de Playwright en modo cabeza (se omiten si no está instalado)
contra una página HTML servida desde el propio test. Las de CORS y manifest no necesitan navegador.
"""
import asyncio
import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

FORM_PAGE = """<!doctype html><html lang="es"><head><meta charset="utf-8"><title>Formulario de prueba</title></head>
<body>
<h1>Formulario</h1>
<form id="f">
  <label>Correo <input id="correo" type="text" name="correo"></label>
  <label>Contraseña <input id="clave" type="password" name="clave"></label>
  <button type="submit" id="enviar">Enviar</button>
</form>
<p id="salida"></p>
<script>
document.getElementById('f').addEventListener('submit', function (e) {
  e.preventDefault();
  document.getElementById('salida').textContent = 'Enviado: ' + document.getElementById('correo').value;
});
</script>
</body></html>"""

SIMPLE_PAGE = """<!doctype html><html lang="es"><head><meta charset="utf-8"><title>Página simple</title></head>
<body>
<h1>Página simple</h1>
<p>Texto de ejemplo de una página tranquila.</p>
<button id="mas" onclick="document.getElementById('det').textContent='Aquí está la información adicional.'">
  Más información</button>
<p id="det"></p>
</body></html>"""


@pytest.fixture(scope="module")
def site():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            body = (SIMPLE_PAGE if "/simple" in self.path else FORM_PAGE).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture(scope="module")
def bw(tmp_path_factory):
    """Entorno aislado con el navegador del agente en modo cabeza (mismos módulos para tools y browser)."""
    tmp = tmp_path_factory.mktemp("browser")
    import os
    os.environ["G3G3AI_CONFIG_DIR"] = str(tmp / "cfg")
    os.environ["G3G3AI_DATA_DIR"] = str(tmp / "data")
    for m in [m for m in list(sys.modules) if m.startswith("g3g3ai")]:
        del sys.modules[m]
    import g3g3ai.browser as browser
    if not browser.available():
        pytest.skip("Playwright no está instalado")
    browser.HEADLESS = True
    browser.CHANNELS = (None,)   # el Chromium de Playwright: sin depender del Edge/Chrome del sistema
    import g3g3ai.tools as tools
    from g3g3ai.config import Config
    from g3g3ai.files import Files
    cfg = Config(tmp / "cfg" / "config.json")
    cfg.data.update({"image_dir": str(tmp / "img"), "agent_workdir": str(tmp / "work"),
                     "file_roots": [str(tmp)], "write_roots": [str(tmp / "work")]})
    cfg.save()
    ns = SimpleNamespace(cfg=cfg, tmp=tmp, browser=browser, tools=tools, Files=Files)
    yield ns
    asyncio.run(browser.close())


def parse_refs(snap: str) -> dict:
    """«{label: ref}» del snapshot: líneas como «e2 textbox «Correo» (input name=correo)»."""
    out = {}
    for m in re.finditer(r"^(e\d+) \S+ «([^»]+)»", snap, re.M):
        out.setdefault(m.group(2), m.group(1))
    return out


# --- Flujo básico: open → snapshot → type → click → extract -----------------------------------
def test_flujo_abrir_snapshot_escribir_pulsar_extraer(bw, site):
    cfg, browser = bw.cfg, bw.browser

    async def main():
        out, shot = await browser.run(cfg, {"action": "open", "url": site + "/form"})
        assert out.startswith("Abrió 127.0.0.1") and "Formulario de prueba" in out
        assert shot and Path(shot).is_file(), "la apertura deja captura para la tarjeta"
        out, _ = await browser.run(cfg, {"action": "snapshot"})
        assert out.startswith("Miró la página")
        refs = parse_refs(out)
        assert "Correo" in refs and "Enviar" in refs, f"refs faltantes en el snapshot: {out[:500]}"
        out, _ = await browser.run(cfg, {"action": "type", "ref": refs["Correo"], "text": "hola@ejemplo.com"})
        assert out.startswith("Escribió")
        out, _ = await browser.run(cfg, {"action": "click", "ref": refs["Enviar"]})
        assert out.startswith("Pulsó")
        out, _ = await browser.run(cfg, {"action": "extract"})
        assert out.startswith("Leyó el texto") and "Enviado: hola@ejemplo.com" in out

    asyncio.run(main())


# --- Permisos: «Enviar» siempre pide permiso fuerte, también con «Control total» -----------------
def test_enviar_pide_permiso_fuerte_aunque_control_total(bw, site):
    cfg = bw.cfg
    T, Files = bw.tools, bw.Files
    cfg.data.update(full_control=True, ai_write="auto", agent_workdir=str(bw.tmp / "work"))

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
        ctx = T.ToolContext(Files(cfg), cfg)
        evs, res = await call(ctx, {"action": "open", "url": site + "/form"})
        assert not any(e["type"] == "approval" for e in evs)   # navegar no pregunta
        evs, res = await call(ctx, {"action": "snapshot"})
        refs = parse_refs(res)
        # «Enviar» es una acción sensible: pide permiso con aviso fuerte aunque haya «Control total»
        evs, res = await call(ctx, {"action": "click", "ref": refs["Enviar"]}, answer="no")
        ap = next(e for e in evs if e["type"] == "approval")
        assert ap["dangerous"] and not ap["can_always"]
        assert any("acción sensible" in w for w in ap["warnings"])
        assert res.startswith("El usuario ha denegado")
        # En una página sin nada sensible, con «Control total» el clic no pregunta
        evs, res = await call(ctx, {"action": "open", "url": site + "/simple"})
        evs, res = await call(ctx, {"action": "snapshot"})
        refs = parse_refs(res)
        evs, res = await call(ctx, {"action": "click", "ref": refs["Más información"]})
        assert not any(e["type"] == "approval" for e in evs)
        assert res.startswith("Pulsó")

    asyncio.run(main())


# --- Nunca se escribe en campos de contraseña --------------------------------------------------
def test_campo_password_rechazado(bw, site):
    cfg = bw.cfg
    T, Files = bw.tools, bw.Files
    cfg.data.update(full_control=True, ai_write="auto")

    async def main():
        ctx = T.ToolContext(Files(cfg), cfg)
        sink = []
        async for ev in T.tool_events(ctx, "browser", {"action": "open", "url": site + "/form"}, sink):
            pass
        async for ev in T.tool_events(ctx, "browser", {"action": "snapshot"}, sink):
            pass
        refs = parse_refs(sink[-1])
        sink2 = []
        async for ev in T.tool_events(ctx, "browser",
                                      {"action": "type", "ref": refs["Contraseña"], "text": "secreto"}, sink2):
            pass
        assert "Inicia sesión tú" in sink2[0]
        # Y en la ejecución directa también (por si el ref viene de un snapshot viejo)
        out, _ = await bw.browser.run(cfg, {"action": "type", "ref": refs["Contraseña"], "text": "secreto"})
        assert "Inicia sesión tú" in out

    asyncio.run(main())


# --- Sin Playwright la herramienta no se ofrece -------------------------------------------------
def test_sin_playwright_no_aparece(bw, monkeypatch):
    monkeypatch.setattr(bw.browser, "HAVE_PW", False)
    cfg = bw.cfg
    ctx = bw.tools.ToolContext(bw.Files(cfg), cfg)
    assert "browser" not in ctx.names()

    async def go():
        sink = []
        async for ev in bw.tools.tool_events(ctx, "browser", {"action": "snapshot"}, sink):
            pass
        return sink[0]

    assert "no está disponible" in asyncio.run(go())


# --- CORS: sólo la extensión del navegador, y siempre con token ----------------------------------
@pytest.fixture()
def app_env(tmp_path, monkeypatch):
    monkeypatch.setenv("G3G3AI_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("G3G3AI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("G3G3AI_NO_UPDATE_CHECK", "1")
    for m in [m for m in list(sys.modules) if m.startswith("g3g3ai")]:
        del sys.modules[m]
    from fastapi.testclient import TestClient
    from g3g3ai.config import Config
    from g3g3ai.server import create_app
    cfg = Config(tmp_path / "cfg" / "config.json")
    cfg.data.update({"localhost_without_token": False})
    cfg.save()
    with TestClient(create_app(cfg)) as client:
        yield client, cfg


def test_cors_extension_con_token(app_env):
    client, cfg = app_env
    h = {"Origin": "chrome-extension://abc", "Authorization": f"Bearer {cfg['token']}"}
    r = client.get("/api/status", headers=h)
    assert r.status_code == 200
    assert r.headers.get("access-control-allow-origin") == "chrome-extension://abc"
    # Preflight de la extensión (la petición real llevará el token)
    r = client.options("/api/chat", headers={"Origin": "chrome-extension://abc",
                                             "Access-Control-Request-Method": "POST",
                                             "Access-Control-Request-Headers": "authorization,content-type"})
    assert r.status_code in (200, 204)
    assert r.headers.get("access-control-allow-origin") == "chrome-extension://abc"
    # Sin token, la API no da cabeceras CORS: la extensión no puede leer nada
    r = client.get("/api/status", headers={"Origin": "chrome-extension://abc"})
    assert r.status_code == 401
    assert "access-control-allow-origin" not in r.headers
    # El otro esquema de extensión también se admite (y el emparejamiento por código, que devuelve el token)
    r = client.get("/api/discover", headers={"Origin": "extension://xyz"})
    assert r.status_code == 200
    assert r.headers.get("access-control-allow-origin") == "extension://xyz"


def test_extension_sin_token_no_entra_ni_con_acceso_local(app_env):
    """Otra extensión instalada no se cuela por «acceso local sin contraseña» ni por la cookie."""
    client, cfg = app_env
    cfg.data["localhost_without_token"] = True
    client.cookies.set("g3g3ai_token", cfg["token"])
    r = client.get("/api/status", headers={"Origin": "chrome-extension://otra"})
    assert r.status_code == 401
    assert "access-control-allow-origin" not in r.headers


def test_cors_web_normal_no_puede_llamar(app_env):
    client, cfg = app_env
    r = client.post("/api/chat", headers={"Origin": "https://evil.example",
                                          "Authorization": f"Bearer {cfg['token']}"},
                    json={"message": "hola"})
    assert r.status_code == 403   # CSRF: una web ajena no puede usar la API ni con el token
    assert "access-control-allow-origin" not in r.headers
    r = client.get("/api/status", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in r.headers


# --- Manifest de la extensión -------------------------------------------------------------------
def test_manifest_extension():
    ext = Path(__file__).parent.parent / "browser-extension"
    m = json.loads((ext / "manifest.json").read_text("utf-8"))
    assert m["manifest_version"] == 3
    assert set(m["permissions"]) == {"sidePanel", "contextMenus", "activeTab", "scripting", "storage"}
    assert set(m["host_permissions"]) == {"http://127.0.0.1/*", "http://localhost/*"}
    assert m.get("side_panel", {}).get("default_path") == "sidepanel.html"
    for f in ("background.js", "sidepanel.html", "sidepanel.js", "options.html", "options.js"):
        assert (ext / f).is_file(), f"falta {f}"
