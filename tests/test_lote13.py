"""Lote 13: correcciones del chat tras la auditoría (A1, A2, A3/B1, M1–M6, B2–B4, U9)."""
from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

import pytest

from test_app import auth, env, free_port, load_model, sse  # noqa: F401  (fixture y ayudantes compartidos)


def _wait_until(fn, timeout: float = 10.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.05)
    return False


def _slow_chat(client, h, cid: str | None = None, message: str = "respuesta lenta de prueba"):
    """Lanza un chat lento en un hilo y devuelve (hilo, eventos, errores)."""
    events: list[dict] = []
    errors: list[BaseException] = []
    body = {"message": message}
    if cid:
        body["conversation_id"] = cid

    def run():
        try:
            with client.stream("POST", "/api/chat", headers=h, json=body) as r:
                for line in r.iter_lines():
                    if line.startswith("data:"):
                        events.append(json.loads(line[5:]))
        except BaseException as e:  # noqa: BLE001  (el hilo falla, el test lo comprueba)
            errors.append(e)

    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t, events, errors


def test_delete_conversation_cancels_its_run(env):
    """A1: borrar con una respuesta en curso la cancela sin error de clave ajena ni evento de error."""
    client, cfg, *_ = env
    h = auth(cfg)
    load_model(client, h)
    cid = client.post("/api/conversations", headers=h, json={}).json()["id"]
    db = client.app.state.db
    t, events, errors = _slow_chat(client, h, cid)
    assert _wait_until(lambda: any(e.get("type") == "content" for e in events)), events

    assert client.delete(f"/api/conversations/{cid}", headers=h).status_code == 200
    t.join(timeout=10)
    assert not t.is_alive() and not errors, errors
    assert not any(e.get("type") == "error" for e in events), events
    assert db.get_conversation(cid) is None


@pytest.fixture()
def live_server(tmp_path, monkeypatch):
    """Servidor uvicorn real con su propia app: el TestClient entrega el cuerpo del stream de golpe al
    cerrarlo (todos los eventos llegan a la vez), así que el «stop» llega siempre tarde y el flujo de
    cancelación no se puede reproducir contra él (daba ok:false aunque el producto cancele bien)."""
    monkeypatch.setenv("G3G3AI_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("G3G3AI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("G3G3AI_NO_UPDATE_CHECK", "1")
    for m in [m for m in sys.modules if m.startswith("g3g3ai")]:
        del sys.modules[m]
    import uvicorn
    from g3g3ai.config import Config
    from g3g3ai.server import create_app

    home = tmp_path / "home"
    (home / "docs").mkdir(parents=True)
    models = tmp_path / "models" / "org__repo"
    models.mkdir(parents=True)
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
    cfg.data.update({"file_roots": [str(home)], "write_roots": [str(home)], "models_dir": str(tmp_path / "models"),
                     "llama_server_path": str(fake), "llama_port": free_port(), "autoload_last_model": False,
                     "localhost_without_token": False, "agent_profile": "standard"})
    cfg.save()
    port = free_port()
    app = create_app(cfg)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.1)
    import httpx
    with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=30) as client:
        yield client, cfg, app
    server.should_exit = True
    t.join(timeout=10)


def test_stop_ends_in_done_without_generator_error(live_server):
    """A2: parar nunca emite «aclose(): asynchronous generator is already running» ni error; queda done/stopped.

    Contra un servidor uvicorn real: con TestClient el cuerpo llega entero al final y el stop siempre
    llega tarde (ok:false). Contra servidor real el primer content llega en décimas y el stop inmediato."""
    client, cfg, app = live_server
    h = auth(cfg)
    load_model(client, h)
    cid = client.post("/api/conversations", headers=h, json={}).json()["id"]
    db = app.state.db
    t, events, errors = _slow_chat(client, h, cid)
    assert _wait_until(lambda: any(e.get("type") == "content" for e in events)), events

    assert client.post(f"/api/chat/{cid}/stop", headers=h).json()["ok"] is True
    t.join(timeout=10)
    assert not t.is_alive() and not errors, errors
    kinds = [e.get("type") for e in events]
    assert "error" not in kinds, events
    assert not any("asynchronous generator" in str(e.get("message", "")) for e in events)
    final = events[-1]
    assert final["type"] == "done" and final.get("stopped") is True, events
    # El texto parcial se guarda con la nota de corte («finish» = stopped)
    conv = db.get_conversation(cid)
    last = conv["messages"][-1]
    assert last["role"] == "assistant" and last["content"].strip()
    assert (last["meta"] or {}).get("finish") == "stopped"


def test_with_keepalive_swallows_aclose_runtime_error():
    """A2 (unidad): with_keepalive no propaga el RuntimeError de aclose() al cancelar."""
    import asyncio

    from g3g3ai.server import with_keepalive

    class Gen:
        def __aiter__(self):
            return self

        async def __anext__(self):
            await asyncio.sleep(3600)

        async def aclose(self):
            raise RuntimeError("aclose(): asynchronous generator is already running")

    async def main():
        async def consume():
            async for _ in with_keepalive(Gen(), every=0.01):
                pass

        task = asyncio.create_task(consume())
        await asyncio.sleep(0.05)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(main())


