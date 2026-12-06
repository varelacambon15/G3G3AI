"""Búsqueda web automática: herramientas disponibles, instrucción del sistema y heurística.

Con `web_mode="auto"` (por defecto) la IA puede buscar aunque el cliente no envíe `use_web`: decide ella
cuando hace falta. Con `"off"` no se ofrecen, salvo que un cliente antiguo (o MCP) los fuerce.
"""
from __future__ import annotations

import json
import socket
import sys
import time
from pathlib import Path

import pytest

from g3g3ai import web


def fake_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture()
def cfg(tmp_path):
    from g3g3ai.config import Config
    c = Config(tmp_path / "cfg" / "config.json")
    c.data.update({"file_roots": [str(tmp_path)], "write_roots": [str(tmp_path)], "web_mode": "auto"})
    c.save()
    return c


def ctx_for(cfg, **kw):
    from g3g3ai.files import Files
    from g3g3ai.tools import ToolContext
    return ToolContext(Files(cfg), cfg, **kw)


def test_auto_offers_web_tools_and_system_instruction(cfg):
    ctx = ctx_for(cfg, agent=False)
    assert {"web_search", "fetch_url"} <= set(ctx.names())
    hint = ctx.system_hint()
    assert "Busca en internet solo si el usuario lo pide" in hint
    assert "cita las fuentes con enlaces" in hint
    assert time.strftime("%Y-%m-%d") in hint          # la IA sabe qué es «reciente»


def test_off_hides_web_tools(cfg):
    cfg.set("web_mode", "off")
    ctx = ctx_for(cfg, agent=True)
    assert not {"web_search", "fetch_url"} & set(ctx.names())
    assert "Busca en internet solo si" not in ctx.system_hint()


def test_forced_use_web_wins_over_off(cfg):
    cfg.set("web_mode", "off")
    ctx = ctx_for(cfg, agent=True, web=True)          # cliente antiguo, MCP o tarea
    assert {"web_search", "fetch_url"} <= set(ctx.names())


def test_search_provider_without_key_does_not_enable_web(cfg):
    cfg.set("web_provider", "brave")
    cfg.set("web_api_key", "")
    assert not web.tools_enabled(cfg)
    cfg.set("web_api_key", "clave")
    assert web.tools_enabled(cfg)


@pytest.mark.parametrize("text", [
    "¿qué tiempo hace hoy en Madrid?",
    "busca el precio del portátil",
    "precio del bitcoin",
    "última versión de Python",
    "https://ejemplo.com/noticia",
    "cuánto cuesta el tren a Valencia",
    "noticias de hoy",
    "how much does it cost",
    "latest version of Python",
    "search for the match",
    "¿qué pasó con el partido del domingo?",
])
def test_heuristic_positive(text):
    assert web.wants_search(text) is True


@pytest.mark.parametrize("text", [
    "hola",
    "escribe un poema",
    "resume este archivo",
    "explica qué es una hipoteca",
    "¿cómo estás?",
    "hazme una página web bonita",
    "actualiza la lista de tareas",
])
def test_heuristic_negative(text):
    assert web.wants_search(text) is False


def test_first_url():
    assert web.first_url("mira https://ejemplo.com/a?b=1.") == "https://ejemplo.com/a?b=1"
    assert web.first_url("hola") is None


def test_migration_from_old_web_switch(tmp_path):
    from g3g3ai.config import Config
    p = tmp_path / "viejo.json"
    p.write_text(json.dumps({"web": False, "token": "t"}), "utf-8")
    cfg = Config(p)
    assert cfg["web_mode"] == "off" and "web" not in cfg.data
    p.write_text(json.dumps({"web": True, "token": "t"}), "utf-8")
    assert Config(p)["web_mode"] == "auto"


# --- La búsqueda previa de los modelos locales sólo ocurre cuando hace falta -------------------------
@pytest.fixture()
def live(tmp_path, monkeypatch):
    """Servidor con el llama-server falso (igual que en test_app, recortado)."""
    monkeypatch.setenv("G3G3AI_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("G3G3AI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("G3G3AI_NO_UPDATE_CHECK", "1")
    for m in [m for m in sys.modules if m.startswith("g3g3ai")]:
        del sys.modules[m]
    from fastapi.testclient import TestClient
    from g3g3ai.config import Config
    from g3g3ai.server import create_app

    home = tmp_path / "home"; home.mkdir()
    models = tmp_path / "models" / "org__repo"; models.mkdir(parents=True)
    (models / "tiny-Q4_K_M.gguf").write_bytes(b"GGUF" + b"\0" * 100)
    script = Path(__file__).parent / "fake_llama_server.py"
    if sys.platform == "win32":
        fake = tmp_path / "llama-server.bat"
        fake.write_text(f'@"{sys.executable}" "{script}" %*\r\n')
    else:
        fake = tmp_path / "llama-server"
        fake.write_text(f"#!/bin/sh\nexec {sys.executable} {script} \"$@\"\n")
        fake.chmod(0o755)
    c = Config(tmp_path / "cfg" / "config.json")
    c.data.update({"file_roots": [str(home)], "write_roots": [str(home)], "models_dir": str(tmp_path / "models"),
                   "llama_server_path": str(fake), "llama_port": fake_port(), "autoload_last_model": False,
                   "localhost_without_token": False, "agent_profile": "standard"})
    c.save()
    app = create_app(c)
    with TestClient(app) as client:
        yield client, c


def _auth(cfg):
    return {"Authorization": f"Bearer {cfg['token']}"}


def _sse(resp):
    out = []
    for block in resp.text.split("\n\n"):
        data = next((ln[5:] for ln in block.splitlines() if ln.startswith("data:")), None)
        if data is not None:
            out.append(json.loads(data))
    return out


def _load_model(client, h):
    model = next(m for m in client.get("/api/models/local", headers=h).json() if not m["mmproj"])
    client.post("/api/llama/load", headers=h, json={"path": model["path"]})
    for _ in range(50):
        if client.get("/api/llama/status", headers=h).json()["state"] == "ready":
            return
        time.sleep(0.2)
    raise AssertionError("el modelo no cargó")


def test_local_pre_search_only_when_the_message_needs_it(live, monkeypatch):
    client, cfg = live
    h = _auth(cfg)
    calls: list[str] = []
    from g3g3ai import web as web_mod   # tras recargar el paquete en el fixture

    async def fake_search(cfg_, q, n):
        calls.append(q)
        return [{"title": "Resultado", "url": "https://ejemplo.com/x", "snippet": "dato-42"}]

    monkeypatch.setattr(web_mod, "search", fake_search)
    _load_model(client, h)

    evs = _sse(client.post("/api/chat", headers=h, json={"message": "escribe un poema"}))
    assert not any(e["type"] == "tool_call" and e["name"] == "web_search" for e in evs)
    assert calls == []

    evs = _sse(client.post("/api/chat", headers=h, json={"message": "busca el precio del portátil"}))
    assert any(e["type"] == "tool_call" and e["name"] == "web_search" for e in evs)
    assert calls and "portátil" in calls[0]
