"""Extras de la app de escritorio de Windows: bandeja, atajos globales, ventana rápida,
captura de pantalla y avisos nativos.

Se carga SÓLO desde `desktop.py`. Todo va envuelto para que un fallo (sin bandeja, atajo ocupado,
sin permisos, sin winotify…) se registre y no impida arrancar. En el servidor, Android o los tests
normales este módulo no se importa; los tests propios usan dobles.
"""
from __future__ import annotations

import importlib
import json
import logging
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Callable
from urllib.parse import quote, urlencode

from fastapi import Request

from .config import parse_quick_actions  # noqa: F401  (se reexporta para los tests y la ventana rápida)

log = logging.getLogger("g3g3ai.desktop")

APP_ID = "G3G3AI.Desktop"
RUN_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "G3"
RUN_VALUE_OLD = "G3G3AI"  # valor usado por versiones anteriores; se migra al arrancar
IS_WINDOWS = sys.platform == "win32"

# Cómo se escribe cada tecla especial para pynput.
_PYNPUT_KEYS = {
    "ctrl": "<ctrl>", "control": "<ctrl>", "alt": "<alt>", "option": "<alt>",
    "shift": "<shift>", "win": "<cmd>", "super": "<cmd>", "cmd": "<cmd>",
    "space": "<space>", "espacio": "<space>", "tab": "<tab>", "enter": "<enter>",
    "intro": "<enter>", "esc": "<esc>", "escape": "<esc>", "backspace": "<backspace>",
    "delete": "<delete>", "supr": "<delete>", "home": "<home>", "end": "<end>",
    "pageup": "<page_up>", "pagedown": "<page_down>", "up": "<up>", "down": "<down>",
    "left": "<left>", "right": "<right>", "insert": "<insert>", "menu": "<menu>",
}


def pynput_combo(combo: str) -> str:
    """«ctrl+alt+space» → «<ctrl>+<alt>+<space>» (sintaxis de pynput)."""
    parts = [p.strip().lower() for p in str(combo or "").split("+") if p.strip()]
    if not parts:
        raise ValueError("Atajo vacío")
    out = []
    for p in parts:
        if p in _PYNPUT_KEYS:
            out.append(_PYNPUT_KEYS[p])
        elif len(p) == 1:
            out.append(p)
        elif p.startswith("f") and p[1:].isdigit() and 1 <= int(p[1:]) <= 24:
            out.append(f"<{p}>")
        else:
            raise ValueError(f"Tecla desconocida en el atajo: {p}")
    if not any(x.startswith("<") for x in out) and len(out) == 1:
        # Una sola tecla normal también vale como atajo.
        return out[0]
    return "+".join(out)


def pretty_hotkey(combo: str) -> str:
    """Texto legible para el menú: «Ctrl+Alt+Espacio»."""
    names = {"ctrl": "Ctrl", "control": "Ctrl", "alt": "Alt", "option": "Alt", "shift": "Shift",
             "win": "Win", "super": "Win", "cmd": "Win", "space": "Espacio", "esc": "Esc",
             "escape": "Esc", "enter": "Intro", "intro": "Intro"}
    parts = []
    for p in str(combo or "").split("+"):
        p = p.strip()
        if p:
            parts.append(names.get(p.lower(), p.upper() if len(p) == 1 else p.capitalize()))
    return "+".join(parts)


# --- Portapapeles --------------------------------------------------------------------
def clipboard_get() -> str:
    """Texto actual del portapapeles ('' si no hay o no se puede leer)."""
    try:
        import win32clipboard
        import win32con
        win32clipboard.OpenClipboard()
        try:
            if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                return win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT) or ""
            return ""
        finally:
            win32clipboard.CloseClipboard()
    except Exception:  # noqa: BLE001  (portapapeles ocupado por otra app, sin win32…)
        return ""


def clipboard_set(text: str) -> bool:
    try:
        import win32clipboard
        import win32con
        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, str(text))
            return True
        finally:
            win32clipboard.CloseClipboard()
    except Exception:  # noqa: BLE001
        return False


