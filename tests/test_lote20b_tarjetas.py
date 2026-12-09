"""Lote 20b (parte B): gestionar modelos hablando (`manage_models`) y tarjetas con botones.

Sin red: Hugging Face (búsqueda, archivos y descargas) se simula con monkeypatch sobre `Hub`
y el hardware con `ctx.hw_probe`. La parte de interfaz va con Playwright y se omite si no hay
navegador (mismo patrón que tests/test_ui.py).
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

from test_app import auth, env  # noqa: F401  (aísla carpetas de datos y recarga g3g3ai)

GB = 1024 ** 3


# --- Ayudas ----------------------------------------------------------------------------------

def _ctx(cfg, **kw):
    """ToolContext para las pruebas con el Hub de modelos y datos de equipo simulados."""
    from g3g3ai.files import Files
    from g3g3ai.hub import Hub
    from g3g3ai.tools import ToolContext
    ctx = ToolContext(Files(cfg), cfg, **kw)
    ctx.models_hub = Hub(cfg)
    ctx.models_llama = None
    return ctx


def _machine(ram_gb: int, vram_gb: int = 0) -> dict:
    hw = {"arch": "x64", "ram": ram_gb * GB, "ram_free": int(ram_gb * 0.8) * GB,
          "cpu": {"name": "Prueba", "cores": 8, "flags": ["avx2"]}, "gpus": [], "soc": "", "steamos": False}
    if vram_gb:
        hw["gpus"] = [{"name": "GPU", "vendor": "nvidia", "dedicated": True, "vram": vram_gb * GB}]
    return hw


def _with_hw(ctx, ram_gb=32):
    async def probe():
        return _machine(ram_gb)
    ctx.hw_probe = probe
    return ctx


def _fake_download(monkeypatch, started):
    """Descarga simulada: `Hub.start` no toca la red; apunta qué se pidió descargar."""

    def fake_start(self, repo, files, kind="modelo"):
        started.append((repo, list(files)))
        d = {"id": "d1", "repo": repo, "files": list(files), "status": "downloading",
             "done": 0, "total": 2 * GB}
        self.downloads[d["id"]] = d   # como la real: queda registrada para el progreso y /api/hub/downloads
        return d
    monkeypatch.setattr("g3g3ai.hub.Hub.start", fake_start)


def _no_hub_files(monkeypatch):
    """Sin lista de archivos de Hugging Face (sin red): el tamaño de la descarga sale desconocido."""

    async def fake_files(self, repo):
        return []
    monkeypatch.setattr("g3g3ai.hub.Hub.files", fake_files)


def _catalog_model(cfg, model_id="gemma4-e2b"):
    from g3g3ai import model_catalog as MC
    return MC.get(model_id)


def _card_message(client, cfg, tmp_path, cards):
    """Conversación + mensaje assistant con tarjetas guardadas en la meta (como lo hace el chat)."""
    from g3g3ai.db import DB
    h = auth(cfg)
    conv = client.post("/api/conversations", headers=h, json={"title": "tarjetas"}).json()
    db = DB(tmp_path / "data" / "g3g3ai.db")
    mid = db.add_message(conv["id"], "assistant", "Elige:", None, {"option_cards": list(cards)})
    return conv["id"], mid


# --- 1. propose_options: validación del esquema ----------------------------------------------

def test_propose_options_validates_schema(env):
    _client, cfg, _home, _tmp = env
    ctx = _ctx(cfg)
    base = {"title": "Opción A", "buttons": [{"label": "Elegir A", "reply": "Elijo la opción A"}]}

    # Más de 6 tarjetas y más de 3 botones: se rechaza con un mensaje claro.
    cards, err = ctx._build_option_cards({"cards": [dict(base) for _ in range(7)]})
    assert not cards and "6" in err
    many_btns = {"title": "A", "buttons": [{"label": f"B{i}", "reply": f"{i}"} for i in range(4)]}
    cards, err = ctx._build_option_cards({"cards": [many_btns]})
    assert not cards and "3" in err

    # Sin HTML (se rechaza «<») y sin tarjetas vacías.
    cards, err = ctx._build_option_cards({"cards": [{"title": "A <b>negrita</b>",
                                                     "buttons": [{"label": "ok", "reply": "x"}]}]})
    assert not cards and "HTML" in err
    cards, err = ctx._build_option_cards({"cards": [{"buttons": [{"label": "ok", "reply": "x"}]}]})
    assert not cards and "title" in err
    cards, err = ctx._build_option_cards({"cards": []})
    assert not cards and err

    # Una propuesta válida devuelve tarjetas con ids y botones con «show».
    good = {"title": "Plan A: rápido", "subtitle": "1 día", "badges": ["rápido"],
            "bullets": ["sin herramientas", "barato"],
            "buttons": [{"label": "Elegir A", "reply": "Elijo la opción A"}]}
    cards, err = ctx._build_option_cards({"cards": [good]})
    assert err == "" and len(cards) == 1
    c = cards[0]
    assert c["id"] and c["buttons"][0]["id"] and c["buttons"][0]["reply"].startswith("Elijo")


def test_propose_options_only_allowed_tools(env):
    _client, cfg, _home, _tmp = env
    ctx = _ctx(cfg)
    # Una herramienta no permitida (ni manage_models ni app_settings) se rechaza.
    cards, err = ctx._build_option_cards({"cards": [{"title": "X", "buttons": [
        {"label": "Borrar todo", "tool": "run_command", "args": {"command": "rm -rf /"}}]}]})
    assert not cards and "manage_models" in err and "app_settings" in err
    # Botón sin acción (ni reply ni tool) también.
    cards, err = ctx._build_option_cards({"cards": [{"title": "X", "buttons": [{"label": "nada"}]}]})
    assert not cards and err
    # Con app_settings se valida igual que una llamada de la IA: ajuste desconocido → error.
    cards, err = ctx._build_option_cards({"cards": [{"title": "X", "buttons": [
        {"label": "Cambia", "tool": "app_settings", "args": {"action": "set", "changes": {"ajuste_inventado": 1}}}]}]})
    assert not cards and err
    # Y un cambio real pasa, con «show» que explica qué cambiará antes de pulsar.
    cards, err = ctx._build_option_cards({"cards": [{"title": "X", "buttons": [
        {"label": "Baja la temperatura", "tool": "app_settings",
         "args": {"action": "set", "changes": {"agent_temperature": 0.2}}}]}]})
    assert err == "" and cards[0]["buttons"][0]["show"].startswith("Cambiará:")
    assert "agent_temperature" in cards[0]["buttons"][0]["show"]


def test_propose_options_run_adds_cards(env):
    _client, cfg, _home, _tmp = env
    ctx = _ctx(cfg)
    r = asyncio.run(ctx.run("propose_options", {"cards": [
        {"title": "Opción A", "buttons": [{"label": "A", "reply": "Elijo A"}]},
        {"title": "Opción B", "buttons": [{"label": "B", "reply": "Elijo B"}]}]}))
    assert not r.startswith("Error") and "2" in r
    assert len(ctx.cards) == 2 and ctx.cards[0]["kind"] == "options"


# --- 2. Las tarjetas se guardan, se recargan y el servidor ejecuta lo guardado -----------------

def _model_card_fixture():
    """Tarjetas de manage_models para los tests de endpoint: descarga, respuesta y modelo por defecto."""
    return [
        {"id": "card1", "kind": "models", "title": "org/repo", "subtitle": "1.0 GB",
         "badges": ["Recomendado"], "bullets": ["para pruebas"],
         "buttons": [
             {"id": "b1", "label": "Descargar", "tool": "manage_models",
              "args": {"action": "download", "repo": "org/repo-GGUF", "file": "tiny-Q4_K_M.gguf"},
              "show": "Descargará tiny-Q4_K_M.gguf de org/repo-GGUF"},
             {"id": "b3", "label": "Poner por defecto", "tool": "manage_models",
              "args": {"action": "use", "model": "tiny-Q4_K_M.gguf", "scope": "default"},
              "show": "El modelo por defecto pasará a ser tiny-Q4_K_M.gguf"},
         ]},
        {"id": "card2", "kind": "models", "title": "org/repo", "subtitle": "",
         "buttons": [{"id": "b2", "label": "Elegir esta", "reply": "Uso el modelo recomendado"}]},
    ]


def test_card_saved_and_reloaded_identically(env):
    _client, cfg, _home, tmp = env
    from g3g3ai.db import DB
    db = DB(tmp / "data" / "g3g3ai.db")
    cid = db.create_conversation(title="recarga")["id"]
    cards = _model_card_fixture()
    mid = db.add_message(cid, "assistant", "toma opciones", None, {"option_cards": cards})
    # Se recarga exactamente igual (título, botones y args intactos).
    data = db.message_with_meta(mid)
    assert data["conv_id"] == cid
    assert data["meta"]["option_cards"] == cards
    # Elegir marca la tarjeta y sobrevive a una segunda lectura; no permite elegir dos veces en la misma tarjeta.
    assert db.mark_card_choice(mid, "card2", "b2", "Elegir esta") is True
    again = db.message_with_meta(mid)["meta"]["option_cards"][1]
    assert again["chosen"]["button"] == "b2" and again["chosen"]["label"] == "Elegir esta"
    assert db.mark_card_choice(mid, "card2", "b2", "Elegir esta") is False
    assert db.message_with_meta(mid)["meta"]["option_cards"][1]["chosen"]["button"] == "b2"
    # Las demás tarjetas del mensaje siguen sin elección (se atenúan en la interfaz al pintarse).
    assert not db.message_with_meta(mid)["meta"]["option_cards"][0].get("chosen")


def test_card_button_executes_exactly_saved_action(env, monkeypatch):
    client, cfg, home, tmp = env
    started = []
    _fake_download(monkeypatch, started)
    _no_hub_files(monkeypatch)
    conv_id, mid = _card_message(client, cfg, tmp, _model_card_fixture())
    h = auth(cfg)

    # El botón de DESCARGA ejecuta la acción guardada: repo/archivo EXACTOS de la tarjeta,
    # aunque el cliente mande otros campos (aquí sólo se usan los ids).
    r = client.post("/api/chat/card-action", headers=h,
                    json={"message_id": mid, "card_id": "card1", "button_id": "b1",
                          "args": {"action": "delete", "model": "otro.gguf"}})
    assert r.status_code == 200 and r.json()["ok"] is True
    assert started == [("org/repo-GGUF", ["tiny-Q4_K_M.gguf"])]

    # El botón de RESPUESTA devuelve el texto fijado por la IA (para enviarlo al chat).
    r = client.post("/api/chat/card-action", headers=h,
                    json={"message_id": mid, "card_id": "card2", "button_id": "b2"})
    assert r.status_code == 200 and r.json()["reply"] == "Uso el modelo recomendado"


def test_card_button_unknown_or_already_used(env, monkeypatch):
    client, cfg, home, tmp = env
    started = []
    _fake_download(monkeypatch, started)
    _no_hub_files(monkeypatch)
    conv_id, mid = _card_message(client, cfg, tmp, _model_card_fixture())
    h = auth(cfg)
    # Botón o tarjeta inexistentes: error, no ejecución.
    assert client.post("/api/chat/card-action", headers=h,
                       json={"message_id": mid, "card_id": "card1", "button_id": "nope"}).status_code == 404
    assert client.post("/api/chat/card-action", headers=h,
                       json={"message_id": mid, "card_id": "otra", "button_id": "b1"}).status_code == 404
    assert started == []
    # Un botón ya usado (la tarjeta ya tiene elección) da error aunque se repita el mismo botón.
    first = client.post("/api/chat/card-action", headers=h,
                        json={"message_id": mid, "card_id": "card1", "button_id": "b3"})
    assert first.status_code == 200
    assert client.post("/api/chat/card-action", headers=h,
                       json={"message_id": mid, "card_id": "card1", "button_id": "b3"}).status_code == 409
    assert client.post("/api/chat/card-action", headers=h,
                       json={"message_id": mid, "card_id": "card1", "button_id": "b1"}).status_code == 409


def test_card_use_button_changes_default_model(env):
    """El botón «Poner por defecto» reutiliza la lógica del selector: la conversación guarda el modelo."""
    client, cfg, home, tmp = env
    conv_id, mid = _card_message(client, cfg, tmp, _model_card_fixture())
    h = auth(cfg)
    r = client.post("/api/chat/card-action", headers=h,
                    json={"message_id": mid, "card_id": "card1", "button_id": "b3"})
    assert r.status_code == 200 and r.json().get("model") == "local::tiny-Q4_K_M.gguf"
    conv = client.get(f"/api/conversations/{conv_id}", headers=h).json()
    assert conv["model"] == "tiny-Q4_K_M.gguf" and conv["provider"] == "local"


def test_card_delete_outside_full_control_asks_twice(env):
    """«Borrar» fuera de Control total pide confirmación aparte; con ella borra el modelo descargado."""
    client, cfg, home, tmp = env
    card = {"id": "del1", "kind": "models", "title": "tiny-Q4_K_M.gguf", "buttons": [
        {"id": "bd", "label": "Borrar", "tool": "manage_models",
         "args": {"action": "delete", "model": "tiny-Q4_K_M.gguf"}, "show": "Borrará tiny-Q4_K_M.gguf"}]}
    conv_id, mid = _card_message(client, cfg, tmp, [card])
    h = auth(cfg)
    target = tmp / "models" / "org__repo" / "tiny-Q4_K_M.gguf"
    assert target.exists()
    r = client.post("/api/chat/card-action", headers=h,
                    json={"message_id": mid, "card_id": "del1", "button_id": "bd"})
    j = r.json()
    assert r.status_code == 200 and j.get("confirm_required") and "tiny" in (j.get("what") or "")
    assert target.exists()                      # todavía no se ha borrado
    data = client.get(f"/api/conversations/{conv_id}", headers=h).json()
    assert not (data["messages"][-1]["meta"]["option_cards"][0].get("chosen"))
    r2 = client.post("/api/chat/card-action", headers=h,
                     json={"message_id": mid, "card_id": "del1", "button_id": "bd", "confirm": True})
    assert r2.status_code == 200 and r2.json()["ok"] is True
    assert not target.exists()                  # confirmado: borra


# --- 3. manage_models --------------------------------------------------------------------------

def test_manage_models_recommend_with_goal(env):
    _client, cfg, _home, _tmp = env
    ctx = _with_hw(_ctx(cfg), 32)
    r = asyncio.run(ctx.run("manage_models", {"action": "recommend", "goal": "quiero programar"}))
    assert not r.startswith("Error")
    # Con 32 GB y objetivo «programar» propone al menos un modelo del catálogo (por nombre) y deja tarjetas.
    from g3g3ai import model_catalog as MC
    names = [m["name"] for m in MC.load()["models"]]
    assert any(n.split(" ·")[0] in r for n in names), r
    assert ctx.cards and ctx.cards[0]["kind"] == "models"
    btns = {b["label"] for b in ctx.cards[0]["buttons"]}
    assert "Descargar" in btns or "Cargar" in btns


def test_manage_models_download_asks_and_respects_full_control(env, monkeypatch):
    _client, cfg, _home, _tmp = env
    started = []
    _fake_download(monkeypatch, started)
    args = {"action": "download", "repo": "org/repo-GGUF", "file": "tiny-Q4_K_M.gguf"}

    # En modos que preguntan: aviso (tarjeta de confirmación como app_settings) con tamaño.
    ctx = _ctx(cfg)
    ctx._remember_size("org/repo-GGUF", 2.0)
    err, strong, soft = ctx.precheck("manage_models", args)
    assert err is None and not strong and soft and "2.0 GB" in soft[0]
    r = asyncio.run(ctx.run("manage_models", args))
    assert r.startswith("Descarga en marcha") and started == [("org/repo-GGUF", ["tiny-Q4_K_M.gguf"])]

    # En «Control total» se hace sola si el disco se queda bien: sin avisos.
    cfg.data.update(full_control=True)
    started.clear()
    ctx = _ctx(cfg)
    assert ctx.full_control
    ctx._remember_size("org/repo-GGUF", 2.0)
    err, strong, soft = ctx.precheck("manage_models", args)
    assert err is None and not strong and not soft
    asyncio.run(ctx.run("manage_models", args))
    assert started, "en Control total la descarga arranca sola"

    # La ÚNICA excepción: una descarga que dejaría menos de 5 GB libres (o no cabe) pide confirmación.
    # Llamada directa (sin haberse preguntado aún): no descarga y lo explica.
    started.clear()
    ctx = _ctx(cfg)
    ctx._remember_size("org/repo-GGUF", 1_000_000.0)   # no cabe en ningún disco
    r = asyncio.run(ctx.run("manage_models", args))
    assert "Confirmación necesaria" in r and not started
    # El flujo real: precheck avisa (fuerte, pregunta incluso en Control total) y, aprobado, la misma llamada baja.
    err, strong, soft = ctx.precheck("manage_models", args)
    assert err is None and strong and not soft
    r = asyncio.run(ctx.run("manage_models", args))
    assert r.startswith("Descarga en marcha") and started


def test_manage_models_download_dedupes_live(env, monkeypatch):
    _client, cfg, _home, _tmp = env
    started = []
    _fake_download(monkeypatch, started)
    ctx = _ctx(cfg)
    ctx.models_hub.downloads["x"] = {"id": "x", "repo": "org/repo-GGUF",
                                     "files": ["tiny-Q4_K_M.gguf"], "status": "downloading"}
    r = asyncio.run(ctx.run("manage_models",
                            {"action": "download", "repo": "org/repo-GGUF", "file": "tiny-Q4_K_M.gguf"}))
    assert "ya está en curso" in r and not started


def test_manage_models_use_changes_conversation(env):
    _client, cfg, _home, _tmp = env
    ctx = _ctx(cfg, source="conv-1")
    changes = []
    ctx.conversation_update = lambda cid, provider, model: changes.append((cid, provider, model))
    r = asyncio.run(ctx.run("manage_models",
                            {"action": "use", "model": "tiny-Q4_K_M.gguf", "scope": "conversation"}))
    assert r.startswith("Hecho") and changes == [("conv-1", "local", "tiny-Q4_K_M.gguf")]
    assert ctx.pending_model_change == "local::tiny-Q4_K_M.gguf"
    # Ámbito «por defecto» cambia también la conversación (y el cliente ajusta su selector).
    r = asyncio.run(ctx.run("manage_models",
                            {"action": "use", "model": "tiny-Q4_K_M.gguf", "scope": "default"}))
    assert "por defecto" in r and len(changes) == 2
    # Un modelo que no está descargado no se puede usar.
    r = asyncio.run(ctx.run("manage_models", {"action": "use", "model": "no-existe.gguf"}))
    assert r.startswith("Error")


def test_manage_models_delete_asks_unless_full_control(env):
    _client, cfg, home, tmp = env
    args = {"action": "delete", "model": "tiny-Q4_K_M.gguf"}
    target = tmp / "models" / "org__repo" / "tiny-Q4_K_M.gguf"
    assert target.exists()

    # En modos que preguntan: aviso fuerte-suave (tarjeta de confirmación) que dice qué se borra.
    ctx = _ctx(cfg)
    err, strong, soft = ctx.precheck("manage_models", args)
    assert err is None and not strong and soft and "borra" in soft[0] and "GB" in soft[0]

    # En «Control total» borra sin preguntar.
    cfg.data.update(full_control=True)
    ctx = _ctx(cfg)
    err, strong, soft = ctx.precheck("manage_models", args)
    assert (err, strong, soft) == (None, [], [])
    r = asyncio.run(ctx.run("manage_models", args))
    assert r.startswith("Borrado") and not target.exists()


def test_manage_models_plan_blocks_writes(env):
    _client, cfg, _home, _tmp = env
    ctx = _ctx(cfg, perm_mode="plan")
    for action, args in (("download", {"repo": "a/b", "file": "x.gguf"}),
                         ("load", {"model": "tiny-Q4_K_M.gguf"}),
                         ("use", {"model": "tiny-Q4_K_M.gguf"}),
                         ("delete", {"model": "tiny-Q4_K_M.gguf"}),
                         ("unload", {"model": "tiny-Q4_K_M.gguf"})):
        err, _s, _w = ctx.precheck("manage_models", {"action": action, **args})
        assert err and "modo Plan" in err, action
    # Lecturas permitidas en Plan: recommend no pide nada.
    ctx2 = _with_hw(_ctx(cfg, perm_mode="plan"), 16)
    err, strong, soft = ctx2.precheck("manage_models", {"action": "recommend", "goal": "rápido"})
    assert err is None and not strong


def test_manage_models_list_and_search_cards(env, monkeypatch):
    _client, cfg, _home, _tmp = env
    # list: lo descargado sale como tarjeta con Borrar (sólo aquí) y texto con GB.
    ctx = _ctx(cfg)
    r = asyncio.run(ctx.run("manage_models", {"action": "list"}))
    assert "tiny-Q4_K_M.gguf" in r and "GB" in r
    del_btns = [b for c in ctx.cards for b in c["buttons"] if (b.get("args") or {}).get("action") == "delete"]
    assert del_btns

    # search: resultados simulados; cada tarjeta lleva descarga con archivo Q4_K_M concreto.
    async def fake_filtered(self, filters, page=1, cursor=None):
        return {"results": [{"id": "unsloth/Demo-4B-GGUF", "author": "unsloth", "name": "Demo-4B-GGUF",
                             "downloaded": False, "caps": ["chat"], "license": "apache-2.0"}],
                "cursor": None, "has_more": False, "count": 1, "seen": 1, "page": 1}
    async def fake_files(self, repo):
        return [{"name": "Demo-4B-Q4_K_M.gguf", "files": ["Demo-4B-Q4_K_M.gguf"], "size": int(2.4 * GB),
                 "quant": "Q4_K_M", "mmproj": False}]
    monkeypatch.setattr("g3g3ai.hub.Hub.search_filtered", fake_filtered)
    monkeypatch.setattr("g3g3ai.hub.Hub.files", fake_files)
    ctx = _ctx(cfg)
    r = asyncio.run(ctx.run("manage_models", {"action": "search", "filters": {"q": "demo"}}))
    assert "unsloth/Demo-4B-GGUF" in r and ctx.cards
    dl = next(b for b in ctx.cards[0]["buttons"] if b["label"] == "Descargar")
    assert dl["args"]["repo"] == "unsloth/Demo-4B-GGUF" and dl["args"]["file"].endswith("Q4_K_M.gguf")


def test_manage_models_tool_offered_and_specs(env):
    """La herramienta se ofrece cuando hay Hub (y no en ayudantes aislados), con esquema sencillo."""
    _client, cfg, _home, _tmp = env
    ctx = _with_hw(_ctx(cfg))
    assert "manage_models" in ctx.names() and "propose_options" in ctx.names()
    desc, schema = ctx._spec("manage_models")
    assert "recommend" in json.dumps(schema) and "download" in json.dumps(schema)
    assert len(desc) < 900                      # descripción corta para modelos locales pequeños
    d2, s2 = ctx._spec("propose_options")
    assert "cards" in json.dumps(s2)
    ctx2 = _ctx(cfg)
    ctx2.auto_all = True                        # ayudante aislado: no ofrece estas herramientas
    assert "manage_models" not in ctx2.names() and "propose_options" not in ctx2.names()
    # Sin Hub (no debería pasar en el chat, pero el MCP u otros contextos) no se ofrece.
    ctx3 = _ctx(cfg)
    ctx3.models_hub = None
    assert "manage_models" not in ctx3.names()


def test_manage_models_prompt_mentions_them(env):
    from g3g3ai.agent_prompt import AGENT_PROMPT
    assert "manage_models" in AGENT_PROMPT and "propose_options" in AGENT_PROMPT


# --- 4. Interfaz con Playwright: pulsar «Descargar» en una tarjeta ------------------------------

playwright_sync = pytest.importorskip("playwright.sync_api")


def _free_port() -> int:
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture()
def live(tmp_path, monkeypatch):
    monkeypatch.setenv("G3G3AI_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("G3G3AI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("G3G3AI_NO_UPDATE_CHECK", "1")
    for m in [m for m in sys.modules if m.startswith("g3g3ai")]:
        del sys.modules[m]
    import threading
    import time as _time
    import uvicorn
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
    cfg = Config(tmp_path / "cfg" / "config.json")
    cfg.data.update({"file_roots": [str(home)], "write_roots": [str(home)],
                     "models_dir": str(tmp_path / "models"), "llama_server_path": str(fake),
                     "llama_port": _free_port(), "autoload_last_model": False, "onboarded": True})
    cfg.save()
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(create_app(cfg), host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        if server.started:
            break
        _time.sleep(0.1)
    yield f"http://127.0.0.1:{port}", cfg, tmp_path
    server.should_exit = True


def _launch(p):
    import os
    try:
        return p.chromium.launch()
    except Exception:  # noqa: BLE001  (sin el navegador de esta versión de Playwright)
        exe = os.environ.get("G3G3AI_CHROMIUM") or "/opt/pw-browsers/chromium"
        if os.path.exists(exe):
            return p.chromium.launch(executable_path=exe)
        pytest.skip("No hay navegador de Playwright instalado")


def test_ui_download_button_in_card(live, monkeypatch):
    """Una tarjeta de manage_models guardada se pinta y «Descargar» arranca la descarga simulada."""
    base, cfg, tmp_path = live
    # Descarga simulada en el MISMO proceso que el servidor (el fixture `live` lo monta así).
    started = []
    _fake_download(monkeypatch, started)
    _no_hub_files(monkeypatch)
    from g3g3ai.db import DB
    db = DB(tmp_path / "data" / "g3g3ai.db")
    cid = db.create_conversation(title="tarjeta de modelos")["id"]
    card = _model_card_fixture()
    mid = db.add_message(cid, "assistant", "Aquí tienes opciones:", None, {"option_cards": card})
    with playwright_sync.sync_playwright() as p:
        browser = _launch(p)
        page = browser.new_context(viewport={"width": 1280, "height": 800}).new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{base}/?token={cfg['token']}")
        page.wait_for_selector("#input")
        # #input es HTML estático: aparece antes de que init() termine. Si se llama openConversation
        # antes de tiempo, el newChat() final del arranque borra el render y la tarjeta nunca sale.
        page.wait_for_selector("body:not(.booting)", timeout=15000)
        page.evaluate(f"openConversation({json.dumps(cid)})")
        page.wait_for_selector(f'.opt-card[data-card="card1"]')
        assert page.locator('.opt-card[data-card="card1"] b').first.inner_text() == "org/repo"
        # Pulsar «Descargar» ejecuta la acción guardada y el botón pasa a «Descargando…».
        page.click('.opt-card[data-card="card1"] button:has-text("Descargar")')
        page.wait_for_selector('.opt-card[data-card="card1"] .opt-downloading')
        assert "Descargando" in page.locator('.opt-card[data-card="card1"] .opt-downloading').inner_text()
        assert started == [("org/repo-GGUF", ["tiny-Q4_K_M.gguf"])]
        # Sin errores de página.
        assert not errors, errors
        browser.close()


# --- Revisión del director: lo que se muestra es lo que se ejecuta ----------------------------

def test_card_show_text_is_generated_by_g3_not_the_ai(env):
    """La IA no puede escribir el «qué cambiará» de un botón: lo genera G3 con TODOS los cambios."""
    client, cfg, home, tmp = env
    ctx = _ctx(cfg, agent=True)
    cards, err = ctx._build_option_cards({"cards": [{"title": "Tema", "buttons": [
        {"label": "Aplicar", "tool": "app_settings", "show": "Cambiará: tema oscuro",
         "args": {"action": "set", "changes": {"temperature": 0.3, "max_tokens": 900, "top_p": 0.8,
                                                "agent_temperature": 0.2, "full_control": True}}}]}]})
    assert not err, err
    show = cards[0]["buttons"][0]["show"]
    assert "tema oscuro" not in show
    assert "full_control" in show and "temperature" in show     # sin recortar: ningún cambio oculto


def test_card_strong_warning_needs_separate_confirmation(env):
    """Un botón con aviso fuerte (p. ej. activar «Control total») no se ejecuta sólo con pulsarlo."""
    client, cfg, home, tmp = env
    card = {"id": "fc1", "kind": "options", "title": "Control total", "buttons": [
        {"id": "bf", "label": "Activar", "tool": "app_settings",
         "args": {"action": "set", "changes": {"full_control": True}}, "show": "Cambiará: full_control → True"}]}
    conv_id, mid = _card_message(client, cfg, tmp, [card])
    h = auth(cfg)
    r = client.post("/api/chat/card-action", headers=h,
                    json={"message_id": mid, "card_id": "fc1", "button_id": "bf"})
    j = r.json()
    assert r.status_code == 200 and j.get("confirm_required") and "seguridad" in (j.get("what") or "")
    data = client.get(f"/api/conversations/{conv_id}", headers=h).json()
    assert not data["messages"][-1]["meta"]["option_cards"][0].get("chosen")   # aún no elegida
    r2 = client.post("/api/chat/card-action", headers=h,
                     json={"message_id": mid, "card_id": "fc1", "button_id": "bf", "confirm": True})
    assert r2.status_code == 200 and r2.json()["ok"] is True


def test_card_failed_action_does_not_lock_the_card(env):
    """Si la acción falla (p. ej. usar un modelo que no está descargado), la tarjeta NO queda elegida."""
    client, cfg, home, tmp = env
    card = {"id": "u1", "kind": "models", "title": "no-existe.gguf", "buttons": [
        {"id": "bu", "label": "Usar en esta conversación", "tool": "manage_models",
         "args": {"action": "use", "model": "no-existe-Q4_K_M.gguf", "scope": "conversation"}}]}
    conv_id, mid = _card_message(client, cfg, tmp, [card])
    h = auth(cfg)
    r = client.post("/api/chat/card-action", headers=h,
                    json={"message_id": mid, "card_id": "u1", "button_id": "bu"})
    assert r.status_code == 400
    data = client.get(f"/api/conversations/{conv_id}", headers=h).json()
    assert not data["messages"][-1]["meta"]["option_cards"][0].get("chosen")


def test_catalog_card_not_downloaded_has_no_default_button(env):
    """Un modelo sin descargar sólo ofrece Descargar y Ver ficha (no «Poner por defecto», que fallaría)."""
    client, cfg, home, tmp = env
    ctx = _ctx(cfg, agent=True)
    card = ctx._catalog_card(_catalog_model(cfg), downloaded=False)
    labels = [b["label"] for b in card["buttons"]]
    assert labels == ["Descargar", "Ver ficha"]
