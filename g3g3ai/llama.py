"""Gestión del proceso llama-server (llama.cpp) para los modelos locales. Multiplataforma."""
from __future__ import annotations

import asyncio
import atexit
import os
import shlex
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path

import httpx

from .config import DATA_DIR

EXE = "llama-server.exe" if sys.platform == "win32" else "llama-server"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def find_llama_server(configured: str = "", prefer_gpu: bool = False) -> str | None:
    from . import extras
    candidates = [configured, str(DATA_DIR / "llama.cpp" / "build" / "bin" / EXE)]
    engine = DATA_DIR / "engine"
    if engine.is_dir():
        candidates += [str(p) for p in sorted(engine.rglob(EXE))]
    bundled = extras.llama_server(prefer_gpu)          # edición completa: motor incluido, sin descargar nada
    candidates.append(str(bundled) if bundled else "")
    candidates.append(shutil.which("llama-server") or "")
    for c in candidates:
        if c and Path(c).is_file() and (sys.platform == "win32" or os.access(c, os.X_OK)):
            return c
    return None


def default_threads() -> int:
    n = os.cpu_count() or 4
    return max(1, n)


class LlamaManager:
    def __init__(self, cfg):
        self.cfg = cfg
        self.proc: subprocess.Popen | None = None
        self.model_path: str | None = None
        self.params: dict = {}
        self.state = "stopped"  # stopped | loading | ready | error
        self.error: str | None = None
        self.started_at: float | None = None
        self.logs: deque[str] = deque(maxlen=400)
        self._lock = asyncio.Lock()
        atexit.register(self._kill_sync)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.cfg['llama_port']}"

    @property
    def ready(self) -> bool:
        return self.state == "ready"

    @property
    def vision(self) -> bool:
        return self.ready and bool(self.params.get("mmproj"))

    @staticmethod
    def find_mmproj(model_path: str) -> str | None:
        """Proyector de visión (mmproj) descargado junto al modelo, si lo hay."""
        cands = sorted(Path(model_path).parent.glob("*mmproj*.gguf"),
                       key=lambda p: (("f16" not in p.name.lower()), p.name))
        return str(cands[0]) if cands else None

    def status(self) -> dict:
        return {
            "state": self.state,
            "model": Path(self.model_path).name if self.model_path else None,
            "model_path": self.model_path,
            "params": self.params,
            "error": self.error,
            "started_at": self.started_at,
            "binary": find_llama_server(self.cfg["llama_server_path"]),
            "vision": self.vision,
        }

    def _read_logs(self, proc: subprocess.Popen):
        assert proc.stdout
        for line in iter(proc.stdout.readline, b""):
            self.logs.append(line.decode("utf-8", errors="replace").rstrip())

    async def load(self, model_path: str, ctx: int | None = None, threads: int | None = None,
                   gpu_layers: int | None = None, extra_args: str | None = None) -> dict:
        async with self._lock:
            await self._stop_locked()
            binary = find_llama_server(self.cfg["llama_server_path"], prefer_gpu=int((gpu_layers if gpu_layers is not None else self.cfg["llama_gpu_layers"]) or 0) > 0)
            if not binary:
                self.state, self.error = "error", (
                    "No se encuentra llama-server. Instálalo desde Modelos → Motor llama.cpp "
                    "(o con install.sh en Linux)."
                )
                return self.status()
            if not Path(model_path).is_file():
                self.state, self.error = "error", f"No existe el modelo: {model_path}"
                return self.status()

            threads = int(threads or self.cfg["llama_threads"] or 0)
            if not threads:  # automático: núcleos físicos (con hyperthreading, usar todos los hilos va más lento)
                from . import hardware
                try:
                    threads = int((await asyncio.to_thread(hardware.detect)).get("cpu", {}).get("cores") or 0)
                except Exception:
                    threads = 0
                threads = threads or default_threads()
            gpu_layers = int(gpu_layers if gpu_layers is not None else self.cfg["llama_gpu_layers"])
            extra = extra_args if extra_args is not None else self.cfg["llama_extra_args"]
            ctx = int(ctx or self.cfg["llama_ctx"] or 0)
            if not ctx:  # automático
                from . import hardware
                try:
                    gpus = await asyncio.to_thread(lambda: [g for g in hardware.detect().get("gpus", []) if g.get("dedicated")])
                except Exception:
                    gpus = []
                vram = max((g.get("vram") or 0 for g in gpus), default=0)
                ctx = hardware.auto_ctx(Path(model_path).stat().st_size, gpu_layers, vram, extra_args=extra or "")
            cmd = [
                binary, "-m", model_path,
                "--host", "127.0.0.1", "--port", str(self.cfg["llama_port"]),
                "-c", str(ctx), "-t", str(threads),
                "-ngl", str(gpu_layers),
                "-np", "1",  # una sola ranura: todo el contexto es para la conversación (con varias se reparte)
                "--jinja",  # plantillas de chat del modelo + llamadas a herramientas
            ] + shlex.split(extra or "", posix=sys.platform != "win32")
            # Velocidad con agentes (OpenCode, equipo): reutiliza la caché del prompt entre turnos (las instrucciones
            # y herramientas se repiten en cada petición) y procesa el prompt en lotes grandes.
            if "--cache-reuse" not in (extra or ""):
                cmd += ["--cache-reuse", "256"]
            if not any(f in (extra or "").split() for f in ("-b", "--batch-size")):
                cmd += ["-b", "2048"]
            if not any(f in (extra or "").split() for f in ("-ub", "--ubatch-size")):
                cmd += ["-ub", "512"]
            mmproj = self.find_mmproj(model_path) if "mmproj" not in Path(model_path).name.lower() else None
            if mmproj and "--mmproj" not in (extra or ""):
                cmd += ["--mmproj", mmproj]
            self.params = {"ctx": ctx, "threads": threads, "gpu_layers": gpu_layers, "extra_args": extra,
                           "mmproj": mmproj}
            self.logs.clear()
            self.logs.append("$ " + " ".join(cmd))
            self.state, self.error = "loading", None
            self.model_path = model_path
            self.started_at = time.time()
            try:
                self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                             stdin=subprocess.DEVNULL, cwd=str(Path(binary).parent),
                                             creationflags=NO_WINDOW)
            except OSError as e:
                self.state, self.error = "error", f"No se pudo iniciar llama-server: {e}"
                return self.status()
            threading.Thread(target=self._read_logs, args=(self.proc,), daemon=True).start()
            self.cfg.set("last_model", model_path)

        asyncio.create_task(self._wait_ready(self.proc))
        return self.status()

    async def _wait_ready(self, proc: subprocess.Popen):
        deadline = time.time() + 600
        async with httpx.AsyncClient(timeout=3, trust_env=False) as client:
            while time.time() < deadline:
                if proc is not self.proc:
                    return
                if proc.poll() is not None:
                    await asyncio.sleep(0.3)  # deja que el lector capture las últimas líneas
                    tail = "\n".join(list(self.logs)[-15:])
                    self.state, self.error = "error", f"llama-server terminó (código {proc.returncode}).\n{tail}"
                    return
                try:
                    r = await client.get(self.base_url + "/health")
                    if r.status_code == 200:
                        self.state = "ready"
                        return
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(0.7)
        self.state, self.error = "error", "Tiempo de espera agotado cargando el modelo."

    @staticmethod
    def _kill_tree(proc: subprocess.Popen) -> None:
        """En Windows, terminate() solo cierra el primer proceso: si es un .bat (cmd.exe), el servidor real queda
        huérfano. taskkill /T cierra también los hijos."""
        if sys.platform == "win32":
            try:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, timeout=10,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except (OSError, subprocess.SubprocessError):
                pass
        if proc.poll() is None:
            proc.kill()

    async def _stop_locked(self):
        proc, self.proc = self.proc, None
        if proc and proc.poll() is None and sys.platform == "win32":
            await asyncio.to_thread(self._kill_tree, proc)
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                await asyncio.to_thread(proc.wait, 15)
            except subprocess.TimeoutExpired:
                proc.kill()
                await asyncio.to_thread(proc.wait)
        self.state, self.model_path, self.started_at, self.params = "stopped", None, None, {}

    def _kill_sync(self):
        if self.proc and self.proc.poll() is None:
            self._kill_tree(self.proc)

    async def unload(self) -> dict:
        async with self._lock:
            await self._stop_locked()
        return self.status()
