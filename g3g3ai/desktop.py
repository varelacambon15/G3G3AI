"""Aplicación de escritorio (usada por el .exe de Windows y los binarios de PC).

Arranca el servidor en segundo plano y abre la interfaz en una ventana propia (pywebview / WebView2).
Si no hay pywebview, abre el navegador. Con --headless sólo arranca el servidor (para dejarlo
encendido y usarlo desde el móvil).
"""
from __future__ import annotations

import argparse
import os
import sys
import threading
import time
import webbrowser


def _fix_stdio(log_dir) -> None:
    # En un .exe sin consola, stdout/stderr son None y uvicorn falla al configurar el registro.
    # Archivo aparte del g3g3ai.log del registro (logsetup): dos escritores sobre el mismo archivo no se
    # llevan bien en Windows al rotarlo.
    if sys.stdout is None or sys.stderr is None:
        log_dir.mkdir(parents=True, exist_ok=True)
        f = open(log_dir / "g3g3ai-console.log", "a", encoding="utf-8", buffering=1)  # noqa: SIM115
        sys.stdout = sys.stdout or f
        sys.stderr = sys.stderr or f


def _port_in_use(port: int) -> bool:
    import socket
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


_INSTANCE = None   # se mantiene viva mientras dure el proceso


def _claim_instance(data_dir) -> bool:
    """¿Somos la única G3 de este usuario? Dos G3 a la vez (el «Abrir G3» del instalador más un doble clic, el
    inicio con Windows…) abren la misma base de datos y la segunda falla con «database is locked»."""
    global _INSTANCE
    try:
        if sys.platform == "win32":
            import ctypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateMutexW.restype = ctypes.c_void_p
            k32.CloseHandle.argtypes = [ctypes.c_void_p]
            handle = k32.CreateMutexW(None, False, "Local\\G3-instancia-unica")
            if not handle:
                return True                                              # sin candado: arrancar como siempre
            if ctypes.get_last_error() == 183:                           # ERROR_ALREADY_EXISTS: hay otra G3
                k32.CloseHandle(handle)                                  # no mantener vivo el candado ajeno
                return False
            _INSTANCE = handle
            return True
        import fcntl
        data_dir.mkdir(parents=True, exist_ok=True)
        _INSTANCE = open(data_dir / "g3.lock", "w")                      # noqa: SIM115
        fcntl.flock(_INSTANCE, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False
    except Exception:  # noqa: BLE001  sin poder comprobarlo, se arranca como siempre
        return True


def _unblock_own_dlls(base=None) -> int:
    """Quita la marca «descargado de Internet» (Zone.Identifier) a las DLL .NET de la ventana propia.

    Al descomprimir el zip portátil con el Explorador, Windows marca cada archivo; .NET Framework se niega
    entonces a cargar Python.Runtime.dll («Failed to resolve Python.Runtime.Loader.Initialize») y G3 acaba
    en el navegador. Sólo toca las DLL del propio programa. Devuelve cuántas marcas quitó."""
    if base is None:
        if sys.platform != "win32" or not getattr(sys, "frozen", False):
            return 0
        from pathlib import Path
        base = Path(sys.executable).resolve().parent / "_internal"
    quitadas = 0
    for sub in ("pythonnet", "clr_loader", "webview"):
        d = base / sub
        if not d.is_dir():
            continue
        for p in d.rglob("*.dll"):
            try:
                os.remove(f"{p}:Zone.Identifier")
                quitadas += 1
            except OSError:
                pass                               # sin marca, o no se puede: se intenta abrir igual
    return quitadas


def _notice(text: str) -> None:
    """Aviso legible (el .exe no tiene consola): ventana de Windows o, si no, la salida estándar."""
    print(text)
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, "G3", 0x40)   # MB_ICONINFORMATION
        except Exception:  # noqa: BLE001
            pass


