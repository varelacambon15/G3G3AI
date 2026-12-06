"""Pruebas de los extras de escritorio con dobles (sin pystray/pynput/winotify/mss reales)."""
from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest


@pytest.fixture()
def de():
    from g3g3ai import desktop_extras
    return desktop_extras


# --- Bandeja -------------------------------------------------------------------------
class _MenuItem:
    def __init__(self, text, action=None, default=False):
        self.text, self.action, self.default = text, action, default


class _Menu:
    SEPARATOR = object()

    def __init__(self, *items):
        self.items = items


def test_tray_menu_has_expected_entries(de):
    cfg = {"desktop_quick_hotkey": "ctrl+alt+space", "desktop_actions_hotkey": "ctrl+alt+r",
           "desktop_capture_hotkey": "ctrl+alt+p", "desktop_open_at_login": False,
           "desktop_notifications": True, "close_to_tray": True}
    extras = de.DesktopExtras(cfg, "http://127.0.0.1:8800")
    fake = SimpleNamespace(MenuItem=_MenuItem, Menu=_Menu)
    menu = extras._tray_menu(fake)
    labels = []
    for item in menu.items:
        if item is _Menu.SEPARATOR:
            continue
        labels.append(item.text() if callable(item.text) else item.text)
    assert "Abrir G3" in labels
    assert "Pregunta rápida (Ctrl+Alt+Espacio)" in labels
    assert "Nueva conversación" in labels
    assert "Pausar tareas programadas" in labels
    assert "Salir" in labels


# --- Atajos --------------------------------------------------------------------------
class _FakeHotKeys:
    instances = []

    def __init__(self, mapping):
        self.mapping = mapping
        self.started = self.stopped = False
        _FakeHotKeys.instances.append(self)

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True


def test_hotkey_parse_and_change(de):
    assert de.pynput_combo("ctrl+alt+space") == "<ctrl>+<alt>+<space>"
    assert de.pynput_combo("Ctrl + Alt + R") == "<ctrl>+<alt>+r"
    with pytest.raises(ValueError):
        de.pynput_combo("ctrl+tecla-rara")

    _FakeHotKeys.instances = []
    backend = SimpleNamespace(GlobalHotKeys=_FakeHotKeys)
    manager = de.HotkeyManager(backend=backend)
    assert manager.register({"ctrl+alt+space": lambda: None})
    first = _FakeHotKeys.instances[-1]
    assert first.started and "<ctrl>+<alt>+<space>" in first.mapping
    assert manager.register({"ctrl+alt+r": lambda: None})
    assert first.stopped
    second = _FakeHotKeys.instances[-1]
    assert second is not first and "<ctrl>+<alt>+r" in second.mapping
    manager.stop()
    assert second.stopped


def test_hotkey_manager_reports_bad_combo(de):
    manager = de.HotkeyManager(backend=SimpleNamespace(GlobalHotKeys=_FakeHotKeys))
    assert not manager.register({"ctrl+tecla-rara": lambda: None})
    assert manager.errors
    assert manager.register({})


# --- Arranque con Windows ------------------------------------------------------------
class _FakeKey:
    def __init__(self, registry):
        self.registry = registry

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakeRegistry:
    HKEY_CURRENT_USER = "HKCU"
    REG_SZ = 1
    KEY_SET_VALUE = 2

    def __init__(self):
        self.values = {}
        self.path = None

    def CreateKey(self, root, path):
        assert root == self.HKEY_CURRENT_USER
        self.path = path
        return _FakeKey(self)

    def OpenKey(self, root, path, *args):
        self.path = path
        return _FakeKey(self)

    def SetValueEx(self, key, name, reserved, kind, value):
        self.values[name] = value

    def DeleteValue(self, key, name):
        if name not in self.values:
            raise FileNotFoundError(name)
        del self.values[name]


def test_run_key_written_and_removed(de):
    reg = _FakeRegistry()
    assert de.set_run_at_login(True, command='"C:\\G3.exe" --tray', registry=reg)
    assert reg.path == de.RUN_PATH
    assert reg.values[de.RUN_VALUE] == '"C:\\G3.exe" --tray'
    assert de.set_run_at_login(False, registry=reg)
    assert de.RUN_VALUE not in reg.values
    # Borrar una clave que ya no está tampoco falla.
    assert de.set_run_at_login(False, registry=reg)
    # Migración: si la versión antigua dejó su valor «G3G3AI», activar el nuevo lo borra (sin duplicar)
    reg.values["G3G3AI"] = '"C:\\G3G3AI.exe" --tray'
    assert de.set_run_at_login(True, command='"C:\\G3.exe" --tray', registry=reg)
    assert "G3G3AI" not in reg.values and reg.values[de.RUN_VALUE] == '"C:\\G3.exe" --tray'
    assert de.set_run_at_login(False, registry=reg)
    assert "G3G3AI" not in reg.values and de.RUN_VALUE not in reg.values


