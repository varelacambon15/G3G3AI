r"""Actualizar G3 a la última versión publicada en sus Releases de GitHub.

- Comprueba la última Release del repositorio de la aplicación y la compara con la versión en uso.
- En Windows hay dos formas de instalación:
  · Instalada (Inno Setup): descarga G3-Setup-<versión>.exe, comprueba su huella SHA-256 y lo ejecuta
    en modo silencioso (/VERYSILENT /SUPPRESSMSGBOXES /CLOSEAPPLICATIONS) tras cerrar la app; el
    instalador deja G3 de nuevo en marcha.
  · Portátil (portable.txt junto al ejecutable): descarga G3-windows-portable.zip, lo descomprime y
    sustituye la carpeta del programa conservando datos\ (ajustes, conversaciones y modelos incluidos).
- En Linux descarga el portátil G3-linux-x64-portable.tar.gz y cambia la carpeta conservando datos/.
  En macOS descarga G3G3AI-macos.zip con la aplicación.
- La huella SHA-256 la publica GitHub (campo digest del asset); si no coincide, no se instala.
- Si se ejecuta desde el código fuente no se sustituye nada: se avisa de que hay versión nueva.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import __version__

REPO = "varelacambon15/G3G3AI"
API = "https://api.github.com"
CHECK_EVERY = 6 * 3600


class UpdateError(Exception):
    pass


def parse_version(v: str) -> tuple:
    nums = re.findall(r"\d+", str(v or ""))[:3]
    return tuple(int(x) for x in nums) + (0,) * (3 - len(nums))


def update_mode() -> str | None:
    """«instalada» (Inno Setup) | «portatil» (zip con portable.txt) | «macos» | None (código fuente)."""
    if not getattr(sys, "frozen", False):
        return None
    exe = Path(sys.executable).resolve()
    if sys.platform == "darwin":
        return "macos"
    if sys.platform.startswith("linux"):
        return "portatil"                     # en Linux sólo se publica el portátil (tar.gz)
    return "portatil" if (exe.parent / "portable.txt").is_file() else "instalada"


def is_portable() -> bool:
    return update_mode() == "portatil"


def asset_name() -> str | None:
    """El archivo de la Release que le toca a esta instalación."""
    modo = update_mode()
    if modo == "instalada":
        return None                          # en Windows instalada se busca G3-Setup-*.exe (prefijo)
    if modo == "portatil":
        return "G3-windows-portable.zip" if sys.platform == "win32" else "G3-linux-x64-portable.tar.gz"
    if modo == "macos":
        return "G3G3AI-macos.zip"
    return None


def setup_asset_name(version: str) -> str:
    return f"G3-Setup-{version}.exe"


def installed_exe() -> Path | None:
    """Lo que se puede sustituir (sólo en la aplicación compilada): el ejecutable o, en macOS, la carpeta G3.app."""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        if sys.platform == "darwin":
            app = next((p for p in exe.parents if p.suffix == ".app"), None)
            return app
        return exe
    return None


def mac_script(app: Path, stage: Path, pid: int, args: list[str]) -> str:
    """Script de macOS: espera a que la app se cierre, cambia la carpeta .app por la nueva y la vuelve a abrir."""
    import shlex
    q = shlex.quote
    argv = (" --args " + " ".join(q(a) for a in args)) if args else ""
    return ("#!/bin/sh\n"
            f"while kill -0 {pid} 2>/dev/null; do sleep 1; done\n"
            f"rm -rf {q(str(app) + '.old')}\n"
            f"if mv {q(str(app))} {q(str(app) + '.old')} && mv {q(str(stage / app.name))} {q(str(app))}; then\n"
            f"  open -n {q(str(app))}{argv}\n"
            f"  sleep 3; rm -rf {q(str(app) + '.old')} {q(str(stage))}\n"
            "else\n"
            f"  [ -d {q(str(app) + '.old')} ] && [ ! -d {q(str(app))} ] && mv {q(str(app) + '.old')} {q(str(app))}\n"
            f"  open -n {q(str(app))}{argv}\n"
            "fi\n"
            'rm -f "$0"\n')


class Updater:
    def __init__(self, cfg, token_fn=lambda: ""):
        self.cfg, self.token_fn = cfg, token_fn
        self.repo = os.environ.get("G3G3AI_UPDATE_REPO") or REPO
        self.state = {"phase": "idle", "done": 0, "total": 0, "error": None, "version": None}
        self._last: tuple[float, dict] | None = None
        self.request_exit = None            # lo pone el servidor: cerrar la app para reiniciarla

    def _headers(self, accept: str = "application/vnd.github+json") -> dict:
        h = {"Accept": accept, "User-Agent": f"G3/{__version__}", "X-GitHub-Api-Version": "2022-11-28"}
        tok = (self.token_fn() or "").strip()
        if tok:
            h["Authorization"] = f"Bearer {tok}"
        return h

    def check(self, force: bool = False) -> dict:
        if os.environ.get("G3G3AI_NO_UPDATE_CHECK"):
            return {"current": __version__, "latest": __version__, "newer": False, "can_install": False, "disabled": True,
                    "reason": "Comprobación de actualizaciones desactivada.", "asset": None, "notes": "", "name": "", "url": None}
        if self._last and not force and time.time() - self._last[0] < CHECK_EVERY:
            return self._last[1]
        import httpx
        try:
            r = httpx.get(f"{API}/repos/{self.repo}/releases/latest", headers=self._headers(), timeout=20, follow_redirects=True)
        except httpx.HTTPError as e:
            raise UpdateError(f"No se pudo consultar GitHub: {e}") from e
        if r.status_code == 404:
            raise UpdateError("No encuentro versiones publicadas. Si el repositorio es privado, conecta tu cuenta de "
                              "GitHub en «Conectores».")
        if r.status_code >= 400:
            raise UpdateError(f"GitHub respondió {r.status_code} al buscar actualizaciones.")
        rel = r.json()
        latest = str(rel.get("tag_name") or "").lstrip("v")
        want = setup_asset_name(latest) if update_mode() == "instalada" else asset_name()
        assets = rel.get("assets") or []
        asset = None
        if update_mode() == "instalada":
            # G3-Setup-<versión>.exe: coincide aunque GitHub añada sufijos
            asset = next((a for a in assets if str(a.get("name", "")).lower().startswith("g3-setup-")
                          and a["name"].lower().endswith(".exe")), None)
        else:
            asset = next((a for a in assets if a.get("name") == want), None)
        exe = installed_exe()
        translocated = bool(exe and "AppTranslocation" in str(exe))
        if translocated:
            exe = None
        if not exe and translocated:
            how = "Mueve G3 a la carpeta Aplicaciones y ábrela desde allí: así podrá actualizarse sola."
        elif not exe:
            how = "Estás usando G3 desde el código fuente: actualiza con «git pull» (o descarga la versión nueva)."
        elif not asset:
            how = "Esta versión no tiene instalador para tu sistema; descárgala desde la página de la versión."
        else:
            how = None
        out = {"current": __version__, "latest": latest, "newer": parse_version(latest) > parse_version(__version__),
               "name": rel.get("name") or f"G3 {latest}", "notes": (rel.get("body") or "")[:6000],
               "published": rel.get("published_at"), "url": rel.get("html_url"),
               "asset": {"name": asset["name"], "size": asset.get("size"), "id": asset.get("id"),
                         "digest": asset.get("digest"), "download": asset.get("browser_download_url")} if asset else None,
               "can_install": bool(exe and asset), "reason": how, "exe": str(exe) if exe else None}
        self._last = (time.time(), out)
        return out

    # --- Descargar e instalar -----------------------------------------------------------
    def start_install(self) -> dict:
        if self.state["phase"] in ("downloading", "installing", "restarting"):
            return self.state
        info = self.check(force=True)
        if not info["newer"]:
            raise UpdateError(f"Ya tienes la última versión ({info['current']}).")
        if not info["can_install"]:
            raise UpdateError(info["reason"] or "No se puede actualizar automáticamente.")
        self.state = {"phase": "downloading", "done": 0, "total": info["asset"]["size"] or 0, "error": None,
                      "version": info["latest"]}
        threading.Thread(target=self._install, args=(info,), daemon=True).start()
        return self.state

    def _install(self, info: dict) -> None:
        try:
            exe = Path(info["exe"])
            nombre = str(info["asset"]["name"]).lower()
            sufijo = ".new.exe" if nombre.endswith(".exe") else ".new.tar.gz" if nombre.endswith(".tar.gz") else ".new.zip"
            new = exe.with_name("." + exe.stem + "-actualizacion" + sufijo)
            self._download(info["asset"], new)
            self.state["phase"] = "installing"
            self._verify(new, info["asset"])
            self.state["phase"] = "restarting"
            self._swap_and_restart(exe, new)
        except Exception as e:  # noqa: BLE001
            self.state.update(phase="error", error=str(e))

    def _download(self, asset: dict, dest: Path) -> None:
        import httpx
        url = f"{API}/repos/{self.repo}/releases/assets/{asset['id']}"
        sha = hashlib.sha256()
        with httpx.stream("GET", url, headers=self._headers("application/octet-stream"), timeout=httpx.Timeout(30, read=120),
                          follow_redirects=True) as r:
            if r.status_code >= 400:
                raise UpdateError(f"GitHub respondió {r.status_code} al descargar {asset['name']}.")
            self.state["total"] = int(r.headers.get("content-length") or asset.get("size") or 0)
            with open(dest, "wb") as f:
                for chunk in r.iter_bytes(1 << 20):
                    f.write(chunk)
                    sha.update(chunk)
                    self.state["done"] += len(chunk)
        self._sha = sha.hexdigest()

    def _verify(self, path: Path, asset: dict) -> None:
        size = path.stat().st_size
        if asset.get("size") and size != asset["size"]:
            raise UpdateError("La descarga está incompleta; vuelve a intentarlo.")
        digest = str(asset.get("digest") or "")
        if digest.startswith("sha256:") and digest[7:].lower() != self._sha:
            path.unlink(missing_ok=True)
            raise UpdateError("La huella del archivo descargado no coincide con la publicada: no se instala.")
        with open(path, "rb") as f:
            head = f.read(4)
        nombre = str(asset.get("name") or "").lower()
        # instalada: instalador .exe (MZ) · portátil Windows: zip (PK) · portátil Linux: tar.gz (gzip) · macOS: zip (PK)
        ok = ((update_mode() == "instalada" and head[:2] == b"MZ") or (update_mode() == "portatil" and sys.platform.startswith("linux") and head[:2] == b"\x1f\x8b")
              or (nombre.endswith(".zip") and head[:2] == b"PK") or (nombre.endswith(".exe") and head[:2] == b"MZ"))
        if not ok:
            path.unlink(missing_ok=True)
            raise UpdateError("El archivo descargado no es un instalador válido.")

    def _swap_and_restart(self, exe: Path, new: Path) -> None:
        import shlex
        args = [a for a in sys.argv[1:]]
        argline = " ".join(f'"{a}"' for a in args)
        argline_sh = " ".join(shlex.quote(a) for a in args)
        pid = os.getpid()
        # NEW_PROCESS_GROUP | CREATE_NO_WINDOW. Sin DETACHED_PROCESS: con él «timeout» falla y la espera gira sin pausa.
        flags = 0x00000200 | 0x08000000
        # cmd.exe lee los .cmd con la página de códigos de la consola, no en UTF-8: las rutas (p. ej. una carpeta de
        # usuario con acentos) viajan por variables de entorno y el script sólo lleva texto ASCII.
        env = {**os.environ, "G3_PID": str(pid), "G3_EXE": str(exe), "G3_EXE_NAME": exe.name,
               "G3_DIR": str(exe.parent), "G3_NEW": str(new), "G3_ARGS": argline}
        modo = update_mode()
        if modo == "macos":
            stage = exe.parent / ".G3-actualizacion"
            if stage.exists():
                shutil.rmtree(stage)
            stage.mkdir()
            r = subprocess.run(["ditto", "-x", "-k", str(new), str(stage)], capture_output=True, text=True)
            new.unlink(missing_ok=True)
            if r.returncode != 0 or not (stage / exe.name).is_dir():
                shutil.rmtree(stage, ignore_errors=True)
                raise UpdateError("No se pudo descomprimir la actualización: " + (r.stderr or "archivo no válido")[:200])
            script = exe.parent / ".g3g3ai-actualizar.sh"
            script.write_text(mac_script(exe, stage, pid, args), encoding="utf-8")
            os.chmod(script, 0o755)
            subprocess.Popen(["/bin/sh", str(script)], start_new_session=True, close_fds=True)
        elif modo == "instalada":
            # Instalador de Inno Setup: cuando la app se cierra, se ejecuta en silencio y él
            # mismo vuelve a abrir G3 al terminar (entrada [Run] del instalador).
            script = exe.parent / "g3-actualizar.cmd"
            script.write_text(
                "@echo off\r\n"
                ":wait\r\n"
                'tasklist /FI "PID eq %G3_PID%" /NH | find /I "%G3_EXE_NAME%" >nul && (timeout /t 1 /nobreak >nul & goto wait)\r\n'
                'start "" /wait "%G3_NEW%" /VERYSILENT /SUPPRESSMSGBOXES /CLOSEAPPLICATIONS /NORESTART\r\n'
                'del /F /Q "%G3_NEW%" >nul 2>&1\r\n'
                '(goto) 2>nul & del "%~f0"\r\n', encoding="ascii")
            subprocess.Popen(["cmd", "/c", str(script)], creationflags=flags, close_fds=True, env=env)
        elif sys.platform == "win32":
            # Portátil: descomprime el zip nuevo a una carpeta oculta y, al cerrarse la app,
            # lo copia encima conservando datos\ (el zip no la incluye).
            import zipfile
            stage = exe.parent / ".G3-nueva"
            if stage.exists():
                shutil.rmtree(stage)
            with zipfile.ZipFile(new) as z:
                z.extractall(stage)
            new.unlink(missing_ok=True)
            script = exe.parent / "g3-actualizar.cmd"
            env["G3_STAGE"] = str(stage)
            script.write_text(
                "@echo off\r\n"
                ":wait\r\n"
                'tasklist /FI "PID eq %G3_PID%" /NH | find /I "%G3_EXE_NAME%" >nul && (timeout /t 1 /nobreak >nul & goto wait)\r\n'
                'robocopy "%G3_STAGE%" "%G3_DIR%" /E /NFL /NDL /NJH /NJS /NP\r\n'
                "if errorlevel 8 goto fin\r\n"
                'rmdir /S /Q "%G3_STAGE%" >nul 2>&1\r\n'
                ":fin\r\n"
                'start "" "%G3_EXE%" %G3_ARGS%\r\n'          # se reabre G3 también si la copia falló
                "timeout /t 3 /nobreak >nul\r\n"
                '(goto) 2>nul & del "%~f0"\r\n', encoding="ascii")
            subprocess.Popen(["cmd", "/c", str(script)], creationflags=flags, close_fds=True, env=env)
        else:
            # Portátil Linux: se cambia la carpeta entera conservando datos/
            import tarfile
            stage = exe.parent / ".G3-nueva"
            if stage.exists():
                shutil.rmtree(stage)
            with tarfile.open(new, "r:gz") as t:
                t.extractall(stage, filter="data")
            new.unlink(missing_ok=True)
            q = shlex.quote
            app = exe.parent
            script = app.parent / ".g3-actualizar.sh"
            script.write_text(
                "#!/bin/sh\n"
                f"while kill -0 {pid} 2>/dev/null; do sleep 1; done\n"
                f"rm -rf {q(str(app) + '.old')}\n"
                f"if mv {q(str(app))} {q(str(app) + '.old')} && mv {q(str(stage))} {q(str(app))}; then\n"
                f"  [ -d {q(str(app) + '.old/datos')} ] && mv {q(str(app) + '.old/datos')} {q(str(app) + '/datos')}\n"
                f"  chmod +x {q(str(exe))} 2>/dev/null\n"
                f"  rm -rf {q(str(app) + '.old')}\n"
                f"  (cd {q(str(app))} && nohup {q(str(exe))} {argline_sh} >/dev/null 2>&1 &)\n"
                "fi\n"
                'rm -f "$0"\n', encoding="utf-8")
            os.chmod(script, 0o755)
            subprocess.Popen(["/bin/sh", str(script)], start_new_session=True, close_fds=True)
        self._exit_soon()

    def _exit_soon(self) -> None:
        def bye():
            time.sleep(1.5)                      # deja que la interfaz reciba el «reiniciando»
            if self.request_exit:
                try:
                    self.request_exit()
                except Exception:  # noqa: BLE001
                    pass
            time.sleep(1.5)
            if os.environ.get("PYTEST_CURRENT_TEST"):   # P8: bajo pytest, salir a lo bruto rompería la suite entera
                return
            os._exit(0)
        threading.Thread(target=bye, daemon=True).start()


def wait_for_previous() -> None:
    """Al arrancar tras una actualización (Linux): esperar a que la versión anterior suelte el puerto."""
    pid = os.environ.pop("G3G3AI_WAIT_PID", None)
    if not pid:
        return
    for _ in range(60):
        if os.name == "nt":          # P8: en Windows os.kill(pid, 0) TERMINA el proceso; se sondea sin matar
            from .tasks import _pid_alive
            alive = _pid_alive(int(pid))
        else:
            try:
                os.kill(int(pid), 0)
                alive = True
            except (OSError, ValueError):
                alive = False
        if not alive:
            return
        time.sleep(0.25)
