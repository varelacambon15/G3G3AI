"""Lote 18: comodidad de uso diario.

- Paginación de GET /api/conversations/{cid} (?limit= y ?before=) para conversaciones largas.
- Interfaz (Playwright): buscador de Ajustes con resaltado, chuleta de atajos (Ctrl+/),
  borrador por conversación y apertura instantánea de una conversación de 600 mensajes.

Se omite si Playwright o el navegador no están instalados (pip install playwright && playwright install chromium).
"""
from __future__ import annotations

import socket
import sys
import threading
import time
from pathlib import Path

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """Servidor de prueba (TestClient) con aislamiento de carpetas, como en el lote 16."""
    monkeypatch.setenv("G3G3AI_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("G3G3AI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("G3G3AI_NO_UPDATE_CHECK", "1")
    for m in [m for m in sys.modules if m.startswith("g3g3ai")]:
        del sys.modules[m]
    from fastapi.testclient import TestClient
    from g3g3ai.config import Config
    from g3g3ai.server import create_app

    home = tmp_path / "home"; home.mkdir()
    cfg = Config(tmp_path / "cfg" / "config.json")
    cfg.data.update({"file_roots": [str(home)], "write_roots": [str(home)], "models_dir": str(tmp_path / "models"),
                     "llama_server_path": "", "llama_port": free_port(), "autoload_last_model": False,
                     "localhost_without_token": False})
    cfg.save()
    app = create_app(cfg)
    with TestClient(app) as c:
        c.home = home
        c.tmp = tmp_path
        c.cfg = cfg
        c.data_dir = tmp_path / "data"
        yield c


def auth(cfg) -> dict:
    return {"Authorization": f"Bearer {cfg['token']}"}


def seed_conversation(data_dir: Path, n: int, title: str = "Conversación larga") -> str:
    """Crea una conversación con n mensajes de prueba y devuelve su id."""
    from g3g3ai.db import DB

    db = DB(data_dir / "g3g3ai.db")
    conv = db.create_conversation(title)
    for i in range(n):
        db.add_message(conv["id"], "user" if i % 2 == 0 else "assistant",
                       f"mensaje {i}: " + "texto de relleno para que la meta pese " * 3)
    return conv["id"]


# --- Paginación de la API ---------------------------------------------------------------------------
def test_conversation_pagination_window(client):
    cid = seed_conversation(client.data_dir, 60)
    r = client.get(f"/api/conversations/{cid}?limit=40", headers=auth(client.cfg))
    assert r.status_code == 200
    c = r.json()
    assert c["total"] == 60
    assert len(c["messages"]) == 40
    assert c["offset"] == 20 and c["has_more"] is True
    assert [m["id"] for m in c["messages"]] == sorted(m["id"] for m in c["messages"])
    ids = {m["id"] for m in c["messages"]}
    todos = client.get(f"/api/conversations/{cid}", headers=auth(client.cfg)).json()["messages"]
    assert ids == {m["id"] for m in todos[-40:]}            # la ventana son los últimos 40


def test_conversation_pagination_before(client):
    cid = seed_conversation(client.data_dir, 60)
    todos = client.get(f"/api/conversations/{cid}", headers=auth(client.cfg)).json()["messages"]
    corte = todos[30]["id"]                                  # ventana que termina (exclusivo) en el 30
    r = client.get(f"/api/conversations/{cid}?limit=10&before={corte}", headers=auth(client.cfg))
    c = r.json()
    assert len(c["messages"]) == 10
    assert c["offset"] == 20 and c["has_more"] is True
    assert all(m["id"] < corte for m in c["messages"])
    assert {m["id"] for m in c["messages"]} == {m["id"] for m in todos[20:30]}
    # Sin límite (como antes del lote): se devuelve la conversación completa
    completa = client.get(f"/api/conversations/{cid}", headers=auth(client.cfg)).json()
    assert completa["total"] == 60 and len(completa["messages"]) == 60
    assert completa["offset"] == 0 and completa["has_more"] is False


def test_conversation_pagination_unknown(client):
    assert client.get("/api/conversations/noexiste", headers=auth(client.cfg)).status_code == 404


# --- Interfaz (Playwright) --------------------------------------------------------------------------
GROUP_VIEWS = {"settings": "config", "files": "library", "tasks": "automate"}


def goto(page, view):
    if view in GROUP_VIEWS:
        page.click(f"[data-view={GROUP_VIEWS[view]}]")
    page.click(f"[data-view={view}]")


def launch(p, **kw):
    import os
    try:
        return p.chromium.launch(**kw)
    except Exception:  # noqa: BLE001  (sin el navegador de esta versión de Playwright)
        exe = os.environ.get("G3G3AI_CHROMIUM") or "/opt/pw-browsers/chromium"
        if exe and Path(exe).exists():
            return p.chromium.launch(executable_path=exe, **kw)
        pytest.skip("No hay navegador de Playwright instalado")


@pytest.fixture()
def live(tmp_path, monkeypatch):
    """Servidor real en un hilo (uvicorn), como en test_ui.py."""
    monkeypatch.setenv("G3G3AI_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("G3G3AI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("G3G3AI_NO_UPDATE_CHECK", "1")
    for m in [m for m in sys.modules if m.startswith("g3g3ai")]:
        del sys.modules[m]
    import uvicorn
    from g3g3ai.config import Config
    from g3g3ai.server import create_app

    home = tmp_path / "home"; home.mkdir()
    cfg = Config(tmp_path / "cfg" / "config.json")
    cfg.data.update({"file_roots": [str(home)], "write_roots": [str(home)], "models_dir": str(tmp_path / "models"),
                     "llama_server_path": "", "llama_port": free_port(), "autoload_last_model": False,
                     "onboarded": True})
    cfg.save()
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(create_app(cfg), host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.1)
    yield f"http://127.0.0.1:{port}", cfg, tmp_path / "data"
    server.should_exit = True
    t.join(timeout=10)


def open_ui(page_factory, base, cfg):
    browser = page_factory
    page = browser.new_context(viewport={"width": 1280, "height": 800}).new_page()
    page.goto(f"{base}/?token={cfg['token']}")
    page.wait_for_selector("#input", timeout=15000)
    return page


def test_buscador_ajustes_filtra_y_resalta(live):
    base, cfg, _ = live
    with playwright_sync.sync_playwright() as p:
        page = open_ui(launch(p), base, cfg)
        goto(page, "settings")
        page.wait_for_selector("#settings-form", state="visible", timeout=5000)
        page.click("#settings-tabs [data-stab=models]")      # la temperatura vive en «Modelos y proveedores»
        page.wait_for_selector("#settings-form [name=temperature]", state="visible", timeout=5000)
        page.fill("#settings-search", "puerto")
        page.wait_for_selector("#settings-form [name=port]", state="visible", timeout=5000)
        assert not page.is_visible("#settings-form [name=temperature]")
        marks = page.eval_on_selector_all("#view-settings mark[data-hl]", "els => els.map(e => e.textContent)")
        assert marks and any("uerto" in m.lower() for m in marks), marks
        # Esc limpia la búsqueda y restaura la pestaña
        page.press("#settings-search", "Escape")
        assert page.input_value("#settings-search") == ""
        assert page.is_visible("#settings-form [name=temperature]")
        assert page.eval_on_selector_all("#view-settings mark[data-hl]", "els => els.length") == 0


def test_chuleta_atajos_ctrl_barra(live):
    base, cfg, _ = live
    with playwright_sync.sync_playwright() as p:
        page = open_ui(launch(p), base, cfg)
        page.keyboard.press("Control+Slash")
        page.wait_for_selector("#shortcuts-dlg[open]", timeout=3000)
        assert page.is_visible("#shortcuts-dlg >> text=Copiar la última respuesta")
        assert page.is_visible("#shortcuts-dlg >> text=Buscar todo: conversaciones, acciones y ajustes")
        page.keyboard.press("Escape")
        page.wait_for_selector("#shortcuts-dlg", state="detached", timeout=3000)
        # También desde el menú ⋯
        page.click("#top-menu-btn")
        page.click("#top-shortcuts")
        page.wait_for_selector("#shortcuts-dlg[open]", timeout=3000)
        page.click("#shortcuts-dlg button.primary")
        page.wait_for_selector("#shortcuts-dlg", state="detached", timeout=3000)


def test_borrador_por_conversacion(live):
    base, cfg, data_dir = live
    cid = seed_conversation(data_dir, 2, title="Con borrador")
    with playwright_sync.sync_playwright() as p:
        page = open_ui(launch(p), base, cfg)
        page.fill("#input", "borrador que debe recordarse")
        # Abrir otra conversación: el cuadro queda vacío…
        page.click(f'.conv-item[data-id="{cid}"]')
        page.wait_for_selector("#messages .msg.user", timeout=5000)
        assert page.input_value("#input") == ""
        # …y al volver a una conversación nueva, el borrador vuelve
        page.click("#new-chat")
        assert page.input_value("#input") == "borrador que debe recordarse"


def test_conversacion_600_mensajes_abre_en_menos_de_un_segundo(live):
    base, cfg, data_dir = live
    cid = seed_conversation(data_dir, 600)
    with playwright_sync.sync_playwright() as p:
        page = open_ui(launch(p), base, cfg)
        # Sesión ya establecida: el enlace profundo va en el hash («#c=id»), porque al entrar con
        # «?token=» la aplicación limpia la query (y el hash) antes de leerlo.
        t0 = time.perf_counter()
        page.goto(f"{base}/#c={cid}")
        page.wait_for_selector("#messages .msg", timeout=10000)
        elapsed = time.perf_counter() - t0
        n = page.eval_on_selector_all("#messages .msg", "els => els.length")
        assert n <= 45, f"se pintaron {n} mensajes: debería pintarse sólo una ventana"   # ventana, no todo
        assert page.is_visible(".load-older") and "560" in page.text_content(".load-older")
        # Al pulsar «Ver anteriores» llegan los del servidor (paginación real, no del caché)
        page.click(".load-older")
        page.wait_for_function("document.querySelectorAll('#messages .msg').length >= 80", timeout=20000)   # runner de CI compartido/lento: la aserción dura es la de <1 s de apertura, no esta espera
        print(f"\nApertura de 600 mensajes: {elapsed * 1000:.0f} ms ({n} mensajes pintados)")
        assert elapsed < 1.0, f"la conversación tardó {elapsed:.2f} s en abrirse"