def test_fork_and_branch_validate_the_body(env):
    """A3/B1: fork/branch responden 400 en español si falta el dato (antes: 500)."""
    client, cfg, *_ = env
    h = auth(cfg)
    cid = client.post("/api/conversations", headers=h, json={}).json()["id"]
    r = client.post(f"/api/conversations/{cid}/fork", headers=h, json={})
    assert r.status_code == 400 and "Falta message_id" in r.json()["detail"]
    r = client.post(f"/api/conversations/{cid}/branch", headers=h, json={})
    assert r.status_code == 400 and "Falta position" in r.json()["detail"]
    assert client.post("/api/conversations/no-existe/fork", headers=h,
                       json={"message_id": 1}).status_code == 404


def test_rewind_discards_branches_of_dropped_positions(env):
    """M1: volver atrás borra las ramas de las posiciones descartadas (y las huérfanas)."""
    client, cfg, *_ = env
    h = auth(cfg)
    db = client.app.state.db
    cid = client.post("/api/conversations", headers=h, json={}).json()["id"]
    db.add_message(cid, "user", "uno")
    db.add_message(cid, "assistant", "eco uno")
    m3 = db.add_message(cid, "user", "dos")
    db.add_message(cid, "assistant", "eco dos")

    # Editar/regenerar guarda el final como rama (posición 2): sigue viva
    client.post(f"/api/conversations/{cid}/fork", headers=h, json={"message_id": m3})
    conv = client.get(f"/api/conversations/{cid}", headers=h).json()
    assert conv["branches"] == {"2": {"n": 1, "i": -1}}, conv["branches"]

    db.add_message(cid, "user", "tres")
    db.add_message(cid, "assistant", "eco tres")
    assert client.get(f"/api/conversations/{cid}", headers=h).json()["branches"] == {"2": {"n": 2, "i": 1}}
    # Volver al mensaje «dos» con truncado: las posiciones 2+ ya no existen
    assert client.post(f"/api/conversations/{cid}/restore", headers=h,
                       json={"id": m3, "truncate": True}).status_code == 200
    conv = client.get(f"/api/conversations/{cid}", headers=h).json()
    assert [m["content"] for m in conv["messages"]] == ["uno", "eco uno"]
    assert conv["branches"] == {}
    # La rama vieja no puede volver a aparecer al escribir de nuevo
    db.add_message(cid, "user", "nuevo")
    assert client.get(f"/api/conversations/{cid}", headers=h).json()["branches"] == {}


def test_message_size_limit(env):
    """B2: un mensaje de más de 200 000 caracteres se rechaza con un aviso claro en español."""
    client, cfg, *_ = env
    h = auth(cfg)
    r = client.post("/api/chat", headers=h, json={"message": "x" * 200_001})
    assert r.status_code == 400
    assert "demasiado largo" in r.json()["detail"] and "200.000" in r.json()["detail"]


def test_temp_chats_are_pruned_by_last_activity_and_streaming_markers_cleared(env):
    """M3/B5: poda de temporales por última actividad (sin run vivo) y limpieza de meta.streaming huérfano."""
    client, cfg, *_ = env
    db = client.app.state.db
    viejo = db.create_conversation(kind="temp")["id"]
    nuevo = db.create_conversation(kind="temp")["id"]
    db.add_message(viejo, "user", "viejo")
    db._q("UPDATE conversations SET updated=? WHERE id=?", (time.time() - 7200, viejo))
    # El que tiene una generación en curso no se poda
    assert db.prune_temp(3600, skip={nuevo}) == 1
    assert db.get_conversation(viejo) is None and db.get_conversation(nuevo) is not None

    mid = db.add_message(nuevo, "assistant", "a medias", meta={"streaming": {"text": "a medias"}})
    assert db.clear_streaming() == 1
    meta = db.get_conversation(nuevo)["messages"][-1]["meta"]
    assert "streaming" not in meta and mid


def test_compare_one_streams_per_panel(env):
    """M4: cada panel de «Comparar» tiene su petición SSE y su resultado, cancelable por separado."""
    client, cfg, *_ = env
    h = auth(cfg)
    load_model(client, h)
    cid = client.post("/api/conversations", headers=h, json={}).json()["id"]
    client.app.state.db.add_message(cid, "user", "pregunta para comparar")

    r = client.post("/api/chat/compare/one", headers=h, json={"conversation_id": cid, "model": "local::local"})
    assert r.status_code == 200, r.text
    evs = sse(r)
    assert any(e["type"] == "delta" and e.get("text") for e in evs), evs
    done = next(e for e in evs if e["type"] == "done")
    assert done["result"]["text"].strip() and done["result"]["elapsed"] >= 0
    assert client.post("/api/chat/compare/one", headers=h,
                       json={"conversation_id": cid, "model": ""}).status_code == 400


