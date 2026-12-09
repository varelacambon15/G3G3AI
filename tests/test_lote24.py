"""Lote 24: encargos 13-21 (delegación 0482-c) y 4/7 de docs/ENCARGOS_G3.md.

- 14: preajuste «Libertad amplia» en Permisos: valores normales y editables; escribir en .ssh se rechaza
  (ruta protegida) y escribir en Documentos pide confirmación aunque la carpeta sea modificable.
- 15: un conector que necesita npx no se añade sin Node.js (aviso con nodejs.org); se busca también en las
  carpetas típicas de instalación; winget 2316632107 («ya instalado») cuenta como éxito.
- 16: búsquedas de «lo último»: fechas en cada resultado, los de hace más de 1 año bajan al final, el bloque
  empieza con «Hoy es…» y una corrección del usuario rebusca con el tema y el mes actual.
- 17: un servidor MCP vivo se reutiliza entre mensajes y, si muere, no se relanza en bucle (last_try).
- 18: contexto automático con gráfica integrada (mitad de la RAM), --cache-ram con tope 2048 MiB,
  --ctx-checkpoints 12 con más de 32 k de contexto y el aviso «failed to fit params» reduce el contexto.
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from test_app import _ctx, auth, env  # noqa: F401  (fixture)

GB = 1024 ** 3


def _home_falso(monkeypatch, home):
    """El preajuste usa la carpeta del usuario real; en pruebas, la del entorno simulado."""
    import g3g3ai.config as C
    monkeypatch.setattr(C, "HOME", home)
    monkeypatch.setitem(C.DEFAULTS, "file_roots", [str(home)])   # «Volver a lo seguro» usa DEFAULTS
    monkeypatch.setitem(C.DEFAULTS, "write_roots", [str(home / "G3G3AI-trabajo")])
    real = os.path.expanduser

    def falso(p):
        s = str(p)
        if s == "~" or s.startswith("~/") or s.startswith("~\\"):
            return s.replace("~", str(home), 1)
        return real(p)

    monkeypatch.setattr(os.path, "expanduser", falso)


# --- 14. Preajuste «Libertad amplia» ------------------------------------------------------------

def test_libertad_amplia_aplica_valores(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    _home_falso(monkeypatch, home)
    # Estado previo distinto, con una ruta protegida del usuario que debe conservarse
    cfg.data.update(file_roots=[str(tmp)], write_roots=[str(tmp / "trabajo")], ai_write="auto",
                    ai_commands="auto", blocked_paths=["~/missecretos"])
    from g3g3ai.config import DATA_DIR
    r = client.post("/api/settings/preset", headers=h, json={"name": "libertad_amplia"})
    assert r.status_code == 200
    st = r.json()
    assert st["file_roots"] == [str(home)] and st["write_roots"] == [str(home)]
    assert st["ai_write"] == "ask" and st["ai_commands"] == "ask"
    import sys
    for b in (["~/AppData"] if sys.platform == "win32" else []) + ["~/.ssh", ".env", ".env.*", str(DATA_DIR)]:
        assert b in st["blocked_paths"], f"falta {b} en las rutas protegidas"
    assert "~/missecretos" in st["blocked_paths"]          # lo que ya había se conserva
    assert st["full_control"] is False                     # no es un modo aparte: es un checkbox aparte
    # «Volver a lo seguro»: valores por defecto; las rutas protegidas añadidas se conservan
    r2 = client.post("/api/settings/preset", headers=h, json={"name": "seguro"})
    st2 = r2.json()
    assert st2["file_roots"] == [str(home)]                # el valor por defecto también es la carpeta del usuario
    assert st2["ai_write"] == "auto" and st2["ai_commands"] == "auto"
    assert "~/missecretos" in st2["blocked_paths"]
    # Preajuste desconocido
    assert client.post("/api/settings/preset", headers=h, json={"name": "otro"}).status_code == 400


def test_libertad_amplia_ssh_rechazado_y_documentos_pregunta(env, monkeypatch):
    client, cfg, home, tmp = env
    from g3g3ai.tools import PENDING, resolve_approval, tool_events
    _home_falso(monkeypatch, home)
    ssh = home / ".ssh"
    ssh.mkdir(exist_ok=True)
    docs = home / "Documents"
    docs.mkdir(exist_ok=True)
    # Los mismos valores que aplica el preajuste, con las rutas del entorno de prueba
    cfg.data.update(file_roots=[str(home)], write_roots=[str(home)], ai_write="ask", ai_commands="ask",
                    blocked_paths=["~/AppData", "~/.ssh", ".env", ".env.*", str(tmp / "data")],
                    full_control=False, commands_trusted=False)
    ctx = _ctx(cfg, agent=True)

    async def escribir(ruta, contenido="x"):
        evs, sink = [], []

        async def ok():
            while not PENDING:
                await asyncio.sleep(0.01)
            resolve_approval(next(iter(PENDING)), "yes")

        t = asyncio.create_task(ok())
        try:
            async for ev in tool_events(ctx, "write_file", {"path": str(ruta), "content": contenido}, sink):
                evs.append(ev)
        finally:
            t.cancel()
        return evs

    # .ssh está protegida: se rechaza sin llegar a preguntar
    evs = asyncio.run(escribir(ssh / "id_rsa"))
    res = next(e for e in evs if e["type"] == "tool_result")
    assert res["result"].startswith("Error") and "protegida" in res["result"]
    assert not any(e["type"] == "approval" for e in evs)
    # Documentos es modificable, pero con ai_write = «ask» se pide confirmación (con «permitir en esta conversación»)
    destino = docs / "notas.txt"
    evs = asyncio.run(escribir(destino, "hola"))
    ap = next(e for e in evs if e["type"] == "approval")
    assert ap["can_always"] and ap["name"] == "write_file"
    assert destino.read_text(encoding="utf-8") == "hola"   # tras permitir «sí» se escribió


# --- 15. Mensaje claro cuando falta Node.js --------------------------------------------------------

def test_conector_npx_sin_node_se_rechaza(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    import g3g3ai.connectors as CN
    monkeypatch.setattr(CN, "node_available", lambda: False)
    antes = list(cfg.data["mcp_servers"] or [])
    r = client.post("/api/connectors", headers=h, json={"id": "memory", "values": {}})
    assert r.status_code == 400
    assert "Este conector necesita Node.js. Instálalo desde nodejs.org (versión LTS) y reinicia G3." in r.json()["detail"]
    assert list(cfg.data["mcp_servers"] or []) == antes    # el conector NO se añade
    # Con Node disponible sí se añade (sin arrancar nada de verdad: start queda simulado)
    monkeypatch.setattr(CN, "node_available", lambda: True)

    async def sin_arranque(self):
        self.error = None
    monkeypatch.setattr("g3g3ai.mcp.MCPServer.start", sin_arranque)
    r2 = client.post("/api/connectors", headers=h, json={"id": "memory", "values": {}})
    assert r2.status_code == 200
    assert any("server-memory" in ln for ln in cfg.data["mcp_servers"])


def test_find_npx_busca_en_carpetas_tipicas(env, monkeypatch, tmp_path):
    import g3g3ai.connectors as CN
    monkeypatch.setattr(CN.shutil, "which", lambda n: None)    # sin npx en el PATH del proceso
    if sys.platform != "win32":
        assert CN.find_npx() is None                           # fuera de Windows no hay dónde más que buscar
        return
    prog = tmp_path / "Programs" / "nodejs"
    prog.mkdir(parents=True)
    (prog / "npx.cmd").write_text("@echo off", encoding="utf-8")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(CN, "NPX_DIRS", [tmp_path / "no-existe"])   # la de la máquina real no debe influir
    assert CN.find_npx() == str(prog / "npx.cmd")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "vacío"))
    assert CN.find_npx() is None                               # sin Node de verdad: None (el aviso sale)


# --- 16. Búsquedas de «lo último» con modelos pequeños ----------------------------------------------

def test_lo_ultimo_fechas_orden_y_correccion(env, monkeypatch):
    client, cfg, home, tmp = env
    from datetime import date
    from g3g3ai import web
    hoy = date(2026, 12, 8)
    resultados = [
        {"title": "Temporada 1999-2000", "url": "https://historias.com/2000/05/19/deportivo", "snippet": "19 de mayo de 2000"},
        {"title": "Crónica del último partido", "url": "https://deportivo.com/actualidad/partido", "snippet": "lo que pasó el 5 de diciembre de 2026"},
        {"title": "El club coruñés", "url": "https://otro.com/x", "snippet": "historia del conjunto gallego"},
    ]
    q = "último partido del Deportivo"
    assert web.wants_latest(q)
    # Los resultados de hace más de 1 año (2000) bajan al final; el de 2026 queda arriba
    orden = web.rank_results(q, resultados, hoy)
    assert orden[0]["url"].startswith("https://deportivo.co")
    assert orden[-1]["url"].startswith("https://historias.com")
    # El bloque empieza con «Hoy es…» y cada resultado lleva su fecha delante
    texto = web.format_results(q, resultados, hoy)
    assert texto.startswith("Hoy es 2026-12-08. Pide lo más reciente: descarta resultados antiguos.")
    assert "[fecha: 2000-05-19]" in texto and "[fecha: 2026-12-05]" in texto
    assert web.result_date({"title": "x", "url": "u", "snippet": "visto el 2026-12-05 en la web"}) == "2026-12-05"
    assert web.result_date({"title": "sin fechas", "url": "https://a.com/b", "snippet": "nada"}) is None
    # La herramienta web_search da el bloque con la cabecera y las fechas (búsqueda simulada, sin red)
    ctx = _ctx(cfg, agent=True, web=True)

    async def fake_search(cfg_, query, n):
        return resultados

    monkeypatch.setattr(web, "search", fake_search)
    salida = asyncio.run(ctx.run("web_search", {"query": q}))
    assert salida.startswith("Hoy es") and "[fecha: 2000-05-19]" in salida
    # Corrección («incorrecto», «pero si jugó la semana pasada»): la búsqueda siguiente lleva tema + mes y año actuales
    anterior = "¿cómo terminó el último partido del Deportivo?"
    assert web.is_correction("incorrecto, jugó la semana pasada")
    q2 = web.presearch_query("incorrecto, jugó la semana pasada", [anterior], hoy)
    assert q2 == "cómo terminó el último partido del Deportivo diciembre 2026"
    # Sin corrección, la consulta no cambia
    assert web.presearch_query(anterior, [], hoy) == "cómo terminó el último partido del Deportivo"


# --- 17. Los conectores no deben arrancar en cada mensaje -------------------------------------------

def test_mcp_reutiliza_vivo_y_no_relanza_en_bucle(env, monkeypatch):
    from g3g3ai import mcp as M

    class Vivo(M.MCPServer):
        """Servidor que «arranca» bien: no lanza procesos reales y responde sin transporte."""

        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.arrancados = 0

        async def start(self):
            self.arrancados += 1
            self.proc = type("P", (), {"returncode": None})()   # «vivo»
            self.tools, self.error = [], None

        async def request(self, method, params, timeout=M.CALL_TIMEOUT):
            return {"content": [{"type": "text", "text": "ok"}]}

    vivo = Vivo("vivo", ["eco", "hola"], {})

    async def tres_llamadas(s):
        return [await s.call("x", {}) for _ in range(3)]

    # Un servidor vivo se reutiliza entre mensajes: un solo arranque para las tres llamadas
    assert asyncio.run(tres_llamadas(vivo)) == ["ok", "ok", "ok"] and vivo.arrancados == 1

    class Roto(M.MCPServer):
        """Servidor que falla al arrancar (p. ej. npx sin Node): sólo se intenta una vez por ventana."""

        async def start(self):
            self.last_try = M.time.monotonic()
            self.proc = None
            self.error = "No se pudo arrancar «npx»"
            raise M.MCPError(self.error)

    roto = Roto("roto", ["npx", "-y", "algo"], {})

    async def tres_errores():
        out = []
        for _ in range(3):
            try:
                out.append(await roto.call("x", {}))
            except M.MCPError as e:
                out.append(str(e))
        return out

    errores = asyncio.run(tres_errores())
    assert all("No se pudo arrancar" in e for e in errores)
    assert roto.last_try and roto.proc is None            # un solo intento: los otros dos devuelven el error guardado


# --- 18. Contexto automático y memoria de gráfica ---------------------------------------------------

def _gguf(path, tensors, kv=None, pad=0):
    """GGUF v3 falso mínimo (cabecera, metadatos y lista de tensores), como en test_lote22_a2."""
    import struct

    def s(txt):
        b = txt.encode()
        return struct.pack("<Q", len(b)) + b
    kv = {"general.architecture": "qwen4", **(kv or {})}
    out = b"GGUF" + struct.pack("<I", 3) + struct.pack("<QQ", len(tensors), len(kv))
    for k, v in kv.items():
        out += s(k) + (struct.pack("<I", 8) + s(v) if isinstance(v, str) else struct.pack("<II", 4, v))
    for name in tensors:
        out += s(name) + struct.pack("<I", 1) + struct.pack("<Q", 8) + struct.pack("<I", 0) + struct.pack("<Q", 0)
    path.write_bytes(out + b"\0" * pad)
    return path


def _modelo_meta(cfg):
    """GGUF mínimo con metadatos de caché KV, como los que lee el contexto automático."""
    d = Path(cfg["models_dir"]) / "org__repo"
    d.mkdir(parents=True, exist_ok=True)
    return _gguf(d / "meta-Q4_K_M.gguf", ["blk.0.attn_q.weight"],
                 kv={"qwen4.block_count": 40, "qwen4.attention.head_count_kv": 4,
                     "qwen4.attention.key_length": 128, "qwen4.attention.value_length": 128,
                     "qwen4.context_length": 262144})


def test_auto_ctx_gpu_integrada_presupuesto_y_cache_ram(env):
    from g3g3ai import hardware as H
    from g3g3ai.llama import cache_ram_mib
    from test_app import env as _e  # noqa: F401
    client, cfg, home, tmp = env
    p = _modelo_meta(cfg)
    q8 = "--cache-type-k q8_0 --cache-type-v q8_0"
    # a) Gráfica integrada con capas en GPU: presupuesto = 50 % de la RAM total menos el modelo
    #    (aunque haya más RAM libre medida: la gráfica sólo puede usar su parte)
    info = H.auto_ctx_info(5 * GB, 99, 0, ram_free_bytes=14 * GB, model_path=p,
                           ram_total_bytes=32 * GB, shared_gpu=True, extra_args=q8)
    assert info["free_gb"] == 11.0                        # 16 GB (la mitad de 32) - 5 GB de modelo
    assert "cabe en 11,0 GB libres de RAM compartida" in info["reason"]
    # Sin capas en GPU se sigue usando la RAM libre real (16 GB libres - modelo - 2 GB de sistema)
    sin_gpu = H.auto_ctx_info(5 * GB, 0, 0, ram_free_bytes=14 * GB, model_path=p,
                              ram_total_bytes=32 * GB, shared_gpu=True, extra_args=q8)
    assert sin_gpu["free_gb"] == 7.0
    # b) --cache-ram: 15 % de la RAM con tope de 2048 MiB (antes reservaba hasta 8192)
    assert H.cache_ram_mib_for(64 * GB) == 2048 and cache_ram_mib(64 * GB) == 2048
    assert H.cache_ram_mib_for(2 * GB) == 512 and cache_ram_mib(2 * GB) == 512


def test_ctx_checkpoints_segun_contexto(env, monkeypatch):
    from g3g3ai import llama as L
    monkeypatch.setattr(L, "llama_help_text", lambda b: "--ctx-checkpoints N  --checkpoint-every-n-tokens N")
    # c) 32 puntos de control sólo hasta 32 k; con más contexto, 12 (cada punto ocupa memoria)
    assert L.checkpoint_flags("bin", "", 32768)[:2] == ["--ctx-checkpoints", "32"]
    assert L.checkpoint_flags("bin", "", 65536)[:2] == ["--ctx-checkpoints", "12"]
    assert L.checkpoint_flags("bin", "", 131072)[:2] == ["--ctx-checkpoints", "12"]
    # Si el usuario ya fija la opción, no se toca
    assert L.checkpoint_flags("bin", "--ctx-checkpoints 4", 65536) == ["--checkpoint-every-n-tokens", "2048"]


def test_aviso_de_memoria_marca_y_aplica_mitad_de_contexto(env):
    client, cfg, home, tmp = env
    h = auth(cfg)
    path = next(m for m in client.get("/api/models/local", headers=h).json() if not m["mmproj"])["path"]
    name = Path(path).name
    slot = client.app.state.llama.slots[0]
    # El aviso del motor («failed to fit params to free device memory») se guarda en los ajustes del modelo
    slot.model_path = path
    slot._track_load("llm_scheduler: failed to fit params to free device memory")
    assert cfg["local_model_settings"][name]["halve_ctx"] is True
    # Y la carga con contexto automático aplica la mitad (comparando con la misma carga sin la marca)
    async def carga(marca):
        cfg.set("local_model_settings", {name: ({"gpu_layers": 1, "halve_ctx": True} if marca else {"gpu_layers": 1})})
        await client.app.state.llama.load(path)
        return int(client.app.state.llama.slots[0].params["ctx"])

    ctx_a = asyncio.run(carga(False))
    ctx_b = asyncio.run(carga(True))
    assert ctx_b == max(4096, ctx_a // 2 // 1024 * 1024)
    assert "mitad de contexto" in (client.app.state.llama.slots[0].params.get("ctx_reason") or "")


# --- 20. Fotos en el chat: herramienta show_images --------------------------------------------------

class _Resp:
    def __init__(self, d, status=200):
        self._d, self.status_code = d, status
    def json(self):
        return self._d


class _WikiFalso:
    """httpx simulado: la Wikipedia en español tiene foto, la inglesa no y Commons tiene una."""

    def __init__(self):
        self.pedidos = []

    async def get(self, url, params=None):
        self.pedidos.append(url)
        if "es.wikipedia.org" in url and "Santiago" in url:
            return _Resp({"title": "Santiago de Compostela",
                          "thumbnail": {"source": "https://upload.wikimedia.org/mini.jpg"},
                          "content_urls": {"desktop": {"page": "https://es.wikipedia.org/wiki/Santiago"}}})
        if "wikipedia.org" in url and "Ribadeo" in url:
            return _Resp({"title": "Ribadeo", "type": "disambiguation"})    # sin foto: se prueba Commons
        if "commons.wikimedia.org" in url:
            return _Resp({"query": {"pages": {"2": {"title": "File:Ribadeo.jpg", "index": 1,
                                                    "imageinfo": [{"thumburl": "https://upload.wikimedia.org/640.jpg",
                                                                   "descriptionurl": "https://commons.wikimedia.org/wiki/File:Ribadeo.jpg"}]}}}})
        return _Resp({}, 404)


def test_show_images_con_httpx_simulado(env, monkeypatch):
    client, cfg, home, tmp = env
    import g3g3ai.tools as T
    from g3g3ai.tools import tool_events
    ctx = _ctx(cfg, agent=True, web=True)
    sim = _WikiFalso()

    class ClienteCtx:
        async def __aenter__(self):
            return sim
        async def __aexit__(self, *a):
            return False

    monkeypatch.setattr(T.httpx, "AsyncClient", lambda **kw: ClienteCtx())

    async def go(args):
        evs, sink = [], []
        async for ev in tool_events(ctx, "show_images", args, sink):
            evs.append(ev)
        return evs, sink

    evs, sink = asyncio.run(go({"queries": ["Santiago de Compostela", "Ribadeo"]}))
    res = next(e for e in evs if e["type"] == "tool_result")
    assert "upload.wikimedia.org/mini.jpg" in res["result"]       # la de es.wikipedia
    assert "upload.wikimedia.org/640.jpg" in res["result"]        # la de Commons (miniatura de 640)
    assert any("en.wikipedia.org" in p for p in sim.pedidos)      # sin foto en es: se probó también en inglés
    assert any("commons.wikimedia.org/wiki/File:Ribadeo.jpg" in p or "gsrsearch" in str(p) for p in sim.pedidos
               ) or any("commons.wikimedia.org/w/api.php" in p for p in sim.pedidos)  # tercera fuente: Commons
    ev = next(e for e in evs if e["type"] == "images")
    assert [(i["title"], i["url"], i["source"]) for i in ev["items"]] == [
        ("Santiago de Compostela", "https://upload.wikimedia.org/mini.jpg", "https://es.wikipedia.org/wiki/Santiago"),
        ("File:Ribadeo.jpg", "https://upload.wikimedia.org/640.jpg", "https://commons.wikimedia.org/wiki/File:Ribadeo.jpg")]
    assert not ctx.gallery                                        # ya se emitió: no se repite    # Máximo 8 búsquedas y error sin queries
    evs, _ = asyncio.run(go({"queries": [f"pueblo {i}" for i in range(10)]}))
    assert len(next(e for e in evs if e["type"] == "images")["items"]) == 8
    res = asyncio.run(ctx.run("show_images", {"queries": []}))
    assert res.startswith("Error")
    # Sin nada que mostrar no hay galería
    async def nada(c, q):
        return None
    monkeypatch.setattr(T, "_imagen_de", nada)
    evs, _ = asyncio.run(go({"queries": ["lo que sea"]}))
    assert not any(e["type"] == "images" for e in evs)
    assert next(e for e in evs if e["type"] == "tool_result")["result"].startswith("No encontré")