def main() -> None:
    from .config import DATA_DIR, Config

    _fix_stdio(DATA_DIR)
    ap = argparse.ArgumentParser(prog="G3")
    ap.add_argument("--headless", action="store_true", help="Sólo servidor, sin ventana")
    ap.add_argument("--browser", action="store_true", help="Abrir en el navegador en vez de en ventana propia")
    ap.add_argument("--tray", action="store_true", help="Arrancar minimizado en la bandeja (inicio con Windows)")
    ap.add_argument("--port", type=int)
    args = ap.parse_args()
    from .updater import wait_for_previous
    wait_for_previous()      # tras actualizarse: esperar a que la versión anterior se cierre

    cfg = Config()
    port = args.port or cfg["port"]
    url = f"http://127.0.0.1:{port}/"

    server = None
    app = None
    if not _claim_instance(DATA_DIR) and not _port_in_use(port):
        # Otra G3 está arrancando: se espera a que sirva la interfaz y se abre ésa en vez de chocar con ella.
        for _ in range(60):
            time.sleep(0.5)
            if _port_in_use(port) or _claim_instance(DATA_DIR):   # ya sirve, o la otra se cerró: seguimos
                break
        else:
            _notice("G3 ya está abierto en este equipo (mira en la bandeja del sistema, junto al reloj).\n\n"
                    "Si no lo ves, ciérralo desde el Administrador de tareas (G3.exe o G3G3AI.exe) y vuelve a abrir G3.")
            return
    if _port_in_use(port):
        print(f"G3 ya está en marcha en el puerto {port}; abriendo la interfaz.")
    else:
        import sqlite3

        import uvicorn

        from .server import create_app

        try:
            app = create_app(cfg)
        except sqlite3.OperationalError as e:
            if "locked" not in str(e).lower():
                raise
            _notice("Otro programa está usando los datos de G3, casi seguro otra G3 o la antigua G3G3AI que sigue "
                    "abierta (mira en la bandeja del sistema, junto al reloj).\n\n"
                    "Ciérrala (o termina G3.exe / G3G3AI.exe en el Administrador de tareas) y vuelve a abrir G3.")
            return
        server = uvicorn.Server(uvicorn.Config(app, host=cfg["host"], port=port, log_level="warning",
                                               use_colors=False))
        app.state.request_exit = lambda: setattr(server, "should_exit", True)
        t = threading.Thread(target=server.run, daemon=True)
        t.start()
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.1)
        if args.headless:
            print(f"G3 escuchando en {url} (contraseña: {cfg['token']})")
            try:
                while t.is_alive():
                    t.join(1)
            except KeyboardInterrupt:
                server.should_exit = True
                t.join(10)
            return

    opened = False
    extras = None
    if app is not None:
        try:
            from . import desktop_extras
            extras = desktop_extras.install(cfg, url, app)
            if extras is not None:
                extras.attach_routes(app)     # endpoints de la ventana rápida (captura, pegar…)
        except Exception as e:  # noqa: BLE001  (nunca impedir que arranque)
            print(f"No se pudieron preparar los extras de escritorio: {e}")
    if not args.browser and not os.environ.get("G3G3AI_NO_WEBVIEW"):
        try:
            if _unblock_own_dlls():
                print("Quitada la marca «descargado de Internet» de las piezas de la ventana propia.")
            import webview  # pywebview

            # text_select=True: pywebview desactiva por defecto la selección de texto (no se podría copiar)
            try:
                webview.settings["ALLOW_DOWNLOADS"] = True     # exportar conversaciones y copias de seguridad
            except Exception:  # noqa: BLE001  (versiones antiguas de pywebview)
                pass
            window = webview.create_window("G3", url, width=1280, height=840, min_size=(380, 500),
                                           text_select=True, hidden=bool(args.tray))
            if extras is not None:
                extras.set_window(window)

                def on_closing():
                    # Cerrar la ventana la oculta en la bandeja (si el ajuste está activo).
                    if extras.quitting or not cfg["close_to_tray"]:
                        extras.close_quick()
                        extras.stop()
                        return True
                    extras.hide_main()
                    return False

                try:
                    window.events.closing += on_closing
                except Exception:  # noqa: BLE001
                    pass

            def after_start():
                if extras is not None:
                    extras.start()
                if args.tray:
                    try:
                        window.hide()
                    except Exception:  # noqa: BLE001
                        pass

            webview.start(after_start)
            opened = True
        except Exception as e:  # noqa: BLE001
            print(f"No se pudo abrir la ventana propia ({e}); uso el navegador.")
        finally:
            if extras is not None:
                extras.stop()
    if not opened:
        webbrowser.open(url)
        if server:
            try:
                while not server.should_exit:
                    time.sleep(1)
            except KeyboardInterrupt:
                pass
    if server:
        server.should_exit = True
        time.sleep(1.5)


if __name__ == "__main__":
    main()