def test_resume_starts_with_the_accumulated_text(env):
    """M5: al engancharse a un run en curso, lo primero es el texto acumulado (no se pierde el principio)."""
    client, cfg, *_ = env
    h = auth(cfg)
    load_model(client, h)
    cid = client.post("/api/conversations", headers=h, json={}).json()["id"]
    t, events, errors = _slow_chat(client, h, cid)
    assert _wait_until(lambda: sum(len(e.get("text", "")) for e in events if e.get("type") == "content") > 0)
    r = client.get(f"/api/chat/{cid}/stream?after=0", headers=h)
    t.join(timeout=10)
    evs = sse(r)
    resume = next((i for i, e in enumerate(evs) if e["type"] == "resume"), -1)
    assert resume >= 0 and evs[resume]["text"].strip(), evs[:4]
    assert all(e["type"] != "content" for e in evs[:resume])
    assert not errors


def test_main_reconfigures_console_encoding(monkeypatch):
    """B3: en consolas cp1252 la salida no mata el proceso por caracteres no representables."""
    from g3g3ai import __main__ as cli

    calls = []

    class Fake:
        def reconfigure(self, **kw):
            calls.append(kw)

    monkeypatch.setattr(sys, "stdout", Fake())
    monkeypatch.setattr(sys, "stderr", Fake())
    cli._prepare_console()
    assert calls == [{"errors": "replace"}, {"errors": "replace"}]


@pytest.fixture()
def live(tmp_path, monkeypatch):
    """Servidor real (como test_ui) para probar el cliente con un navegador."""
    import socket

    monkeypatch.setenv("G3G3AI_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("G3G3AI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("G3G3AI_NO_UPDATE_CHECK", "1")
    for m in [m for m in sys.modules if m.startswith("g3g3ai")]:
        del sys.modules[m]
    import uvicorn
    from g3g3ai.config import Config
    from g3g3ai.server import create_app

    def free_port() -> int:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]

    home = tmp_path / "home"; home.mkdir()
    cfg = Config(tmp_path / "cfg" / "config.json")
    cfg.data.update({"file_roots": [str(home)], "write_roots": [str(home)], "autoload_last_model": False,
                     "localhost_without_token": False, "onboarded": True})
    cfg.save()
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(create_app(cfg), host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.1)
    yield f"http://127.0.0.1:{port}", cfg
    server.should_exit = True
    t.join(timeout=10)


def test_ui_send_failure_keeps_text_and_provider_errors_readable(live):
    """M2/M6: un 400 devuelve el texto al cuadro y los errores de proveedor se traducen (detalle aparte)."""
    playwright_sync = pytest.importorskip("playwright.sync_api")
    base, cfg = live
    with playwright_sync.sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except Exception:  # noqa: BLE001
            pytest.skip("No hay navegador de Playwright instalado")
        page = browser.new_context(viewport={"width": 1200, "height": 800}).new_page()
        page.goto(f"{base}/?token={cfg['token']}")
        page.wait_for_selector("#input")

        errs = page.evaluate("""() => ["HTTP 401: {\\"error\\":{\\"message\\":\\"Invalid API key\\"}}",
            "HTTP 404: model not found", "HTTP 429: rate limit", "timeout de 60 s"].map(providerErrorText)""")
        assert errs == ["La clave no es válida", "La dirección (URL base) o el modelo no existe",
                        "Sin cupo ahora: reintenta en un rato", "El proveedor no responde"], errs

        page.evaluate("""async () => { await send("este texto no se debe perder", ["C:/no/existe/archivo.txt"]); }""")
        page.wait_for_selector("#chat-error", timeout=8000)
        assert page.input_value("#input") == "este texto no se debe perder"
        assert page.evaluate("S.attachments.some((a) => a.path.endsWith('archivo.txt'))") is True

        # U9: borrar deja 5 s para deshacer (y no se pierde lo escrito)
        cid = page.evaluate("""async () => (await (await fetch('/api/conversations', {method: 'POST',
            headers: {'Content-Type': 'application/json'}, body: '{}'})).json()).id""")
        page.evaluate("(cid) => { convCache.push({id: cid, title: 'Prueba'}); deleteConversation({id: cid, title: 'Prueba'}); }", cid)
        assert page.evaluate("(cid) => PENDING_DELETE.has(cid)", cid) is True
        page.click("#toast .toast-undo button")
        page.wait_for_timeout(300)
        assert page.evaluate("""async (cid) => (await fetch('/api/conversations/' + cid)).ok""", cid) is True

        # B4: al borrar de verdad se limpia la cola guardada de esa conversación
        page.evaluate("""(cid) => {
            localStorage.setItem('g3:queue:' + cid, JSON.stringify([{id: 'q1', text: 'pendiente', att: [], conv: cid}]));
            deleteConversation({id: cid, title: 'Prueba'});
            deleteConversationNow(cid);
        }""", cid)
        page.wait_for_timeout(400)
        assert page.evaluate("(cid) => localStorage.getItem('g3:queue:' + cid)", cid) is None
        browser.close()
