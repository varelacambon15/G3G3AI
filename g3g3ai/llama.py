"""Gestión del proceso llama-server (llama.cpp) para los modelos locales. Multiplataforma."""
from __future__ import annotations

import asyncio
import atexit
import logging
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

log = logging.getLogger("g3g3ai.llama")

EXE = "llama-server.exe" if sys.platform == "win32" else "llama-server"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
KV_UNIFIED = False   # medido: con -np 1 + --cache-ram la caché de prompts ya reutiliza el prefijo sin este flag
FLASH_ATTN = ""      # medido: «-fa on» no mejora el prefill en esta iGPU (se deja el valor automático del motor)

# Errores de llama-server cuando no admite la caché KV cuantizada (V cuantizada exige flash attention).
# Sólo frases de error: «flash_attn = auto» o «type_v» salen también en el arranque normal.
_KV_ERR = re.compile(r"v cache quantization requires|quantized v cache.*requires|requires flash.?attn|"
                     r"requires flash attention|(unsupported|invalid|unknown) cache type|"
                     r"cache.type.*(not supported|unsupported|invalid)", re.I)
_KV_FLAGS_K = ("--cache-type-k", "-ctk")
_KV_FLAGS_V = ("--cache-type-v", "-ctv")

# Caché de la ruta del binario: `status()` la pedía en cada sondeo (45 ms con un engine/ grande).
_binary_cache: dict[tuple, str | None] = {}


# Texto de relleno para medir la lectura de contexto (prefill): prosa corriente, sin repeticiones triviales.
PREFILL_TEXT = ("El mar estaba tranquilo aquella tarde y los barcos pesqueros volvían despacio hacia el puerto mientras "
                "las gaviotas los seguían. En la orilla, un grupo de niños construía un castillo de arena y discutía "
                "sobre dónde poner la muralla; más allá, un hombre mayor recogía redes y contaba historias de "
                "tormentas pasadas. ")


class ModelIncompleteError(ValueError):
    """Modelo dividido al que le falta alguna parte: se avisa antes de liberar nada ni lanzar llama-server."""


def check_model_complete(model_path: str, repo: str = "") -> None:
    """Lanza `ModelIncompleteError` con un texto claro si falta alguna parte `-0000N-of-0000M` del modelo."""
    from . import hardware
    msg = hardware.missing_parts_message(model_path)
    if msg:
        if not repo:   # la carpeta de descargas lleva el repositorio («autor__modelo»)
            repo = Path(model_path).parent.name.replace("__", "/")
        raise ModelIncompleteError(
            f"No se puede cargar {Path(model_path).name}: {msg}." + hardware.ista_ngram_hint(repo, model_path))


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


def _is_gpu_engine(binary: str | Path | None) -> bool:
    """¿El motor es de gráfica (Vulkan, CUDA, ROCm o Metal)? Se deduce de la carpeta que lo contiene."""
    if not binary:
        return False
    name = (Path(binary).parent.name + " " + Path(binary).name).lower()
    return any(x in name for x in ("vulkan", "metal", "rocm", "cuda"))


def gpu_layers_auto(binary: str | Path | None) -> int:
    """«Capas en GPU = auto»: 99 si el motor elegido es de gráfica (Vulkan, CUDA o ROCm) y 0 si es el de procesador."""
    return 99 if _is_gpu_engine(binary) else 0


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


def _parse_netstat_owner(text: str, port: int) -> int:
    """PID que escucha en `port` según la salida de `netstat -ano` (válida en cualquier idioma de Windows: no usa el
    texto del estado, que sale traducido; un socket que escucha tiene como dirección remota «…:0»)."""
    for ln in text.splitlines():
        parts = ln.split()
        if len(parts) >= 5 and parts[0].upper() == "TCP" and parts[1].rsplit(":", 1)[-1] == str(port)                 and parts[2].rsplit(":", 1)[-1] == "0":
            try:
                return int(parts[-1])
            except ValueError:
                continue
    return 0


def port_owner(port: int) -> tuple[int, str]:
    """(PID, nombre del programa) que ocupa el puerto; (0, "") si no se sabe. Solo Windows."""
    if sys.platform != "win32":
        return 0, ""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, timeout=10,
                             creationflags=flags).stdout
        pid = _parse_netstat_owner(out, port)
        if not pid:
            return 0, ""
        t = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                           timeout=10, creationflags=flags).stdout
        return pid, t.strip().split(",")[0].strip('"')
    except (OSError, subprocess.SubprocessError):
        return 0, ""


def kill_pid(pid: int) -> None:
    try:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(int(pid))], capture_output=True, timeout=10,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError, ValueError):
        pass