def capture_selected_text(clipboard, copy: Callable[[], None] | None = None,
                          delay: float = 0.18) -> str:
    """Copia la selección con Ctrl+C y devuelve su texto, restaurando el portapapeles."""
    old = clipboard.get()
    try:
        if copy:
            copy()
            if delay:
                time.sleep(delay)
        text = clipboard.get()
        return "" if text == old else text
    finally:
        clipboard.set(old)


def replace_selection_text(text: str, clipboard, paste: Callable[[], None] | None = None,
                           focus: Callable[[], None] | None = None, delay: float = 0.22) -> bool:
    """Pega `text` en la ventana activa y al terminar deja el portapapeles como estaba."""
    old = clipboard.get()
    try:
        if not clipboard.set(text):
            return False
        if focus:
            focus()
        if delay:
            time.sleep(delay)
        if paste:
            paste()
        if delay:
            time.sleep(delay)
        return True
    finally:
        clipboard.set(old)


# --- Arranque con Windows ------------------------------------------------------------
def default_run_command() -> str:
    """Comando que Windows ejecutará al iniciar sesión (siempre minimizado en la bandeja)."""
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    runner = pyw if pyw.exists() else exe
    if getattr(sys, "frozen", False):
        return f'"{exe}" --tray'
    script = Path(sys.argv[0]) if sys.argv and sys.argv[0] else None
    if script and script.suffix.lower() == ".py" and script.exists():
        return f'"{runner}" "{script}" --tray'
    root = Path(__file__).resolve().parent.parent
    return f'"{runner}" "{root / "run_desktop.py"}" --tray'


def set_run_at_login(enabled: bool, command: str | None = None, registry=None) -> bool:
    """Escribe (o borra) la clave Run de HKCU. Devuelve si el resultado es el pedido.

    Al activar borra también el valor antiguo «G3» para que no queden dos
    entradas de inicio automático (migración desde versiones anteriores).
    """
    reg = registry or importlib.import_module("winreg")

    def _borrar(valor: str) -> None:
        try:
            with reg.OpenKey(reg.HKEY_CURRENT_USER, RUN_PATH, 0, reg.KEY_SET_VALUE) as key:
                reg.DeleteValue(key, valor)
        except FileNotFoundError:
            pass
        except OSError as e:  # clave o valor inexistente
            if getattr(e, "winerror", None) not in (2, 3):
                raise

    try:
        if enabled:
            command = command or default_run_command()
            with reg.CreateKey(reg.HKEY_CURRENT_USER, RUN_PATH) as key:
                reg.SetValueEx(key, RUN_VALUE, 0, reg.REG_SZ, command)
            _borrar(RUN_VALUE_OLD)  # migración: la entrada antigua ya no hace falta
            return True
        _borrar(RUN_VALUE)
        _borrar(RUN_VALUE_OLD)
        return True
    except Exception:  # noqa: BLE001
        log.exception("No se pudo cambiar el arranque con Windows")
        return False


# --- Atajos globales -----------------------------------------------------------------
class HotkeyManager:
    """Registra un conjunto de atajos con pynput; cambiarlos detiene los anteriores."""

    def __init__(self, backend=None):
        self.backend = backend
        self._handler = None
        self.combos: dict[str, Callable[[], None]] = {}
        self.errors: list[str] = []

    def register(self, combos: dict[str, Callable[[], None]]) -> bool:
        self.stop()
        self.errors = []
        valid = {}
        for combo, callback in (combos or {}).items():
            if not str(combo or "").strip():
                continue
            try:
                valid[pynput_combo(combo)] = callback
            except ValueError as e:
                self.errors.append(str(e))
        if not valid:
            return not self.errors
        try:
            backend = self.backend or importlib.import_module("pynput.keyboard")
            handler = backend.GlobalHotKeys(valid)
            handler.start()
            self._handler = handler
            self.combos = combos
            return True
        except Exception as e:  # noqa: BLE001  (atajo ocupado, sin permisos…)
            self.errors.append(str(e))
            log.exception("No se pudieron registrar los atajos globales")
            return False

    def stop(self) -> None:
        if self._handler is not None:
            try:
                self._handler.stop()
            except Exception:  # noqa: BLE001
                pass
        self._handler = None

    def available(self) -> bool:
        return self._handler is not None


# --- Icono / ventana rápida ----------------------------------------------------------
def icon_path() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    for name in ("icon.png", "icon.ico"):
        p = base / "packaging" / name
        if p.exists():
            return p
    return base / "packaging" / "icon.png"


