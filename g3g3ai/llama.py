"""Gestión del proceso llama-server (llama.cpp) para los modelos locales. Multiplataforma."""
from __future__ import annotations

import asyncio
import atexit
import os
import re
import shlex
import shutil
import socket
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
KV_UNIFIED = False   # medido: con -np 1 + --cache-ram la caché de prompts ya reutiliza el prefijo sin este flag
FLASH_ATTN = ""      # medido: «-fa on» no mejora el prefill en esta iGPU (se deja el valor automático del motor)

# Caché de la ruta del binario: `status()` la pedía en cada sondeo (45 ms con un engine/ grande).
_binary_cache: dict[tuple, str | None] = {}


def clear_binary_cache() -> None:
    """Invalida la ruta cacheada del motor (al instalar o cambiar de variante)."""
    _binary_cache.clear()


def _engine_mtime() -> tuple[int, ...]:
    out = []
    for p in (DATA_DIR / "engine", DATA_DIR / "llama.cpp" / "build" / "bin"):
        try:
            out.append(p.stat().st_mtime_ns)
        except OSError:
            out.append(0)
    return tuple(out)


def _variant_rank(path: Path, prefer_gpu: bool) -> tuple[int, str]:
    """Orden de preferencia entre builds del motor: Vulkan si se piden capas GPU, CPU si no.

    El instalador deja cada variante en su carpeta (`…-cpu-x64`, `…-vulkan-x64`) y el orden alfabético ponía
    «cpu» antes que «vulkan»: con las dos instaladas se arrancaba la de CPU aunque se pidiera GPU."""
    name = path.parent.name.lower()
    gpu = any(x in name for x in ("vulkan", "metal", "rocm", "cuda"))
    cpu = any(x in name for x in ("cpu", "avx", "blas"))
    if gpu and cpu:
        return (1, name)
    if gpu:
        return (0 if prefer_gpu else 2, name)
    if cpu:
        return (2 if prefer_gpu else 0, name)
    return (1, name)


def find_llama_server(configured: str = "", prefer_gpu: bool = False) -> str | None:
    from . import extras
    key = (configured, bool(prefer_gpu), _engine_mtime())
    cached = _binary_cache.get(key)
    if cached is not None or key in _binary_cache:
        return cached
    candidates = [configured]
    bundled = extras.llama_server(prefer_gpu)          # edición completa: motor incluido, sin descargar nada
    if bundled:
        candidates.append(str(bundled))
    engine = DATA_DIR / "engine"
    if engine.is_dir():
        candidates += [str(p) for p in sorted(engine.rglob(EXE), key=lambda p: _variant_rank(p, prefer_gpu))]
    candidates.append(str(DATA_DIR / "llama.cpp" / "build" / "bin" / EXE))
    candidates.append(shutil.which("llama-server") or "")
    found = None
    for c in candidates:
        if c and Path(c).is_file() and (sys.platform == "win32" or os.access(c, os.X_OK)):
            found = c
            break
    _binary_cache[key] = found
    return found