def port_is_free(port: int, host: str = "127.0.0.1") -> bool:
    """¿Está el puerto libre? Se comprueba antes de arrancar para no dar por bueno otro programa."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if sys.platform != "win32":
        # En Linux/macOS el puerto del motor recién cerrado queda en TIME_WAIT un rato: sin esto se daría por
        # ocupado al cambiar de modelo. llama-server también lo usa. (En Windows significa otra cosa: no se pone.)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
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
    """--cache-ram: 15 % de la RAM del equipo, con tope de 2048 MiB (mínimo 512). Antes reservaba hasta 8192
    y se quedaba la memoria que necesitaba el contexto. Así, al volver a una conversación anterior el
    servidor conserva su KV y no reprocesa todo el prompt de nuevo."""
    return max(512, min(2048, int(ram_bytes * 0.15 / 1024 / 1024)))


def load_timeout_seconds(model_gb: float) -> int:
    """Plazo de carga adaptativo: 5 min de base y 90 s por cada GB del modelo (un MoE de 20 GB desde
    disco mecánico o con offload a iGPU puede pasar de los 10 min fijos de antes)."""
    return max(300, int(max(0.0, model_gb) * 90))


_HELP_CACHE: dict[str, str] = {}


def llama_help_text(binary: str) -> str:
    """Salida de `llama-server --help` (con caché); vacía si no se puede ejecutar."""
    if binary in _HELP_CACHE:
        return _HELP_CACHE[binary]
    try:
        r = subprocess.run([binary, "--help"], capture_output=True, timeout=60, stdin=subprocess.DEVNULL,
                           creationflags=NO_WINDOW, cwd=str(Path(binary).parent))
        text = (r.stdout or b"").decode("utf-8", "replace") + "\n" + (r.stderr or b"").decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        text = ""
    # Sólo se guarda una ayuda válida: un fallo puntual (antivirus revisando el .exe la primera vez, arranque lento)
    # no debe dejar el motor marcado para siempre como «sin borrador ni puntos de control».
    if "--" in text and len(text) > 200:
        _HELP_CACHE[binary] = text
    return text


def kv_error(text: str) -> bool:
    """¿El fallo de arranque se debe a la caché KV cuantizada / flash attention?"""
    return bool(_KV_ERR.search(text or ""))


def flash_attn_value(binary: str) -> str:
    """«on» si el motor acepta `-fa on` (según su --help); vacío si no se sabe (se deja el automático)."""
    text = llama_help_text(binary)
    return "on" if re.search(r"--flash-attn\s+\[on", text) else ""


def _help_has(text: str, flag: str) -> bool:
    """¿El --help lista esta opción como vigente? Debe abrir una línea o un grupo separado por comas
    (formato de llama.cpp) y la línea no puede marcarla como retirada/deprecada: las versiones nuevas
    aún mencionan `--draft-max` (y similares) en la línea «the argument has been removed», y elegirla
    hace salir al servidor con código 1 al cargar con borrador."""
    rx = re.compile(r"(^|,)\s*" + re.escape(flag) + r"(?![\w-])")
    for line in text.splitlines():
        low = line.lower()
        if "removed" in low or "deprecated" in low:
            continue
        if rx.search(line):
            return True
    return False


def draft_flags(binary: str) -> dict:
    """Opciones de borrador especulativo que el motor realmente tiene (según su --help).

    Devuelve {"model", "max", "ngl"} con el nombre real de cada opción; vacío si no admite borrador."""
    text = llama_help_text(binary)

    def pick(*names: str) -> str:
        return next((n for n in names if _help_has(text, n)), "")

    model = pick("--model-draft", "-md")
    if not model:
        return {}
    out = {"model": model, "max": pick("--spec-draft-n-max", "--draft-max", "--draft-n", "--draft"),
           "ngl": pick("--gpu-layers-draft", "--n-gpu-layers-draft", "-ngld")}
    if _help_has(text, "--spec-type"):
        out["spec_type"] = "--spec-type"   # borradores especiales (DSpark): ver build_cmd
    return out


def mtp_flags(binary: str) -> dict:
    """Opciones MTP que el motor realmente tiene (según su --help).

    «draft-mtp» usa la capa de predicción que el propio modelo trae dentro (`nextn_predict_layers`),
    sin modelo borrador aparte. Devuelve {"spec_type", "max"} con el nombre real de cada opción;
    vacío si el motor no admite `--spec-type draft-mtp`."""
    text = llama_help_text(binary)
    if "draft-mtp" not in text:
        return {}

    if not _help_has(text, "--spec-type"):
        return {}
    max_flag = next((n for n in ("--spec-draft-n-max", "--draft-max", "--draft-n", "--draft") if _help_has(text, n)), "")
    return {"spec_type": "--spec-type", "max": max_flag}


def gguf_has_mtp(path: str) -> bool:
    """¿El GGUF trae capa MTP (predicción de varias palabras) dentro? En los metadatos:
    `nextn_predict_layers` > 0 (lector de hardware.py)."""
    from . import hardware
    try:
        meta = hardware.gguf_metadata(path) or {}
        return int(meta.get("nextn_predict_layers") or 0) > 0
    except (OSError, TypeError, ValueError):
        return False


def checkpoint_flags(binary: str, extra: str = "", ctx: int = 0) -> list[str]:
    """Puntos de control de la caché (modelos híbridos/recurrentes): con memoria recurrente el servidor no puede
    rebobinar la caché, así que guarda «instantáneas» del estado; con más instantáneas, un prompt que difiere sólo
    al final (o un poco antes) se reaprovecha casi entero en lugar de releerse. Sólo con las opciones que el motor
    tiene de verdad (según su --help) y salvo que los argumentos extra del usuario ya las fijen.
    Con contexto de 32 k o menos van 32 instantáneas; con más contexto, 12: cada punto de control de un modelo
    híbrido ocupa memoria, y con contexto grande se nota."""
    text = llama_help_text(binary)
    words = (extra or "").split()
    out: list[str] = []
    if re.search(r"(?<![\w-])--ctx-checkpoints(?![\w-])", text) \
            and not any(w.split("=")[0] in ("--ctx-checkpoints", "--swa-checkpoints", "-ctxcp") for w in words):
        out += ["--ctx-checkpoints", "32" if ctx <= 32768 else "12"]
    # Instantánea cada cierto tramo del prompt durante su lectura (el nombre cambia según la versión del motor):
    # «n-tokens» cuenta tokens; «nb» cuenta lotes (de 512 tokens con el -ub que se usa aquí).
    if not any(w.split("=")[0].startswith("--checkpoint-every") for w in words):
        if re.search(r"(?<![\w-])--checkpoint-every-n-tokens(?![\w-])", text):
            out += ["--checkpoint-every-n-tokens", "2048"]
        elif re.search(r"(?<![\w-])--checkpoint-every-nb(?![\w-])", text):
            out += ["--checkpoint-every-nb", "4"]
    return out


def is_dspark(path: str | None) -> bool:
    """Borrador DSpark (LiquidAI): no es un modelo completo sino un acoplado que comparte las palabras y la salida
    del modelo principal; llama-server sólo lo carga con `--spec-type draft-dspark`."""
    return bool(path) and "dspark" in Path(str(path)).name.lower()


def find_model_file(cfg, name: str) -> str | None:
    """Ruta de un GGUF descargado a partir de su nombre de archivo."""
    if not name:
        return None
    try:
        for p in Path(cfg["models_dir"]).rglob(Path(name).name):
            if p.is_file():
                return str(p)
    except OSError:
        pass
    return None


def model_settings(cfg, model_path: str) -> dict:
    """Ajustes propios de un modelo (`local_model_settings[nombre de archivo]`)."""
    allm = cfg.get("local_model_settings") if hasattr(cfg, "get") else None
    if not isinstance(allm, dict):
        return {}
    s = allm.get(Path(model_path).name)
    return dict(s) if isinstance(s, dict) else {}


def draft_size(cfg, model_path: str) -> int:
    """Bytes del modelo borrador configurado para ese modelo (0 si no hay)."""
    p = find_model_file(cfg, str(model_settings(cfg, model_path).get("draft") or ""))
    try:
        return Path(p).stat().st_size if p else 0
    except OSError:
        return 0


def build_cmd(binary: str, model_path: str, port: int, ctx: int, threads: int, gpu_layers: int,
              extra: str, mmproj: str | None, cache_reuse: bool = True, cache_ram_mib: int | None = None,
              kv_unified: bool = False, flash_attn: str = "", draft_path: str | None = None,
              draft_opts: dict | None = None, kv_q8: bool = False, kv_k_only: bool = False,
              mtp_opts: dict | None = None) -> list[str]:
    """Argumentos de llama-server. `extra` («Argumentos extra» del usuario) manda sobre los automáticos.

    `kv_q8`: caché KV en 8 bits (K y V; sólo K con `kv_k_only`, el modo de reserva). Si el usuario ya fija
    el tipo de caché en `extra`, no se toca. `mtp_opts` (de `mtp_flags`) activa el MTP del propio modelo;
    es excluyente con el borrador: si hay `draft_path`, no se añade."""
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
    if kv_q8:
        words = (extra or "").split()
        if not any(f in words for f in _KV_FLAGS_K):
            cmd += ["--cache-type-k", "q8_0"]
        if not kv_k_only and not any(f in words for f in _KV_FLAGS_V):
            cmd += ["--cache-type-v", "q8_0"]
    if flash_attn and not any(f in (extra or "").split() for f in ("-fa", "--flash-attn")):
        cmd += ["-fa", flash_attn]
    if not any(f in (extra or "").split() for f in ("-b", "--batch-size")):
        cmd += ["-b", "2048"]
    if not any(f in (extra or "").split() for f in ("-ub", "--ubatch-size")):
        cmd += ["-ub", "512"]
    if mmproj and "--mmproj" not in (extra or ""):
        cmd += ["--mmproj", mmproj]
    cmd += checkpoint_flags(binary, extra, ctx)
    # Borrador especulativo: sólo con las opciones que el motor tiene de verdad (draft_opts sale de su --help).
    dspark = is_dspark(draft_path)
    if dspark and not (draft_opts or {}).get("spec_type"):
        draft_path = None   # motor sin --spec-type: un DSpark haría fallar la carga, así que va sin borrador
    if draft_path and draft_opts and draft_opts.get("model") \
            and not any(f in (extra or "").split() for f in ("-md", "--model-draft")):
        cmd += [draft_opts["model"], draft_path]
        if dspark and "--spec-type" not in (extra or ""):
            cmd += [draft_opts["spec_type"], "draft-dspark"]
        if draft_opts.get("max"):
            cmd += [draft_opts["max"], "16"]
        if draft_opts.get("ngl"):
            cmd += [draft_opts["ngl"], str(gpu_layers)]
    # MTP: la capa de predicción que el modelo trae dentro (`--spec-type draft-mtp`, sin modelo borrador
    # aparte). Excluyente con el borrador: el llamador ya decidió (mtp_opts sólo llega si no hay draft_path).
    if mtp_opts and mtp_opts.get("spec_type") and not draft_path:
        words = (extra or "").split()
        if not any(f in words for f in ("--spec-type", "-md", "--model-draft")):
            cmd += [mtp_opts["spec_type"], "draft-mtp"]
            if mtp_opts.get("max") and not any(w.split("=")[0] == mtp_opts["max"] for w in words):
                cmd += [mtp_opts["max"], "3"]   # punto de partida; probar 2 y 4 exige recargar el motor (caro)
    return cmd


class LlamaManager:
    def __init__(self, cfg, port: int | None = None, role: str = "main"):
        self.cfg = cfg
        self.role = role  # «main»: principal (el del chat) · «helper»: segunda ranura (ayudante)
        self.port = int(port or cfg["llama_port"])
        self.proc: subprocess.Popen | None = None
        self.model_path: str | None = None
        self.params: dict = {}
        self.state = "stopped"  # stopped | loading | ready | error
        self.error: str | None = None
        self.started_at: float | None = None
        self.logs: deque[str] = deque(maxlen=2000)
        self.no_cache_reuse: set[str] = set()  # modelos que no admiten --cache-reuse (híbridos/recurrentes)
        self.kv_k_only: set[str] = set()  # modelos/motores que no admiten V cuantizada: sólo K en 8 bits
        self._load_args: dict | None = None  # argumentos de la última carga (para reintentar sin V cuantizada)
        self._kv_retry_done = False
        self._lock = asyncio.Lock()
        self.binary: str | None = None
        self.load_progress: dict = {}
        self.last_stats: dict = {}     # tok/s reales del último turno local (para «¿Por qué va lento?»)
        self.last_used: float | None = None
        self.notice: str | None = None  # aviso breve (p. ej. «modelo liberado por inactividad»)
        atexit.register(self._kill_sync)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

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
            "port": self.port,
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
        if "failed to fit params to free device memory" in low:
            self._mark_device_oom()   # no cabía en la memoria de la gráfica: la próxima carga usa la mitad de contexto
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

    def _mark_device_oom(self) -> None:
        """llama-server avisó «failed to fit params to free device memory»: se guarda en los ajustes del modelo
        para que la siguiente carga (con contexto automático y capas en GPU) use la mitad de contexto."""
        name = Path(self.model_path or "").name
        if not name:
            return
        try:
            allm = dict(self.cfg.get("local_model_settings") or {})
            st = dict(allm.get(name) or {})
            if not st.get("halve_ctx"):
                st["halve_ctx"] = True
                allm[name] = st
                self.cfg.set("local_model_settings", allm)
        except Exception:  # noqa: BLE001  un aviso del motor no debe romper la carga
            pass

    def touch(self) -> None:
        """Marca actividad del modelo (para el apagado por inactividad)."""
        self.last_used = time.time()
        self.notice = None

    async def load(self, model_path: str, ctx: int | None = None, threads: int | None = None,
                   gpu_layers: int | None = None, extra_args: str | None = None,
                   draft: str | None = None, mtp: bool | None = None) -> dict:
        """`draft`: None = el borrador guardado del modelo; "" = sin borrador; nombre = ese borrador.
        `mtp`: None = lo que diga el ajuste guardado («mtp»); True/False = forzar con o sin MTP."""
        model_path = str(Path(model_path).expanduser())
        check_model_complete(model_path)   # antes de parar nada: un modelo incompleto no debe tumbar el que está cargado
        ms = model_settings(self.cfg, model_path)
        # Ajustes propios del modelo: sólo si el llamador no fija el valor.
        if ctx is None and ms.get("ctx") not in (None, "", "auto"):
            ctx = ms["ctx"]
        if gpu_layers is None and ms.get("gpu_layers") not in (None, "", "auto"):
            gpu_layers = ms["gpu_layers"]
        draft_name = str(ms.get("draft") or "") if draft is None else str(draft)
        use_mtp = (ms.get("mtp") is True) if mtp is None else bool(mtp)
        self._load_args = dict(model_path=model_path, ctx=ctx, threads=threads, gpu_layers=gpu_layers,
                               extra_args=extra_args, draft=draft, mtp=mtp)
        if isinstance(ctx, str) and ctx.strip().lower() == "auto":
            ctx = None
        async with self._lock:
            if self.state == "ready" and self.model_path == model_path:
                # Dos clientes a la vez no deben recargar desde cero: si ya está listo con este modelo, se reutiliza.
                p = self.params or {}
                ctx_want = 0 if ctx in (None, 0) or (isinstance(ctx, str) and ctx.strip().lower() == "auto") else \
                    (int(ctx) if str(ctx).strip().lstrip("-").isdigit() else None)
                if gpu_layers is None:
                    gl_want = None
                elif str(gpu_layers).strip().lower() == "auto":
                    gl_want = gpu_layers_auto(self.binary)   # «auto»: según el motor que ya está corriendo
                else:
                    gl_want = int(gpu_layers)
                same = ((ctx_want == 0 or ctx_want == int(p.get("ctx") or 0))
                        and (threads is None or int(threads) == int(p.get("threads") or 0))
                        and (gl_want is None or gl_want == int(p.get("gpu_layers") or 0))
                        and draft_name == str(p.get("draft_req") or "")
                        and use_mtp == bool(p.get("mtp"))
                        and (extra_args is None or str(extra_args) == str(p.get("extra_args") or "")))
                if same:
                    return self.status()
            if self._mem_snap is None:   # carga directa (sin ranuras): RAM antes de liberar el modelo anterior
                self._mem_snap = self._snapshot_mem([self])
            await self._stop_locked()
            gl_raw = gpu_layers if gpu_layers is not None else self.cfg["llama_gpu_layers"]
            gl_auto = str(gl_raw).strip().lower() == "auto"
            try:
                gl_value = 0 if gl_auto else int(gl_raw or 0)
            except (TypeError, ValueError):
                gl_value = 0
            # «auto» elige primero el motor: si sale uno de gráfica (Vulkan, CUDA o ROCm) son 99 capas;
            # si sale el de procesador, 0.
            binary = find_llama_server(self.cfg["llama_server_path"], prefer_gpu=gl_auto or gl_value > 0)
            gpu_layers_want = gpu_layers_auto(binary) if gl_auto else gl_value
            if not binary:
                self.state, self.error = "error", (
                    "No se encuentra llama-server. Instálalo desde Modelos → Motor llama.cpp "
                    "(o con install.sh en Linux)."
                )
                return self.status()
            if not Path(model_path).is_file():
                self.state, self.error = "error", f"No existe el modelo: {model_path}"
                return self.status()
            draft_path, draft_opts = None, None
            if draft_name:
                draft_path = find_model_file(self.cfg, draft_name)
                draft_opts = await asyncio.to_thread(draft_flags, binary) if draft_path else None
                if not draft_opts or (is_dspark(draft_path) and not draft_opts.get("spec_type")):
                    draft_path = None   # motor sin borrador (o sin DSpark) o archivo ausente: se carga sin él
            mtp_opts = None
            if use_mtp and not draft_path:
                # MTP: la capa de predicción que el propio modelo trae dentro. Excluyente con el borrador
                # (si hay draft_path, no se activa). Sólo con las opciones que el motor tiene de verdad.
                mtp_opts = await asyncio.to_thread(mtp_flags, binary)
                if not mtp_opts or not await asyncio.to_thread(gguf_has_mtp, model_path):
                    mtp_opts = None   # motor sin draft-mtp o GGUF sin capa nextn: se carga normal
            port = self.port
            free = False
            for _ in range(60):  # hasta ~18 s: un motor grande tarda en soltar el puerto tras cerrarlo (sobre todo en Windows)
                free = await asyncio.to_thread(port_is_free, port)
                if free:
                    break
                await asyncio.sleep(0.3)
            who = ""
            if not free:
                pid, name = await asyncio.to_thread(port_owner, port)
                if pid and name.lower().startswith("llama-server"):
                    # Un llama-server que nadie controla (de un cierre anterior de G3): ocupa el puerto de este
                    # motor, así que se cierra y se sigue.
                    log.warning("El puerto %s lo ocupaba un llama-server huérfano (PID %s): se cierra", port, pid)
                    await asyncio.to_thread(kill_pid, pid)
                    for _ in range(20):
                        free = await asyncio.to_thread(port_is_free, port)
                        if free:
                            break
                        await asyncio.sleep(0.3)
                elif pid:
                    who = f" ({name or 'programa desconocido'}, PID {pid})"
            if not free:
                self.state, self.error = "error", (
                    f"El puerto {port} ya está ocupado por otro programa{who}. Ciérralo o cambia el puerto "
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
            kv_q8 = bool(self.cfg.get("local_kv_q8", True)) and not (
                any(f in (extra or "").split() for f in _KV_FLAGS_K) and any(f in (extra or "").split() for f in _KV_FLAGS_V))
            k_only = model_path in self.kv_k_only
            # Mismo cálculo de contexto automático que el real: la caché en 8 bits ocupa la mitad.
            extra_eff = (extra or "") + ("" if not kv_q8 else
                                         (" --cache-type-k q8_0" if not any(f in (extra or "").split() for f in _KV_FLAGS_K) else "")
                                         + (" --cache-type-v q8_0" if not k_only and not any(f in (extra or "").split() for f in _KV_FLAGS_V) else ""))
            fa = FLASH_ATTN
            if kv_q8 and not k_only and not fa:
                fa = await asyncio.to_thread(flash_attn_value, binary)  # V cuantizada exige flash attention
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
                ram_free = hw.get("ram_free") or None
                snap, self._mem_snap = self._mem_snap, None
                if snap and ram_free is not None:
                    # El modelo anterior se acaba de liberar y Windows tarda en devolver la RAM: se cuenta la que se libera.
                    before, freed = snap[0], sum(b for sl, b in snap[1] if sl is self or sl.state in ("stopped", "error"))
                    ram_free = min(hw.get("ram") or (before + freed), max(ram_free, before + freed))
                # Tamaño EFECTIVO: la tabla n-gram de un modelo dividido no cuenta entera (hardware.effective_model_bytes).
                ctx_info = hardware.auto_ctx_info(
                    hardware.effective_model_bytes(model_path) + (Path(draft_path).stat().st_size if draft_path else 0),
                    gpu_layers, vram,
                    extra_args=extra_eff, model_path=model_path, ram_total_bytes=hw.get("ram") or 0,
                    ram_free_bytes=ram_free,
                    shared_gpu=bool(integrated) and not dedicated,   # la integrada usa la RAM compartida
                    min_tokens=16384 if kv_q8 else 4096)             # modelos con herramientas: nunca 4096 si cabe en 8 bits
                ctx = int(ctx_info["tokens"])
                if ms.get("halve_ctx") and gpu_layers:
                    # Una carga anterior avisó «failed to fit params to free device memory»: mitad de contexto
                    ctx = max(4096, ctx // 2 // 1024 * 1024)
                    ctx_info["reason"] += " · mitad de contexto: la carga anterior se quedó sin memoria de gráfica"
                vision = ms.get("vision") is not False   # «Visión» por modelo: activada por defecto
            else:
                vision = True
            mmproj = None
            if vision and "mmproj" not in Path(model_path).name.lower():
                mmproj = self.find_mmproj(model_path)    # desactivada: sin --mmproj se ahorra ~1 GB
            from . import hardware
            try:
                ram_bytes = await asyncio.to_thread(hardware.ram_total)
            except Exception:  # noqa: BLE001  sin RAM conocida se deja el mínimo del caché
                ram_bytes = 0
            cmd = build_cmd(binary, model_path, port, ctx, threads, gpu_layers,
                            extra or "", mmproj, cache_reuse=model_path not in self.no_cache_reuse,
                            cache_ram_mib=(ctx_info["cache_ram_mib"] if ctx_info and "cache_ram_mib" in ctx_info
                                           else (cache_ram_mib(ram_bytes) or None)), kv_unified=KV_UNIFIED,
                            flash_attn=fa, draft_path=draft_path, draft_opts=draft_opts,
                            kv_q8=kv_q8, kv_k_only=k_only, mtp_opts=mtp_opts)
            self.params = {"ctx": ctx, "threads": threads, "gpu_layers": gpu_layers, "extra_args": extra,
                           "mmproj": mmproj, "draft": Path(draft_path).name if draft_path else None,
                           "draft_req": draft_name, "mtp": bool(mtp_opts)}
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
            if self.role == "main":   # el ayudante no cambia el «último modelo» del chat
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
                    mp = self.model_path or ""
                    if (self._load_args and not self._kv_retry_done and mp not in self.kv_k_only
                            and self.cfg.get("local_kv_q8", True) and kv_error(tail)):
                        # El motor no admite la V cuantizada: se recuerda y se recarga una vez sólo con K en 8 bits.
                        self.kv_k_only.add(mp)
                        self._kv_retry_done = True
                        args = dict(self._load_args)
                        try:
                            await self.load(**args)
                        finally:
                            self._kv_retry_done = False
                        return
                    self.state, self.error = "error", f"llama-server terminó (código {proc.returncode}).\n{tail}"
                    return
                try:
                    r = await client.get(self.base_url + "/health")
                    if r.status_code == 200:
                        props = await self._read_props(client)
                        if props is not None and not self._props_match(props):
                            port = self.port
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
            try:
                proc.wait(5)   # al salir de G3: que el motor quede cerrado de verdad, no solo avisado
            except subprocess.TimeoutExpired:
                pass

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

    _mem_snap = None   # (RAM libre antes de liberar, [(ranura, bytes efectivos de su modelo)]) para el contexto automático

    @staticmethod
    def _snapshot_mem(slots) -> tuple:
        from . import hardware
        try:
            before = hardware._ram_available()
        except Exception:  # noqa: BLE001
            before = 0
        sizes = [(s, hardware.effective_model_bytes(s.model_path)) for s in slots
                 if s.model_path and s.state in ("ready", "loading")]
        return (before, sizes)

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

    async def quick_bench(self, n_predict: int = 32, prefill_tokens: int = 0) -> dict | None:
        """Generación corta para medir tok/s del motor cargado (prueba CPU frente a Vulkan).

        Con `prefill_tokens` (p. ej. 2000) mide además la lectura de contexto: un prompt largo sin caché y una sola
        palabra de salida; el resultado va en `prefill_per_second` (None si no se pudo medir)."""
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
        out = {"tokens_per_second": round(float(tps), 2),
               "prompt_per_second": timing.get("prompt_per_second"),
               "seconds": round(secs, 2), "tokens": predicted,
               "binary": self.binary,
               "engine": "vulkan" if self.binary and "vulkan" in Path(self.binary).parent.name.lower() else "cpu"}
        if prefill_tokens:
            out["prefill_per_second"] = await self._bench_prefill(prefill_tokens)
        return out

    async def _bench_prefill(self, tokens: int) -> float | None:
        """Velocidad de lectura de contexto (tokens/s) con un prompt de ~`tokens` tokens y sin caché de prompt."""
        text = PREFILL_TEXT * max(1, round(tokens * 4 / len(PREFILL_TEXT)))   # ≈4 caracteres por token
        payload = {"messages": [{"role": "user", "content": "[prueba de velocidad de lectura]\n" + text}],
                   "max_tokens": 1, "temperature": 0, "cache_prompt": False}
        t0 = time.time()
        try:
            async with httpx.AsyncClient(timeout=900, trust_env=False) as c:
                r = await c.post(self.base_url + "/v1/chat/completions", json=payload)
                r.raise_for_status()
                data = r.json()
        except (httpx.HTTPError, ValueError):
            return None
        timing = data.get("timings") or {}
        n = timing.get("prompt_n") or (data.get("usage") or {}).get("prompt_tokens")
        tps = timing.get("prompt_per_second")
        if not tps and n and timing.get("prompt_ms"):
            tps = float(n) / (float(timing["prompt_ms"]) / 1000)
        if not tps and n:
            tps = float(n) / max(0.001, time.time() - t0)
        return round(float(tps), 1) if tps else None


# --- Dos modelos a la vez ----------------------------------------------------------------------
def max_loaded(cfg) -> int:
    """Cuántos modelos locales pueden estar cargados a la vez (1 o 2).

    `local_max_loaded` es 1 o 2 a elección del usuario; 0 = automático y significa 1: un modelo
    local cada vez (decisión del usuario). Es un ajuste de este equipo: no se sincroniza."""
    try:
        v = int(cfg.get("local_max_loaded") or 0)
    except (TypeError, ValueError):
        v = 0
    return v if v in (1, 2) else 1


def fits_together(path_a: str, path_b: str, extra_a: int = 0, extra_b: int = 0) -> bool:
    """¿Cargan los dos modelos a la vez? Misma lógica de hardware.py: memoria libre real menos
    el modelo ya cargado; para el segundo, primero el contexto y después la caché de prompts
    (nunca al revés, como en el lote 15). Sin datos de memoria, no se expulsa nada por si acaso."""
    from . import hardware
    try:
        hw = hardware.detect()
    except Exception:  # noqa: BLE001
        return True
    size_a = hardware.effective_model_bytes(path_a)   # tamaño efectivo (tabla n-gram reducida)
    size_b = hardware.effective_model_bytes(path_b)
    size_a += extra_a   # modelos borrador cargados junto a cada uno
    size_b += extra_b
    info = hardware.auto_ctx_info(size_b, 0, 0, ram_free_bytes=max(0, (hw.get("ram_free") or 0) - size_a),
                                  ram_total_bytes=hw.get("ram") or 0)
    return float(info.get("free_gb") or 0) > 0.3   # margen pequeño para el arranque del motor


class LlamaSlots:
    """Dos ranuras de modelos locales: «principal» (el del chat) y «ayudante» (la segunda).

    `local_max_loaded` decide cuántas pueden vivir a la vez. Al cargar un modelo:
    - si ya está en una ranura, se reutiliza (volver a un chat no recarga nada);
    - con 2 ranuras, ocupa la libre si los dos caben en memoria (lógica de hardware.py) y, si no
      caben, libera el que se usó hace más tiempo (LRU) avisando con un texto claro;
    - con 1 ranura, se comporta como siempre: el nuevo sustituye al anterior.
    El ayudante sólo se usa en tareas pequeñas (títulos, ventana rápida…) si el usuario activa
    `local_helper_for_small`; nunca por sorpresa. Expone la misma interfaz que LlamaManager (lo
    que no es de ranuras se delega en la ranura activa) para no cambiar a quien la usa."""

    def __init__(self, cfg):
        self.cfg = cfg
        base = int(cfg["llama_port"])
        second = base + 1
        for cand in range(base + 1, base + 21):   # el primer puerto libre a partir del principal
            if port_is_free(cand):
                second = cand
                break
        self.slots = [LlamaManager(cfg, role="main"),
                      LlamaManager(cfg, port=second, role="helper")]
        self.active_idx = 0
        self.pair_notice: str | None = None   # aviso de expulsión LRU (sobrevive al touch de la carga)

    # --- delegación en la ranura activa ---------------------------------------------------------
    @property
    def active(self) -> LlamaManager:
        return self.slots[self.active_idx]

    @property
    def state(self) -> str: return self.active.state

    @property
    def ready(self) -> bool: return self.active.ready

    @property
    def model_path(self) -> str | None: return self.active.model_path

    @property
    def params(self) -> dict: return self.active.params

    @property
    def error(self) -> str | None: return self.active.error

    @property
    def notice(self) -> str | None: return self.active.notice

    @property
    def vision(self) -> bool: return self.active.vision

    @property
    def binary(self) -> str | None: return self.active.binary

    @property
    def logs(self) -> deque: return self.active.logs

    @property
    def load_progress(self) -> dict: return self.active.load_progress

    @property
    def started_at(self) -> float | None: return self.active.started_at

    @property
    def last_stats(self) -> dict: return self.active.last_stats

    @last_stats.setter
    def last_stats(self, v: dict) -> None: self.active.last_stats = v

    @property
    def base_url(self) -> str: return self.active.base_url

    find_mmproj = LlamaManager.find_mmproj

    @property
    def proc(self): return self.active.proc

    async def quick_bench(self, *a, **kw):
        return await self.active.quick_bench(*a, **kw)

    _FORWARD_SET = {"state", "error", "notice", "model_path", "params", "vision", "binary", "started_at",
                    "load_progress", "proc"}

    def __setattr__(self, name, value):
        # Escribir un atributo de la ranura (p. ej. llama.error = …) lo cambia en la activa, como antes.
        if name in LlamaSlots._FORWARD_SET and "slots" in self.__dict__:
            setattr(self.active, name, value)
        else:
            object.__setattr__(self, name, value)

    def __getattr__(self, name):
        # Red de seguridad: lo que no sea de ranuras (y no esté arriba) va a la ranura activa, como antes.
        if name.startswith("__") or name in ("slots", "active_idx"):
            raise AttributeError(name)
        return getattr(self.slots[self.active_idx], name)

    # --- ranuras ----------------------------------------------------------------------------------
    def slot_of(self, model_path: str | None) -> LlamaManager | None:
        if not model_path:
            return None
        p = Path(model_path).expanduser()
        return next((s for s in self.slots if s.model_path and Path(s.model_path) == p), None)

    def loaded(self) -> list[LlamaManager]:
        return [s for s in self.slots if s.state in ("ready", "loading")]

    def small_slot(self) -> LlamaManager | None:
        """La otra ranura («ayudante») si está lista y el usuario permite usarla en tareas pequeñas."""
        if not bool(self.cfg.get("local_helper_for_small")) or max_loaded(self.cfg) < 2:
            return None
        other = self.slots[1 - self.active_idx]
        return other if other.ready else None

    def status(self) -> dict:
        st = dict(self.active.status())
        st["notice"] = self.active.notice or self.pair_notice
        st["slots"] = [s.status() for s in self.slots]
        st["max_loaded"] = max_loaded(self.cfg)
        helper = self.small_slot()
        st["helper"] = ({"model": Path(helper.model_path).name, "port": helper.port} if helper else None)
        return st

    def touch(self) -> None:
        self.active.touch()

    def _fits(self, other_path: str, model_path: str) -> bool:
        """fits_together contando los borradores de cada modelo (sin pasar nada extra si no hay)."""
        ea, eb = draft_size(self.cfg, other_path), draft_size(self.cfg, model_path)
        return fits_together(other_path, model_path, extra_a=ea, extra_b=eb) if (ea or eb) \
            else fits_together(other_path, model_path)

    async def load(self, model_path: str, ctx: int | None = None, threads: int | None = None,
                   gpu_layers: int | None = None, extra_args: str | None = None,
                   draft: str | None = None, exclusive: bool = False, mtp: bool | None = None) -> dict:
        """`exclusive`: sólo lo usan el selector del chat y Configuración → Modelos: libera siempre los demás
        modelos locales (uno a la vez), aunque cupieran dos. Sin él (tareas, Automatizar, envíos) manda `local_max_loaded`.
        `mtp`: None = lo que diga el ajuste guardado («mtp»); True/False = forzar con o sin MTP."""
        model_path = str(Path(model_path).expanduser())
        check_model_complete(model_path)   # ANTES de liberar ningún modelo cargado y sin lanzar llama-server
        snap = LlamaManager._snapshot_mem(self.slots)   # RAM antes de liberar nada (contexto automático)
        for s in self.slots:
            s._mem_snap = snap
        notice = None
        already = self.slot_of(model_path)
        if exclusive:
            freed = []
            for s in self.slots:
                if s is already or s.state == "stopped":
                    continue
                if s.model_path:
                    freed.append(Path(s.model_path).name.removesuffix(".gguf"))
                await s.unload()
            if freed:
                notice = f"Se ha liberado {', '.join(freed)} para cargar {Path(model_path).name.removesuffix('.gguf')} (un modelo local a la vez)."
            if already is None:
                self.active_idx = 0
                st = await self.slots[0].load(model_path, ctx, threads, gpu_layers, extra_args, draft, mtp=mtp)
                return self._status_with(st, notice)
            if already.state == "loading":   # ya se está cargando: no se reinicia
                self.active_idx = self.slots.index(already)
                return self._status_with(already.status(), notice)
        if already:  # volver a un chat con su modelo: nada que recargar si es el mismo archivo
            self.active_idx = self.slots.index(already)
            st = await already.load(model_path, ctx, threads, gpu_layers, extra_args, draft, mtp=mtp)
            return self._status_with(st, notice)
        if max_loaded(self.cfg) >= 2:
            free = next((s for s in self.slots if s.state in ("stopped", "error")), None)
            if free is None:
                # Las dos ocupadas: se libera la que se usó hace más tiempo (LRU) y se avisa. Pero si el
                # modelo que quedaría no cabe con el nuevo, se libera ese en su lugar (no se dejan tres a la vez).
                victim = min(self.slots, key=lambda s: s.last_used or 0.0)
                other = next((s for s in self.slots if s is not victim and s.state == "ready"), None)
                if other and not self._fits(other.model_path or "", model_path):
                    victim = other
                name = Path(victim.model_path or "").name or "el modelo anterior"
                await victim.unload()
                notice = (f"Se ha liberado {name} porque no caben los dos modelos en memoria a la vez. "
                          f"Cargando {Path(model_path).name}.")
                free = victim
            else:
                occupied = next((s for s in self.slots if s is not free and s.state == "ready"), None)
                if occupied and not self._fits(occupied.model_path or "", model_path):
                    name = Path(occupied.model_path or "").name or "el modelo anterior"
                    await occupied.unload()
                    notice = (f"Se ha liberado {name} porque no caben los dos modelos en memoria a la vez. "
                              f"Cargando {Path(model_path).name}.")
                    free = occupied
            target = free
        else:
            target = self.slots[0]
        self.active_idx = self.slots.index(target)
        st = await target.load(model_path, ctx, threads, gpu_layers, extra_args, draft, mtp=mtp)
        return self._status_with(st, notice)

    def _status_with(self, st: dict, notice: str | None) -> dict:
        self.pair_notice = notice or None   # un aviso nuevo sustituye al anterior
        if notice:
            st = dict(st)
            st["notice"] = notice
        return st

    async def unload(self) -> dict:
        """Para todas las ranuras (es lo que espera «Liberar modelo» y el cierre de la app)."""
        for s in self.slots:
            await s.unload()
        self.active_idx = 0
        return self.status()

    async def idle_unload(self, minutes: int) -> bool:
        out = False
        for s in self.slots:
            try:
                out = bool(await s.idle_unload(minutes)) or out
            except Exception:  # noqa: BLE001  una ranura mal no impide revisar la otra
                pass
        return out

    def _kill_sync(self):
        for s in self.slots:
            s._kill_sync()