# --- Portapapeles / selección --------------------------------------------------------
class _Clip:
    def __init__(self, value=""):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value
        return True


def test_replace_selection_restores_clipboard(de):
    clip = _Clip("lo que había")
    events = []

    def focus():
        events.append(("focus", clip.value))

    def paste():
        events.append(("paste", clip.value))

    assert de.replace_selection_text("respuesta", clip, paste=paste, focus=focus, delay=0)
    assert ("paste", "respuesta") in events
    assert clip.value == "lo que había"


def test_capture_selection_restores_clipboard(de):
    clip = _Clip("lo que había")

    def copy():
        clip.set("texto seleccionado")

    assert de.capture_selected_text(clip, copy=copy, delay=0) == "texto seleccionado"
    assert clip.value == "lo que había"


def test_parse_quick_actions(de):
    acts = de.parse_quick_actions(["Corregir = Corrige esto", {"label": "Resumir", "prompt": "Resume"}])
    assert acts[0] == {"label": "Corregir", "prompt": "Corrige esto"}
    assert acts[1]["label"] == "Resumir"
    assert de.parse_quick_actions(None) == []


class _FakeWindow:
    def __init__(self):
        self.events = SimpleNamespace(closed=_AddOnly())
        self.shown = self.destroyed = False

    def show(self):
        self.shown = True

    def destroy(self):
        self.destroyed = True


class _AddOnly:
    def __iadd__(self, other):
        return self


def test_open_quick_uses_token_only_when_kept(de, monkeypatch):
    created = []

    def create_window(title, url, **kwargs):
        created.append({"title": title, "url": url, **kwargs})
        return _FakeWindow()

    monkeypatch.setitem(sys.modules, "webview", SimpleNamespace(create_window=create_window))
    cfg = {"desktop_quick_hotkey": "ctrl+alt+space", "desktop_actions_hotkey": "ctrl+alt+r",
           "desktop_capture_hotkey": "ctrl+alt+p", "desktop_open_at_login": False,
           "desktop_notifications": True, "close_to_tray": True}
    extras = de.DesktopExtras(cfg, "http://127.0.0.1:8800")
    extras._selection = {"token": "", "text": "texto seleccionado"}
    assert extras.open_quick("quick", remember=False, keep_selection=True)
    url = created[-1]["url"]
    assert "/quick?" in url and "token=" in url and "mode=quick" in url
    assert created[-1]["on_top"] is True and created[-1]["frameless"] is True

    # Una apertura desde la bandeja no arrastra la selección anterior.
    assert extras.open_quick("quick", remember=False)
    assert "token=" not in created[-1]["url"]
    assert extras.selection_text("cualquiera") == ""


# --- Endpoints del servidor sin la app de escritorio ---------------------------------
@pytest.fixture()
def app_client(tmp_path, monkeypatch):
    monkeypatch.setenv("G3G3AI_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("G3G3AI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("G3G3AI_NO_UPDATE_CHECK", "1")
    for name in [m for m in sys.modules if m.startswith("g3g3ai")]:
        del sys.modules[name]
    from fastapi.testclient import TestClient
    from g3g3ai.config import Config
    from g3g3ai.server import create_app

    home = tmp_path / "home"
    home.mkdir()
    cfg = Config(tmp_path / "cfg" / "config.json")
    cfg.data.update({"file_roots": [str(home)], "write_roots": [str(home)],
                     "models_dir": str(tmp_path / "models"), "localhost_without_token": False})
    cfg.save()
    app = create_app(cfg)
    with TestClient(app) as client:
        yield client, cfg, app


def _headers(cfg):
    return {"Authorization": f"Bearer {cfg['token']}"}


def test_notify_noop_without_desktop(app_client):
    client, cfg, app = app_client
    h = _headers(cfg)
    r = client.post("/api/notify", headers=h, json={"title": "Hola", "body": "Texto"})
    assert r.status_code == 200
    assert r.json() == {"ok": False, "desktop": False}

    calls = []
    app.state.notifier = lambda title, body, cid=None: calls.append((title, body, cid))
    r = client.post("/api/notify", headers=h, json={"title": "Hola", "body": "Texto", "cid": "c1"})
    assert r.status_code == 200 and r.json()["ok"] is True
    assert calls == [("Hola", "Texto", "c1")]


def test_quick_page_and_actions(app_client):
    client, cfg, _ = app_client
    h = _headers(cfg)
    page = client.get("/quick", headers=h)
    assert page.status_code == 200
    assert "/static/js/quick.js" in page.text
    js = client.get("/static/js/quick.js", headers=h)
    assert js.status_code == 200
    assert "/api/chat" in js.text
    actions = client.get("/api/quick/actions", headers=h).json()["actions"]
    labels = [a["label"] for a in actions]
    assert "Corregir" in labels and "Responder a este correo" in labels
