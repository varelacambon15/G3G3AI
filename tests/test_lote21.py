"""Lote 21 (Parte B): Programas del PC.

- Detección de programas instalados (pcapps): rutas falsas, registro simulado, caché y rutas a mano.
- Herramienta run_app: permisos y rutas protegidas, cancelación, tiempo agotado, archivos producidos,
  plantilla de Blender y adjunto de imágenes al modelo con visión.
- Endpoints /api/pcapps para la pestaña Multimedia de Ajustes.
"""
from __future__ import annotations

import base64
import socket
import struct
import sys
import threading
import time
from pathlib import Path

import pytest


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("G3G3AI_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("G3G3AI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("G3G3AI_NO_UPDATE_CHECK", "1")
    for m in [m for m in sys.modules if m.startswith("g3g3ai")]:
        del sys.modules[m]
    from fastapi.testclient import TestClient
    from g3g3ai.config import Config
    from g3g3ai.server import create_app

    home = tmp_path / "home"; (home / "docs").mkdir(parents=True)
    (home / "hola.txt").write_text("contenido")

    cfg = Config(tmp_path / "cfg" / "config.json")
    cfg.data.update({"file_roots": [str(tmp_path)], "write_roots": [str(tmp_path)],
                     "llama_port": free_port(), "autoload_last_model": False,
                     "localhost_without_token": False, "agent_profile": "standard"})
    cfg.save()
    app = create_app(cfg)
    with TestClient(app) as client:
        yield client, cfg, tmp_path, home


def auth(cfg):
    return {"Authorization": f"Bearer {cfg['token']}"}


@pytest.fixture()
def blender_falso(tmp_path):
    """Un «Blender» que ejecuta de verdad la plantilla (bpy mínimo): devuelve la ruta del ejecutable."""
    script = Path(__file__).parent / "fake_blender.py"
    if sys.platform == "win32":
        exe = tmp_path / "blender.bat"
        exe.write_text(f'@"{sys.executable}" "{script}" %*\r\n')
    else:
        exe = tmp_path / "blender"
        exe.write_text(f'#!/bin/sh\nexec {sys.executable} "{script}" "$@"\n')
        exe.chmod(0o755)
    return str(exe)


def _ctx(cfg, **kw):
    from g3g3ai.files import Files
    from g3g3ai.tools import ToolContext
    return ToolContext(Files(cfg), cfg, **kw)


def _aislar_scan(monkeypatch):
    """Que la detección no mire el equipo real (registro, Program Files, Steam ni versiones)."""
    from g3g3ai import pcapps
    monkeypatch.setattr(pcapps, "_registry_candidates", lambda: [])
    monkeypatch.setattr(pcapps, "_program_dirs", lambda: [])
    monkeypatch.setattr(pcapps, "_steam_dirs", lambda cfg: [])
    monkeypatch.setattr(pcapps, "_version_of", lambda p, cmd=None: None)


def _exe(nombre: str) -> str:
    return nombre + (".exe" if sys.platform == "win32" else "")


def _png(ancho: int, alto: int) -> bytes:
    """PNG mínimo válido para probar la lectura de dimensiones (firma + IHDR)."""
    firma = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", ancho, alto) + b"\x08\x06\x00\x00\x00"
    return firma + ihdr + b"\x00" * 8


# --- Detección (pcapps) ---------------------------------------------------------------------------

def test_pcapps_find_con_carpetas_falsas_y_cache(tmp_path, monkeypatch):
    from g3g3ai import pcapps
    pcapps.reset_cache()
    _aislar_scan(monkeypatch)
    d = tmp_path / "progs"; d.mkdir()
    (d / _exe("blender")).write_text("")
    cfg = {}
    apps = pcapps.find(cfg, refresh=True, extra_dirs=[d])
    blender = next(a for a in apps if a["id"] == "blender")
    assert blender["path"] and Path(blender["path"]).name == _exe("blender")
    assert blender["source"] == "carpeta indicada"
    # Caché: el segundo find NO vuelve a escanear (aunque la carpeta haya cambiado)
    (d / _exe("blender")).unlink()
    apps2 = pcapps.find(cfg)
    assert next(a for a in apps2 if a["id"] == "blender")["path"]
    # refresh=True vuelve a mirar y ya no está
    apps3 = pcapps.find(cfg, refresh=True, extra_dirs=[d])
    assert not next(a for a in apps3 if a["id"] == "blender")["path"]


def test_pcapps_registro_simulado_y_version(tmp_path, monkeypatch):
    from g3g3ai import pcapps
    pcapps.reset_cache()
    _aislar_scan(monkeypatch)
    carpeta = tmp_path / "GIMP 2" / "bin"; carpeta.mkdir(parents=True)
    nombre = _exe("gimp-2.10") if sys.platform == "win32" else "gimp"   # nombres que busca cada sistema
    (carpeta / nombre).write_text("")
    # «Registro» simulado: devuelve la ruta del ejecutable
    monkeypatch.setattr(pcapps, "_registry_candidates", lambda: [carpeta / nombre])
    monkeypatch.setattr(pcapps, "_version_of", lambda p, cmd=None: "2.10.34")
    apps = pcapps.find({}, refresh=True)
    gimp = next(a for a in apps if a["id"] == "gimp")
    assert gimp["path"] and gimp["version"] == "2.10.34" and gimp["source"] == "registro"


def test_pcapps_ruta_manual_tiene_prioridad(tmp_path, monkeypatch):
    from g3g3ai import pcapps
    pcapps.reset_cache()
    _aislar_scan(monkeypatch)
    d1 = tmp_path / "a"; d1.mkdir()
    d2 = tmp_path / "b"; d2.mkdir()
    (d1 / _exe("blender")).write_text("")
    (d2 / _exe("blender")).write_text("")
    cfg = {"pc_apps_paths": {"blender": str(d2 / _exe("blender"))}}
    apps = pcapps.find(cfg, refresh=True, extra_dirs=[d1])
    blender = next(a for a in apps if a["id"] == "blender")
    assert Path(blender["path"]) == (d2 / _exe("blender")).resolve() and blender["source"] == "manual"
    ruta, fuente = pcapps.resolve_app(cfg, "blender")
    assert ruta and fuente == "manual"
    # una ruta manual que no existe se ignora (no sustituye a la detección)
    cfg2 = {"pc_apps_paths": {"blender": str(d2 / "no_existe" / _exe("blender"))}}
    assert pcapps._overrides(cfg2) == {}


# --- run_app: oferta, permisos y rutas protegidas -------------------------------------------------

def test_run_app_solo_si_hay_programas_y_permisos(env, monkeypatch):
    from g3g3ai import pcapps
    pcapps.reset_cache()
    client, cfg, tmp, home = env
    ctx = _ctx(cfg)
    assert "run_app" not in ctx.names()          # sin nada detectado, no se ofrece
    cfg.set("pc_apps_paths", {"ffmpeg": sys.executable})
    monkeypatch.setattr(pcapps, "_registry_candidates", lambda: [])
    monkeypatch.setattr(pcapps, "_program_dirs", lambda: [])
    monkeypatch.setattr(pcapps, "_steam_dirs", lambda c: [])
    monkeypatch.setattr(pcapps, "_version_of", lambda p, cmd=None: None)
    pcapps.find(cfg, refresh=True)
    assert "run_app" in ctx.names()              # la ruta manual cuenta como detectado
    # con «Comandos» en off no se ofrece; en modo Plan tampoco
    cfg.data["ai_commands"] = "off"
    assert "run_app" not in _ctx(cfg).names()
    cfg.data["ai_commands"] = "ask"
    plan = _ctx(cfg, perm_mode="plan")
    assert "run_app" not in plan.names()
    # precheck: app desconocida → error claro
    err, _, _ = _ctx(cfg).precheck("run_app", {"app": "maya"})
    assert err and "no está detectado" in err
    # «script» sólo para blender
    err, _, _ = _ctx(cfg).precheck("run_app", {"app": "ffmpeg", "script": "print(1)"})
    assert err and "sólo se usa con blender" in err
    # cwd fuera de las carpetas modificables → error
    err, _, _ = _ctx(cfg).precheck("run_app", {"app": "ffmpeg", "cwd": str(Path.home())})
    assert err and "sólo puede modificar" in err
    # rutas protegidas en los argumentos → aviso fuerte que obliga a preguntar
    err, strong, _ = _ctx(cfg).precheck("run_app", {"app": "ffmpeg", "args": f"-i {home}/id_rsa.png out.mp4"})
    assert err is None and strong and "rutas protegidas" in strong[0]


# --- run_app: ejecución, cancelación, tiempo agotado y archivos producidos ------------------------

def test_run_app_ejecuta_y_devuelve_salida(env):
    client, cfg, tmp, home = env
    cfg.set("pc_apps_paths", {"ffmpeg": sys.executable})
    ctx = _ctx(cfg)
    r = _run(ctx, {"app": "ffmpeg", "args": '-c "print(\'hola-desde-run_app\')"'})
    assert "Código de salida: 0" in r and "hola-desde-run_app" in r
    # salida limitada: no devuelve más de APP_MAX_LINES líneas
    r = _run(ctx, {"app": "ffmpeg", "args": '-c "print(\'x\'*40); print(\'\\n\'.join(str(i) for i in range(400)))"'})
    assert len([l for l in r.splitlines() if l.strip().isdigit()]) <= 150


def _run(ctx, args):
    import asyncio
    return asyncio.run(ctx.run("run_app", args))


def test_run_app_tiempo_agotado_mata_proceso(env):
    client, cfg, tmp, home = env
    cfg.set("pc_apps_paths", {"ffmpeg": sys.executable})
    ctx = _ctx(cfg)
    py = sys.executable.replace("\\", "/")
    t0 = time.monotonic()
    r = _run(ctx, {"app": "ffmpeg", "args": f'-c "import time; print(1, flush=True); time.sleep(30)"', "timeout": 2})
    assert "Tiempo agotado (2s)" in r and time.monotonic() - t0 < 15


def test_run_app_cancelar_mata_proceso(env):
    client, cfg, tmp, home = env
    cfg.set("pc_apps_paths", {"ffmpeg": sys.executable})
    ctx = _ctx(cfg)
    py = sys.executable.replace("\\", "/")
    threading.Timer(0.8, ctx.cancel.set).start()
    t0 = time.monotonic()
    r = _run(ctx, {"app": "ffmpeg", "args": f'-c "import time; print(1, flush=True); time.sleep(30)"', "timeout": 60})
    assert "Cancelado" in r and time.monotonic() - t0 < 15


def test_run_app_archivos_producidos_y_vision(env):
    client, cfg, tmp, home = env
    cfg.set("pc_apps_paths", {"ffmpeg": sys.executable})
    trabajo = tmp / "render-obra"; trabajo.mkdir()
    ctx = _ctx(cfg)
    # sin visión: lista los archivos con nombre y dimensiones, pero no adjunta imagen al modelo
    png = base64.b64encode(_png(320, 240)).decode()
    r = _run(ctx, {"app": "ffmpeg", "cwd": str(trabajo),
                   "args": f'-c "from pathlib import Path; Path(r\'{trabajo}/salida.png\').write_bytes(__import__(\'base64\').b64decode(\'{png}\'))"'})
    assert "Archivos producidos" in r and "salida.png" in r
    assert "(imagen, 320x240)" in r
    assert ctx.generated and ctx.generated[0].endswith("salida.png")
    assert ctx.tool_image is None
    assert str(trabajo / "salida.png") in ctx.files_out
    # con visión: la primera imagen producida se adjunta al modelo
    ctx2 = _ctx(cfg)
    ctx2.vision = True
    r2 = _run(ctx2, {"app": "ffmpeg", "cwd": str(trabajo),
                     "args": f'-c "from pathlib import Path; Path(r\'{trabajo}/segunda.png\').write_bytes(__import__(\'base64\').b64decode(\'{png}\'))"'})
    assert ctx2.tool_image and ctx2.tool_image[0] == "image/png"
    assert base64.b64decode(ctx2.tool_image[1]) == _png(320, 240)


def test_run_app_pc_apps_lista_programas(env):
    client, cfg, tmp, home = env
    ctx = _ctx(cfg)
    cfg.set("pc_apps_paths", {"ffmpeg": sys.executable})
    r = _run(ctx, {"app": "pc_apps"})
    assert "FFmpeg" in r and "Blender" in r


# --- Plantilla de Blender --------------------------------------------------------------------------

def test_run_app_plantilla_blender_y_errores_python(env, blender_falso):
    client, cfg, tmp, home = env
    trabajo = tmp / "blend"; trabajo.mkdir()
    cfg.set("pc_apps_paths", {"blender": blender_falso, "ffmpeg": sys.executable})
    ctx = _ctx(cfg)
    r = _run(ctx, {"app": "blender", "cwd": str(trabajo), "script": "print('mi-tarea')"})
    sp = trabajo / "tarea_blender.py"
    assert sp.is_file()
    texto = sp.read_text("utf-8")
    assert "PLANTILLA G3" in texto and "CONSERVAR_ESCENA = False" in texto and "VISTA_PREVIA = True" in texto
    assert "    print('mi-tarea')" in texto          # la tarea queda indentada dentro de g3_tarea
    assert "escena.blend" in texto and "vista_previa" in texto
    compile(texto, "tarea_blender.py", "exec")
    # el Blender falso ejecuta la plantilla entera: guarda el .blend, hace la vista previa y termina OK
    assert "G3_OK" in r
    assert "Archivos producidos (2)" in r
    assert "vista_previa.png (imagen, 64x48)" in r    # dimensiones leídas de la cabecera PNG
    assert str(trabajo / "vista_previa.png") in ctx.generated   # la imagen va al chat
    assert any(f.endswith("escena.blend") for f in ctx.files_out)
    # con visión, la primera imagen producida se adjunta al modelo
    ctx2 = _ctx(cfg)
    ctx2.vision = True
    r2 = _run(ctx2, {"app": "blender", "cwd": str(trabajo), "script": "print('otra')"})
    assert "G3_OK" in r2 and ctx2.tool_image and ctx2.tool_image[0] == "image/png"
    # los errores de Python de la tarea se devuelven claros (marcador + traza)
    r3 = _run(ctx2, {"app": "blender", "cwd": str(trabajo), "script": "raise ValueError('boom')"})
    assert "ERROR de Python" in r3 and "G3_ERROR_PYTHON" in r3 and "ValueError: boom" in r3
    # keep_scene y preview=false se reflejan en la plantilla
    r4 = _run(ctx, {"app": "blender", "cwd": str(trabajo), "keep_scene": True, "preview": False,
                    "script": "print('otra-mas')"})
    texto2 = sp.read_text("utf-8")
    assert "CONSERVAR_ESCENA = True" in texto2 and "VISTA_PREVIA = False" in texto2
    # «script» con otro programa → error claro
    r5 = _run(ctx, {"app": "ffmpeg", "script": "x"})
    assert "sólo se usa con blender" in r5


def test_run_app_programa_no_detectado(env):
    client, cfg, tmp, home = env
    ctx = _ctx(cfg)
    r = _run(ctx, {"app": "maya", "args": "x"})
    assert "no está detectado" in r and "pc_apps" in r


# --- Endpoints de la pestaña Multimedia ------------------------------------------------------------

def test_endpoints_pcapps(env, monkeypatch):
    from g3g3ai import pcapps
    pcapps.reset_cache()
    _aislar_scan(monkeypatch)
    client, cfg, tmp, home = env
    h = auth(cfg)
    # guardar rutas: sólo programas conocidos y existentes
    r = client.put("/api/pcapps", headers=h, json={"paths": {"ffmpeg": sys.executable, "nope": "x"}})
    assert r.status_code == 200
    assert r.json()["paths"] == {"ffmpeg": sys.executable}
    assert cfg["pc_apps_paths"] == {"ffmpeg": sys.executable}
    # ruta inexistente → error claro
    r2 = client.put("/api/pcapps", headers=h, json={"paths": {"blender": str(tmp / "no" / _exe("blender"))}})
    assert r2.status_code == 400 and "no existe" in r2.json()["detail"]
    # el listado incluye todos los programas conocidos y el ffmpeg configurado
    r3 = client.get("/api/pcapps", headers=h)
    assert r3.status_code == 200
    datos = r3.json()
    ids = {a["id"] for a in datos["apps"]}
    assert {"blender", "ffmpeg", "libreoffice", "godot"} <= ids
    ffmpeg = next(a for a in datos["apps"] if a["id"] == "ffmpeg")
    assert Path(ffmpeg["path"]).resolve() == Path(sys.executable).resolve() and ffmpeg["source"] == "manual"
    # sin token no se entra
    assert client.get("/api/pcapps").status_code in (401, 403)


def test_pc_apps_paths_no_viaja_en_sincronizacion(env):
    """Las rutas de programas de este equipo son locales: no están en SYNC_KEYS."""
    from g3g3ai.sync import SYNC_KEYS
    assert "pc_apps_paths" not in SYNC_KEYS