def _xml_text(text: str) -> str:
    """Texto seguro para el XML del aviso de Windows (los títulos pueden traer &, < o >)."""
    return (str(text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace("\x00", ""))


def _set_app_user_model_id() -> None:
    if not IS_WINDOWS:
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:  # noqa: BLE001
        pass


def _foreground_window() -> int:
    try:
        import win32gui
        return int(win32gui.GetForegroundWindow())
    except Exception:  # noqa: BLE001
        return 0


def _window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    try:
        import win32gui
        if not hwnd or not win32gui.IsWindow(hwnd) or not win32gui.IsWindowVisible(hwnd):
            return None
        if win32gui.IsIconic(hwnd):
            return None
        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        if right - left < 8 or bottom - top < 8:
            return None
        return left, top, right, bottom
    except Exception:  # noqa: BLE001
        return None


def _screen_size() -> tuple[int, int]:
    try:
        import ctypes
        user32 = ctypes.windll.user32
        return int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))
    except Exception:  # noqa: BLE001
        return 1280, 800


def _cursor_pos() -> tuple[int, int]:
    try:
        import win32gui
        return tuple(int(v) for v in win32gui.GetCursorPos())
    except Exception:  # noqa: BLE001
        w, h = _screen_size()
        return w // 2, h // 2


class QuickApi:
    """API que la página /quick puede llamar desde pywebview."""

    def __init__(self, extras: "DesktopExtras"):
        self.extras = extras

    def close_quick(self):
        self.extras.close_quick()
        return True

    def open_in_app(self, cid: str = ""):
        self.extras.open_in_app(str(cid or ""))
        return True

    def replace_selection(self, text: str = "", token: str = ""):
        return self.extras.replace_selection(str(text or ""), str(token or ""))

    def capture(self, mode: str = "window", ocr: bool = False):
        return self.extras.capture(mode=mode, run_ocr=bool(ocr))

    def selection(self):
        return self.extras.selection_text()


def is_local_request(request) -> bool:
    """¿La petición viene del propio equipo? (las acciones sobre el escritorio y el portapapeles sólo valen así)."""
    host = request.client.host if getattr(request, "client", None) else ""
    return host in ("127.0.0.1", "::1", "localhost", "testclient")