def port_is_free(port: int, host: str = "127.0.0.1") -> bool:
    """¿Está el puerto libre? Se comprueba antes de arrancar para no dar por bueno otro programa."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind((host, int(port)))
        return True
    except OSError:
        return False
    finally:
        s.close()


def default_threads() -> int:
    n = os.cpu_count() or 4
    return max(1, n)


def cache_ram_mib(ram_bytes: int) -> int:
    """--cache-ram: 15 % de la RAM del equipo, con tope de 8192 MiB (mínimo 512). Así, al volver a una
    conversación anterior el servidor conserva su KV y no reprocesa todo el prompt de nuevo."""
    return max(512, min(8192, int(ram_bytes * 0.15 / 1024 / 1024)))


def load_timeout_seconds(model_gb: float) -> int:
    """Plazo de carga adaptativo: 5 min de base y 90 s por cada GB del modelo (un MoE de 20 GB desde
    disco mecánico o con offload a iGPU puede pasar de los 10 min fijos de antes)."""
    return max(300, int(max(0.0, model_gb) * 90))


def build_cmd(binary: str, model_path: str, port: int, ctx: int, threads: int, gpu_layers: int,
              extra: str, mmproj: str | None, cache_reuse: bool = True, cache_ram_mib: int | None = None,
              kv_unified: bool = False, flash_attn: str = "") -> list[str]:
    """Argumentos de llama-server. `extra` («Argumentos extra» del usuario) manda sobre los automáticos."""
    cmd = [
        binary, "-m", model_path,
        "--host", "127.0.0.1", "--port", str(port),
        "-c", str(ctx), "-t", str(threads),
        "-ngl", str(gpu_layers),
        "-np", "1",  # una sola ranura: todo el contexto es para la conversación (con varias se reparte)
        "--jinja",  # plantillas de chat del modelo + llamadas a herramientas
    ] + shlex.split(extra or "", posix=sys.platform != "win32")
    # Velocidad con agentes (OpenCode, equipo): reutiliza la caché del prompt entre turnos (las instrucciones
    # y herramientas se repiten en cada petición) y procesa el prompt en lotes grandes. Sólo si el modelo lo
    # admite: los híbridos/recurrentes lo rechazan con un aviso en cada arranque.
    if cache_reuse and "--cache-reuse" not in (extra or ""):
        cmd += ["--cache-reuse", "256"]
    # None = no decidir (lo que traiga llama-server); 0 = sin caché de prompts en RAM (no hay sitio): se pasa
    # explícito porque el valor por defecto de llama-server reserva varios GB.
    if cache_ram_mib is not None and "--cache-ram" not in (extra or ""):
        cmd += ["--cache-ram", str(max(0, int(cache_ram_mib)))]
    if kv_unified and not any(f in (extra or "").split() for f in ("--kv-unified", "-kvu")):
        # Con -np 1 el servidor no activa la caché de prompts en RAM salvo que el KV sea unificado.
        cmd += ["--kv-unified"]
    if flash_attn and not any(f in (extra or "").split() for f in ("-fa", "--flash-attn")):
        cmd += ["-fa", flash_attn]
    if not any(f in (extra or "").split() for f in ("-b", "--batch-size")):
        cmd += ["-b", "2048"]
    if not any(f in (extra or "").split() for f in ("-ub", "--ubatch-size")):
        cmd += ["-ub", "512"]
    if mmproj and "--mmproj" not in (extra or ""):
        cmd += ["--mmproj", mmproj]
    return cmd


class LlamaManager:
    def __init__(self, cfg):
        self.cfg = cfg
        self.proc: subprocess.Popen | None = None
        self.model_path: str | None = None
        self.params: dict = {}
        self.state = "stopped"  # stopped | loading | ready | error
        self.error: str | None = None
        self.started_at: float | None = None
        self.logs: deque[str] = deque(maxlen=2000)
        self.no_cache_reuse: set[str] = set()  # modelos que no admiten --cache-reuse (híbridos/recurrentes)
        self._lock = asyncio.Lock()
        self.binary: str | None = None
        self.load_progress: dict = {}
        self.last_stats: dict = {}     # tok/s reales del último turno local (para «¿Por qué va lento?»)
        self.last_used: float | None = None
        self.notice: str | None = None  # aviso breve (p. ej. «modelo liberado por inactividad»)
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
        """Proyector de visión (mmproj) del mismo modelo, si se descargó junto a él.

        Antes se cogía el `*mmproj*.gguf` más «f16» de la carpeta sin mirar de qué modelo era: con dos
        cuantizaciones o modelos en la misma carpeta se acoplaba el proyector de otro y fallaba al ver imágenes."""
        stem = Path(model_path).stem.lower()
        family = re.split(r"[-_.]q\d|[-_.]iq\d|[-_.]f16|[-_.]bf16|[-_.]f32", stem)[0]
        cands = sorted(Path(model_path).parent.glob("*mmproj*.gguf"),
                       key=lambda p: (("f16" not in p.name.lower()), p.name))
        if not cands:
            return None
        if len(cands) == 1:  # el caso normal: se descargó con el modelo
            return str(cands[0])
        match = [p for p in cands if family and family in p.name.lower()]
        return str(match[0]) if match else None

    def status(self) -> dict:
        binary = self.binary or find_llama_server(self.cfg["llama_server_path"],
                                                  prefer_gpu=int(self.params.get("gpu_layers") or 0) > 0)
        engine = "vulkan" if binary and any(x in Path(binary).parent.name.lower()
                                             for x in ("vulkan", "metal", "rocm")) else "cpu"
        return {
            "state": self.state,
            "model": Path(self.model_path).name if self.model_path else None,
            "model_path": self.model_path,
            "params": self.params,
            "error": self.error,
            "notice": self.notice,
            "started_at": self.started_at,
            "binary": binary,
            "engine": engine,
            "progress": self.load_progress if self.state == "loading" else None,
            "vision": self.vision,
        }

    def _log_line(self, text: str) -> str | None:
        """Ajusta una línea del log del motor. El aviso de cache_reuse se recuerda (para no pasarlo al recargar)
        y se sustituye por una nota clara, una sola vez, en vez de ensuciar el log en cada arranque."""
        if "cache_reuse is not supported" in text:
            self.no_cache_reuse.add(self.model_path or "")
            text = ("Este modelo no admite --cache-reuse (híbrido/recurrente): la caché de prompt funciona "
                    "por coincidencia exacta de prefijo.")
            if text in self.logs:
                return None
        return text

    def _read_logs(self, proc: subprocess.Popen):
        assert proc.stdout
        for line in iter(proc.stdout.readline, b""):
            text = self._log_line(line.decode("utf-8", errors="replace").rstrip())
            if text is None:
                continue
            self.logs.append(text)
            self._track_load(text)

    def _track_load(self, text: str) -> None:
        """Progreso real de la carga a partir del log del motor (M5)."""
        low = text.lower()
        p = dict(self.load_progress or {})
        pct = p.get("pct") or 3
        stage = p.get("text") or "Arrancando llama-server…"
        if "loading model" in low or "load_tensors" in low or "llama_model_load" in low:
            pct, stage = max(pct, 15), "Leyendo el modelo del disco…"
        m = re.search(r"offloaded\s+(\d+)/(\d+)\s+layers", text, re.I)
        if m:
            done, total = int(m.group(1)), max(1, int(m.group(2)))
            pct = max(pct, 20 + int(65 * done / total))
            stage = f"Capas en GPU: {done}/{total}"
        m = re.search(r"load_tensors:.*?([\d.]+)\s*MiB", text, re.I)
        if m:
            pct = max(pct, 60)
            stage = f"Cargando tensores… ({float(m.group(1)):.0f} MiB)"
        if "model loaded" in low or "llama_model_load: model size" in low:
            pct, stage = max(pct, 92), "Modelo cargado; preparando el servidor…"
        if "server is listening" in low or "starting the main loop" in low:
            pct, stage = 98, "Servidor listo; comprobando…"
        p.update(pct=min(int(pct), 99), text=stage)
        self.load_progress = p

    def touch(self) -> None:
        """Marca actividad del modelo (para el apagado por inactividad)."""
        self.last_used = time.time()
        self.notice = None

    async def load(self, model_path: str, ctx: int | None = None, threads: int | None = None,
                   gpu_layers: int | None = None, extra_args: str | None = None) -> dict:
        model_path = str(Path(model_path).expanduser())
        if isinstance(ctx, str) and ctx.strip().lower() == "auto":
            ctx = None
        async with self._lock:
            if self.state == "ready" and self.model_path == model_path:
                # Dos clientes a la vez no deben recargar desde cero: si ya está listo con este modelo, se reutiliza.
                p = self.params or {}
                ctx_want = 0 if ctx in (None, 0) or (isinstance(ctx, str) and ctx.strip().lower() == "auto") else \
                    (int(ctx) if str(ctx).strip().lstrip("-").isdigit() else None)
                gl_want = None if gpu_layers is None else (99 if str(gpu_layers).strip().lower() == "auto"
                                                           else int(gpu_layers))
                same = ((ctx_want == 0 or ctx_want == int(p.get("ctx") or 0))
                        and (threads is None or int(threads) == int(p.get("threads") or 0))
                        and (gl_want is None or gl_want == int(p.get("gpu_layers") or 0))
                        and (extra_args is None or str(extra_args) == str(p.get("extra_args") or "")))
                if same:
                    return self.status()
            await self._stop_locked()
            gpu_layers_want = gpu_layers if gpu_layers is not None else self.cfg["llama_gpu_layers"]
            try:
                gpu_layers_want = 99 if str(gpu_layers_want).strip().lower() == "auto" else int(gpu_layers_want or 0)
            except (TypeError, ValueError):
                gpu_layers_want = 0
            binary = find_llama_server(self.cfg["llama_server_path"], prefer_gpu=gpu_layers_want > 0)
            if not binary:
                self.state, self.error = "error", (
                    "No se encuentra llama-server. Instálalo desde Modelos → Motor llama.cpp "
                    "(o con install.sh en Linux)."
                )
                return self.status()
            if not Path(model_path).is_file():
                self.state, self.error = "error", f"No existe el modelo: {model_path}"
                return self.status()
            port = int(self.cfg["llama_port"])
            free = False
            for _ in range(5):  # el puerto tarda un instante en liberarse tras cerrar el motor anterior
                free = await asyncio.to_thread(port_is_free, port)
                if free:
                    break
                await asyncio.sleep(0.3)
            if not free:
                self.state, self.error = "error", (
                    f"El puerto {port} ya está ocupado por otro programa. Ciérralo o cambia el puerto "
                    "en Ajustes → llama.cpp.")
                return self.status()

            threads = int(threads or self.cfg["llama_threads"] or 0)
            if not threads:  # automático: núcleos físicos (con hyperthreading, usar todos los hilos va más lento)
                from . import hardware
                try:
                    threads = int((await asyncio.to_thread(hardware.detect)).get("cpu", {}).get("cores") or 0)
                except Exception:
                    threads = 0
                threads = threads or default_threads()
            gpu_layers = gpu_layers_want
            extra = extra_args if extra_args is not None else self.cfg["llama_extra_args"]
            ctx = int(ctx or self.cfg["llama_ctx"] or 0)
            ctx_info = None
            if not ctx:  # automático: metadatos GGUF + memoria real (VRAM dedicada o RAM compartida)
                from . import hardware
                try:
                    hw = await asyncio.to_thread(hardware.detect)
                except Exception:  # noqa: BLE001
                    hw = {}
                gpus = hw.get("gpus", [])
                dedicated = [g for g in gpus if g.get("dedicated") and g.get("vram")]
                integrated = next((g for g in gpus if not g.get("dedicated")), None)
                vram = max((g.get("vram") or 0 for g in dedicated), default=0)
                ctx_info = hardware.auto_ctx_info(
                    Path(model_path).stat().st_size, gpu_layers, vram,
                    extra_args=extra or "", model_path=model_path, ram_total_bytes=hw.get("ram") or 0,
                    ram_free_bytes=hw.get("ram_free") or None,
                    shared_gpu=bool(integrated) and not dedicated)  # la integrada usa la RAM compartida
                ctx = int(ctx_info["tokens"])
            mmproj = self.find_mmproj(model_path) if "mmproj" not in Path(model_path).name.lower() else None
            from . import hardware
            try:
                ram_bytes = await asyncio.to_thread(hardware.ram_total)
            except Exception:  # noqa: BLE001  sin RAM conocida se deja el mínimo del caché
                ram_bytes = 0
            cmd = build_cmd(binary, model_path, port, ctx, threads, gpu_layers,
                            extra or "", mmproj, cache_reuse=model_path not in self.no_cache_reuse,
                            cache_ram_mib=(ctx_info["cache_ram_mib"] if ctx_info and "cache_ram_mib" in ctx_info
                                           else (cache_ram_mib(ram_bytes) or None)), kv_unified=KV_UNIFIED,
                            flash_attn=FLASH_ATTN)
            self.params = {"ctx": ctx, "threads": threads, "gpu_layers": gpu_layers, "extra_args": extra,
                           "mmproj": mmproj}
            if ctx_info:  # elegido automáticamente: se guarda el motivo para mostrarlo en Modelos
                self.params.update(ctx_auto=True, ctx_reason=ctx_info.get("reason") or "")
            self.logs.clear()
            self.logs.append("$ " + " ".join(cmd))
            self.state, self.error, self.notice = "loading", None, None
            self.model_path = model_path
            self.binary = binary
            self.started_at = time.time()
            self.last_used = time.time()
            self.load_progress = {"pct": 3, "text": "Arrancando llama-server…"}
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
        try:
            p = Path(self.model_path or "")
            size = p.stat().st_size
            m = re.match(r"^(.*)-(\d{5})-of-(\d{5})\.gguf$", p.name, re.I)
            if m:  # modelo dividido: cuenta todas las partes para el plazo
                size = sum(x.stat().st_size for x in p.parent.glob(f"{m.group(1)}-*-of-{m.group(3)}.gguf"))
            gb = size / 1024 ** 3
        except OSError:
            gb = 0
        limit = load_timeout_seconds(gb)  # un 35B-A3B de 20 GB desde disco mecánico tarda bastante más que 10 min
        deadline = time.time() + limit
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
                        props = await self._read_props(client)
                        if props is not None and not self._props_match(props):
                            port = int(self.cfg["llama_port"])
                            async with self._lock:
                                if proc is self.proc:
                                    await self._stop_locked()
                                    self.state = "error"
                                    self.error = (f"El puerto {port} lo usa otro programa (otro llama-server). "
                                                  "Ciérralo o cambia el puerto en Ajustes → llama.cpp.")
                            return
                        if props:
                            self._adopt_props(props)
                        self.load_progress = {"pct": 100, "text": "Listo"}
                        self.state = "ready"
                        self.touch()
                        return
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(0.7)
        async with self._lock:
            if proc is not self.proc:
                return
            await self._stop_locked()
            self.state = "error"
            self.error = (f"El modelo tardó más de {limit // 60} minutos en cargar y se cerró el motor para no "
                          "dejar la memoria ocupada. Prueba con menos capas en la gráfica, un contexto menor o un "
                          "modelo más pequeño.")

    async def _read_props(self, client: httpx.AsyncClient) -> dict | None:
        """GET /props: qué modelo sirve de verdad el puerto y qué admite el motor (fix 7 y 18)."""
        try:
            r = await client.get(self.base_url + "/props", timeout=5)
            if r.status_code == 200:
                data = r.json()
                return data if isinstance(data, dict) else None
        except (httpx.HTTPError, ValueError):
            pass
        return None

    def _props_match(self, props: dict) -> bool:
        wanted = Path(self.model_path or "").name.lower()
        gen = props.get("default_generation_settings") or {}
        values = [props.get("model_path"), props.get("model_alias"), gen.get("model"), props.get("model")]
        names = []
        for v in values:
            if not isinstance(v, str) or not v.strip():
                continue
            if "/" in v or "\\" in v or v.lower().endswith(".gguf"):
                names.append(Path(v.replace("\\", "/")).name.lower())
        if not names or not wanted:
            return True  # el motor no dice qué modelo sirve: no se puede distinguir
        return any(wanted == n or wanted.startswith(n) or n.startswith(wanted) for n in names)

    def _adopt_props(self, props: dict) -> None:
        gen = props.get("default_generation_settings") or {}
        info = {}
        for key in ("model_alias", "model_ftype", "n_ctx", "total_slots", "chat_template"):
            v = props.get(key, gen.get(key))
            if v not in (None, "", []):
                info[key] = v if key != "chat_template" else True
        if info:
            self.params["engine_props"] = info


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
        self.error = None  # un fallo anterior no debe quedarse pegado en la tarjeta tras liberar
        self.load_progress = {}

    def _kill_sync(self):
        if self.proc and self.proc.poll() is None:
            self._kill_tree(self.proc)

    async def unload(self) -> dict:
        async with self._lock:
            await self._stop_locked()
        return self.status()

    async def idle_unload(self, minutes: int) -> bool:
        """Libera la RAM si el modelo lleva `minutes` sin usarse (0 = nunca). Devuelve si lo cerró."""
        if not minutes or not self.ready or not self.last_used:
            return False
        if time.time() - self.last_used < minutes * 60:
            return False
        async with self._lock:
            if self.state != "ready":
                return False
            await self._stop_locked()
            self.notice = f"Modelo liberado tras {minutes} min sin usarse para dejar libre la memoria."
        return True

    async def quick_bench(self, n_predict: int = 32) -> dict | None:
        """Generación corta para medir tok/s del motor cargado (prueba CPU frente a Vulkan)."""
        if not self.ready:
            return None
        payload = {"messages": [{"role": "user", "content": "Escribe una frase corta sobre el mar."}],
                   "max_tokens": n_predict, "temperature": 0}
        t0 = time.time()
        async with httpx.AsyncClient(timeout=180, trust_env=False) as c:
            r = await c.post(self.base_url + "/v1/chat/completions", json=payload)
            r.raise_for_status()
            data = r.json()
        secs = max(0.001, time.time() - t0)
        timing = data.get("timings") or {}
        usage = data.get("usage") or {}
        predicted = timing.get("predicted_n") or usage.get("completion_tokens") or n_predict
        tps = timing.get("predicted_per_second") or (predicted / secs)
        return {"tokens_per_second": round(float(tps), 2),
                "prompt_per_second": timing.get("prompt_per_second"),
                "seconds": round(secs, 2), "tokens": predicted,
                "binary": self.binary,
                "engine": "vulkan" if self.binary and "vulkan" in Path(self.binary).parent.name.lower() else "cpu"}