class DesktopExtras:
    def __init__(self, cfg, url: str, app=None):
        self.cfg, self.url, self.app = cfg, str(url).rstrip("/") + "/", app
        self.main_window = None
        self.quick_window = None
        self.tray_icon = None
        self.hotkeys = HotkeyManager()
        self._selection = {"token": "", "text": ""}
        self._target_hwnd = 0
        self._keyboard = None
        self._stopping = threading.Event()
        self._quitting = False
        self._watcher = None
        self._last_settings: tuple | None = None
        self._last_errors: list[str] = []
        self.started = False

    # --- Ciclo de vida -------------------------------------------------------------
    def attach_routes(self, app) -> None:
        """Endpoints locales que usa la ventana rápida (sólo existen con la app de escritorio)."""
        from fastapi import HTTPException

        @app.get("/api/desktop/selection")
        async def desktop_selection(token: str = ""):
            text = self.selection_text(token)
            return {"text": text, "has_text": bool(text)}

        @app.post("/api/desktop/quick")
        async def desktop_quick(request: Request, body: dict | None = None):
            """Abre la ventana rápida (misma ruta que el atajo; útil para diagnosticar)."""
            if not is_local_request(request):
                raise HTTPException(403, "Sólo se puede abrir desde este ordenador")
            body = body or {}
            ok = await self._to_thread(self.open_quick, str(body.get("mode") or "quick"),
                                       bool(body.get("remember", True)), bool(body.get("capture")))
            if not ok:
                raise HTTPException(409, "No se pudo abrir la ventana rápida")
            return {"ok": True}

        @app.post("/api/desktop/replace")
        async def desktop_replace(request: Request, body: dict):
            if not is_local_request(request):
                raise HTTPException(403, "Sólo se puede pegar el texto desde este ordenador")
            ok = await self._to_thread(self.replace_selection, str(body.get("text") or ""),
                                       str(body.get("token") or ""))
            if not ok:
                raise HTTPException(409, "No se pudo pegar el texto en la ventana anterior")
            return {"ok": True}

        @app.post("/api/desktop/capture")
        async def desktop_capture(request: Request, body: dict | None = None):
            if not is_local_request(request):
                raise HTTPException(403, "Sólo se puede capturar la pantalla desde este ordenador")
            body = body or {}
            try:
                return await self._to_thread(self.capture, str(body.get("mode") or "window"),
                                             bool(body.get("ocr")))
            except Exception as e:  # noqa: BLE001
                raise HTTPException(409, f"No se pudo capturar la pantalla: {e}") from e

        @app.get("/api/desktop/status")
        async def desktop_status():
            return {"available": True, "started": self.started, "tray": self.tray_icon is not None,
                    "tray_visible": bool(getattr(self.tray_icon, "visible", False)),
                    "hotkeys_ok": self.hotkeys.available(), "tasks_paused": self.tasks_paused(),
                    "hotkeys": self.hotkey_help(), "target": bool(self._target_hwnd)}

    async def _to_thread(self, fn, *args):
        import asyncio
        return await asyncio.to_thread(fn, *args)

    def set_window(self, window) -> None:
        self.main_window = window

    def start(self) -> bool:
        """Arranca bandeja, atajos y vigilancia de ajustes. Nunca lanza: devuelve si algo quedó activo."""
        _set_app_user_model_id()
        ok = False
        try:
            self.apply_run_at_login(bool(self.cfg["desktop_open_at_login"]))
        except Exception:  # noqa: BLE001
            log.exception("No se pudo aplicar el arranque con Windows")
        try:
            ok = self.register_hotkeys() or ok
        except Exception:  # noqa: BLE001
            log.exception("No se pudieron registrar los atajos")
        try:
            self.start_tray()
            ok = True
        except Exception:  # noqa: BLE001
            log.exception("No se pudo crear el icono de la bandeja")
        self._watcher = threading.Thread(target=self._watch_settings, name="g3g3ai-desktop-settings",
                                         daemon=True)
        self._watcher.start()
        self.started = True
        log.info("Extras de escritorio activos: bandeja=%s, atajos=%s (%s)", self.tray_icon is not None,
                 self.hotkeys.available(), self.hotkey_help())
        return ok

    def stop(self) -> None:
        self._stopping.set()
        try:
            self.hotkeys.stop()
        except Exception:  # noqa: BLE001
            pass
        try:
            if self.tray_icon is not None:
                self.tray_icon.stop()
        except Exception:  # noqa: BLE001
            pass
        self.tray_icon = None

    @property
    def quitting(self) -> bool:
        return self._quitting

    def quit(self) -> None:
        self._quitting = True
        try:
            self.close_quick()
        except Exception:  # noqa: BLE001
            pass
        try:
            if self.main_window is not None:
                self.main_window.destroy()
        except Exception:  # noqa: BLE001
            pass
        self.stop()
        stop = getattr(getattr(self.app, "state", None), "request_exit", None)
        if callable(stop):
            try:
                stop()
            except Exception:  # noqa: BLE001
                pass

    # --- Ventana principal ---------------------------------------------------------
    def show_main(self) -> None:
        w = self.main_window
        if w is None:
            return
        try:
            w.show()
        except Exception:  # noqa: BLE001
            pass
        try:
            w.restore()
        except Exception:  # noqa: BLE001
            pass

    def hide_main(self) -> None:
        if self.main_window is not None:
            try:
                self.main_window.hide()
            except Exception:  # noqa: BLE001
                log.exception("No se pudo ocultar la ventana")
        if not self.cfg["desktop_tray_hint_shown"]:
            shown = self.notify("G3 sigue en la bandeja",
                                "Cierra esta ventana cuando quieras: abre G3 desde el icono de la bandeja.",
                                force=True)
            if not shown and self.tray_icon is not None:
                try:
                    self.tray_icon.notify("Sigo en la bandeja. Abre G3 desde este icono.", "G3")
                except Exception:  # noqa: BLE001
                    pass
            try:
                self.cfg.set("desktop_tray_hint_shown", True)
            except Exception:  # noqa: BLE001
                pass

    def new_chat(self) -> None:
        self.show_main()
        try:
            self.main_window.evaluate_js(
                "window.setView && window.setView('chat'); window.newChat && window.newChat()")
        except Exception:  # noqa: BLE001
            log.debug("No se pudo abrir una conversación nueva", exc_info=True)

    def open_in_app(self, cid: str = "") -> None:
        self.show_main()
        if cid:
            try:
                self.main_window.evaluate_js(
                    f"window.setView && window.setView('chat');"
                    f"window.openConversation && window.openConversation({json.dumps(cid)})")
            except Exception:  # noqa: BLE001
                try:
                    self.main_window.load_url(f"{self.url}?c={quote(cid)}")
                except Exception:  # noqa: BLE001
                    log.exception("No se pudo abrir la conversación %s", cid)
        self.close_quick()

    # --- Bandeja -------------------------------------------------------------------
    def tasks_paused(self) -> bool:
        sched = getattr(getattr(self.app, "state", None), "scheduler", None)
        return bool(getattr(sched, "paused", False))

    def toggle_tasks(self) -> None:
        sched = getattr(getattr(self.app, "state", None), "scheduler", None)
        if sched is None:
            return
        try:
            sched.resume() if getattr(sched, "paused", False) else sched.pause()
        except Exception:  # noqa: BLE001
            log.exception("No se pudieron pausar/reanudar las tareas")
        try:
            if self.tray_icon is not None:
                self.tray_icon.update_menu()
        except Exception:  # noqa: BLE001
            pass

    def apply_run_at_login(self, enabled: bool) -> bool:
        return set_run_at_login(bool(enabled))

    def start_tray(self) -> None:
        pystray = importlib.import_module("pystray")
        from PIL import Image
        menu = self._tray_menu(pystray)
        image = Image.open(icon_path())
        icon = pystray.Icon("g3g3ai", image, "G3", menu)
        self.tray_icon = icon
        t = threading.Thread(target=icon.run, name="g3g3ai-tray", daemon=True)
        t.start()

    def _tray_menu(self, pystray):
        def pause_label(item=None):
            return "Reanudar tareas programadas" if self.tasks_paused() else "Pausar tareas programadas"

        quick = pretty_hotkey(self.cfg["desktop_quick_hotkey"])
        return pystray.Menu(
            pystray.MenuItem("Abrir G3", lambda: self.show_main(), default=True),
            pystray.MenuItem(f"Pregunta rápida ({quick})" if quick else "Pregunta rápida",
                             lambda: self.open_quick("quick", remember=False)),
            pystray.MenuItem("Nueva conversación", lambda: self.new_chat()),
            pystray.MenuItem(pause_label, lambda: self.toggle_tasks()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Salir", lambda: self.quit()),
        )

    # --- Atajos --------------------------------------------------------------------
    def hotkey_help(self) -> dict:
        return {"quick": self.cfg["desktop_quick_hotkey"],
                "actions": self.cfg["desktop_actions_hotkey"],
                "capture": self.cfg["desktop_capture_hotkey"]}

    def register_hotkeys(self) -> bool:
        quick = self.cfg["desktop_quick_hotkey"]
        actions = self.cfg["desktop_actions_hotkey"]
        capture = self.cfg["desktop_capture_hotkey"]
        combos = {}
        repeated = []
        for label, combo, callback in (("pregunta rápida", quick, self._hotkey_quick),
                                       ("acciones", actions, self._hotkey_actions),
                                       ("captura", capture, self._hotkey_capture)):
            combo = str(combo or "").strip()
            if not combo:
                continue
            if combo in combos:
                repeated.append(f"«{combo}» está repetido ({label})")
                continue
            combos[combo] = callback
        ok = self.hotkeys.register(combos) if combos else True
        errors = tuple(self.hotkeys.errors + repeated)
        if errors and errors != tuple(self._last_errors):
            log.warning("Atajos globales: %s", "; ".join(errors))
            self.notify("No se pudieron activar los atajos", "; ".join(errors)[:180], force=True)
        self._last_errors = list(errors)
        return ok

    def _hotkey_quick(self) -> None:
        self.remember_target()
        self._selection = {"token": "", "text": self.capture_selected()}
        self.open_quick("quick", remember=False, keep_selection=True)

    def _hotkey_actions(self) -> None:
        self.remember_target()
        self._selection = {"token": "", "text": self.capture_selected()}
        self.open_quick("actions", remember=False, keep_selection=True)

    def _hotkey_capture(self) -> None:
        self.remember_target()
        self._selection = {"token": "", "text": ""}
        self.open_quick("quick", remember=False, capture=True)

    def _watch_settings(self) -> None:
        while not self._stopping.wait(2.0):
            try:
                state = (self.cfg["desktop_quick_hotkey"], self.cfg["desktop_actions_hotkey"],
                         self.cfg["desktop_capture_hotkey"], bool(self.cfg["desktop_open_at_login"]))
                if self._last_settings is None:
                    self._last_settings = state
                    continue
                if state != self._last_settings:
                    self._last_settings = state
                    self.register_hotkeys()
                    self.apply_run_at_login(state[3])
            except Exception:  # noqa: BLE001
                log.debug("Vigilancia de ajustes de escritorio", exc_info=True)

    # --- Selección del portapapeles ------------------------------------------------
    def remember_target(self) -> None:
        self._target_hwnd = _foreground_window()

    def _keyboard_controller(self):
        if self._keyboard is None:
            from pynput.keyboard import Controller, Key
            self._keyboard = (Controller(), Key)
        return self._keyboard

    def capture_selected(self) -> str:
        try:
            keyboard, Key = self._keyboard_controller()
        except Exception:  # noqa: BLE001
            return ""

        def copy():
            with keyboard.pressed(Key.ctrl):
                keyboard.press("c")
                keyboard.release("c")

        class _Clip:
            def get(self):
                return clipboard_get()

            def set(self, value):
                return clipboard_set(value)

        try:
            return capture_selected_text(_Clip(), copy)
        except Exception:  # noqa: BLE001
            log.debug("No se pudo leer la selección", exc_info=True)
            return ""

    def selection_text(self, token: str = "") -> str:
        if token and token == self._selection.get("token"):
            return str(self._selection.get("text") or "")
        return ""

    def replace_selection(self, text: str, token: str = "") -> bool:
        if not text:
            return False
        try:
            target = self._target_hwnd

            def focus():
                if not IS_WINDOWS or not target:
                    return
                try:
                    import win32con
                    import win32gui
                    if win32gui.IsIconic(target):
                        win32gui.ShowWindow(target, win32con.SW_RESTORE)
                    win32gui.SetForegroundWindow(target)
                except Exception:  # noqa: BLE001
                    log.debug("No se pudo enfocar la ventana anterior", exc_info=True)

            def paste():
                keyboard, Key = self._keyboard_controller()
                with keyboard.pressed(Key.ctrl):
                    keyboard.press("v")
                    keyboard.release("v")

            class _Clip:
                def get(self):
                    return clipboard_get()

                def set(self, value):
                    return clipboard_set(value)

            return replace_selection_text(text, _Clip(), paste=paste, focus=focus)
        except Exception:  # noqa: BLE001
            log.exception("No se pudo reemplazar la selección")
            return False

    # --- Captura de pantalla -------------------------------------------------------
    def capture(self, mode: str = "window", run_ocr: bool = False) -> dict:
        import mss
        from mss import tools as mss_tools
        out_dir = self.capture_dir()
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"captura-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}.png"
        with mss.mss() as sct:
            primary = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            everything = sct.monitors[0] or primary      # caja que engloba todos los monitores
            region = primary
            if mode == "window":
                rect = _window_rect(self._target_hwnd)
                if rect:
                    left, top, right, bottom = rect
                    left, top = max(left, everything["left"]), max(top, everything["top"])
                    right = min(right, everything["left"] + everything["width"])
                    bottom = min(bottom, everything["top"] + everything["height"])
                    if right - left >= 8 and bottom - top >= 8:
                        region = {"left": left, "top": top, "width": right - left, "height": bottom - top}
            shot = sct.grab(region)
            mss_tools.to_png(shot.rgb, shot.size, output=str(path))
        text = ""
        if run_ocr:
            try:
                from . import ocr
                if ocr.available():
                    text = ocr.image_text(path)
            except Exception:  # noqa: BLE001
                log.debug("OCR de la captura", exc_info=True)
        return {"path": str(path), "name": path.name, "text": text}

    def capture_dir(self) -> Path:
        roots = self.cfg["file_roots"] or []
        base = Path(roots[0]).expanduser() if roots else Path.home()
        return base / "G3G3AI-capturas"

    # --- Ventana rápida ------------------------------------------------------------
    def open_quick(self, mode: str = "quick", remember: bool = True, capture: bool = False,
                   keep_selection: bool = False) -> bool:
        if remember:
            self.remember_target()
        if not keep_selection:
            self._selection = {"token": "", "text": ""}
        if not self._selection.get("text"):
            self._selection = {"token": "", "text": ""}
        elif not self._selection.get("token"):
            self._selection["token"] = uuid.uuid4().hex
        params = {"mode": mode}
        if self._selection.get("token"):
            params["token"] = self._selection["token"]
        if capture:
            params["capture"] = "1"
        self.close_quick()
        try:
            import webview
            w, h = _screen_size()
            if mode == "actions":
                cx, cy = _cursor_pos()
                width, height = 380, 470
                x = max(0, min(cx - width // 2, w - width - 8))
                y = max(0, min(cy + 12, h - height - 48))
            else:
                width, height = 700, 440
                x, y = max(0, (w - width) // 2), max(32, h // 9)
            window = webview.create_window(
                "G3", f"{self.url}/quick?{urlencode(params)}", width=width, height=height,
                x=x, y=y, frameless=True, on_top=True, resizable=False, text_select=True,
                easy_drag=False, js_api=QuickApi(self),
            )
            self.quick_window = window

            def closed(*_args):
                if self.quick_window is window:
                    self.quick_window = None

            try:
                window.events.closed += closed
            except Exception:  # noqa: BLE001
                pass
            return True
        except Exception:  # noqa: BLE001
            log.exception("No se pudo abrir la ventana rápida")
            self.quick_window = None
            return False

    def close_quick(self) -> None:
        window, self.quick_window = self.quick_window, None
        if window is not None:
            try:
                window.destroy()
            except Exception:  # noqa: BLE001
                log.debug("No se pudo cerrar la ventana rápida", exc_info=True)

    # --- Avisos nativos ------------------------------------------------------------
    def notify(self, title: str, body: str = "", cid: str | None = None, force: bool = False) -> bool:
        if not IS_WINDOWS or (not force and not self.cfg["desktop_notifications"]):
            return False
        try:
            winotify = importlib.import_module("winotify")
            audio = importlib.import_module("winotify.audio")
        except Exception:  # noqa: BLE001
            return False
        try:
            launch = f"{self.url}?c={quote(cid)}" if cid else self.url
            toast = winotify.Notification(APP_ID, _xml_text(title)[:120], _xml_text(body)[:300],
                                          icon=str(icon_path()),
                                          duration="long" if len(body or "") > 90 else "short",
                                          launch=launch)
            try:
                toast.set_audio(audio.Default, False)
            except Exception:  # noqa: BLE001
                pass
            toast.show()
            return True
        except Exception:  # noqa: BLE001
            log.exception("No se pudo mostrar el aviso de Windows")
            return False

    def notify_download(self, download: dict) -> None:
        if download.get("status") != "done":
            return
        name = str(download.get("repo") or "modelo")
        kind = str(download.get("kind") or "modelo")
        title = {"voz": "Modelo de voz descargado", "proyector": "Proyector de visión descargado",
                 "modelo con visión": "Modelo con visión descargado"}.get(kind, "Modelo descargado")
        self.notify(title, f"{name} ya está listo para usar en G3.")


# --- Atador con el servidor ----------------------------------------------------------
def install(cfg, url: str, app=None) -> DesktopExtras | None:
    """Crea los extras y engancha el aviso en `app.state.notifier` (si hay app)."""
    if not IS_WINDOWS:
        return None
    try:
        extras = DesktopExtras(cfg, url, app)
        if app is not None:
            app.state.desktop = extras
            app.state.notifier = extras.notify
            try:
                app.state.hub.on_complete = extras.notify_download
            except Exception:  # noqa: BLE001
                pass
        return extras
    except Exception:  # noqa: BLE001
        log.exception("No se pudieron preparar los extras de escritorio")
        return None
