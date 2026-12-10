"""Servidor web de G3: API + interfaz, accesible desde la red local."""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import secrets
import shutil
import platform
import re
import socket
import sqlite3
import sys
import tempfile
import time
import uuid
from collections import deque
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import httpx
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__
from .config import MASK, DATA_DIR, Config, parse_quick_actions
from .db import DB
from .files import FileAccessError, Files, ReadOnlyFiles
from .hub import Hub
from .logsetup import install_asyncio_exception_handler, setup_logging
from .memory import Memory, MemoryRejected
from .llama import LlamaManager, LlamaSlots, ModelIncompleteError, clear_binary_cache, default_threads, draft_flags, find_llama_server, gguf_has_mtp, mtp_flags
from . import router, sandbox
from . import backup, catalog, costs, mcp_server, profiles, subagent, team
from . import diag_export
from .lock import LockManager
from .mail import MailIndex, thunderbird_profiles, mail_sources
from .mcp import MCPManager
from .tasks import Scheduler, TaskError, TaskStore, next_run
from . import tasks as tasks_mod
from .profiles import profile_for
from .undo import UndoJournal, prune_undo
from .engine import EngineInstaller
from . import documents as D
from . import devtools, extras, hardware, images, ollama, pcapps, project_index, projects, prompts, web
from . import activity as activity_mod, citations, personas, thinking, titling
from .context import HistoryBuilder, wire_hash
from .sync import INTERVAL as SYNC_INTERVAL, Sync, SyncError, new_key as new_sync_key
from . import providers as providers_mod
from .providers import ProviderError, chat_stream, complete, complete_messages, list_models
from .tools import COMMAND_TOOLS, WRITE_TOOLS, ToolContext, emit_progress, pending_approvals, resolve_approval, tool_events

log = logging.getLogger("g3g3ai.server")

STATIC = Path(__file__).parent / "static"
COOKIE = "g3g3ai_token"
LOCAL_PROVIDER = "local"
LOCAL_HELPER = "local-helper"   # pseudo-proveedor: el segundo modelo cargado para tareas pequeñas (si hay y se permite)
AUTO_PROVIDER = "auto"
MAX_MESSAGE_CHARS = 200_000     # tope de un mensaje de texto: evita llenar la base y el contexto sin querer


MAX_RUNS_CLOUD = 3              # chats simultáneos con modelos en la nube
MAX_RUNS_LOCAL = 1              # ... y con el modelo local (sólo uno a la vez en esta máquina)


def concurrency_block(runs: dict, pid: str, cid: str | None) -> str | None:
    """Tope de generaciones simultáneas: máximo 3 en la nube + 1 en local (4 en total), como en Claude.

    La conversación que se reenvía (cid) no cuenta: su run anterior se cancela al crear el nuevo.
    Devuelve el mensaje de bloqueo, o None si se puede generar."""
    act = [r for r in runs.values() if not r.get("done") and (not cid or r.get("cid") != cid)]
    if pid == LOCAL_PROVIDER:
        if any(r.get("provider") == LOCAL_PROVIDER for r in act):
            return ("Ya hay una respuesta en curso con el modelo local y esta máquina sólo puede "
                    "trabajar con un modelo local a la vez. Espera a que termine o cambia a un modelo en la nube.")
    elif sum(1 for r in act if r.get("provider") != LOCAL_PROVIDER) >= MAX_RUNS_CLOUD:
        return ("Ya hay 3 respuestas en curso con modelos en la nube (máximo simultáneo). "
                "Espera a que termine alguna o detén una respuesta.")
    return None


def sse(obj: dict) -> str:
    return f"data: {json.dumps(obj, ensure_ascii=False)}\n\n"


# --- Utilidades del sistema ----------------------------------------------------------
_mem_cache: dict = {"t": 0.0, "v": {}}
last_local_stats: dict = {}   # tok/s del último turno con el modelo local (para «¿Por qué va lento?»)


def meminfo() -> dict:
    """RAM total y disponible. En Linux se lee /proc/meminfo; en Windows/macOS, con la API del sistema
    (`hardware._ram`), con una caché de 2 s porque `/api/status` se consulta a menudo."""
    now = time.time()
    if now - _mem_cache["t"] < 2:
        return _mem_cache["v"]
    if sys.platform in ("win32", "darwin"):
        total = hardware._ram()
        v = {"total": total, "available": hardware._ram_available(), "swap_total": 0} if total else {}
        _mem_cache.update(t=now, v=v)
        return v
    info = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            k, v = line.split(":", 1)
            info[k] = int(v.split()[0]) * 1024
    except OSError:
        _mem_cache.update(t=now, v={})
        return {}
    out = {"total": info.get("MemTotal", 0), "available": info.get("MemAvailable", 0),
           "swap_total": info.get("SwapTotal", 0)}
    _mem_cache.update(t=now, v=out)
    return out


def _gguf_size_b(name: str) -> float | None:
    """Parámetros (miles de millones) a partir del nombre del GGUF (4B, 30B-A3B, 8x7B)."""
    from .hub import EXPERTS_RE, MOE_RE, SIZE_RE
    n = str(name or "")
    if (m := MOE_RE.search(n)):
        return float(m.group(1))
    if (m := EXPERTS_RE.search(n)):
        return round(int(m.group(1)) * float(m.group(2)) * 0.8, 1)
    sizes = [float(x) for x in SIZE_RE.findall(n) if 0.05 <= float(x) <= 1000]
    return sizes[0] if sizes else None


def _local_meta(m: dict, cache: dict) -> dict:
    key = m.get("path") or m.get("name")
    if key not in cache:
        meta = hardware.gguf_metadata(m["path"]) if m.get("path") and not m.get("partial") else None
        cache[key] = meta or {}
    return cache[key]


def _same_pick(pick: dict, local: dict, cache: dict) -> bool:
    """¿Este modelo local es el mismo que ofrece la recomendación? Por arquitectura y tamaño del GGUF."""
    pname = str(pick.get("name") or "")
    lname = str(local.get("name") or "")
    pparams = _gguf_size_b(pname)
    if pparams is None:
        return False
    meta = _local_meta(local, cache)
    lparams = (meta.get("parameter_count") or 0) / 1e9 if meta.get("parameter_count") else _gguf_size_b(lname)
    if not lparams or abs(lparams - pparams) > max(0.5, pparams * 0.12):
        return False
    repo = str(pick.get("repo") or "").lower()
    arch = str(meta.get("arch") or "").lower()
    for family in ("qwen", "gemma", "llama", "mistral", "phi", "deepseek"):
        if family in pname.lower() and family in repo:
            return family in arch or family in lname.lower() or not arch
    return True


def _parse_int(value, label: str, default: int | None = None, lo: int | None = None,
               hi: int | None = None) -> int | None:
    """Convierte un entero de la API; «auto», vacío o None usan el valor automático. Error en español."""
    if value is None or value == "" or (isinstance(value, str) and value.strip().lower() == "auto"):
        return default
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"«{label}» debe ser un número entero (o «auto»).") from None
    if lo is not None and n < lo:
        raise ValueError(f"«{label}» no puede ser menor que {lo}.")
    if hi is not None and n > hi:
        raise ValueError(f"«{label}» no puede ser mayor que {hi}.")
    return n


def _process_ram(pid: int) -> int:
    """RAM que ocupa un proceso (bytes); 0 si no se puede saber. Sin dependencias nuevas."""
    if not pid:
        return 0
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            class PMC(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
            k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            psapi = ctypes.windll.psapi  # type: ignore[attr-defined]
            k32.OpenProcess.restype = wintypes.HANDLE
            k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
            psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
            handle = k32.OpenProcess(0x0410, False, pid)  # QUERY_INFORMATION | VM_READ
            if not handle:
                return 0
            try:
                counters = PMC()
                counters.cb = ctypes.sizeof(PMC)
                if psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                    return int(counters.WorkingSetSize)
            finally:
                k32.CloseHandle(handle)
        except (AttributeError, OSError):
            return 0
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) * 1024
    except (OSError, ValueError):
        pass
    return 0


def lan_addresses() -> list[str]:
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for res in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(res[4][0])
    except OSError:
        pass
    return sorted(ip for ip in ips if not ip.startswith("127."))


def tailscale_addresses() -> list[str]:
    """IPs de Tailscale (100.64.0.0/10), sin depender de paquetes ni de consultar la red."""
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("100.100.100.100", 1))     # la ruta de Tailscale, si existe, elige esta IP de origen
        ip = s.getsockname()[0]
        s.close()
        if ip.startswith("100.") and 64 <= int(ip.split(".")[1]) <= 127:
            ips.add(ip)
    except (OSError, ValueError, IndexError):
        pass
    for ip in lan_addresses():
        if ip.startswith("100."):
            try:
                if 64 <= int(ip.split(".")[1]) <= 127:
                    ips.add(ip)
            except (ValueError, IndexError):
                pass
    return sorted(ips)


def net_info(port: int) -> dict:
    """Datos para conectarse desde fuera y para el Wake-on-LAN; nunca secretos."""
    macs = []
    try:
        node = uuid.getnode()
        if not (node >> 40) & 1:              # si el bit de multicast está puesto es un valor aleatorio
            macs = [":".join(f"{(node >> bit) & 0xff:02X}" for bit in (40, 32, 24, 16, 8, 0))]
    except Exception:  # noqa: BLE001
        pass
    return {"lan": lan_addresses(), "tailscale": tailscale_addresses(), "macs": macs, "port": port}


async def with_keepalive(agen, every: float = 15.0):
    """Reenvía los eventos de `agen`; si pasan `every` segundos sin ninguno, produce None (latido)."""
    it = agen.__aiter__()
    nxt = asyncio.ensure_future(it.__anext__())
    try:
        while True:
            done, _ = await asyncio.wait({nxt}, timeout=every)
            if not done:
                yield None
                continue
            try:
                ev = nxt.result()
            except StopAsyncIteration:
                return
            yield ev
            nxt = asyncio.ensure_future(it.__anext__())
    finally:
        nxt.cancel()
        # Al cancelar el turno, el generador puede seguir «en marcha» y aclose() lanza
        # RuntimeError («aclose(): asynchronous generator is already running»): se ignora, no es un error del proveedor.
        if hasattr(it, "aclose"):
            with suppress(RuntimeError):
                await it.aclose()


ARTIFACT_NOTE = (
    "Si te piden una página web, una visualización, un gráfico o un diagrama, entrégalo en un único bloque de código "
    "completo y autocontenido (```html con CSS y JS dentro, ```svg o ```mermaid): el usuario lo ve funcionando en un panel "
    "al lado del chat. Para cambiarlo, vuelve a escribir el bloque entero.")
APP_FEATURES = (
    "## Qué ofrece G3 (si te preguntan si algo existe o cómo se hace, contesta con esto; nunca digas que no existe "
    "una función de esta lista)\n"
    "- Tareas programadas: sección «Tareas» (hora, días de la semana, encargo); tú también puedes crearlas con scheduled_tasks.\n"
    "- Permisos en el propio chat: el selector Manual / Semi-auto / Auto junto al cuadro de texto.\n"
    "- Archivos en el chat: con attach_file adjuntas cualquier archivo existente (abrir / mostrar en la carpeta / descargar); "
    "create_document crea Word, Excel, PowerPoint o PDF.\n"
    "- Proyectos (instrucciones y documentos compartidos), Code, Equipo de IAs, Modelos locales, búsqueda en las "
    "conversaciones, exportar una conversación (Markdown/Word/PDF), dictado por voz, Ctrl+K, copia cifrada en OneDrive/Google Drive.\n"
    "- Los PDF escaneados y las imágenes se leen con OCR en el propio equipo.\n"
    "- Equipo de IAs (sección «Equipo»): el modelo del chat hace de director y delega con team_delegate en hasta 8 "
    "miembros; cada miembro tiene nombre, papel (instrucciones de hasta 600 caracteres), modelo (cualquier proveedor "
    "configurado o el local) y herramientas «ninguna» o «sólo lectura» (leer archivos, web, correo; nunca modifica). "
    "Los miembros no ven la conversación: el director les pasa todo el contexto. Se activa con el interruptor de la sección; "
    "lo configura el usuario allí (tú no puedes crear miembros), pero puedes proponerle nombres, papeles y modelos concretos. "
    "Se pueden guardar varios equipos con nombre y asignar uno a cada proyecto (en la página del proyecto). "
    "Si te piden sugerir o diseñar un equipo para una tarea, propónlo con suggest_team: el usuario lo ve como "
    "tarjeta y lo guarda con un botón.\n"
    "- Conectores (sección «Conectores»): GitHub, servidores MCP de un catálogo (navegador, Notion, documentación, "
    "bases de datos…) o remotos por URL, y plugins compatibles con los de Claude Code (habilidades, comandos /, "
    "conectores) instalables desde un repositorio de GitHub.\n"
    "- Chats y Code son apartados separados, cada uno con su lista; las conversaciones se pueden fijar arriba y marcar como favoritas (☆).")
# Versión corta para modelos locales con contexto pequeño: la lista completa son ~600 tokens, casi una cuarta parte
# de un contexto de 4096, y bastan para que el modelo resuma la conversación antes de tener nada que resumir.
APP_FEATURES_SHORT = (
    "## Qué ofrece G3 (contesta con esto si te preguntan; nunca digas que una función de la lista no existe)\n"
    "- Tareas programadas («Tareas»; también con scheduled_tasks), permisos Manual/Semi-auto/Auto en el chat, "
    "proyectos, Code, Equipo de IAs (suggest_team), conectores MCP y plugins.\n"
    "- Archivos: attach_file para adjuntar los que ya existen, create_document para Word/Excel/PowerPoint/PDF. "
    "Los PDF escaneados y las imágenes se leen con OCR en el equipo.\n"
    "- Exportar conversaciones (Markdown/Word/PDF), dictado por voz, Ctrl+K, copia cifrada en OneDrive/Google Drive.")


def features_for(cpid: str, n_ctx: int = 0) -> str:
    """Lista de funciones del prompt de sistema. En un modelo local con poco contexto se usa la corta: la completa
    son ~600 tokens, y con 4096 de contexto eso es una cuarta parte antes de escribir nada."""
    return APP_FEATURES_SHORT if (cpid == LOCAL_PROVIDER and 0 < int(n_ctx) < 8192) else APP_FEATURES
NO_AGENT_NOTE = (
    "## Herramientas del equipo desactivadas\n"
    "El modo Agente está desactivado en este chat: no puedes leer archivos, ejecutar comandos ni ver el hardware del "
    "usuario. Si lo que pide lo necesita (hardware, archivos, correo, comandos, carpetas), díselo en una frase y dile que "
    "active «🛠 Agente» en el menú ⚙ junto al cuadro de texto; no le pidas que te pegue la salida de comandos que el agente "
    "podría obtener solo. Lo que SÍ puedes hacer siempre: crear documentos Word, Excel, PowerPoint o PDF con create_document "
    "(si te piden «un Excel», «un Word», «un PDF», créalo; nunca digas que no puedes ni ofrezcas CSV para copiar).")


def create_app(cfg: Config | None = None, data_dir: Path | None = None, port: int | None = None) -> FastAPI:
    cfg = cfg or Config()
    data_dir = data_dir or DATA_DIR
    setup_logging(data_dir)
    db = DB(data_dir / "g3g3ai.db")
    prompts.seed(db)              # biblioteca de plantillas (sólo la primera vez)
    db.prune_temp(0)              # las conversaciones temporales no sobreviven a un reinicio
    db.clear_streaming()          # marcas de «respuesta en curso» de un cierre a mitad (ya no hay nadie generando)
    files = Files(cfg)
    hub = Hub(cfg)
    llama = LlamaSlots(cfg)   # dos ranuras: principal (chat) y ayudante; misma interfaz que LlamaManager
    lock = LockManager(cfg)
    engines = {"llama": EngineInstaller(cfg, "llama"), "sd": EngineInstaller(cfg, "sd")}
    memory = Memory(db)
    sync = Sync(cfg, db, memory)
    from .cloudsync import CloudError, CloudSync
    cloud = CloudSync(cfg, sync)
    mcp_mgr = MCPManager(cfg)
    from .plugins import PluginError, Plugins
    plugins = Plugins(cfg)
    mcp_mgr.extra = plugins.mcp
    task_store = TaskStore(db)
    mail_index = MailIndex(cfg)
    session_allow: dict[str, set] = {}  # conversación -> herramientas permitidas «siempre»
    session_state: dict[str, dict] = {}  # conversación -> {"read": archivos leídos, "todos": plan de la tarea}
    # Generaciones en curso: viven aunque el cliente se desconecte, para poder reengancharse después.
    # Cada entrada: {seq, events, done, task, started, finished, changed, title, text}.
    RUNS: dict[str, dict] = {}
    ACTIVITY: deque = deque(maxlen=1000)   # avisos recientes (done/error) para /api/activity
    RUN_TTL = 600                          # los runs terminados se conservan 10 minutos

    def state_for(cid: str, conv: dict | None = None) -> dict:
        if cid not in session_state:
            todos = []
            for m in reversed((conv or {}).get("messages", [])):  # recupera el plan si el servidor se reinició
                if (m.get("meta") or {}).get("todos"):
                    todos = m["meta"]["todos"]
                    break
            session_state[cid] = {"read": {}, "todos": todos}
        return session_state[cid]

    def prune_runs() -> None:
        """Sólo se conservan durante 10 minutos las ejecuciones ya terminadas."""
        now = time.time()
        for cid, run in list(RUNS.items()):
            if run["done"] and now - run["finished"] > RUN_TTL:
                RUNS.pop(cid, None)

    def activity_add(kind: str, cid: str, title: str, text: str, approval_id: str | None = None) -> None:
        ACTIVITY.append({"type": kind, "cid": cid, "title": (title or "Conversación")[:120],
                         "text": " ".join((text or "").split())[:140], "ts": int(time.time() * 1000),
                         "approval_id": approval_id})

    async def run_stream(cid: str, after: int):
        """Reenvía los eventos posteriores a `after` y sigue en vivo hasta el done."""
        run = RUNS.get(cid)
        if run is None:
            return
        last_ping = time.time()
        run["viewers"] = run.get("viewers", 0) + 1
        try:
            # Enganche desde el principio: el texto acumulado se envía antes que los eventos, porque el
            # registro de eventos se recorta (5000) y en respuestas muy largas se perdería el comienzo.
            text_seq = run.get("text_seq", 0)
            if after == 0 and text_seq and run.get("text"):
                yield sse({"type": "start", "conversation_id": cid})
                yield sse({"type": "resume", "text": run["text"]})
                after = text_seq
            while True:
                events = list(run["events"])
                for seq, ev in events:
                    if seq > after:
                        yield f"id: {seq}\n" + (ev if isinstance(ev, str) else sse(ev))
                        after = seq
                # Se compara con run["seq"] (no con la última instantánea): el productor puede añadir el texto final
                # y marcar done entre la copia y esta comprobación, y así no se perdería el último tramo.
                if run["done"] and (run["seq"] == 0 or after >= run["seq"]):
                    break
                if time.time() - last_ping >= 15:
                    yield ": ping\n\n"
                    last_ping = time.time()
                await asyncio.sleep(0.05)           # sondeo corto: nunca se pierde un aviso del productor
        except (asyncio.CancelledError, GeneratorExit):
            pass                                    # desconectar al cliente NO cancela la generación
        finally:
            run["viewers"] = max(0, run.get("viewers", 1) - 1)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:  # errores en tareas de asyncio que nadie espera (útil cuando uvicorn crea el bucle después)
            install_asyncio_exception_handler()
        except RuntimeError:
            pass
        last = cfg["last_model"]
        if cfg["autoload_last_model"] and last and Path(last).is_file():
            try:
                await llama.load(last)
            except ModelIncompleteError:
                pass   # modelo dividido sin todas sus partes: arranca sin él (la lista de modelos lo explica)
        sync.start()
        cloud.start()
        try:
            if "pytest" not in sys.modules:   # bajo pytest el escaneo solo compite por CPU y desalinea las medidas de UI
                pcapps.cached(cfg)   # escaneo de programas en segundo plano desde el arranque: run_app ya está en el primer turno
        except Exception:  # noqa: BLE001
            log.debug("pcapps: no se pudo calentar el escaneo de programas", exc_info=True)
        # Instancia única por carpeta de datos: dos procesos con el mismo DATA_DIR duplicarían tareas.
        if tasks_mod.acquire_instance_lock():
            scheduler.start()
        else:
            log.error("Otra instancia de G3 ya está usando la carpeta de datos %s: esta no arranca su "
                       "planificador de tareas (para no ejecutarlas dos veces).", DATA_DIR)
        try:  # descargas que quedaron a medias al cerrar la app: se reanudan solas
            n = hub.resume()
            if n:
                log.info("Hub: %s descarga(s) reanudada(s) al arrancar", n)
        except Exception:  # noqa: BLE001
            log.warning("Hub: no se pudieron reanudar las descargas", exc_info=True)

        async def idle_watch():
            while True:
                await asyncio.sleep(30)
                try:
                    await llama.idle_unload(int(cfg["llama_idle_unload"] or 0))
                except Exception:  # noqa: BLE001
                    log.debug("No se pudo liberar el modelo inactivo", exc_info=True)
        idle_task = asyncio.create_task(idle_watch())
        discovery = pairing.start_discovery(discovery_info)
        if cfg["mail_enabled"]:
            mail_index.start()          # pone al día el índice del correo en segundo plano
        yield
        idle_task.cancel()
        if discovery:
            discovery.stop()
        scheduler.stop()
        tasks_mod.release_instance_lock()
        mail_index._stop = True
        sync.stop()
        cloud.stop()
        await mcp_mgr.stop()
        await llama.unload()

    async def chat_internal(body: dict) -> tuple[str | None, str, str | None, dict]:
        """Llama al propio /api/chat (con todo: herramientas, memoria, uso…) y devuelve (conversación, texto, error, done)."""
        cid, text, err, done = None, "", None, {}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://interno", timeout=3600) as c:
            async with c.stream("POST", "/api/chat", json=body, headers={"Authorization": f"Bearer {cfg['token']}"}) as r:
                if r.status_code >= 400:
                    detail = (await r.aread()).decode("utf-8", "replace")
                    try:
                        detail = json.loads(detail).get("detail", detail)
                    except ValueError:
                        pass
                    return None, "", str(detail), {}
                async for line in r.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    ev = json.loads(line[5:])
                    if ev["type"] == "start":
                        cid = ev["conversation_id"]
                    elif ev["type"] == "content":
                        text += ev["text"]
                    elif ev["type"] == "error":
                        err = ev["message"]
                    elif ev["type"] == "done":
                        done = ev
        return cid, text, err, done

    async def mcp_call(name: str, args: dict) -> tuple[str, bool]:
        if name == "list_models":
            if args.get("provider"):
                try:
                    ms = await list_models(provider_for(str(args["provider"]), allow_cloud=True))
                except (ProviderError, httpx.HTTPError, HTTPException) as e:
                    return f"No se pudo listar: {getattr(e, 'detail', e)}", True
                return "\n".join(f"{args['provider']}::{m}" for m in ms) or "(sin modelos)", False
            lines = [f"local — {'cargado: ' + (llama.status()['model'] or '') if llama.ready else 'no hay modelo local cargado'}"]
            for p in cfg["providers"]:
                if p.get("enabled") and (p.get("api_key") or str(p.get("base_url", "")).startswith("http://")):
                    lines.append(f"{p['id']} — {p['name']} (usa list_models con provider={p['id']} para ver sus modelos)")
            dm = cfg["mcp_default_model"]
            lines.append(f"Modelo por defecto para «ask»: {dm or ('local' if llama.ready else 'ninguno: indica model')}")
            return "\n".join(lines), False
        prompt = str(args.get("prompt") or "").strip()
        if not prompt:
            return "Falta «prompt».", True
        pid, model = mcp_server.parse_model(args.get("model") or cfg["mcp_default_model"])
        if pid is None and model:
            return "Indica el modelo como «proveedor::modelo» (o «local»); mira list_models.", True
        if pid is None:
            if not llama.ready:
                return ("No hay modelo por defecto ni modelo local cargado. Indica «model» (ver list_models) o elige uno en "
                        "G3 → Ajustes → Correo e integraciones → «Modelo para Claude».", True)
            pid, model = LOCAL_PROVIDER, "local"
        tools = bool(args.get("use_tools"))
        body = {"message": prompt, "provider": pid, "model": model, "use_tools": tools, "use_web": bool(args.get("web")),
                "mode": "edits" if args.get("mode") == "edit" else "plan", "unattended": True}
        if args.get("conversation_id"):
            body["conversation_id"] = str(args["conversation_id"])
        if args.get("workdir"):
            body["workdir"] = str(args["workdir"])
        cid, text, err, done = await chat_internal(body)
        if cid and not args.get("conversation_id"):
            db.update_conversation(cid, title=("Claude: " + " ".join(prompt.split()))[:60])
        if err and not text.strip():
            return f"G3 no pudo responder: {err}", True
        shown = llama.status()["model"] if pid == LOCAL_PROVIDER else model
        return f"{text.strip()}\n\n[conversation_id: {cid} · modelo: {shown}]", False

    def _stop_chat_run(cid: str | None) -> None:
        """Cancela la generación interna de una tarea (al agotarse el tiempo o cancelarse la ejecución)."""
        if not cid:
            return
        run = RUNS.get(cid)
        if run and run.get("task") and not run["task"].done():
            run["task"].cancel()

    async def _wait_chat_run_end(cid: str | None, cap: float = 8.0) -> None:
        """Espera (con tope corto) a que la generación deje de correr de verdad: si no, seguiría trabajando con
        las herramientas sin límite aunque la ejecución ya se hubiera dado por terminada."""
        if not cid:
            return
        t = (RUNS.get(cid) or {}).get("task")
        if not t or t.done():
            return
        try:
            await asyncio.wait_for(asyncio.shield(t), cap)
        except asyncio.CancelledError:
            if not t.cancelled():
                raise                      # nuestra propia cancelación: no se traga
        except Exception:  # noqa: BLE001  (el tope está para no bloquear al resto de tareas)
            pass

    async def _stop_task_run(task: dict) -> None:
        """Para la ejecución de una tarea programada (al agotarse el tiempo o cancelarse) y espera su final
        real antes de que el planificador suelte el semáforo."""
        cid = task.get("_conv")
        _stop_chat_run(cid)
        await _wait_chat_run_end(cid)

    def _quota_error(pid: str, conv: str | None = None) -> dict:
        return {"status": "error", "conv": conv,
                "summary": f"Cuota agotada del proveedor «{pid}». Cambia el modelo de la tarea e inténtalo de nuevo.",
                "tokens_in": 0, "tokens_out": 0, "cost": 0.0, "denied_count": 0, "denied_detail": None}

    async def run_task(task: dict) -> dict:
        """Ejecuta una tarea programada llamando al propio /api/chat en modo sin supervisión.

        Devuelve el resultado estructurado para task_runs: {status, conv, summary, tokens_in, tokens_out, cost,
        denied_count, denied_detail}. La conversación 🕒 se crea ANTES de lanzar la petición y su id viaja en el
        cuerpo: así siempre se sabe qué parar si se agota el tiempo (el stream de httpx se lee al final y el
        evento «start» llegaría tarde). Sólo se reintentan los errores transitorios (429 sin mensaje de cuota,
        5xx, timeouts/errores de red) y sólo si la ejecución aún no ha ejecutado herramientas con efectos
        (escritura, comandos…): si ya las ejecutó, no se repiten los cambios. La cuota agotada y el resto de
        errores no se reintentan. Un error con texto parcial es «error», nunca «Terminada»."""
        pid, model = task["provider"] or LOCAL_PROVIDER, task["model"] or "local"

        def fail(summary: str, conv: str | None = None) -> dict:
            return {"status": "error", "conv": conv, "summary": summary[:300], "tokens_in": 0, "tokens_out": 0,
                    "cost": 0.0, "denied_count": 0, "denied_detail": None}

        if pid == LOCAL_PROVIDER and not llama.ready and llama.state != "loading" and not pick_local_model():
            return fail("No se ejecutó: no hay ningún modelo local descargado.")   # si lo hay, /api/chat lo carga solo
        if pid != LOCAL_PROVIDER and cfg["local_only"]:
            return fail("No se ejecutó: Modo solo local activo (no se usan proveedores de la nube).")
        if pid != LOCAL_PROVIDER and not provider_available(pid):
            return fail(f"No se ejecutó: el proveedor «{pid}» no está disponible o no tiene clave.")
        prompt = prompts.expand_command(db, task["prompt"])   # un encargo «/atajo …» usa su plantilla
        body = {"message": tasks_mod.render_prompt(prompt), "provider": pid, "model": model,
                "use_tools": True,
                "use_web": web.tools_enabled(cfg),  # con «web_mode» desactivado, las tareas tampoco buscan
                "mode": task["mode"], "unattended": True, "task_level": task.get("level"),
                "task_scope": {"write_roots": task["write_roots"] or None,
                               "create_only": bool(task["create_only"])},
                "system": (cfg["default_system_prompt"] or "") + "\n\nTrabajas en SEGUNDO PLANO, sin supervisión: nadie puede "
                          "aprobar acciones. Si algo se deniega, sigue sin ello. Termina con un informe breve de lo que hiciste y encontraste."}
        if task.get("workdir"):
            body["workdir"] = task["workdir"]

        conv = db.create_conversation(title=f"🕒 {task['name']} · {time.strftime('%d/%m %H:%M')}"[:60],
                                      provider=pid, model=model, system=body.get("system"))
        cid = conv["id"]
        task["_conv"] = cid                    # por si hay que cancelar o reportar la conversación
        body["conversation_id"] = cid
        task_store.attach_conv(task.get("_run_id"), cid)

        def on_start(started_cid: str) -> None:
            db.update_conversation(started_cid, title=f"🕒 {task['name']} · {time.strftime('%d/%m %H:%M')}"[:60])

        track: dict = {"conv": cid}
        try:
            attempt, res, effects = 0, None, 0    # effects: herramientas con efecto ya ejecutadas
            eff_total = eff_denied = 0
            while True:
                res = await tasks_mod.chat_attempt(app, cfg["token"], body, track, on_start)
                effects += int(res.get("effect_ok") or 0)
                eff_total += int(res.get("effect_total") or 0)
                eff_denied += int(res.get("effect_denied") or 0)
                code, error = res["code"], res["error"]
                if code and code >= 400:
                    kind = tasks_mod.classify_failure(code, error or "")
                elif error:
                    kind = tasks_mod.classify_failure(code, error)   # error del stream (con o sin texto parcial)
                else:
                    kind = None
                if kind is None:                     # sin error: ya está
                    break
                if kind == "quota":
                    return _quota_error(pid, res.get("conv") or cid)
                if kind != "transient":              # los errores no transitorios no se reintentan nunca
                    return fail(f"Falló: {error or f'HTTP {code}'}", res.get("conv") or cid)
                if effects:
                    # ya se ejecutaron acciones con efectos (escritura, comandos…): reintentar repetiría cambios
                    return fail(f"Falló: {error or f'HTTP {code}'} · No se reintenta porque ya había hecho cambios",
                                res.get("conv") or cid)
                if attempt < len(tasks_mod.RETRY_DELAYS):
                    delay = tasks_mod.RETRY_DELAYS[attempt]
                    log.warning("Tarea «%s»: error transitorio (%s); reintento %d en %d s",
                                task["name"], (error or code), attempt + 1, delay)
                    slot = task.get("_slot")
                    if slot is not None:
                        slot.release()               # el semáforo no se retiene durante la espera del reintento
                    await asyncio.sleep(delay)
                    if slot is not None:
                        await slot.acquire()         # …y se vuelve a pedir al reanudar
                    # antes de reintentar se vuelve a leer la tarea: puede haberse pausado o borrado
                    cur = task_store.get(task["id"])
                    if cur is None or (task.get("enabled") and not cur["enabled"]):
                        return {"status": "skipped", "conv": res.get("conv") or cid,
                                "summary": "La tarea se pausó o se borró durante la ejecución: se cancelaron los reintentos",
                                "tokens_in": 0, "tokens_out": 0, "cost": 0.0,
                                "denied_count": 0, "denied_detail": None}
                    attempt += 1
                    if res.get("conv"):
                        body["conversation_id"] = res["conv"]   # un solo hilo de conversación por ejecución
                    continue
                # reintentos agotados: un 429 es «el proveedor está saturado», salvo que hable de cuota
                if code == 429 and re.search(r"cuota|quota|insufficient|limit", error or "", re.I):
                    return _quota_error(pid, res.get("conv") or cid)
                if code == 429:
                    return fail(f"El proveedor «{pid}» está saturado: {error or 'HTTP 429'}. Inténtalo más tarde.",
                                res.get("conv") or cid)
                return fail(f"Falló: {error or f'HTTP {code}'}", res.get("conv") or cid)
        except asyncio.CancelledError:
            _stop_chat_run(task.get("_conv") or track.get("conv"))
            raise
        except Exception as e:  # noqa: BLE001  (stream caído: parar la generación interna antes de devolver error)
            # Sin esto, el planificador ya habría soltado el semáforo mientras la generación interna sigue
            # corriendo (escribiendo en la conversación y ejecutando herramientas) sin límite por detrás.
            log.exception("Tarea «%s»: falló la llamada al chat", task.get("name"))
            try:
                await _stop_task_run(task)
            except Exception:  # noqa: BLE001
                log.exception("Tarea «%s»: no se pudo parar su generación interna", task.get("name"))
            return fail(f"Falló: {str(e)[:200]}", task.get("_conv") or track.get("conv"))
        cid = res.get("conv") or body.get("conversation_id")
        text = res["text"]
        denied = res.get("denied") or []
        used_in, used_out, cost = 0, 0, 0.0
        conv = db.get_conversation(cid) if cid else None
        for m in reversed((conv or {}).get("messages") or []):
            if m["role"] == "assistant":
                u = (m.get("meta") or {}).get("usage") or {}
                used_in, used_out, cost = u.get("in") or 0, u.get("out") or 0, u.get("cost") or 0.0
                break
        all_effect_denied = eff_total > 0 and eff_denied == eff_total   # todo lo que intentó con efecto, denegado
        status = tasks_mod.run_outcome(text, None, len(denied), res.get("tools_ok") or 0,
                                       all_effect_denied=all_effect_denied)
        summary = " ".join(text.split())[:240] if text.strip() else "(sin texto)"
        if denied:
            summary = (summary + " · " + tasks_mod.denied_note(denied))[:300]
        return {"status": status, "conv": cid, "summary": summary, "tokens_in": used_in, "tokens_out": used_out,
                "cost": cost, "denied_count": len(denied),
                "denied_detail": "; ".join((f"{d.get('tool', '?')}: {d.get('summary', '')}" for d in denied))[:600]
                or None}

    def _prune_undo_files() -> None:
        """Limpieza diaria de DATA_DIR/undo y archivado automático de conversaciones sin actividad."""
        try:
            res = prune_undo(int(cfg["undo_max_mb"] or 0), int(cfg["undo_max_days"] or 0))
        except Exception:  # noqa: BLE001  (la limpieza nunca debe tumbar el servidor)
            log.exception("Falló la limpieza de las copias de deshacer")
            res = {"folders": 0, "bytes": 0}
        if res["folders"]:
            log.info("Limpieza de «deshacer»: %d carpetas, %.1f MB liberados",
                     res["folders"], res["bytes"] / (1024 * 1024))
        try:
            days = int(cfg["archive_after_days"] or 0)
            if days > 0:
                n = db.auto_archive_before(time.time() - days * 86400)
                if n:
                    log.info("Archivadas %d conversaciones sin actividad en %d días", n, days)
        except Exception:  # noqa: BLE001
            log.exception("Falló el archivado automático de conversaciones")
        try:
            n = db.prune_tombstones(180)
            if n:
                log.info("Podadas %d lápidas de borrado con más de 180 días", n)
        except Exception:  # noqa: BLE001
            log.exception("Falló el podado de lápidas de sincronización")

    def _prune_temps() -> None:
        """Podado periódico de los chats temporales: más de 1 h sin actividad y sin generación en curso."""
        try:
            live = {cid for cid, run in RUNS.items() if not run["done"]}
            n = db.prune_temp(3600, skip=live)
            if n:
                log.info("Borradas %d conversaciones temporales sin actividad", n)
        except Exception:  # noqa: BLE001  (la limpieza nunca debe tumbar el servidor)
            log.exception("Falló la limpieza de conversaciones temporales")

    async def run_task_notified(task: dict) -> dict:
        """Ejecuta la tarea y avisa en el escritorio de cómo acabó (las omitidas no avisan)."""
        res = await run_task(task)
        st = (res or {}).get("status")
        if st in ("ok", "partial", "denied", "error", "timeout"):
            title = f"Tarea {'fallida' if st in ('error', 'timeout') else 'terminada'}: {task.get('name', '')}"
            app_notify(title, (res or {}).get("summary") or "", (res or {}).get("conv"))
        return res

    scheduler = Scheduler(task_store, run_task_notified, daily=_prune_undo_files, hourly=_prune_temps,
                          stop_run=_stop_task_run)

    app = FastAPI(title="G3", version=__version__, lifespan=lifespan)
    app.state.mcp = mcp_mgr
    app.state.cfg, app.state.db, app.state.llama, app.state.hub = cfg, db, llama, hub
    app.state.task_store = task_store
    app.state.scheduler = scheduler
    app.state.session_allow = session_allow   # «permitir siempre aquí» por conversación (para pruebas/inspección)
    app.state.lock = lock                     # estado del bloqueo (PIN / Windows Hello)
    app.state.notifier = None       # la app de escritorio lo rellena con su aviso nativo (desktop_extras)
    app.state.port = int(port) if port else None   # puerto real en escucha (si difiere del de config)

    def app_notify(title: str, body: str = "", cid: str | None = None) -> None:
        """Aviso nativo si la app de escritorio está cargada; en servidor/Android no hace nada."""
        fn = getattr(app.state, "notifier", None)
        if not callable(fn):
            return
        try:
            fn(title, body, cid=cid)
        except Exception:  # noqa: BLE001  (un aviso nunca debe tumbar una tarea)
            log.exception("Falló el aviso nativo")

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        """Errores HTTP de la API en español; los mensajes propios y la interfaz web se dejan como estaban."""
        detail = exc.detail
        if isinstance(detail, str) and (request.url.path == "/api" or request.url.path.startswith("/api/")):
            detail = {"Not Found": "No encontrado", "Method Not Allowed": "Método no permitido"}.get(detail, detail)
        return JSONResponse({"detail": detail}, status_code=exc.status_code, headers=getattr(exc, "headers", None))

    @app.exception_handler(Exception)
    async def unhandled_error(request: Request, exc: Exception):
        # Sólo método y ruta: nunca cuerpos, cabeceras, tokens ni contraseñas.
        log.exception("Error no controlado en %s %s", request.method, request.url.path)
        return PlainTextResponse("Internal Server Error", status_code=500)

    # --- Autenticación --------------------------------------------------------------
    SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

    def local_host(request: Request) -> bool:
        """¿El Host es local? Sin esto, un sitio web puede apuntar su dominio a 127.0.0.1 (DNS rebinding) y entrar
        sin contraseña, y un túnel o proxy inverso (donde todo llega desde 127.0.0.1) se saltaría la contraseña.
        `request.url.hostname` ya trae el host en minúsculas y sin puerto."""
        return (request.url.hostname or "").lower() in ("localhost", "127.0.0.1", "::1")

    def cross_site(request: Request) -> bool:
        """¿La petición la manda una web ajena abierta en el navegador? (CSRF: cualquier página puede hacer un
        POST a localhost). El navegador añade Origin cuando la petición cambia algo; si no cuadra con el Host,
        viene de otro sitio. Sec-Fetch-Site lo confirma, y sirve para las peticiones simples (multipart)."""
        if request.method in SAFE_METHODS:
            return False
        origin = (request.headers.get("origin") or "").strip().lower()
        if origin:
            if EXT_ORIGIN.match(origin):
                return False   # extensiones del navegador: se autorizan con token, nunca con cookies ni CORS abierto
            if origin == "null":  # iframe en sandbox o file://
                return True
            # Host propio: el de la petición, o el que puso un proxy inverso delante (X-Forwarded-Host).
            host = (request.headers.get("host") or "").strip().lower()
            fwd = (request.headers.get("x-forwarded-host") or "").strip().lower()
            ohost = origin.split("://", 1)[-1].split("/", 1)[0]
            return ohost not in {h for h in (host, fwd, host.split(":")[0], fwd.split(":")[0]) if h}
        return (request.headers.get("sec-fetch-site") or "").strip().lower() in ("cross-site", "same-site")

    # Extensión del navegador (Chrome/Edge, Manifest V3): CORS SÓLO para sus orígenes y siempre con la
    # contraseña (token) de la API. Nunca se abre CORS a webs normales.
    EXT_ORIGIN = re.compile(r"^(chrome-extension|extension)://", re.I)

    def extension_origin(request: Request) -> str:
        origin = (request.headers.get("origin") or "").strip()
        return origin if EXT_ORIGIN.match(origin) else ""

    def cors_headers(origin: str) -> dict:
        return {"Access-Control-Allow-Origin": origin,
                "Access-Control-Allow-Methods": "GET, POST, PUT, PATCH, DELETE, OPTIONS",
                "Access-Control-Allow-Headers": "Authorization, Content-Type",
                "Access-Control-Max-Age": "600",
                "Vary": "Origin"}

    def request_token(request: Request) -> str:
        token = request.cookies.get(COOKIE) or request.query_params.get("token") or ""
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            token = auth[7:].strip()
        return token

    def token_ok(request: Request) -> bool:
        """¿Trae el token real de la API? (para la extensión: el acceso local sin contraseña no basta)."""
        token = request_token(request)
        return bool(token) and secrets.compare_digest(token, cfg["token"])

    def header_token_ok(request: Request) -> bool:
        auth = request.headers.get("authorization") or ""
        tok = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        return bool(tok) and secrets.compare_digest(tok, cfg["token"])

    def authorized(request: Request) -> bool:
        client = request.client.host if request.client else ""
        if cfg["localhost_without_token"] and client in ("127.0.0.1", "::1") and local_host(request):
            return True
        return token_ok(request)

    @app.middleware("http")
    async def auth_mw(request: Request, call_next):
        path = request.url.path
        api = path.startswith("/api/") or path.startswith("/v1/") or path == "/mcp"
        ext = extension_origin(request)
        if api and cross_site(request):
            return JSONResponse({"detail": "Petición de otro sitio web: bloqueada"}, status_code=403)
        if request.method == "OPTIONS" and ext and api:
            # Preflight de la extensión: sin token (todavía no lo lleva); la petición real sí lo exige y sólo
            # con él se devuelven las cabeceras CORS.
            return Response(status_code=204, headers=cors_headers(ext))
        if (api and path not in ("/api/login", "/api/sync/exchange", "/api/pair", "/api/discover")):  # sincronización cifrada; emparejar y descubrir sin contraseña
            # Una extensión sólo entra con el token en la cabecera Authorization: ni el acceso local sin
            # contraseña ni la cookie de la interfaz le valen (otra extensión instalada no debe colarse).
            if not (header_token_ok(request) if ext else authorized(request)):
                return JSONResponse({"detail": "No autorizado"}, status_code=401)
        # Bloqueo de la app: afecta a la interfaz (cookie o acceso local), NO a los clientes con token Bearer
        # (extensión, OpenCode, app Android con su token).
        if api and not header_token_ok(request):
            lock.maybe_auto_lock()
            exempt = path.startswith("/api/lock/") or path in ("/api/status", "/api/login")
            if lock.enabled and lock.locked and not exempt:
                return JSONResponse({"detail": "G3 está bloqueado. Introduce el PIN para continuar.",
                                     "locked": True}, status_code=423)
            if not lock.locked:
                lock.touch()
        response = await call_next(request)
        # Permite entrar con ?token=... (p.ej. desde un QR) y lo recuerda en una cookie.
        qt = request.query_params.get("token")
        if path == "/" and qt and secrets.compare_digest(qt, cfg["token"]):
            response.set_cookie(COOKIE, qt, max_age=3600 * 24 * 365, httponly=True, samesite="lax")
        if ext and (header_token_ok(request) or path in ("/api/pair", "/api/login", "/api/discover")):
            # Sólo con token (o en el emparejamiento por código, que lo devuelve) recibe cabeceras CORS la extensión.
            response.headers.update(cors_headers(ext))
        return response

    # --- Conectar el móvil: código de emparejamiento, QR y descubrimiento en la red ---------------------
    from . import pairing, qr as qrlib
    pairing_state = pairing.Pairing()

    def device_name() -> str:
        return socket.gethostname()

    def listen_port() -> int:
        """Puerto real en escucha (--port o el que haya elegido uvicorn), no el guardado en config.json."""
        return int(getattr(app.state, "port", None) or cfg["port"])

    def discovery_info() -> dict:
        return pairing.info(device_name(), listen_port(), __version__)

    @app.get("/api/discover")
    async def discover():
        """Quién soy (nombre, puerto y versión); sin secretos. La app lo usa para ver si el PC está en línea."""
        return discovery_info()

    @app.post("/api/pair/new")
    async def pair_new(request: Request):
        """Código nuevo de 6 cifras (10 min) con su QR. Sólo desde el propio equipo o con sesión iniciada."""
        code, expires = pairing_state.new_code()
        ips = lan_addresses()
        port = listen_port()
        link = pairing.pair_link(ips, port, code)
        urls = [f"http://{ip}:{port}" for ip in ips + tailscale_addresses()]   # primero la LAN, luego Tailscale
        return {"code": code, "expires": expires, "link": link, "name": device_name(), "port": port,
                "urls": urls,
                "qr": qrlib.svg(link, dark="#1f1e1d", light="#ffffff") if link else None}

    @app.post("/api/pair")
    async def pair_redeem(body: dict):
        try:
            pairing_state.redeem(str(body.get("code") or ""))
        except pairing.PairError as e:
            raise HTTPException(401, str(e)) from e
        r = JSONResponse({"ok": True, "token": cfg["token"], "name": device_name(), "version": __version__})
        r.set_cookie(COOKIE, cfg["token"], max_age=3600 * 24 * 365, httponly=True, samesite="lax")
        return r

    @app.get("/m", response_class=HTMLResponse)
    async def pair_page(c: str = ""):
        """Página a la que lleva el QR: abrir la app o usar el navegador."""
        import html as _html
        code, _ = pairing_state.current()
        if not code or c != code:
            return HTMLResponse(pairing.PAGE.split("<a class=\"btn p\"")[0].replace("__NAME__", _html.escape(device_name()))
                                + "<p>Este código ya no vale. Genera uno nuevo en el PC: <b>Ajustes → Acceso → Conectar el móvil</b>.</p>"
                                "</main></body></html>", status_code=410)
        urls = [f"http://{ip}:{listen_port()}" for ip in lan_addresses() + tailscale_addresses()]
        page = (pairing.PAGE.replace("__NAME__", _html.escape(device_name()))
                .replace("__INTENT__", _html.escape(pairing.app_intent(urls, code, device_name()), quote=True))
                .replace("__CODE__", code))
        return HTMLResponse(page, headers={"Cache-Control": "no-store"})

    @app.post("/api/login")
    async def login(body: dict):
        token = str(body.get("token", ""))
        if not secrets.compare_digest(token, cfg["token"]):
            raise HTTPException(401, "Contraseña incorrecta")
        r = JSONResponse({"ok": True})
        r.set_cookie(COOKIE, token, max_age=3600 * 24 * 365, httponly=True, samesite="lax")
        return r

    @app.post("/api/logout")
    async def logout():
        r = JSONResponse({"ok": True})
        r.delete_cookie(COOKIE)
        return r

    # --- Bloqueo de la app -------------------------------------------------------------
    def local_request(request: Request) -> bool:
        return bool(request.client and request.client.host in ("127.0.0.1", "::1") and local_host(request))

    def rp_id(request: Request) -> str:
        return (request.url.hostname or "localhost").lower()

    def request_origin(request: Request) -> str:
        return request.headers.get("origin") or f"{request.url.scheme}://{request.url.netloc}"

    @app.get("/api/lock/state")
    async def lock_state():
        lock.maybe_auto_lock()
        return lock.state()

    @app.post("/api/lock/unlock")
    async def lock_unlock(body: dict):
        res = lock.unlock(str(body.get("pin") or ""))
        return JSONResponse(res, status_code=200 if res.get("ok") else (429 if res.get("retry_after") else 401))

    @app.post("/api/lock/lock")
    async def lock_now():
        if not lock.enabled:
            raise HTTPException(409, "El bloqueo no está activado. Actívalo en Ajustes → Seguridad.")
        lock.lock()
        return {"ok": True, "locked": True}

    @app.post("/api/lock/setup")
    async def lock_setup(body: dict):
        if lock.locked:
            raise HTTPException(423, "La app está bloqueada: desbloquéala antes de cambiar el PIN.")
        if lock.enabled and not verify_current_pin(body.get("current_pin") or ""):
            raise HTTPException(403, "El PIN actual no es correcto.")
        try:
            lock.set_pin(str(body.get("pin") or ""), int(body.get("after_minutes") or 0))
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        return {"ok": True, **lock.state()}

    def verify_current_pin(pin: str) -> bool:
        from .lock import verify_pin
        return bool(pin) and verify_pin(str(pin), cfg["lock_pin_hash"], cfg["lock_pin_salt"])

    @app.post("/api/lock/disable")
    async def lock_disable(body: dict):
        if lock.locked:
            raise HTTPException(423, "La app está bloqueada: desbloquéala antes de quitar el bloqueo.")
        if lock.enabled and not verify_current_pin(body.get("pin") or ""):
            raise HTTPException(403, "El PIN no es correcto.")
        lock.disable()
        return {"ok": True, **lock.state()}

    @app.get("/api/lock/webauthn/options")
    async def lock_webauthn_options(request: Request, mode: str = "login"):
        if not local_request(request):
            raise HTTPException(403, "Windows Hello sólo está disponible en el propio equipo.")
        ch = lock.new_challenge()
        if mode == "register":
            if lock.locked:
                raise HTTPException(423, "La app está bloqueada: desbloquéala antes de vincular Windows Hello.")
            return {"publicKey": {
                "challenge": ch, "rp": {"name": "G3", "id": rp_id(request)},
                "user": {"id": base64.urlsafe_b64encode(
                            (cfg["device_id"] or secrets.token_hex(8)).encode()).rstrip(b"=").decode(),
                         "name": "g3g3ai", "displayName": "G3"},
                "pubKeyCredParams": [{"type": "public-key", "alg": -7}, {"type": "public-key", "alg": -257}],
                "authenticatorSelection": {"authenticatorAttachment": "platform", "userVerification": "required",
                                           "residentKey": "preferred"},
                "timeout": 120000, "attestation": "none"}}
        return {"publicKey": {"challenge": ch, "rpId": rp_id(request), "timeout": 120000,
                              "userVerification": "required",
                              "allowCredentials": ([{"type": "public-key",
                                                     "id": json.loads(cfg["lock_webauthn"])["credential_id"]}]
                                                   if lock.webauthn else [])}}

    @app.post("/api/lock/webauthn/register")
    async def lock_webauthn_register(request: Request, body: dict):
        if not local_request(request):
            raise HTTPException(403, "Windows Hello sólo está disponible en el propio equipo.")
        res = lock.webauthn_register(body, rp_id(request), request_origin(request))
        return JSONResponse(res, status_code=200 if res.get("ok") else 400)

    @app.post("/api/lock/webauthn/login")
    async def lock_webauthn_login(request: Request, body: dict):
        if not local_request(request):
            raise HTTPException(403, "Windows Hello sólo está disponible en el propio equipo.")
        res = lock.webauthn_assert(body, rp_id(request), request_origin(request))
        return JSONResponse(res, status_code=200 if res.get("ok") else 401)

    @app.post("/api/access/token")
    async def access_new_token(request: Request):
        """Cambia la contraseña de acceso (sólo desde este equipo). Los dispositivos ya conectados tendrán que
        volver a introducirla."""
        if not (request.client and request.client.host in ("127.0.0.1", "::1") and local_host(request)):
            raise HTTPException(403, "Sólo se puede cambiar desde el propio equipo")
        token = secrets.token_urlsafe(9)
        cfg.set("token", token)
        r = JSONResponse({"ok": True, "token": token,
                          "detail": "Contraseña cambiada. Los demás dispositivos tendrán que reconectarse."})
        r.set_cookie(COOKIE, token, max_age=3600 * 24 * 365, httponly=True, samesite="lax")
        return r

    # --- Estado / ajustes -------------------------------------------------------------
    @app.get("/api/status")
    async def status(request: Request):
        # Bloqueado: la interfaz sólo recibe lo justo para pintar la pantalla de PIN.
        if lock.enabled and lock.locked and not header_token_ok(request):
            return {"version": __version__, "locked": True, "lock": lock.state(), "is_local": False,
                    "token": None,
                    "budget_monthly": costs.budget_limit(cfg), "budget_hard_stop": bool(cfg["budget_hard_stop"])}
        # «local» de verdad: desde el propio equipo Y pedido con un Host local (un túnel llega como 127.0.0.1).
        is_local = bool(request.client and request.client.host in ("127.0.0.1", "::1") and local_host(request))
        port = listen_port()
        last_model = cfg["last_model"] or ""
        try:
            last_size = Path(last_model).stat().st_size if last_model and Path(last_model).is_file() else 0
        except OSError:
            last_size = 0
        return {
            "version": __version__,
            "db_ok": db.ok,
            "config_warning": cfg.warning or None,
            "extras": extras.summary(),
            "ocr": ocr_ok(),
            "llama": llama_status_view(),
            "last_model": {"path": last_model, "size": last_size} if last_model else None,
            "memory": meminfo(),
            "cpu_count": os.cpu_count(),
            "default_threads": default_threads(),
            "hostname": socket.gethostname(),
            "urls": [f"http://{ip}:{port}" for ip in lan_addresses()],
            "net": net_info(port),   # LAN, Tailscale y MAC para conectarse desde fuera / despertar el PC
            # El token completo sólo se muestra en el propio dispositivo.
            "token": cfg["token"] if is_local else None,
            "disk_free": shutil.disk_usage(hub.models_dir).free,
            "downloads_active": sum(1 for d in hub.downloads.values()
                                    if d["status"] in ("pending", "downloading", "retrying")),
            "platform": f"{platform.system()} {platform.machine()}",
            "sandbox": {"available": sandbox.bwrap_path() is not None, "active": sandbox.available(cfg),
                        "supported": sys.platform.startswith("linux")},
            "is_local": bool(is_local),
            "locked": bool(lock.locked),
            "lock": lock.state(),
            "budget_monthly": costs.budget_limit(cfg),
            "budget_hard_stop": bool(cfg["budget_hard_stop"]),
            "budget_override": cfg["budget_override_month"] == costs.month_key(),
            "router": {"fast": cfg["router_fast"], "strong": cfg["router_strong"], "mode": cfg["router_mode"],
                       "fast_ok": provider_available(router.split(cfg["router_fast"])[0]),
                       "strong_ok": provider_available(router.split(cfg["router_strong"])[0])},
        }

    @app.post("/api/shutdown")
    async def shutdown(request: Request):
        if not (request.client and request.client.host in ("127.0.0.1", "::1") and local_host(request)):
            raise HTTPException(403, "Sólo se puede apagar desde el propio equipo")
        stop = getattr(app.state, "request_exit", None)
        if not stop:
            raise HTTPException(501, "No disponible en este modo")
        await llama.unload()
        stop()
        return {"ok": True}

    @app.get("/api/settings")
    async def get_settings():
        return cfg.public()

    @app.put("/api/settings")
    async def put_settings(body: dict):
        if isinstance(body.get("profiles"), list):
            body = {**body, "profiles": personas.clean_list(body["profiles"])}
        cfg.update_public(body)
        return cfg.public()

    @app.post("/api/settings/preset")
    async def settings_preset(body: dict):
        """Preajustes de Permisos como valores normales (luego se pueden editar campo a campo).

        - «libertad_amplia»: la IA ve y puede editar toda la carpeta del usuario, pero cada escritura y cada
          comando piden confirmación (con «permitir en esta conversación»), y se añaden a las rutas protegidas
          AppData, .ssh, los .env y la carpeta de datos de G3. Los archivos editados se copian antes (deshacer).
        - «seguro»: restaura los valores por defecto de esas claves (las rutas protegidas añadidas se conservan:
          quitarlas dejaría de proteger; se pueden quitar a mano en esta misma pestaña).
        """
        from .config import DEFAULTS, HOME
        name = str(body.get("name") or "")
        if name == "libertad_amplia":
            protegidas = list(cfg["blocked_paths"] or [])
            nuevos = ["~/AppData", "~/.ssh", ".env", ".env.*", str(DATA_DIR)]
            if sys.platform != "win32":
                nuevos.remove("~/AppData")   # AppData es de Windows; en Linux/macOS no existe
            for b in nuevos:
                if b not in protegidas:
                    protegidas.append(b)
            cfg.update_public({"file_roots": [str(HOME)], "write_roots": [str(HOME)],
                               "ai_write": "ask", "ai_commands": "ask", "blocked_paths": protegidas})
        elif name == "seguro":
            cfg.update_public({"file_roots": list(DEFAULTS["file_roots"]), "write_roots": list(DEFAULTS["write_roots"]),
                               "ai_write": DEFAULTS["ai_write"], "ai_commands": DEFAULTS["ai_commands"]})
        else:
            raise HTTPException(400, "Preajuste desconocido")
        return cfg.public()

    # --- Perfiles de uso («personas») --------------------------------------------------
    def _profiles() -> list[dict]:
        return personas.clean_list(cfg["profiles"] or [])

    def _save_profiles(items: list[dict]) -> list[dict]:
        clean = personas.clean_list(items)
        cfg.set("profiles", clean)
        return clean

    @app.get("/api/profiles")
    async def profiles_list():
        return _profiles()

    @app.post("/api/profiles")
    async def profiles_create(body: dict):
        items = _profiles()
        used = {p["id"] for p in items}
        p = personas.normalize({**body, "id": body.get("id") or personas.slug(body.get("name") or "")}, used)
        items.append(p)
        _save_profiles(items)
        return p

    @app.patch("/api/profiles/{pid}")
    async def profiles_patch(pid: str, body: dict):
        items = _profiles()
        cur = personas.find(items, pid)
        if not cur:
            raise HTTPException(404, "No existe el perfil")
        used = {p["id"] for p in items if p["id"] != cur["id"]}
        updated = personas.normalize({**cur, **body, "id": cur["id"]}, used)
        items[items.index(cur)] = updated
        _save_profiles(items)
        return updated

    @app.post("/api/profiles/{pid}/duplicate")
    async def profiles_duplicate(pid: str):
        items = _profiles()
        cur = personas.find(items, pid)
        if not cur:
            raise HTTPException(404, "No existe el perfil")
        used = {p["id"] for p in items}
        copy = personas.normalize({**cur, "id": "", "name": f"{cur['name']} (copia)"}, used)
        items.append(copy)
        _save_profiles(items)
        return copy

    @app.delete("/api/profiles/{pid}")
    async def profiles_delete(pid: str):
        items = _profiles()
        cur = personas.find(items, pid)
        if not cur:
            raise HTTPException(404, "No existe el perfil")
        items.remove(cur)
        _save_profiles(items)
        return {"ok": True}

    @app.post("/api/notify")
    async def notify(body: dict):
        """Aviso nativo de Windows pedido por la interfaz. Sin app de escritorio es un no-op."""
        fn = getattr(app.state, "notifier", None)
        if not callable(fn):
            return {"ok": False, "desktop": False}
        title = str(body.get("title") or "G3")[:120]
        text = str(body.get("body") or "")[:300]
        cid = body.get("cid") or None
        try:
            await asyncio.to_thread(fn, title, text, str(cid) if cid else None)
            return {"ok": True, "desktop": True}
        except Exception as e:  # noqa: BLE001
            log.warning("No se pudo enviar el aviso nativo: %s", e)
            return {"ok": False, "desktop": True, "error": str(e)}

    @app.get("/api/quick/actions")
    async def quick_actions():
        """Acciones del menú sobre el texto seleccionado (config «quick_actions», editable)."""
        return {"actions": parse_quick_actions(cfg["quick_actions"])}

    _ocr = {}

    def ocr_ok() -> bool:
        if "ok" not in _ocr:
            from . import ocr
            _ocr["ok"] = ocr.available()
        return _ocr["ok"]

    @app.get("/api/ocr/selftest")
    async def ocr_selftest():
        """Dibuja un texto y lo lee con el OCR (comprueba que los modelos van dentro del ejecutable)."""
        from PIL import Image, ImageDraw, ImageFont

        from . import ocr
        if not ocr.available():
            return {"ok": False, "text": "", "error": "OCR no instalado"}
        img = Image.new("RGB", (900, 200), "white")
        ImageDraw.Draw(img).text((40, 60), "Horas extras 12,5 Núñez 2026", font=ImageFont.load_default(size=48), fill="black")
        try:
            text = await asyncio.to_thread(ocr.image_text, img)
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "text": "", "error": str(e)}
        return {"ok": "2026" in text and "12,5" in text, "text": text}

    # --- Proveedores ---------------------------------------------------------------
    def provider_for(pid: str, allow_cloud: bool = False) -> dict:
        if cfg["local_only"] and not allow_cloud and pid not in (LOCAL_PROVIDER, LOCAL_HELPER, AUTO_PROVIDER):
            raise HTTPException(409, "Modo solo local activo: no se usan proveedores de la nube. "
                                     "Desactívalo en Ajustes → Modelos y proveedores o elige un modelo local.")
        if pid == LOCAL_PROVIDER:
            return {"id": LOCAL_PROVIDER, "type": "openai", "base_url": llama.base_url + "/v1", "api_key": ""}
        if pid == LOCAL_HELPER:   # ayudante: el otro modelo cargado; sin él responde el principal
            s = llama.small_slot()
            if s:
                return {"id": LOCAL_HELPER, "type": "openai", "base_url": s.base_url + "/v1", "api_key": ""}
            return provider_for(LOCAL_PROVIDER)
        p = cfg.provider(pid)
        if not p:
            raise HTTPException(404, f"Proveedor desconocido: {pid}")
        return p

    @app.get("/api/providers")
    async def providers():
        out = [{"id": AUTO_PROVIDER, "name": "Auto (local ↔ API)", "type": "auto", "enabled": True},
               {"id": LOCAL_PROVIDER, "name": "Local (llama.cpp)", "type": "local", "enabled": True}]
        for p in cfg.public()["providers"]:
            out.append({k: p.get(k) for k in ("id", "name", "type", "enabled")})
        return out

    @app.get("/api/providers/catalog")
    async def providers_catalog():
        have = {p.get("id"): p for p in cfg["providers"]}
        return [{**c, "added": c["id"] in have, "configured": bool((have.get(c["id"]) or {}).get("api_key"))
                 or (c["id"] in have and not c["needs_key"])} for c in catalog.as_list()]

    def _provider_from_body(body: dict) -> dict:
        cur = cfg.provider(str(body.get("id") or "")) or {}
        key = body.get("api_key")
        if key in (None, MASK):
            key = cur.get("api_key", "")
        p = {"id": body.get("id") or "", "name": body.get("name") or cur.get("name") or "Proveedor",
             "type": body.get("type") or cur.get("type") or "openai",
             "base_url": (body.get("base_url") or cur.get("base_url") or "").strip().rstrip("/"), "api_key": (key or "").strip()}
        if not p["base_url"].startswith(("http://", "https://")):
            raise HTTPException(400, "La URL base debe empezar por http:// o https://")
        return p

    @app.post("/api/providers/test")
    async def providers_test(body: dict):
        """Comprueba una configuración (aún sin guardar) pidiendo la lista de modelos."""
        p = _provider_from_body(body)
        try:
            models = await list_models(p)
        except (ProviderError, httpx.HTTPError) as e:
            msg = str(e)
            hint = (" (la clave no es válida o no tiene permiso)" if "401" in msg or "403" in msg else
                    " (¿la URL base es correcta?)" if "404" in msg else "")
            return {"ok": False, "error": msg[:300] + hint}
        return {"ok": True, "count": len(models), "sample": models[:8]}

    @app.post("/api/providers/add")
    async def providers_add(body: dict):
        """Añade (o actualiza) un proveedor del catálogo o personalizado, activado y listo para usar."""
        before = cfg.sync_snapshot()
        pre = catalog.preset(str(body.get("preset") or "")) or {}
        merged = {**{k: pre.get(k) for k in ("id", "name", "type", "base_url")}, **{k: v for k, v in body.items() if v not in (None, "")}}
        if not merged.get("id"):
            merged["id"] = re.sub(r"[^a-z0-9]+", "-", str(merged.get("name") or "proveedor").lower()).strip("-")[:24] \
                + "-" + secrets.token_hex(2)
        p = _provider_from_body(merged)
        if pre.get("needs_key") and not p["api_key"]:
            raise HTTPException(400, "Falta la clave API")
        provs = list(cfg["providers"])
        cur = next((x for x in provs if x.get("id") == p["id"]), None)
        if cur:
            cur.update({**p, "enabled": True})
        else:
            provs.append({**p, "enabled": True})
        cfg.data["providers"] = provs
        cfg.touch_sync(before)
        cfg.save()
        return {"ok": True, "id": p["id"]}

    @app.get("/api/providers/export")
    async def providers_export():
        """Proveedores API con sus claves, para el «Chat directo» de la app de Android (requiere la contraseña)."""
        return {"providers": [p for p in cfg["providers"] if p.get("enabled") and p.get("api_key")],
                "system": cfg["default_system_prompt"], "temperature": cfg["temperature"],
                "max_tokens": cfg["max_tokens"]}

    models_seen: dict[str, list[str]] = {}       # modelos que ha devuelto cada proveedor (para proponer equipos)

    @app.get("/api/providers/{pid}/models")
    async def provider_models(pid: str):
        if pid == LOCAL_PROVIDER:
            st = llama.status()
            return [st["model"]] if st["model"] else []
        try:
            ms = await list_models(provider_for(pid, allow_cloud=True))
        except (ProviderError, httpx.HTTPError) as e:
            raise HTTPException(502, str(e)) from e
        models_seen[pid] = ms
        return ms

    def model_choices() -> list[str]:
        """Modelos que el usuario puede usar: favoritos primero, luego el local y los de cada proveedor activo."""
        active = {p["id"] for p in cfg["providers"] if provider_available(p["id"])}
        out = [v for v in (cfg["model_favorites"] or []) if v.split("::", 1)[0] in active or v.startswith("local::")]
        out.append("local::local")
        hidden = set(cfg["model_hidden"] or [])
        for pid in active:
            names = models_seen.get(pid) or list(model_info_cache.get(pid, (0, {}))[1])
            out += [f"{pid}::{m}" for m in names[:60] if f"{pid}::{m}" not in hidden]
        return list(dict.fromkeys(out))

    # --- Conversaciones ------------------------------------------------------------
    def with_running(c: dict) -> dict:
        run = RUNS.get(c["id"])
        c["running"] = bool(run and not run["done"])
        return c

    @app.get("/api/conversations")
    async def conversations(archived: bool | None = None, tag: str = ""):
        items = [with_running(c) for c in db.list_conversations()]
        if archived is not None:
            items = [c for c in items if bool(c.get("archived")) == archived]
        tag = tag.strip().lower()
        if tag:
            items = [c for c in items if tag in [str(t).lower() for t in c.get("tags") or []]]
        return items

    @app.post("/api/conversations")
    async def new_conversation(body: dict | None = None):
        body = body or {}
        c = db.create_conversation(title=body.get("title") or "Nueva conversación", provider=body.get("provider"),
                                   model=body.get("model"), system=body.get("system"), kind=body.get("kind"),
                                   team_id=body.get("team_id") or None)
        # Puente «Continuar en Code»: carpeta de proyecto y un primer mensaje de contexto (sin generar respuesta).
        if body.get("workdir"):
            db.update_conversation(c["id"], workdir=body["workdir"])
        if body.get("message"):
            db.add_message(c["id"], "user", str(body["message"]))
        return with_running(db.get_conversation(c["id"]))

    @app.get("/api/conversations/{cid}")
    async def get_conversation(cid: str, limit: int = 0, before: int = 0):
        c = db.get_conversation(cid)
        if not c:
            raise HTTPException(404, "No existe")
        # Conversaciones muy largas: ?limit=N&before=<id exclusivo> devuelve sólo una ventana de
        # mensajes (los últimos N anteriores a `before`). `total` y `offset` permiten al cliente
        # saber cuántos quedan arriba y calcular las posiciones absolutas de las ramas, que se
        # calculan siempre con la lista completa.
        msgs = c["messages"]
        c["total"] = len(msgs)
        if before > 0:
            msgs = [m for m in msgs if m["id"] < before]
        if limit > 0 and len(msgs) > int(limit):
            c["offset"] = len(msgs) - int(limit)      # índice absoluto del primer mensaje devuelto
            msgs = msgs[-int(limit):]
        else:
            c["offset"] = 0
        c["has_more"] = c["offset"] > 0
        c["messages"] = msgs
        return with_running(c)

    # --- Proyectos ----------------------------------------------------------------------
    def _check_files(paths) -> list[str]:
        out = []
        for p in paths or []:
            resolved = fa(files.resolve, p)          # sólo carpetas visibles (y nunca las protegidas)
            if not resolved.exists():
                raise HTTPException(400, f"El documento «{resolved.name}» ya no existe. Añade uno que siga en su sitio.")
            out.append(str(resolved))
        return list(dict.fromkeys(out))

    @app.get("/api/projects")
    async def projects_list():
        return db.list_projects()

    @app.post("/api/projects")
    async def projects_create(body: dict):
        name = (body.get("name") or "").strip()[:80]
        if not name:
            raise HTTPException(400, "Ponle un nombre al proyecto")
        return db.create_project(name, body.get("instructions") or "", _check_files(body.get("files")))

    @app.get("/api/projects/{pid}")
    async def projects_get(pid: str):
        p = db.get_project(pid)
        if not p:
            raise HTTPException(404, "No existe el proyecto")
        p["conversations"] = [c for c in db.list_conversations() if c.get("project_id") == pid]
        return p

    @app.patch("/api/projects/{pid}")
    async def projects_patch(pid: str, body: dict):
        if not db.get_project(pid):
            raise HTTPException(404, "No existe el proyecto")
        fields = {k: body[k] for k in ("name", "instructions") if k in body}
        if "team_id" in body:
            tid = body["team_id"] or None
            if tid not in (None, "none") and not any(t["id"] == tid for t in _saved_teams()):
                raise HTTPException(400, "Ese equipo ya no existe")
            fields["team_id"] = tid
        if "files" in body:
            fields["files"] = _check_files(body["files"])
        p = db.update_project(pid, **fields)
        if p and "files" in fields:
            try:
                await asyncio.to_thread(project_index.sync, db, files, p)
            except Exception:  # noqa: BLE001  (un documento ilegible no impide guardar el proyecto)
                log.debug("No se pudo indexar el proyecto %s", pid, exc_info=True)
        return p

    @app.delete("/api/projects/{pid}")
    async def projects_delete(pid: str):
        db.delete_project(pid)
        project_index.drop_project(db, pid)
        return {"ok": True}

    @app.get("/api/projects/{pid}/search")
    async def projects_search(pid: str, q: str = "", limit: int = 8):
        p = db.get_project(pid)
        if not p:
            raise HTTPException(404, "No existe el proyecto")
        if not q.strip():
            return {"query": q, "results": []}
        rows = await asyncio.to_thread(project_index.search, db, files, p, q, min(max(int(limit), 1), 20))
        return {"query": q, "results": rows}

    # --- Plantillas de instrucciones («Mis instrucciones») ---------------------------------
    @app.get("/api/prompts")
    async def prompts_list():
        return db.list_prompts()

    @app.post("/api/prompts")
    async def prompts_create(body: dict):
        name = str(body.get("name") or "").strip()
        text = str(body.get("text") or "")
        if not name:
            raise HTTPException(400, "Ponle un nombre a la plantilla")
        if not text.strip():
            raise HTTPException(400, "La plantilla no tiene texto")
        shortcut = str(body.get("shortcut") or "")
        if prompts.shortcut_taken(db, shortcut):
            raise HTTPException(400, "Ya hay una plantilla con ese atajo")
        return db.create_prompt(name, text, shortcut, str(body.get("description") or ""))

    @app.patch("/api/prompts/{pid}")
    async def prompts_patch(pid: str, body: dict):
        if not db.get_prompt(pid):
            raise HTTPException(404, "No existe la plantilla")
        fields = {k: body[k] for k in ("name", "text", "shortcut", "description") if k in body}
        if "name" in fields and not str(fields["name"] or "").strip():
            raise HTTPException(400, "Ponle un nombre a la plantilla")
        if "text" in fields and not str(fields["text"] or "").strip():
            raise HTTPException(400, "La plantilla no tiene texto")
        if "shortcut" in fields and prompts.shortcut_taken(db, str(fields["shortcut"] or ""), pid):
            raise HTTPException(400, "Ya hay una plantilla con ese atajo")
        p = db.update_prompt(pid, **fields)
        return p

    @app.post("/api/prompts/{pid}/duplicate")
    async def prompts_duplicate(pid: str):
        p = db.get_prompt(pid)
        if not p:
            raise HTTPException(404, "No existe la plantilla")
        base = (p["shortcut"] or "").strip()
        shortcut = ""
        if base:
            shortcut, n = base + "-copia", 1
            while prompts.shortcut_taken(db, shortcut):
                n += 1
                shortcut = f"{base}-copia{n}"
        return db.create_prompt(p["name"] + " (copia)", p["text"], shortcut, p["description"])

    @app.delete("/api/prompts/{pid}")
    async def prompts_delete(pid: str):
        db.delete_prompt(pid)
        return {"ok": True}

    @app.get("/api/search")
    async def search_conversations(q: str = ""):
        return await asyncio.to_thread(db.search, q)

    @app.get("/api/conversations/{cid}/export")
    async def export_conversation(cid: str, fmt: str = "md", tools: bool = False):
        from urllib.parse import quote

        from . import office
        c = db.get_conversation(cid)
        if not c:
            raise HTTPException(404, "No existe")
        if c.get("kind") == "temp":
            raise HTTPException(404, "Las conversaciones temporales no se pueden exportar")
        try:
            data = await asyncio.to_thread(office.export_conversation, c, fmt, tools)
        except office.OfficeError as e:
            raise HTTPException(400, str(e)) from e
        name = office.export_filename(c, fmt)
        return Response(data, media_type=office.EXPORT_FORMATS[fmt][0],
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})

    @app.patch("/api/conversations/{cid}")
    async def patch_conversation(cid: str, body: dict):
        if any(k in body for k in ("pinned", "favorite", "tags", "archived")):
            db.mark_conversation(
                cid,
                pinned=None if "pinned" not in body else bool(body["pinned"]),
                favorite=None if "favorite" not in body else bool(body["favorite"]),
                tags=body["tags"] if "tags" in body else None,
                archived=bool(body["archived"]) if "archived" in body else None)
        db.update_conversation(cid, **{k: v for k, v in body.items()
                                       if k not in ("pinned", "favorite", "tags", "archived")})
        return db.get_conversation(cid)

    @app.delete("/api/conversations/{cid}")
    async def delete_conversation(cid: str):
        # Si había una respuesta en curso, se cancela como «Parar»: si no, la tarea seguiría trabajando y al
        # guardar fallaría por la clave ajena (la conversación ya no existe).
        run = RUNS.pop(cid, None)
        if run:
            run["deleted"] = True
            if run.get("task") and not run["task"].done():
                run["task"].cancel()
        db.delete_conversation(cid)
        UndoJournal(cid).clear()
        session_state.pop(cid, None)
        session_allow.pop(cid, None)
        return {"ok": True}

    # --- Copia en la nube (carpeta de OneDrive / Google Drive) ---------------------------------------
    @app.get("/api/cloud")
    async def cloud_status():
        return await asyncio.to_thread(cloud.status)

    @app.post("/api/cloud/setup")
    async def cloud_setup(body: dict):
        try:
            r = await asyncio.to_thread(cloud.setup, str(body.get("dir") or ""), str(body.get("password") or ""),
                                        bool(body.get("conversations", True)))
        except (CloudError, OSError) as e:
            raise HTTPException(400, str(e)) from e
        return {**r, **(await asyncio.to_thread(cloud.status))}

    @app.post("/api/cloud/now")
    async def cloud_now():
        if not cloud.enabled:
            raise HTTPException(409, "La copia en la nube no está activada")
        try:
            r = await cloud.now(force=True)
        except (CloudError, OSError) as e:
            raise HTTPException(400, str(e)) from e
        return {**r, **(await asyncio.to_thread(cloud.status))}

    @app.post("/api/cloud/pull-settings")
    async def cloud_pull_settings():
        """Rescate: trae una vez los ajustes de la nube aunque este equipo tenga marcas más nuevas."""
        if not cloud.enabled:
            raise HTTPException(409, "La copia en la nube no está activada")
        try:
            r = await cloud.pull_settings_now()
        except (CloudError, OSError) as e:
            raise HTTPException(400, str(e)) from e
        return {**r, **(await asyncio.to_thread(cloud.status))}

    @app.post("/api/cloud/disable")
    async def cloud_disable():
        cloud.disable()
        return await asyncio.to_thread(cloud.status)

    @app.post("/api/backup/export")
    async def backup_export(body: dict):
        try:
            data = await asyncio.to_thread(backup.export_bytes, sync, cfg, str(body.get("password") or ""),
                                           bool(body.get("conversations")))
        except backup.BackupError as e:
            raise HTTPException(400, str(e))
        name = time.strftime("g3g3ai-%Y%m%d.g3bak")
        return Response(data, media_type="application/octet-stream",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.post("/api/backup/import")
    async def backup_import(body: dict):
        try:
            raw = base64.b64decode(str(body.get("data") or ""), validate=False)
        except (ValueError, TypeError):
            raise HTTPException(400, "El archivo no parece una copia válida de G3.")
        try:
            return await asyncio.to_thread(backup.import_bytes, sync, raw, str(body.get("password") or ""))
        except backup.BackupError as e:
            raise HTTPException(400, str(e))

    @app.post("/api/backup/inspect")
    async def backup_inspect(body: dict):
        """Resumen de una copia (sin aplicarla): ajustes, conversaciones y recuerdos que trae."""
        try:
            raw = base64.b64decode(str(body.get("data") or ""), validate=False)
        except (ValueError, TypeError):
            raise HTTPException(400, "El archivo no parece una copia válida de G3.")
        try:
            return await asyncio.to_thread(backup.inspect_bytes, raw, str(body.get("password") or ""))
        except backup.BackupError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/tasks")
    async def tasks_list():
        return {"tasks": [{**t, "running": scheduler.busy(t["id"]), "runs": task_store.runs(t["id"], 10),
                           "convs": len(task_store.conv_ids(t["id"]))}      # conversaciones 🕒 de la tarea
                          for t in task_store.list()],
                "unseen_failures": task_store.unseen_failures()}

    @app.post("/api/tasks")
    async def tasks_create(body: dict):
        try:
            return task_store.create(str(body.get("name", "")), str(body.get("prompt", "")), body.get("schedule"),
                                     body.get("provider"), body.get("model"), body.get("workdir"), body.get("mode", "plan"),
                                     body.get("level"), body.get("write_roots"), bool(body.get("create_only", False)),
                                     timeout_min=body.get("timeout_min"), keep_runs=body.get("keep_runs"))
        except TaskError as e:
            raise HTTPException(400, str(e))

    @app.patch("/api/tasks/{tid}")
    async def tasks_update(tid: str, body: dict):
        try:
            t = task_store.update(tid, **{k: v for k, v in body.items() if k in
                                          ("name", "prompt", "schedule", "provider", "model", "workdir", "mode", "enabled", "level",
                                           "write_roots", "create_only", "timeout_min", "keep_runs")})
        except TaskError as e:
            raise HTTPException(400, str(e))
        if not t:
            raise HTTPException(404, "Tarea no encontrada")
        return t

    @app.delete("/api/tasks/{tid}")
    async def tasks_delete(tid: str, with_convs: bool = False):
        """Borra la tarea. Con `with_convs=1` borra también sus conversaciones 🕒 (lo pide la confirmación)."""
        task_store.delete(tid, with_convs=with_convs)
        return {"ok": True}

    @app.post("/api/tasks/seen")
    async def tasks_seen():
        task_store.mark_seen()
        return {"ok": True}

    # --- Plantillas de tareas programadas ---------------------------------------------------------
    from . import task_templates

    @app.get("/api/task-templates")
    async def task_templates_list():
        """Lista todas las plantillas (incluidas + usuario)."""
        return {"templates": task_templates.list_all()}

    @app.post("/api/task-templates")
    async def task_templates_save(body: dict):
        """Guarda una plantilla del usuario. Si el id es de una incluida, crea una copia."""
        try:
            return task_templates.save(body)
        except task_templates.TemplateError as e:
            raise HTTPException(400, str(e))

    @app.delete("/api/task-templates/{tid}")
    async def task_templates_delete(tid: str):
        """Borra una plantilla del usuario. Las incluidas no se pueden borrar."""
        try:
            deleted = task_templates.delete(tid)
            if not deleted:
                raise HTTPException(404, "Plantilla no encontrada")
            return {"ok": True}
        except task_templates.TemplateError as e:
            raise HTTPException(400, str(e))

    @app.post("/api/task-templates/{tid}/fill")
    async def task_templates_fill(tid: str, body: dict):
        """Rellena una plantilla sustituyendo {{clave}} por los valores."""
        try:
            return task_templates.fill(tid, body.get("values", {}))
        except task_templates.TemplateError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/daily-brief")
    async def daily_brief():
        """Resumen de hoy de la tarea «Resumen de mi día», para la tarjeta de la portada del chat."""
        t = time.localtime()
        today = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))
        row = db._q(
            "SELECT r.id AS run_id, r.conv_id, r.summary, r.started, r.seen, r.status, t.name AS task_name "
            "FROM task_runs r JOIN tasks t ON t.id = r.task_id "
            "WHERE t.name = ? AND r.started >= ? AND r.conv_id IS NOT NULL "
            "ORDER BY r.id DESC LIMIT 1", ("Resumen de mi día", today)).fetchone()
        if not row:
            return {"available": False}
        return {"available": True, "run_id": row["run_id"], "conversation_id": row["conv_id"],
                "summary": row["summary"] or "", "started": row["started"], "status": row["status"],
                "seen": bool(row["seen"]), "title": row["task_name"]}

    @app.post("/api/daily-brief/seen")
    async def daily_brief_seen(body: dict):
        task_store.mark_run_seen(body.get("run_id"))
        return {"ok": True}

    @app.post("/api/tasks/{tid}/run")
    async def tasks_run(tid: str):
        t = task_store.get(tid)
        if not t:
            raise HTTPException(404, "Tarea no encontrada")
        if scheduler.busy(tid):
            return {"ok": False, "error": "Ya se está ejecutando"}
        scheduler.spawn_manual(t)   # «Ejecutar ahora»: no toca la programación; stop() la cancela al cerrar
        return {"ok": True}

    @app.get("/api/mail/status")
    async def mail_status():
        profs = await asyncio.to_thread(thunderbird_profiles)
        srcs = await asyncio.to_thread(mail_sources, cfg)
        return {"enabled": bool(cfg["mail_enabled"]), "profiles": [str(p) for p in profs[:3]],
                "sources": [str(s) for s in srcs], **mail_index.stats()}

    @app.post("/api/mail/index")
    async def mail_reindex(body: dict | None = None):
        if not cfg["mail_enabled"]:
            raise HTTPException(409, "Activa primero «La IA puede buscar en mi correo»")
        started = mail_index.start(rebuild=bool((body or {}).get("rebuild")))
        return {"started": started, **mail_index.stats()}

    @app.post("/mcp")
    async def mcp_http(request: Request):
        """Servidor MCP (HTTP «streamable», respuestas JSON) para Claude Code y otros clientes."""
        try:
            msg = json.loads(await request.body())
        except ValueError:
            return JSONResponse(mcp_server.error(None, -32700, "JSON no válido"), status_code=400)
        if isinstance(msg, list):
            out = [r for r in [await mcp_server.handle(m, mcp_call) for m in msg] if r is not None]
            return JSONResponse(out) if out else Response(status_code=202)
        resp = await mcp_server.handle(msg, mcp_call)
        return Response(status_code=202) if resp is None else JSONResponse(resp)

    @app.get("/mcp")
    async def mcp_http_get():
        return Response(status_code=405, headers={"Allow": "POST"})

    @app.delete("/mcp")
    async def mcp_http_delete():
        return Response(status_code=204)   # fin de sesión del cliente: no hay estado que borrar

    def _has_provider() -> bool:
        return any(p.get("enabled") and p.get("api_key") for p in cfg["providers"])

    @app.get("/api/team")
    async def team_get():
        return {**team.DEFAULT, **(cfg["team"] or {})}

    @app.put("/api/team")
    async def team_put(body: dict):
        try:
            t = team.clean(body)
        except ValueError as e:
            raise HTTPException(400, str(e))
        before = cfg.sync_snapshot()
        cfg.data["team"] = t
        cfg.touch_sync(before)
        cfg.save()
        return t

    def _saved_teams() -> list:
        return [t for t in (cfg["teams"] or []) if isinstance(t, dict)]

    def _teams_payload() -> dict:
        uses: dict = {}
        for p in db.list_projects():
            if p.get("team_id"):
                uses.setdefault(p["team_id"], []).append({"id": p["id"], "name": p["name"]})
        problems: dict = {}
        for t in [cfg["team"] or {}] + _saved_teams():
            for m in t.get("members") or []:
                model = str(m.get("model") or "")
                if "::" not in model or model in problems:
                    continue
                pid, mid = model.split("::", 1)
                if pid == LOCAL_PROVIDER:
                    continue        # el modelo local se carga solo: no se marca como «no disponible»
                why = _member_model_problem(pid, mid)
                if why:
                    problems[model] = why
        return {"general": {**team.DEFAULT, **(cfg["team"] or {})},
                "saved": [{**t, "projects": uses.get(t["id"], [])} for t in _saved_teams()],
                "model_problems": problems,
                "general_projects": [x for p in db.list_projects() if not p.get("team_id") for x in [{"id": p["id"], "name": p["name"]}]]}

    @app.get("/api/teams")
    async def teams_list():
        return _teams_payload()

    @app.put("/api/teams/{tid}")
    async def teams_put(tid: str, body: dict):
        try:
            t = team.clean_saved({**body, "id": tid})
        except ValueError as e:
            raise HTTPException(400, str(e))
        saved = _saved_teams()
        if any(x["name"].lower() == t["name"].lower() and x["id"] != t["id"] for x in saved):
            raise HTTPException(400, f"Ya hay un equipo llamado «{t['name']}»")
        if not any(x["id"] == t["id"] for x in saved) and len(saved) >= team.MAX_TEAMS:
            raise HTTPException(400, f"Como mucho {team.MAX_TEAMS} equipos guardados")
        saved = [t if x["id"] == t["id"] else x for x in saved] + ([] if any(x["id"] == t["id"] for x in saved) else [t])
        before = cfg.sync_snapshot()
        cfg.data["teams"] = saved
        cfg.touch_sync(before)
        cfg.save()
        return _teams_payload()

    @app.post("/api/teams/from-proposal")
    async def teams_from_proposal(body: dict):
        """Guarda un equipo propuesto por la IA (y, si se indica, lo asigna a un proyecto)."""
        prop = body.get("team") or {}
        project_id = body.get("project_id")
        if project_id and not db.get_project(project_id):
            raise HTTPException(404, "No existe el proyecto")   # antes de guardar nada
        try:
            t = team.clean_saved({"id": prop.get("id"), "name": body.get("name") or prop.get("name"),
                                  "members": [{k: m.get(k) for k in ("id", "name", "role", "model", "tools", "timeout_min", "fallback")}
                                              for m in prop.get("members") or []]})
        except ValueError as e:
            raise HTTPException(400, str(e))
        saved = _saved_teams()
        base, i = t["name"], 2
        while any(x["name"].lower() == t["name"].lower() and x["id"] != t["id"] for x in saved):
            t["name"] = f"{base} ({i})"
            i += 1
        saved = [x for x in saved if x["id"] != t["id"]] + [t]
        if len(saved) > team.MAX_TEAMS:
            raise HTTPException(400, f"Como mucho {team.MAX_TEAMS} equipos guardados")
        before = cfg.sync_snapshot()
        cfg.data["teams"] = saved
        cfg.touch_sync(before)
        cfg.save()
        if project_id:
            db.update_project(project_id, team_id=t["id"])
        if body.get("message_id"):                      # la tarjeta recuerda que ya se guardó
            db.mark_proposal_saved(int(body["message_id"]), prop.get("id"), t["id"], project_id)
        return {"team": t, **_teams_payload()}

    @app.delete("/api/teams/{tid}")
    async def teams_delete(tid: str):
        before = cfg.sync_snapshot()
        cfg.data["teams"] = [x for x in _saved_teams() if x["id"] != tid]
        cfg.touch_sync(before)
        cfg.save()
        for p in db.list_projects():                      # sus proyectos vuelven al equipo general
            if p.get("team_id") == tid:
                db.update_project(p["id"], team_id=None)
        return _teams_payload()

    # --- Actualizar la aplicación a la última versión publicada -------------------------------------
    from .updater import UpdateError, Updater
    updater = Updater(cfg, lambda: GH.token(cfg))
    updater.request_exit = lambda: (getattr(app.state, "request_exit", None) or (lambda: None))()
    app.state.updater = updater

    @app.get("/api/update/check")
    async def update_check(force: bool = False):
        try:
            return await asyncio.to_thread(updater.check, force)
        except UpdateError as e:
            raise HTTPException(502, str(e)) from e

    @app.post("/api/update/install")
    async def update_install():
        try:
            return await asyncio.to_thread(updater.start_install)
        except UpdateError as e:
            raise HTTPException(400, str(e)) from e

    @app.get("/api/update/status")
    async def update_status():
        return updater.state

    @app.get("/api/onboarding")
    async def onboarding():
        profs = await asyncio.to_thread(thunderbird_profiles)
        docs = Path.home() / "Documents"
        suggested = (docs if docs.is_dir() else Path.home()) / "G3G3AI"
        rec = None
        try:
            if "hw" not in hw_cache:
                hw_cache["hw"] = await asyncio.to_thread(hardware.detect)
            r = hardware.recommend(hw_cache["hw"])
            rec = {"tier": r["main"]["tier"], "searches": r["main"]["searches"], "ram_gb": r["summary"]["ram_gb"],
                   "gpu": r["summary"]["gpu"]}
        except Exception:  # noqa: BLE001
            pass
        return {"needed": not cfg["onboarded"] and not _has_provider() and not llama.ready,
                "has_provider": _has_provider(), "has_local": llama.ready, "thunderbird": bool(profs),
                "mail_enabled": bool(cfg["mail_enabled"]), "suggested_folder": str(suggested),
                "write_roots": [str(p) for p in cfg["write_roots"] or []], "recommendation": rec}

    @app.post("/api/onboarding/folder")
    async def onboarding_folder(body: dict):
        raw = str(body.get("path") or "").strip()
        p = Path(os.path.expandvars(os.path.expanduser(raw))) if raw else None
        if not p or not p.is_absolute():
            raise HTTPException(400, "Indica la ruta completa de la carpeta")
        p = p.resolve()
        if p == Path.home().resolve() or p.parent == p or len(p.parts) <= 2 and sys.platform == "win32":
            raise HTTPException(400, "Elige una carpeta concreta, no la carpeta personal entera ni la raíz del disco")
        try:
            p.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise HTTPException(400, f"No se pudo crear: {e}")
        for k in ("file_roots", "write_roots"):
            cur = list(cfg[k] or [])
            if str(p) not in cur:
                cfg.set(k, cur + [str(p)])
        if not cfg["agent_workdir"]:
            cfg.set("agent_workdir", str(p))
        return {"ok": True, "path": str(p)}

    @app.post("/api/onboarding/done")
    async def onboarding_done():
        cfg.set("onboarded", True)
        return {"ok": True}

    @app.get("/api/diagnostics")
    async def diagnostics(local_in_use: bool = False):
        """«Comprobar todo»: prueba de verdad cada pieza y dice en claro qué falla y cómo arreglarlo."""
        checks: list[dict] = []
        # ajustes que la IA puede cambiar (app_settings) para arreglar cada comprobación
        related = {"local": ["llama_ctx", "llama_gpu_layers", "llama_threads", "autoload_last_model"],
                   "web": ["web_provider"], "folders": ["write_roots", "file_roots"],
                   "commands": ["commands_trusted", "ai_commands", "command_allow"], "mail": ["mail_enabled", "mail_paths"],
                   "disk": [], "providers": [], "browser": [], "router": ["router_mode", "router_fast", "router_strong"],
                   "data": []}

        def add(cid, title, status, detail, fix="", action=None, order=0, **extra):
            checks.append({"id": cid, "title": title, "status": status, "detail": detail, "fix": fix, "action": action,
                           "order": order, "settings": related.get(cid, ["mcp_servers"] if cid.startswith("mcp-") else []),
                           **extra})

        async def local_speed() -> tuple[str, list, float]:
            """Velocidad real del modelo local (último turno), motor, contexto y memoria, con ajustes de un clic."""
            try:
                d = await llama_diagnose()
            except Exception:  # noqa: BLE001  (la comprobación del modelo no depende de esto)
                return "", [], 0.0
            gb = 1024 ** 3
            tps = float(d.get("tokens_per_second") or 0)
            parts = [f"{tps:.1f} tok/s" if tps else ""]
            if d.get("prompt_tokens_per_second"):
                parts.append(f"lectura {float(d['prompt_tokens_per_second']):.0f} tok/s")
            parts.append(d.get("device") or "")
            if d.get("ctx"):
                parts.append(f"contexto {int(d['ctx']):,} tokens".replace(",", "."))
            if d.get("process_ram"):
                parts.append(f"el motor usa {d['process_ram'] / gb:.1f} GB".replace(".", ","))
            if d.get("ram_total"):
                parts.append(f"RAM libre {d['ram_free'] / gb:.1f} de {d['ram_total'] / gb:.0f} GB".replace(".", ","))
            return " · ".join(p for p in parts if p), d.get("actions") or [], tps

        async def timed(coro, secs):
            try:
                return await asyncio.wait_for(coro, secs)
            except Exception as e:  # noqa: BLE001
                return e

        def why(e) -> str:
            m = str(getattr(e, "detail", "") or e) or type(e).__name__
            if isinstance(e, asyncio.TimeoutError):
                return "no respondió a tiempo"
            if "401" in m or "403" in m and "proxy" not in m:
                return m[:160] + " → la clave no es válida o no tiene permiso"
            if "404" in m:
                return m[:160] + " → revisa la URL base"
            return m[:200]

        add("app", "G3", "ok", f"Versión {__version__} en {platform.system()} {platform.machine()}", order=0)

        # --- Modelo local
        async def local_check():
            binary = find_llama_server(cfg["llama_server_path"])
            speed, tuning, tps = await local_speed() if llama.ready else ("", [], 0.0)
            slow = bool(tps) and tps < 5
            slow_fix = ("Va lento: prueba los ajustes de abajo (menos contexto, menos capas en la gráfica o probar "
                        "Vulkan) o un modelo más pequeño.") if slow else ""
            if llama.ready and local_in_use:
                add("local", "Modelo local", "warn" if slow else "ok",
                    f"{llama.status()['model']} (es el que está respondiendo ahora)" + (f" · {speed}" if speed else ""),
                    slow_fix, order=1, tuning=tuning if slow else [])
            elif llama.ready:
                t0 = time.time()
                r = await timed(complete(provider_for(LOCAL_PROVIDER), "local", "Responde solo con la palabra: listo",
                                         max_tokens=8), 120)
                if isinstance(r, Exception):
                    add("local", "Modelo local", "error", f"{llama.status()['model']} no respondió: {why(r)}",
                        "Descárgalo de memoria y vuelve a cargarlo en Modelos; si sigue, prueba con un modelo más pequeño.", "models", 1)
                else:
                    add("local", "Modelo local", "warn" if slow else "ok",
                        f"{llama.status()['model']} responde ({time.time() - t0:.1f} s)" + (f" · {speed}" if speed else ""),
                        slow_fix or "En Modelos, «Probar con el agente» comprueba además si sabe usar herramientas.",
                        "models", 1, tuning=tuning if slow else [])
            elif not binary:
                add("local", "Modelo local", "warn", "No está instalado el motor de modelos locales (llama.cpp). "
                    "La edición completa de G3 ya lo incluye.",
                    "Modelos → instalar el motor. O usa solo proveedores en la nube.", "models", 1)
            elif llama.status().get("error"):
                add("local", "Modelo local", "error", "El último modelo no pudo cargarse: " + str(llama.status()["error"])[:200],
                    "Prueba otro modelo o menos contexto en Modelos.", "models", 1)
            else:
                add("local", "Modelo local", "info", "Hay motor, pero ningún modelo cargado.",
                    "Modelos → carga uno (el recomendado para tu equipo aparece arriba), o usa un proveedor.", "models", 1)

        # --- Proveedores
        async def providers_check():
            active = [p for p in cfg["providers"] if p.get("enabled") and (p.get("api_key") or
                                                                        str(p.get("base_url", "")).startswith("http://"))]
            if not active:
                add("providers", "Proveedores de IA", "warn" if not llama.ready else "info",
                    "No tienes ningún proveedor en la nube activo.",
                    "Ajustes → Proveedores → Añadir (OpenCode Go, OpenRouter, DeepSeek, Claude…).", "providers", 2)
                return

            async def one(p):
                r = await timed(list_models(p), 20)
                if isinstance(r, Exception):
                    add(f"prov-{p['id']}", p["name"], "error", "No conecta: " + why(r),
                        "Revisa la clave y la URL en Ajustes → Proveedores («Probar conexión»).", "providers", 2)
                else:
                    add(f"prov-{p['id']}", p["name"], "ok", f"Conectado: {len(r)} modelos disponibles", order=2)
            await asyncio.gather(*(one(p) for p in active))

        # --- Web
        async def web_check():
            r = await timed(web.search(cfg, "Wikipedia", 2), 15)
            if isinstance(r, Exception) or not r:
                add("web", "Búsqueda web", "warn", f"No funciona con {cfg['web_provider']}: " + (why(r) if isinstance(r, Exception) else "sin resultados"),
                    "Ajustes → General: cambia de buscador (Brave o Tavily son más fiables, con clave gratuita).", "general", 6)
            else:
                add("web", "Búsqueda web", "ok", f"Funciona ({cfg['web_provider']})", order=6)

        # --- Navegador del agente (Playwright): si no está, la herramienta browser no se ofrece
        async def browser_check():
            from . import browser as B
            if B.available():
                add("browser", "Navegador del agente", "ok",
                    "Listo: la IA puede abrir y usar un navegador real con tu perfil (herramienta browser).", order=5)
            else:
                add("browser", "Navegador del agente", "warn",
                    "No está disponible: falta Playwright, así que la herramienta del navegador no se ofrece al modelo.",
                    "Instala Playwright y su navegador con: pip install playwright && playwright install chromium. "
                    "(Las versiones empaquetadas de G3 no incluyen el navegador del agente; el resto de "
                    "herramientas funciona igual.)", None, 5)

        # --- Servidores MCP externos
        async def mcp_check():
            if not cfg["mcp_servers"]:
                return
            await timed(mcp_mgr.refresh(force=True), 45)
            for s in mcp_mgr.status():
                if s["ok"]:
                    add(f"mcp-{s['name']}", f"MCP · {s['name']}", "ok", f"{len(s['tools'])} herramientas", order=7)
                else:
                    add(f"mcp-{s['name']}", f"MCP · {s['name']}", "error", s.get("error") or "no arranca",
                        "Revisa la línea del servidor en Ajustes → Correo e integraciones.", "mail", 7)

        # --- Conexión con Claude Code (el propio /mcp)
        async def claude_check():
            async def probe():
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://interno", timeout=10) as c:
                    r = await c.post("/mcp", headers={"Authorization": f"Bearer {cfg['token']}"},
                                     json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
                    return r.json()["result"]["serverInfo"]["name"]
            r = await timed(probe(), 15)
            cmd = f"claude mcp add --transport http g3g3ai http://127.0.0.1:{listen_port()}/mcp"
            auth_note = ""
            if not cfg["localhost_without_token"]:
                # Sin acceso local sin contraseña, /mcp exige la misma contraseña que el resto de la API.
                cmd += ' --header "Authorization: Bearer TU_CONTRASEÑA"'
                auth_note = " Sustituye TU_CONTRASEÑA por la de Ajustes → Acceso."
            if isinstance(r, Exception):
                add("claude", "Conexión con Claude Code", "error", "El servidor MCP no responde: " + why(r), order=8)
            else:
                add("claude", "Conexión con Claude Code", "ok", "Listo para usarse como subagente.",
                    "Si aún no lo has hecho, ejecuta una vez: " + cmd + auth_note, "copy:" + cmd, 8)

        await asyncio.gather(local_check(), providers_check(), web_check(), browser_check(), mcp_check(), claude_check())

        # --- Datos: integridad de la base de datos y copias automáticas antes de migrar
        async def data_check():
            backups = sorted((data_dir / "g3g3ai.db").parent.glob("g3g3ai.db.bak-*"), reverse=True)
            try:
                rows = [str(r[0]) for r in db._q("PRAGMA integrity_check").fetchall()]
                integrity = rows == ["ok"]
                detail = "La base de datos está íntegra." if integrity else "Integridad: " + "; ".join(rows[:3])
            except sqlite3.DatabaseError as e:
                integrity, detail = False, f"No se pudo comprobar la base de datos: {e}"
            if backups:
                detail += (f" Hay {len(backups)} copia(s) automática(s); la más reciente, "
                           f"{backups[0].name.replace('g3g3ai.db.bak-', '')}.")
            status = "ok" if integrity and db.ok else "error"
            if not integrity or not db.ok:
                add("data", "Datos", "error", detail,
                    "Restaura una copia automática y reinicia G3 para usarla.", "restore-db", 11)
            else:
                add("data", "Datos", status, detail,
                    "Si algo va mal, puedes restaurar una copia automática (se guarda otra de la actual antes)."
                    if backups else "Todavía no hay copias automáticas (se crean antes de actualizar la base).",
                    "restore-db" if backups else None, 11)
            checks[-1]["backups"] = [{"name": b.name, "size": b.stat().st_size, "when": b.stat().st_mtime} for b in backups]
        await data_check()

        # --- Modo Auto: las dos rutas (rápida y potente) tienen que poder usarse
        if cfg["router_mode"] != "off":
            problems = []
            for label, choice in (("rápida", cfg["router_fast"]), ("potente", cfg["router_strong"])):
                rpid, _, rmodel = str(choice or "").partition("::")
                if provider_available(rpid):
                    continue
                if rpid == LOCAL_PROVIDER:
                    if not find_llama_server(cfg["llama_server_path"]):
                        motivo = "no hay motor de modelos locales instalado"
                    elif not llama.ready:
                        motivo = "no hay ningún modelo local cargado"
                    else:
                        motivo = "el modelo local no está disponible"
                else:
                    p = cfg.provider(rpid)
                    if not p:
                        motivo = f"el proveedor «{rpid}» no existe"
                    elif not p.get("enabled"):
                        motivo = f"el proveedor «{p.get('name') or rpid}» está desactivado"
                    elif not (p.get("api_key") or str(p.get("base_url", "")).startswith("http://")):
                        motivo = f"el proveedor «{p.get('name') or rpid}» no tiene clave API"
                    else:
                        motivo = f"el proveedor «{p.get('name') or rpid}» no está disponible"
                problems.append(f"la ruta {label} ({rmodel or rpid}) {motivo}")
            if problems:
                add("router", "Modo Auto", "warn", "No puede completarse: " + "; ".join(problems) + ".",
                    "Elige un modelo disponible para cada ruta en Ajustes → General → opciones avanzadas → «Modo Auto».",
                    "general", 2)

        # --- Carpetas y permisos (sin red)
        missing_w = [str(p) for p in cfg["write_roots"] or [] if not Path(os.path.expanduser(str(p))).is_dir()]
        if not cfg["write_roots"]:
            add("folders", "Carpetas de trabajo", "warn", "La IA no puede crear ni modificar archivos en ninguna carpeta.",
                "Ajustes → Agente y permisos → «Carpetas que la IA puede modificar».", "agent", 3)
        elif missing_w:
            add("folders", "Carpetas de trabajo", "warn", "No existen: " + ", ".join(missing_w),
                "Créalas o quítalas en Ajustes → Agente y permisos.", "agent", 3)
        else:
            add("folders", "Carpetas de trabajo", "ok", "La IA puede trabajar en: " + ", ".join(str(p) for p in cfg["write_roots"]), order=3)
        cmd_mode = cfg["ai_commands"] or "off"
        if cmd_mode == "off":
            add("commands", "Comandos", "info", "La IA no puede ejecutar comandos (desactivado).",
                "Actívalo en Ajustes → Agente y permisos si quieres que ejecute scripts o pruebas.", "agent", 4)
        elif not sandbox.available(cfg) and not cfg["commands_trusted"]:
            add("commands", "Comandos", "info", "Te pedirá permiso para cada comando (en este sistema no hay aislamiento).",
                "Si te resulta pesado, activa «Confiar en mis carpetas» (python, pytest, git de lectura… sin preguntar).", "agent", 4)
        else:
            add("commands", "Comandos", "ok", "Aislados" if sandbox.available(cfg) else "Comandos de desarrollo habituales sin preguntar", order=4)

        # --- Correo
        if not cfg["mail_enabled"]:
            profs = await asyncio.to_thread(thunderbird_profiles)
            add("mail", "Correo", "skip", "Desactivado" + (" (Thunderbird detectado)" if profs else ""),
                "Actívalo en Ajustes → Correo e integraciones si quieres que la IA busque en tu correo.", "mail", 5)
        else:
            st = mail_index.stats()
            srcs = await asyncio.to_thread(mail_sources, cfg)
            if not srcs:
                add("mail", "Correo", "error", "No encuentro el correo: ni perfil de Thunderbird ni rutas extra.",
                    "Añade la carpeta del correo en Ajustes → Correo e integraciones.", "mail", 5)
            elif st["error"]:
                add("mail", "Correo", "error", "Error al indexar: " + st["error"], "Pulsa «Reconstruir» en Ajustes → Correo.", "mail", 5)
            elif st["running"]:
                add("mail", "Correo", "info", f"Indexando… {st['files_done']}/{st['files_total']} buzones, {st['messages']} mensajes", order=5)
            elif not st["messages"]:
                add("mail", "Correo", "warn", "El índice está vacío.", "Ajustes → Correo → «Actualizar índice».", "mail", 5)
            else:
                add("mail", "Correo", "ok", f"{st['messages']} mensajes indexados", order=5)

        ex = extras.summary()
        if ex["dir"]:
            have = [n for k, n in (("llama_cpu", "motor local (CPU)"), ("llama_vulkan", "motor local (gráfica)"), ("sd", "imágenes"),
                                   ("python", "Python"), ("git", "Git")) if ex[k]]
            add("extras", "Edición completa", "ok", "Incluye: " + ", ".join(have), order=9)
        # --- Disco y equipo
        try:
            free = shutil.disk_usage(DATA_DIR if DATA_DIR.exists() else Path.home()).free / 1024 ** 3
            add("disk", "Espacio en disco", "warn" if free < 5 else "ok", f"{free:.0f} GB libres",
                "Libera espacio: los modelos locales ocupan entre 2 y 20 GB." if free < 5 else "", order=9)
        except OSError:
            pass
        try:
            if "hw" not in hw_cache:
                hw_cache["hw"] = await asyncio.to_thread(hardware.detect)
            rec = hardware.recommend(hw_cache["hw"])
            add("hardware", "Tu equipo", "info", f"{rec['summary']['cpu']} · {rec['summary']['ram_gb']} GB RAM · "
                f"modelo local recomendado: {rec['main']['tier']}", order=10)
        except Exception:  # noqa: BLE001
            pass
        checks.sort(key=lambda c: (c["order"], c["title"]))
        summary = {k: sum(1 for c in checks if c["status"] == k) for k in ("ok", "warn", "error", "info", "skip")}
        return {"checks": checks, "summary": summary}

    @app.post("/api/diagnostics/restore-db")
    async def diagnostics_restore_db(body: dict):
        """Restaura una copia automática de la base de datos (antes guarda otra de la actual). Requiere reiniciar."""
        name = str(body.get("name") or "")
        if not re.fullmatch(r"g3g3ai\.db\.bak-[0-9A-Za-z-]+", name):
            raise HTTPException(400, "Nombre de copia no válido")
        src = data_dir / name
        if not src.is_file():
            raise HTTPException(404, "Esa copia ya no existe")
        try:
            fd, tmp_name = tempfile.mkstemp(prefix="g3g3ai-restore-", suffix=".db", dir=str(data_dir))
            os.close(fd)
            tmp = Path(tmp_name)
            try:
                shutil.copy2(src, tmp)               # la copia origen no debe desaparecer al podar las antiguas
                db._backup(data_dir / "g3g3ai.db")   # red de seguridad: la actual también se conserva
                with db.lock:
                    source = sqlite3.connect(tmp)
                    try:
                        source.backup(db.conn)
                    finally:
                        source.close()
                    db.conn.commit()
            finally:
                tmp.unlink(missing_ok=True)
        except (OSError, sqlite3.Error) as e:
            raise HTTPException(400, f"No se pudo restaurar la copia: {e}") from e
        return {"ok": True, "restart": True,
                "detail": "Copia restaurada. Reinicia G3 para empezar a usar la base de datos restaurada."}

    @app.get("/api/diagnostics/export")
    async def diagnostics_export(full: bool = True):
        """Descarga un .zip con el diagnóstico completo, los logs y los ajustes sin secretos."""
        try:
            diag = await diagnostics(local_in_use=False) if full else {"checks": [], "note": "exportación rápida"}
        except Exception as e:  # noqa: BLE001  (aunque una comprobación falle, el zip debe salir)
            log.warning("Diagnóstico para exportar: %s", e)
            diag = {"error": str(e)[:300], "checks": []}
        data = await asyncio.to_thread(diag_export.build_zip, data_dir, cfg, llama, diag)
        name = f"g3g3ai-diagnostico-{time.strftime('%Y%m%d-%H%M')}.zip"
        return Response(data, media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    # --- Conectores, GitHub y plugins -------------------------------------------------------------
    from . import connectors as CN
    from . import github as GH

    @app.get("/api/github/status")
    async def github_status():
        tok = GH.token(cfg)
        if not tok:
            return {"connected": False}
        try:
            async with httpx.AsyncClient(timeout=15) as c:
                r = await c.get("https://api.github.com/user", headers={"Authorization": f"Bearer {tok}", "User-Agent": "G3",
                                                                         "Accept": "application/vnd.github+json"})
        except httpx.HTTPError as e:
            return {"connected": False, "error": f"No se pudo contactar con GitHub: {e}"}
        if r.status_code == 401:
            return {"connected": False, "error": "El token no es válido o ha caducado."}
        u = r.json() if r.status_code < 400 else {}
        return {"connected": r.status_code < 400, "login": u.get("login"), "name": u.get("name"), "avatar": u.get("avatar_url"),
                "scopes": r.headers.get("x-oauth-scopes"), "from_env": not cfg["github_token"]}

    @app.put("/api/github/token")
    async def github_token(body: dict):
        before = cfg.sync_snapshot()
        cfg.data["github_token"] = str(body.get("token") or "").strip()
        cfg.touch_sync(before)
        cfg.save()
        return await github_status()

    def _mcp_lines() -> list[str]:
        return [str(x) for x in (cfg["mcp_servers"] or [])]

    def _line_name(ln: str) -> str | None:
        m = re.match(r"\s*#?\s*([\w.-]+)\s*=", ln)
        return m.group(1) if m else None

    @app.get("/api/connectors")
    async def connectors_list(refresh: bool = False):
        if refresh:
            await mcp_mgr.refresh(force=True)
        else:
            mcp_mgr._sync_servers()
        live = {s["name"]: s for s in mcp_mgr.status()}
        mine = []
        for ln in _mcp_lines():
            n = _line_name(ln)
            if not n:
                continue
            off = ln.lstrip().startswith("#")
            s = live.get(n, {})
            mine.append({"name": n, "enabled": not off, "ok": s.get("ok", False), "error": s.get("error"),
                         "tools": len(s.get("tools") or []), "remote": "://" in ln,
                         "summary": re.sub(r"(TOKEN|[A-Z_]*(KEY|TOKEN|SECRET|PASSWORD))=\S+", r"\1=•••", ln.split("=", 1)[1].strip())[:140]})
        from_plugins = [{"name": s["name"], "ok": s.get("ok", False), "error": s.get("error"), "tools": len(s.get("tools") or [])}
                        for s in mcp_mgr.status() if s["name"] in {x["name"] for x in plugins.mcp()}]
        cat = [{k: v for k, v in it.items() if k != "line"} | {"fields": [{"key": k, "label": f[0], "type": f[1], "help": f[2]}
                                                                         for k, f in it["fields"].items()]} for it in CN.CATALOG]
        return {"catalog": cat, "mine": mine, "plugin_servers": from_plugins, "node": CN.node_available()}

    @app.post("/api/connectors")
    async def connectors_add(body: dict):
        item = next((x for x in CN.CATALOG if x["id"] == body.get("id")), None)
        if not item:
            raise HTTPException(404, "Conector desconocido")
        if item["kind"] == "npx" and not CN.node_available():
            raise HTTPException(400, "Este conector necesita Node.js. Instálalo desde nodejs.org (versión LTS) y reinicia G3.")
        values = dict(body.get("values") or {})
        if item.get("uses_github_token") and not values.get("token"):
            values["token"] = GH.token(cfg)
        try:
            line = CN.build_line(item, values)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        name = _line_name(line)
        lines = [ln for ln in _mcp_lines() if _line_name(ln) != name] + [line]
        cfg.data["mcp_servers"] = lines
        cfg.save()
        await mcp_mgr.refresh(force=True)
        s = next((x for x in mcp_mgr.status() if x["name"] == name), {})
        return {"name": name, "ok": s.get("ok", False), "error": s.get("error"), "tools": len(s.get("tools") or [])}

    @app.patch("/api/connectors/{name}")
    async def connectors_toggle(name: str, body: dict):
        on = bool(body.get("enabled"))
        out = []
        for ln in _mcp_lines():
            if _line_name(ln) == name:
                ln = ln.lstrip().lstrip("#").strip()
                ln = ln if on else "# " + ln
            out.append(ln)
        cfg.data["mcp_servers"] = out
        cfg.save()
        await mcp_mgr.refresh(force=True)
        return await connectors_list()

    @app.delete("/api/connectors/{name}")
    async def connectors_delete(name: str):
        cfg.data["mcp_servers"] = [ln for ln in _mcp_lines() if _line_name(ln) != name]
        cfg.save()
        mcp_mgr._sync_servers()
        return await connectors_list()

    @app.get("/api/plugins")
    async def plugins_list():
        return {"plugins": await asyncio.to_thread(plugins.list)}

    @app.post("/api/plugins/install")
    async def plugins_install(body: dict):
        try:
            names = await asyncio.to_thread(plugins.install, str(body.get("source") or ""), GH.token(cfg))
        except PluginError as e:
            raise HTTPException(400, str(e)) from e
        mcp_mgr._sync_servers()
        return {"installed": names, "plugins": await asyncio.to_thread(plugins.list)}

    @app.patch("/api/plugins/{pid}")
    async def plugins_toggle(pid: str, body: dict):
        plugins.set_enabled(pid, bool(body.get("enabled")))
        mcp_mgr._sync_servers()
        return {"plugins": await asyncio.to_thread(plugins.list)}

    @app.delete("/api/plugins/{pid}")
    async def plugins_delete(pid: str):
        await asyncio.to_thread(plugins.remove, pid)
        mcp_mgr._sync_servers()
        return {"plugins": await asyncio.to_thread(plugins.list)}

    @app.get("/api/plugins/commands")
    async def plugins_commands():
        out = []
        for c in await asyncio.to_thread(plugins.commands):
            out.append({"name": c["name"], "description": c["description"], "hint": c["hint"], "plugin": c["plugin"],
                        "prompt": plugins.command_prompt(c["name"], "$ARGUMENTS")})
        return out

    @app.get("/api/mcp")
    async def mcp_status(refresh: bool = True):
        if refresh:
            await mcp_mgr.refresh(force=True)
        else:
            mcp_mgr._sync_servers()
        return {"servers": mcp_mgr.status()}

    model_info_cache: dict[str, tuple[float, dict]] = {}

    @app.get("/api/models/info")
    async def models_info(fresh: bool = False):
        """Descripción, precios, contexto y cupos de los modelos de cada proveedor activo (lo que publique)."""
        from .providers import model_details
        out: dict[str, dict] = {}

        async def one(p):
            hit = model_info_cache.get(p["id"])
            if hit and not fresh and time.time() - hit[0] < 3600:
                return p["id"], hit[1]
            try:
                d = await asyncio.wait_for(model_details(provider_for(p["id"], allow_cloud=True)), 20)
            except Exception:  # noqa: BLE001  (un proveedor que no responde no impide ver los demás)
                d = hit[1] if hit else {}
            model_info_cache[p["id"]] = (time.time(), d)
            return p["id"], d
        ps = [p for p in cfg["providers"] if p.get("enabled") and (p.get("api_key") or p.get("base_url", "").startswith("http://"))]
        for pid, d in await asyncio.gather(*(one(p) for p in ps)):
            for mid, info in d.items():
                out[f"{pid}::{mid}"] = info
                if info.get("in") is not None and info.get("out") is not None:
                    costs.KNOWN_PRICES[(pid, mid)] = (info["in"], info["out"])
        return out

    def _is_local_url(u: str) -> bool:
        return bool(re.match(r"https?://(127\.0\.0\.1|localhost|\[::1\])(:|/|$)", str(u or "").lower()))

    async def _spend_limits(pid: str) -> dict:
        """Proveedores sin consulta de saldo: lo gastado este mes según G3 y, si el usuario se puso un límite, lo que queda."""
        month = await asyncio.to_thread(costs.summary, db, cfg)
        pm = (month.get("providers") or {}).get(pid) or {}
        toks_in = toks_out = 0
        unpriced = False
        for m in (month.get("models") or {}).values():
            if m.get("provider") == pid:
                toks_in += m.get("input", 0) or 0
                toks_out += m.get("output", 0) or 0
                unpriced = unpriced or bool(m.get("unpriced"))
        try:
            budget = float((cfg["provider_budgets"] or {}).get(pid) or 0) or None
        except (TypeError, ValueError):
            budget = None
        cost = float(pm.get("cost") or 0)
        return {"kind": "spend", "spend": {"cost": cost, "calls": pm.get("calls", 0), "input": toks_in, "output": toks_out,
                                           "unpriced": unpriced, "budget": budget,
                                           "remaining": (max(0.0, budget - cost) if budget else None), "currency": "USD"}}

    async def _limits_of(pid: str, p: dict, fresh: bool = False) -> dict:
        """Cuota real del proveedor si la publica; si no (o si falla), el gasto de G3. Nunca lanza."""
        from .providers import provider_limits
        err = None
        try:
            lim = await provider_limits(p, fresh)
            if lim.get("kind"):
                budget = (cfg["provider_budgets"] or {}).get(pid)
                return {**lim, "budget": budget} if budget else lim
        except ProviderError as e:
            err = str(e)
        except httpx.HTTPStatusError as e:
            err = f"El proveedor respondió {e.response.status_code} al consultar el uso"
        except httpx.HTTPError as e:
            err = f"No se pudo consultar el uso: {e}"
        out = await _spend_limits(pid)
        if err:
            out["error"] = err
        return out

    @app.get("/api/providers/{pid}/limits")
    async def provider_limits_api(pid: str, fresh: bool = False):
        p = provider_for(pid, allow_cloud=True) if pid != LOCAL_PROVIDER else None
        if not p:
            raise HTTPException(404, "Proveedor no configurado")
        return await _limits_of(pid, p, fresh)

    @app.get("/api/limits/all")
    async def limits_all(fresh: bool = False):
        """Uso y cuota de TODOS los proveedores de la nube conectados (menos el local), a la vez."""
        provs = [p for p in (cfg["providers"] or []) if p.get("enabled", True) and p.get("id") and p.get("base_url")
                 and p.get("id") not in (LOCAL_PROVIDER, LOCAL_HELPER, AUTO_PROVIDER) and not _is_local_url(p.get("base_url", ""))]

        async def one(p: dict) -> dict:
            try:
                lim = await asyncio.wait_for(_limits_of(p["id"], p, fresh), 14)
            except Exception as e:  # noqa: BLE001  (un proveedor lento no tumba la lista)
                lim = {"kind": None, "error": str(e) or "No respondió a tiempo"}
            return {"id": p["id"], "name": p.get("name") or p["id"], "limits": lim}

        return {"providers": await asyncio.gather(*[one(p) for p in provs])}

    @app.put("/api/providers/{pid}/budget")
    async def provider_budget(pid: str, body: dict):
        """Límite mensual propio (USD) para un proveedor sin consulta de saldo; vacío o 0 lo quita."""
        if not cfg.provider(pid):
            raise HTTPException(404, "Proveedor no configurado")
        try:
            usd = float(body.get("usd") or 0)
        except (TypeError, ValueError):
            raise HTTPException(400, "El límite debe ser un número")
        if usd < 0 or usd > 1_000_000:
            raise HTTPException(400, "Límite fuera de rango")
        budgets = dict(cfg["provider_budgets"] or {})
        if usd:
            budgets[pid] = round(usd, 2)
        else:
            budgets.pop(pid, None)
        cfg.set("provider_budgets", budgets)
        return await _limits_of(pid, cfg.provider(pid), True)

    @app.get("/api/usage")
    async def usage(days: int = 0, month: str = ""):
        """Tokens y coste estimado: este mes por defecto, un mes concreto (`month=2026-12`) o los últimos `days` días."""
        if days:
            return await asyncio.to_thread(costs.summary, db, cfg, time.time() - days * 86400)
        return await asyncio.to_thread(costs.summary, db, cfg, month=month or None)

    @app.post("/api/usage/override")
    async def usage_override():
        """«Seguir este mes de todos modos»: desactiva el tope duro hasta el mes siguiente."""
        return {"ok": True, "month": costs.set_override(cfg)}

    @app.post("/api/usage/check")
    async def usage_check():
        """Comprueba los umbrales ahora (la interfaz lo usa al abrir el panel de gasto)."""
        return {"new": costs.check_thresholds(cfg, db), "state": await asyncio.to_thread(costs.summary, db, cfg)}

    def offline_fallback_model() -> str | None:
        """Nombre del modelo local con el que responder si falla la nube por falta de conexión."""
        if llama.ready:
            return llama.status().get("model") or None
        path = pick_local_model()
        return Path(path).name if path else None

    def local_setting(key: str):
        """Ajuste propio del modelo local cargado ahora (None si no hay)."""
        allm = cfg["local_model_settings"]
        if not isinstance(allm, dict) or not llama.model_path:
            return None
        return (allm.get(Path(llama.model_path).name) or {}).get(key)

    # Base del prompt de sistema de una conversación (sin la parte que depende del modelo). La usan el chat y el
    # medidor de contexto: si no fuera la misma, el indicador diría menos de lo que de verdad se envía.
    def compose_system(conv: dict, cpid: str, ctx=None, mem_text: str = "", proj_text: str = "",
                       skills_text: str = "", model: str = "", persona_text: str = "") -> str:
        base = conv.get("system") if conv.get("system") is not None else cfg["default_system_prompt"]
        if cpid == LOCAL_PROVIDER:   # instrucciones propias del modelo local: se AÑADEN a las de la conversación
            extra_sys = local_setting("system_prompt")
            if extra_sys:
                base = f"{base}\n\n{extra_sys}" if base else str(extra_sys)
        no_agent = "" if (ctx and ctx.agent) else NO_AGENT_NOTE
        features = features_for(cpid, int((llama.params or {}).get("ctx") or cfg["llama_ctx"] or 0))
        # El modelo debe saber cuál es: si no, responde que no puede consultarlo.
        if cpid == LOCAL_PROVIDER:
            name = llama.status().get("model") or ("" if model == "local" else model)
        else:
            name = model
        name = name or ""
        if cpid == LOCAL_PROVIDER:
            provider_name = "Local (llama.cpp)"
        else:
            provider_name = (cfg.provider(cpid) or {}).get("name") or cpid
        model_line = f"Modelo en uso: {name} ({provider_name})." if name else ""
        return "\n\n".join(x for x in (base, model_line, persona_text, ARTIFACT_NOTE, features, proj_text, mem_text,
                                        skills_text, ctx.system_hint() if ctx else "", no_agent) if x)

    async def hw_probe():
        """Hardware del equipo, con la caché que ya usa la interfaz (para manage_models)."""
        hw = hw_cache.get("hw")
        if hw is None:
            hw_cache["hw"] = hw = await asyncio.to_thread(hardware.detect)
        return hw

    def conv_model_update(cid_: str, provider: str, model: str):
        """Cambio de modelo de una conversación hecho por la IA (manage_models, acción use)."""
        db.update_conversation(cid_, provider=provider, model=model)

    @app.get("/api/conversations/{cid}/context")
    async def conversation_context(cid: str, provider: str = LOCAL_PROVIDER, model: str = "",
                                   agent: bool = False, mode: str = "normal"):
        conv = db.get_conversation(cid)
        if not conv:
            raise HTTPException(404, "Conversación no encontrada")
        ctx = ToolContext(files, cfg, None, agent=True,
                          perm_mode=mode if mode in ("normal", "plan", "edits") else "normal") if agent else None
        if ctx is not None:
            # Igual que hace el chat: en local manda el nombre del modelo cargado, no el alias.
            shown = (llama.status()["model"] or "") if provider == LOCAL_PROVIDER else model
            ctx.profile = profile_for(provider, shown, provider == LOCAL_PROVIDER, cfg["agent_profile"] or "auto")
            ctx.compact_specs = provider == LOCAL_PROVIDER
            ctx.fixed_tools = ctx.compact_specs     # local: conjunto fijo de herramientas (igual que en el chat)
            ctx.plan_in_system = not ctx.compact_specs
        system = compose_system(conv, provider, ctx=ctx, model=model)
        return builder.usage(conv, provider, int(cfg["max_tokens"] or 2048), system, ctx=ctx)

    @app.post("/api/conversations/{cid}/compact")
    async def conversation_compact(cid: str, body: dict):
        """/compact: resume la conversación ahora (conserva sólo el último intercambio) y deja el resumen guardado."""
        conv = db.get_conversation(cid)
        if not conv:
            raise HTTPException(404, "Conversación no encontrada")
        pid, model = body.get("provider") or LOCAL_PROVIDER, body.get("model") or "local"
        system = compose_system(conv, pid, model=model)
        before = builder.usage(conv, pid, int(cfg["max_tokens"] or 2048), system)["used"]
        try:
            async for _ in builder.build(conv, pid, model, system, int(cfg["max_tokens"] or 2048), force=True):
                pass
        except (ProviderError, httpx.HTTPError, RuntimeError) as e:
            raise HTTPException(502, f"No se pudo resumir: {e}")
        conv = db.get_conversation(cid)
        return {"before": before, **builder.usage(conv, pid, int(cfg["max_tokens"] or 2048), system)}

    @app.get("/api/conversations/{cid}/checkpoints")
    async def conversation_checkpoints(cid: str):
        return {"checkpoints": [{"id": c["id"], "files": [f["path"] for f in c["files"]]}
                                for c in UndoJournal(cid).checkpoints()]}

    @app.post("/api/conversations/{cid}/restore")
    async def conversation_restore(cid: str, body: dict):
        """Vuelve los archivos a como estaban antes del mensaje `id`; con truncate también borra ese mensaje y los siguientes."""
        try:
            mid = int(body.get("id"))
        except (TypeError, ValueError):
            raise HTTPException(400, "Falta «id» del mensaje")
        res = await asyncio.to_thread(UndoJournal(cid).restore_to, mid)
        session_state.get(cid, {}).get("read", {}).clear()
        if body.get("truncate"):
            db.delete_messages_from(cid, mid)
        return res

    @app.get("/api/conversations/{cid}/changes")
    async def conversation_changes(cid: str):
        """Archivos que la IA ha modificado o creado en esta conversación (se pueden deshacer)."""
        return {"files": UndoJournal(cid).changes()}

    @app.get("/api/conversations/{cid}/changes/diff")
    async def conversation_change_diff(cid: str, path: str):
        return {"diff": await asyncio.to_thread(UndoJournal(cid).diff, path)}

    @app.post("/api/conversations/{cid}/undo_file")
    async def conversation_undo_file(cid: str, body: dict):
        res = await asyncio.to_thread(UndoJournal(cid).undo_one, body.get("path", ""))
        session_state.get(cid, {}).get("read", {}).pop(body.get("path", ""), None)
        return res

    @app.post("/api/conversations/{cid}/undo")
    async def conversation_undo(cid: str):
        res = await asyncio.to_thread(UndoJournal(cid).undo_all)
        session_state.get(cid, {}).get("read", {}).clear()  # los archivos han cambiado: hay que releerlos
        return res

    @app.post("/api/conversations/{cid}/fork")
    async def fork_conversation(cid: str, body: dict):
        """Editar o regenerar sin perder lo anterior: el final se guarda como rama alternativa."""
        try:
            mid = int(body.get("message_id"))
        except (TypeError, ValueError):
            raise HTTPException(400, "Falta message_id") from None
        if not db.get_conversation(cid):
            raise HTTPException(404, "No existe la conversación")
        db.archive_from(cid, mid)
        session_state.pop(cid, None)
        return db.get_conversation(cid)

    @app.post("/api/conversations/{cid}/branch")
    async def switch_conversation_branch(cid: str, body: dict):
        try:
            pos = int(body.get("position"))
            step = int(body.get("step", 1))
        except (TypeError, ValueError):
            raise HTTPException(400, "Falta position") from None
        if not db.get_conversation(cid):
            raise HTTPException(404, "No existe la conversación")
        db.switch_branch(cid, pos, -1 if step < 0 else 1)
        session_state.pop(cid, None)
        return db.get_conversation(cid)

    @app.delete("/api/conversations/{cid}/messages/{mid}")
    async def truncate_conversation(cid: str, mid: int):
        db.delete_messages_from(cid, mid)
        return db.get_conversation(cid)

    # --- Chat ---------------------------------------------------------------------
    ATTACH_PREVIEW_OVER = 12_000    # con herramientas, un adjunto de más texto que esto se envía como vista previa
    ATTACH_PREVIEW_TEXT = 8_000     # caracteres que se envían de un documento largo (el resto lo lee la IA si lo necesita)

    def _cut_preview(text: str, total: str) -> str:
        shown = f"{ATTACH_PREVIEW_TEXT:,}".replace(",", ".")
        return (text[:ATTACH_PREVIEW_TEXT] + f"\n[Vista previa: se muestran {shown} caracteres de {total}. "
                "Usa read_file con este path (y start_line) para leer el resto.]")

    def expand_attachments(paths: list[str], preview: bool = False) -> tuple[str, list[dict]]:
        """Texto de los adjuntos + metadatos. Imágenes y PDF escaneados se envían aparte (context.py).
        preview=True (hay herramientas): un adjunto grande se sustituye por una vista previa y la IA lee el resto
        con read_table / read_file; así el modelo no procesa decenas de miles de tokens antes de empezar."""
        parts, meta = [], []
        for p in paths:
            try:
                path = files.resolve(p)
                if not path.is_file():
                    raise FileAccessError(f"No es un archivo: {path}")
                kind = D.kind_of(path)
                if kind == "image":
                    meta.append({"name": path.name, "path": str(path), "kind": "image"})
                    continue
                if kind == "document":
                    text = D.extract_text(path)
                    if not text.strip() and path.suffix.lower() == ".pdf":
                        meta.append({"name": path.name, "path": str(path), "kind": "pdf_scan"})
                        continue
                    if preview and len(text) > ATTACH_PREVIEW_OVER:
                        shown = D.table_preview(path) if path.suffix.lower() in D.SPREADSHEET_EXT else None
                        if shown is None:
                            shown = _cut_preview(text, f"{len(text):,}".replace(",", ".") + " en total")
                        parts.append(f"Documento adjunto `{path}`:\n```\n{shown}\n```")
                        meta.append({"name": path.name, "path": str(path), "kind": "document", "preview": True})
                        continue
                    parts.append(f"Documento adjunto `{path}`:\n```\n{text}\n```")
                    meta.append({"name": path.name, "path": str(path), "kind": "document"})
                    continue
                f = files.read_text(str(path), 60_000)
            except (FileAccessError, D.DocumentError) as e:
                raise HTTPException(400, str(e)) from e
            if preview and len(f["content"]) > ATTACH_PREVIEW_OVER:
                shown = D.table_preview(path) if path.suffix.lower() in D.CSV_EXT else None
                if shown is None:
                    shown = _cut_preview(f["content"], f"un archivo de {path.stat().st_size:,} bytes".replace(",", "."))
                parts.append(f"Archivo adjunto `{f['path']}`:\n```\n{shown}\n```")
                meta.append({"name": f["name"], "path": f["path"], "kind": "text", "preview": True})
                continue
            note = "\n[... truncado ...]" if f["truncated"] else ""
            parts.append(f"Archivo adjunto `{f['path']}`:\n```\n{f['content']}{note}\n```")
            meta.append({"name": f["name"], "path": f["path"], "kind": "text"})
        return "\n\n".join(parts), meta

    def provider_available(pid: str) -> bool:
        if pid == LOCAL_PROVIDER:
            return llama.ready
        if cfg["local_only"]:
            return False
        p = cfg.provider(pid)
        if not p or not p.get("enabled"):
            return False
        return bool(p.get("api_key")) or p.get("base_url", "").startswith("http://")

    def _member_model_problem(pid: str, model: str) -> str | None:
        """Por qué un miembro no puede usar ese modelo ahora mismo (None si puede). Se avisa antes de llamar."""
        if pid == LOCAL_PROVIDER:
            return None if llama.ready else "no hay ningún modelo local cargado"
        if cfg["local_only"]:
            return "Modo solo local activo"
        p = cfg.provider(pid)
        if not p or not p.get("enabled"):
            return f"el proveedor «{pid}» no está activo"
        if not (p.get("api_key") or str(p.get("base_url") or "").startswith("http://")):
            return f"el proveedor «{pid}» no tiene clave"
        names = models_seen.get(pid) or list(model_info_cache.get(pid, (0, {}))[1])
        if names and model not in names:
            return f"el proveedor «{pid}» ya no ofrece «{model}»"
        return None

    def _looks_like_missing_model(msg: str) -> bool:
        """¿El error del proveedor dice que el modelo no existe (400/404), en vez de una caída o un límite?"""
        m = (msg or "").lower()
        if not any(x in m for x in ("400", "404", "not found", "does not exist", "doesn't exist", "no such model",
                                    "unknown model", "invalid model", "isn't included", "is not included")):
            return False
        return "model" in m or "isn't included" in m or "is not included" in m or "does not exist" in m

    def _looks_like_quota(msg: str) -> bool:
        """¿El error del proveedor es de cuota/rate-limit (429 o textos de límite), en vez de otra caída?"""
        m = (msg or "").lower()
        return "429" in m or any(x in m for x in ("quota", "rate limit", "rate-limited", "exceeded",
                                                  "insufficient", "too many requests", "limit reached"))

    async def local_complete(prompt: str) -> str:
        p = provider_for(LOCAL_PROVIDER)
        try:
            return await complete(p, "local", prompt, max_tokens=cfg["max_tokens"])
        except (ProviderError, httpx.HTTPError) as e:
            return f"Error del modelo local: {e}"
        except Exception as e:  # noqa: BLE001  (un fallo raro del local no debe tumbar el turno)
            return f"Error del modelo local: {str(e)[:300]}"

    builder = HistoryBuilder(db, cfg, llama, provider_for, provider_available, complete_messages)

    IMAGE_GGUF = re.compile(r"(^|[-_.])(sd|sdxl|flux|stable-diffusion|z-image|qwen-image|wan)([-_.\d]|$)", re.I)

    def pick_local_model() -> str | None:
        """Modelo local a cargar sin preguntar: el último usado o, si no, el descargado más reciente (no de imágenes)."""
        last = cfg["last_model"]
        if last and Path(last).is_file():
            return last
        cands = [m for m in hub.local_models() if not m["mmproj"] and not m.get("partial")
                 and not IMAGE_GGUF.search(m["name"])]
        cands.sort(key=lambda m: Path(m["path"]).stat().st_mtime, reverse=True)
        return cands[0]["path"] if cands else None

    def resolve_local_model(model: str) -> str | None:
        """Ruta del modelo local pedido por el selector o guardado en la conversación (lote 20).
        Puede venir la ruta completa o sólo el nombre del archivo; None si es «local» genérico o no existe."""
        raw = str(model or "").strip()
        if not raw or raw == "local":
            return None
        p = Path(raw).expanduser()
        if p.is_file():
            return str(p)
        try:
            hits = [m for m in hub.local_models() if not m["mmproj"] and Path(m["path"]).name == p.name]
            return hits[0]["path"] if hits else None
        except Exception:  # noqa: BLE001
            return None

    async def ensure_local_loaded(path: str | None):
        """Carga el modelo local (si hace falta) informando del avance; devuelve un error o None."""
        slot = llama.slot_of(path) if path else None
        if path and not (slot and (slot.ready or slot.state == "loading")):   # ya cargándose: sólo se espera
            try:
                await llama.load(path)
            except ModelIncompleteError as e:   # el modelo cargado no se toca
                yield {"type": "error", "message": str(e)}
                return
        name = Path(llama.model_path or path or "").name.removesuffix(".gguf") or "el modelo local"
        t0 = time.time()
        while llama.state == "loading":
            yield {"type": "status", "text": f"⏳ Cargando {name}… {int(time.time() - t0)} s (sólo la primera vez)"}
            await asyncio.sleep(1)
        if not llama.ready:
            yield {"type": "error", "message": f"No se pudo cargar {name}: {(llama.error or 'error desconocido')[:400]}"}

    async def prewarm_send(p: dict, model: str, msgs: list[dict], run_opts: dict, ctx) -> None:
        """Manda a llama-server el prompt ya armado con max_tokens=1 y cache_prompt (sin herramientas ni streaming): sólo
        sirve para que lo procese y lo deje en su caché. El cuerpo replica el de providers._openai_chat para el modelo local."""
        msgs = list(msgs)   # el turno real tampoco recorta nada de lo ya enviado: el prefijo es el mismo
        payload = {"model": model, "messages": msgs, "stream": False, "max_tokens": 1, "cache_prompt": True,
                   "temperature": run_opts.get("temperature")}
        if not run_opts.get("thinking"):
            payload["chat_template_kwargs"] = {"enable_thinking": False}
        if ctx is not None:
            payload["tools"] = ctx.openai_specs()
        payload = {k: v for k, v in payload.items() if v is not None}
        async with httpx.AsyncClient(timeout=httpx.Timeout(30, read=900), trust_env=False) as c:
            r = await c.post(p["base_url"].rstrip("/") + "/chat/completions", json=payload, headers=providers_mod.auth_headers(p))
            if r.status_code >= 400:
                log.debug("Pre-lectura rechazada por el modelo local: HTTP %s", r.status_code)

    # Pre-lectura de adjuntos (modelo local): ver prewarm_chat() más abajo.
    PREWARM: dict[str, dict] = {}   # clave (conversación o prewarm_key) -> {"task": tarea, "phase": "building"|"sending"}

    def prewarm_cancel(*keys) -> None:
        """Una pre-lectura que aún está preparando el prompt se cancela (si siguiera, podría pisar la caché del turno
        real); una que ya está leyendo en llama-server se deja terminar: el turno real espera su turno y aprovecha el prefijo."""
        for k in keys:
            e = PREWARM.get(k) if k else None
            if e and e["phase"] == "building" and not e["task"].done():
                e["task"].cancel()

    @app.post("/api/chat")
    async def chat(body: dict):
        prewarm_cancel(body.get("conversation_id"), body.get("prewarm_key"))
        return await chat_turn(body)

    @app.post("/api/chat/prewarm")
    async def prewarm_chat(body: dict):
        """Mientras el usuario escribe, el modelo local ya procesa el adjunto: construye EXACTAMENTE el prompt que armaría
        /api/chat (mismo sistema, mismas herramientas, mismo historial y el mismo bloque de adjuntos, con el texto vacío)
        y se lo manda a llama-server con max_tokens=1 y cache_prompt. Al enviar de verdad, el prefijo ya está en la caché
        del servidor y sólo se procesa lo que escribió. Responde al momento; el trabajo va en segundo plano."""
        pid = body.get("provider") or LOCAL_PROVIDER
        if pid != LOCAL_PROVIDER:
            return {"ok": True, "started": False, "reason": "no es un modelo local"}
        if not (body.get("attachments") or []) and body.get("conversation_id"):
            return {"ok": True, "started": False, "reason": "sin adjuntos"}   # sin adjuntos sólo en un chat nuevo
        want = resolve_local_model(body.get("model") or "local")
        slot = llama.slot_of(want) if want else None
        if not (slot and slot.ready) and not (llama.ready and not want):
            return {"ok": True, "started": False, "reason": "el modelo local no está cargado"}
        key = str(body.get("conversation_id") or body.get("prewarm_key") or "")
        if not key:
            return {"ok": True, "started": False, "reason": "falta prewarm_key"}
        old = PREWARM.get(key)
        if old and not old["task"].done():
            old["task"].cancel()
        entry = {"phase": "building"}

        async def run() -> None:
            try:
                res = await chat_turn({**body, "_prewarm_entry": entry}, prewarm=True)
                if isinstance(res, dict) and not res.get("started"):
                    log.debug("Pre-lectura omitida: %s", res.get("reason"))
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001  (la pre-lectura nunca debe dar un error visible)
                log.debug("Pre-lectura fallida: %s", str(e)[:200])
            finally:
                if PREWARM.get(key) is entry:
                    PREWARM.pop(key, None)

        entry["task"] = asyncio.create_task(run())
        PREWARM[key] = entry
        return {"ok": True, "started": True}

    async def chat_turn(body: dict, prewarm: bool = False):
        """Un turno de chat. Con prewarm=True hace todo lo que /api/chat hasta tener los mensajes y los manda a llama-server
        sin guardar nada (ni conversación ni mensajes) ni ejecutar herramientas."""
        autoload = None
        cid = body.get("conversation_id")
        pid = body.get("provider") or LOCAL_PROVIDER
        model = body.get("model") or "local"
        if pid == LOCAL_PROVIDER:
            llama.touch()
        text = (body.get("message") or "").strip()
        if len(text) > MAX_MESSAGE_CHARS:
            raise HTTPException(400, f"El mensaje es demasiado largo: {len(text):,} caracteres "
                                     f"(máximo {MAX_MESSAGE_CHARS:,}). Acórtalo o divídelo en varios."
                                .replace(",", "."))
        attachments = body.get("attachments") or []
        agent = bool(body.get("use_tools"))
        direct_image = None
        m_img = re.match(r"^/(imagen|img|image)\s+(.+)", text, re.S | re.I)
        if m_img:
            if not cfg["image_provider"]:
                raise HTTPException(409, "La generación de imágenes está desactivada. Configúrala en Ajustes → Imágenes.")
            direct_image = m_img.group(2).strip()
        use_web = bool(body.get("use_web"))   # clientes antiguos, MCP o tareas: fuerza la búsqueda web
        perm_mode = body.get("mode") if body.get("mode") in ("normal", "plan", "edits") else "normal"
        # «Pensar» por mensaje: el cuerpo (`think`, botón del compositor) o una frase expresa del texto
        # («piénsalo bien», «razona paso a paso»…) sobrescriben el ajuste general SÓLO en este turno;
        # el ajuste `local_thinking` no se toca. None = seguir el ajuste general.
        think_opt: bool | None = None if "think" not in body else bool(body["think"])
        if think_opt is None and thinking.wants(text):
            think_opt = True

        # Perfil de uso: `@nombre` al principio del mensaje o el selector del cuadro de texto. Si no se indica,
        # se usa el que recuerda la conversación.
        profiles_list = personas.clean_list(cfg["profiles"] or [])
        mention_name, mention_rest = personas.parse_mention(text)
        mention_profile = personas.find(profiles_list, mention_name) if mention_name else None
        if mention_profile:
            text = mention_rest
        requested = body.get("profile") or (mention_profile or {}).get("id")
        explicit_profile = personas.find(profiles_list, requested) if requested else None

        conv = db.get_conversation(cid, wire=True) if cid else None
        turn_profile = explicit_profile or personas.effective(profiles_list, conv)
        pcfg = personas.settings(turn_profile)
        profile_web = pcfg.get("web") if pcfg else None
        if explicit_profile and pcfg.get("model"):
            ppid, _, pmodel = pcfg["model"].partition("::")
            if ppid and pmodel and (ppid == LOCAL_PROVIDER or provider_available(ppid)):
                pid, model = ppid, pmodel
        if pcfg:
            if pcfg.get("mode") == "agent":
                agent = True
            elif explicit_profile and pcfg.get("mode") == "chat":
                agent = False
            if pcfg.get("permissions") and (explicit_profile or "mode" not in body):
                perm_mode = pcfg["permissions"]
        # Con herramientas (agent), un adjunto grande va como vista previa y la IA lee el resto con read_table/read_file.
        t_attach = time.time()
        attach_text, attach_meta = await asyncio.to_thread(expand_attachments, attachments, agent)   # el OCR puede tardar
        attach_secs = time.time() - t_attach
        if not text and not attach_text and not body.get("continue") and not prewarm:
            raise HTTPException(400, "Mensaje vacío")
        if mention_profile and not text and not attach_text and not body.get("continue") and not prewarm:
            raise HTTPException(400, "Mensaje vacío: escribe algo después del perfil")
        if prewarm and (direct_image is not None or (attach_meta and not attach_text.strip())
                        or any(a.get("kind") in ("image", "pdf_scan") for a in attach_meta)):
            return {"ok": True, "started": False, "reason": "sin texto de adjunto que leer por adelantado"}
        if turn_profile and profile_web is not None:
            use_web = bool(profile_web)
        web_forced = True if use_web else (False if (turn_profile and profile_web is False) else None)
        web_on = web.tools_enabled(cfg, web_forced)

        last_user_id = next((m["id"] for m in reversed((conv or {}).get("messages", [])) if m["role"] == "user"), None)
        # Último mensaje del usuario (para decidir la ruta al regenerar)
        last_user = text or next((m["content"] for m in reversed((conv or {}).get("messages", []))
                                  if m["role"] == "user"), "")
        if prewarm and pid != LOCAL_PROVIDER:
            return {"ok": True, "started": False, "reason": "no es un modelo local"}
        if direct_image is not None:
            candidates = []
        elif pid == AUTO_PROVIDER:
            candidates = router.plan(cfg, last_user, bool(attachments), agent or use_web, provider_available)
            if not candidates:
                raise HTTPException(409, "Modo Auto: no hay ningún modelo disponible. Carga un modelo local "
                                         "o configura un proveedor API (Ajustes → Modo Auto).")
        else:
            provider_for(pid)
            # El modelo pedido (selector o conversación) manda sobre el último usado (lote 20).
            # Sin modelo explícito, se usa el guardado en la conversación (como con los de la nube).
            if pid == LOCAL_PROVIDER and (not model or model == "local"):
                cmodel = str((conv or {}).get("model") or "")
                if cmodel and cmodel != "local":
                    model = cmodel
            want_path = resolve_local_model(model) if pid == LOCAL_PROVIDER else None
            slot = llama.slot_of(want_path) if want_path else None
            if prewarm and (llama.state == "loading" or not (slot.ready if slot else llama.ready)):
                return {"ok": True, "started": False, "reason": "el modelo local no está cargado"}   # nunca se carga uno por esto
            if pid == LOCAL_PROVIDER and llama.state != "loading":
                if slot and slot.ready:
                    llama.active_idx = llama.slots.index(slot)  # su modelo ya está cargado: se reutiliza
                elif not llama.ready:
                    autoload = want_path or pick_local_model()
                    if not autoload:
                        raise HTTPException(409, "No tienes ningún modelo local descargado. En «Modelos» puedes descargar "
                                                 "el recomendado para tu equipo con un clic, o elige un modelo por API.")
                elif want_path:
                    autoload = want_path   # hay otro modelo cargado: cargar el pedido
            candidates = [(pid, model, None)]
        if not prewarm:
            block = concurrency_block(RUNS, pid, cid)
            if block:
                raise HTTPException(429, block)
        if pid != AUTO_PROVIDER and not prewarm:
            bs = costs.budget_block(cfg, db, pid, model)
            if bs["blocked"]:
                return JSONResponse({"detail": bs["message"], "budget_stop": True, "spent": round(bs["spent"], 2),
                                     "limit": bs["limit"]}, status_code=402)

        turn_mid = None
        if prewarm:
            # Nada se guarda: la conversación (o una nueva, aún sin crear) se arma en memoria con el mensaje del
            # usuario = SÓLO el bloque de adjuntos. El turno real lo continúa con «\n\n» + lo que escriba.
            if not conv:
                proj_id = body.get("project_id") if body.get("project_id") and db.get_project(body["project_id"]) else None
                conv = {"id": None, "title": "Nueva conversación", "provider": pid, "model": model, "system": body.get("system"),
                        "project_id": proj_id, "kind": ("temp" if body.get("temporary") else body.get("kind")),
                        "summary": None, "summary_upto": 0, "workdir": None, "messages": []}
                cid = "prewarm:" + str(body.get("prewarm_key") or uuid.uuid4().hex[:8])
            conv = dict(conv)
            if "system" in body:
                conv["system"] = body.get("system")
            if "workdir" in body:
                conv["workdir"] = body.get("workdir") or None
            conv["messages"] = list(conv.get("messages") or []) + [
                {"id": 10 ** 12, "role": "user", "content": "", "meta": {"attachments": attach_meta, "expanded": attach_text.strip()}}]
        else:
            if not conv:
                proj_id = body.get("project_id") if body.get("project_id") and db.get_project(body["project_id"]) else None
                conv = db.create_conversation(provider=pid, model=model, system=body.get("system"), project_id=proj_id,
                                              kind=("temp" if body.get("temporary") else body.get("kind")),
                                              team_id=body.get("team_id") or None)
                cid = conv["id"]
            if explicit_profile:
                db.update_conversation(cid, profile=explicit_profile["id"])
            if text or attach_text:
                meta = ({"attachments": attach_meta, "expanded": f"{attach_text}\n\n{text}".strip() or text}
                        if attach_meta else None)
                turn_mid = db.add_message(cid, "user", text, meta=meta)
                if conv["title"] == "Nueva conversación":
                    title = text or (attach_meta[0]["name"] if attach_meta else "Conversación")
                    db.update_conversation(cid, title=title[:60])
            db.update_conversation(cid, provider=pid, model=model)
            if "system" in body:
                db.update_conversation(cid, system=body.get("system"))
            if "workdir" in body:
                db.update_conversation(cid, workdir=(body.get("workdir") or None))
            conv = db.get_conversation(cid, wire=True)
            # El sistema que armó la pre-lectura del adjunto (chat nuevo: aún no había id) se hereda, para que el turno
            # real envíe EXACTAMENTE el mismo principio de prompt y el prefijo en caché siga valiendo. (Las herramientas
            # del modelo local ya no dependen del mensaje, así que no hay grupos que heredar.)
            pre_state = session_state.pop("prewarm:" + str(body.get("prewarm_key")), None) if body.get("prewarm_key") else None
            if pre_state and pre_state.get("frozen_system"):
                state_for(cid, conv).setdefault("frozen_system", pre_state["frozen_system"])
        if cid and cid not in session_allow and not prewarm:
            # «Permitir siempre aquí» persistido en la conversación: se recupera tras un reinicio (B2)
            session_allow[cid] = set(db.conv_allow(cid))

        unattended = bool(body.get("unattended"))
        scope = body.get("task_scope") or {}
        has_scope = isinstance(scope, dict) and ("write_roots" in scope or "create_only" in scope)
        run_files = Files(cfg, write_override=scope.get("write_roots")) if has_scope else files
        if not has_scope and pcfg.get("folders"):
            # Carpetas propias del perfil: se pueden leer y modificar (siempre dentro de lo que permita Files).
            run_files = Files(cfg, write_override=pcfg["folders"])
        project = db.get_project(conv["project_id"]) if conv.get("project_id") else None
        profile_temp = pcfg.get("temperature") if pcfg else None
        # Razonamiento por mensaje: el selector del chat («+» → Razonamiento) gana al ajuste global solo en este envío.
        _effort = str(body.get("reasoning_effort") or "").lower()
        opts = {"temperature": body.get("temperature", profile_temp if profile_temp is not None else cfg["temperature"]),
                "max_tokens": body.get("max_tokens", cfg["max_tokens"]),
                "reasoning_effort": _effort if _effort in ("low", "medium", "high", "auto")
                else cfg.get("reasoning_effort", "low")}
        denied_log: list[dict] = []   # acciones que la tarea sin supervisión denegó por falta de permiso

        def memory_for(chosen_pid: str) -> bool:
            if (not cfg["memory_enabled"] or body.get("incognito") or body.get("temporary")
                    or (conv or {}).get("kind") == "temp"):
                return False
            return chosen_pid == LOCAL_PROVIDER or bool(cfg["memory_api"])

        async def image_gen(prompt: str, size=None):
            return await images.generate(cfg, provider_for, prompt, size)

        def make_ctx(chosen_pid: str, chosen_model: str = ""):
            mem = memory if (memory_for(chosen_pid) and cfg["memory_auto"]) else None
            img = image_gen if cfg["image_provider"] else None
            docs = (cfg["ai_write"] or "off") != "off" and bool(run_files.write_roots)   # crear Word/Excel/PDF siempre
            if not (agent or web_on or mem or img or docs or not unattended):
                return None
            delegate = local_complete if (agent and chosen_pid != LOCAL_PROVIDER and llama.ready) else None
            tc = ToolContext(run_files, cfg, delegate, agent=agent, web=web_forced,
                             session_allow=(set(session_allow.get(cid) or ()) if prewarm else session_allow.setdefault(cid, set())),
                             memory=mem, source=cid,
                             image_gen=img, state=state_for(cid, conv), perm_mode=perm_mode,
                             workdir=conv.get("workdir") or None, checkpoint=turn_mid or last_user_id,
                             on_allow=lambda name: db.add_conv_allow(cid, name))   # se guarda en la conversación
            tc.mcp = mcp_mgr if (agent and mcp_mgr.map) else None
            tc.mail = mail_index if (cfg["mail_enabled"] and pcfg.get("mail") is not False) else None
            tc.tasks = task_store
            tc.plugins = plugins
            tc.activity = (lambda days=1: activity_mod.collect(
                cfg, db, task_store, mail_index if cfg["mail_enabled"] else None, days))
            if project:
                def _project_search(q, _limit=8):
                    rows = project_index.search(db, files, project, q, _limit)
                    if not rows:
                        return project_index.format_results(q, rows)
                    lines = [f"Fragmentos de los documentos del proyecto para «{q}»:"]
                    for r in rows:
                        n = tc.add_source({"kind": "file", "path": r["path"], "title": r.get("title") or Path(r["path"]).name,
                                           "page": r.get("page"), "snippet": " ".join(str(r.get("text") or "").split())[:220]})
                        page = f", pág. {r['page']}" if r.get("page") else ""
                        lines.append(f"[{n}] {Path(r['path']).name}{page}\n{r.get('text') or ''}")
                    lines.append("Cita con [n] el fragmento que uses.")
                    return "\n\n---\n\n".join(lines)
                tc.project_search = _project_search
            tc.model_choices = model_choices()
            tc.models_hub = hub
            tc.models_llama = llama
            tc.hw_probe = hw_probe
            tc.conversation_update = conv_model_update
            tc.cloud = chosen_pid != LOCAL_PROVIDER
            tc.vision = builder.supports_vision(chosen_pid)   # la captura del navegador se le enseña si ve imágenes
            tc.compact_specs = chosen_pid == LOCAL_PROVIDER
            # Modelo local: las herramientas y el sistema van al principio del prompt y su caché de prefijo no puede
            # rebobinar (memoria híbrida/recurrente): el conjunto de herramientas es FIJO (no depende del texto del
            # mensaje) y el plan de la tarea no va en el sistema (cambia a cada paso).
            tc.fixed_tools = tc.compact_specs
            tc.plan_in_system = not tc.compact_specs
            recent = [m["content"] or "" for m in (conv.get("messages") or []) if m["role"] == "user"][-3:]
            names = " ".join(a.get("name", "") for a in attach_meta)
            tc.focus = " ".join(recent + [names, text or ""])[-4000:]   # sólo lo usa _relevant (ya no en local)
            tc.unattended = unattended
            tc.task_level = body.get("task_level") if unattended else None
            tc.task_create_only = bool(scope.get("create_only")) if (unattended and isinstance(scope, dict)) else False
            tc.denied = denied_log
            tc.chat_provider = chosen_pid
            tc.chat_model = chosen_model
            tc.profile = profile_for(chosen_pid, (llama.status()["model"] or "") if chosen_pid == LOCAL_PROVIDER else chosen_model,
                                     chosen_pid == LOCAL_PROVIDER,
                                     cfg["agent_profile"] or "auto")
            if agent:
                async def run_subagent(task: str, write: bool = False, _pid=chosen_pid, _model=chosen_model, _tc=tc) -> str:
                    copy = None
                    label = "Ayudante con copia aislada" if write else "Ayudante"
                    started = time.time()

                    def progress(text: str, **extra) -> None:
                        emit_progress({"type": "member_progress", "name": label, "text": text,
                                       "secs": round(time.time() - started, 1), **extra})

                    try:
                        if write:
                            src = _tc.workdir()
                            try:
                                copy, manifest = await asyncio.to_thread(subagent.make_copy, src)
                            except subagent.SubagentError as e:
                                return f"Error: {e}"
                            sub = ToolContext(subagent.ScopedFiles(cfg, copy), cfg, None, agent=True, web=False, memory=None,
                                              source=None, state={}, perm_mode="normal", workdir=str(copy))
                            sub.auto_all = True
                            system = profiles.SUBAGENT_WRITE_PROMPT + "\n\n" + sub.system_hint()
                        else:
                            sub = ToolContext(files, cfg, None, agent=True, web=True if use_web else None,
                                              memory=None, source=None, state={},
                                              perm_mode="plan", workdir=conv.get("workdir") or None)
                            system = profiles.SUBAGENT_PROMPT + "\n\n" + sub.system_hint()
                        sub.profile, sub.result_limit = _tc.profile, _tc.result_limit
                        msgs = [{"role": "system", "content": system}, {"role": "user", "content": task}]
                        text = ""
                        usage = {"in": 0, "out": 0, "cost": 0.0, "reported": False}
                        progress("empezando")
                        try:
                            async for ev in chat_stream(provider_for(_pid), _model, msgs, opts, sub):
                                if ev["type"] == "content":
                                    text += ev["text"]
                                elif ev["type"] == "retract" and text.endswith(ev["text"]):
                                    text = text[: len(text) - len(ev["text"])]
                                elif ev["type"] == "usage":
                                    usage["in"] += ev.get("input") or 0
                                    usage["out"] += ev.get("output") or 0
                                    if ev.get("cost") is not None:
                                        usage["cost"] += ev["cost"]
                                        usage["reported"] = True
                                elif ev["type"] == "tool_call":
                                    progress(team.tool_phrase(ev.get("name", ""), ev.get("args")), tool=ev.get("name"))
                        except (ProviderError, httpx.HTTPError, RuntimeError) as e:
                            progress("falló", done=True, state="failed")
                            return f"Informe del ayudante: falló ({e}); no se aplicó nada."
                        if not usage["reported"] and (usage["in"] or usage["out"]):
                            usage["cost"] = costs.cost_of(cfg, _pid, _model, usage["in"], usage["out"]) or 0.0
                        emit_progress({"type": "member_usage", "name": label, "provider": _pid, "model": _model, "in": usage["in"], "out": usage["out"],
                                       "cost": round(usage["cost"] or 0.0, 6), "secs": round(time.time() - started, 1)})
                        report = text.strip()[-8000:] or "(el ayudante no devolvió nada)"
                        if not write:
                            progress("terminado", done=True, state="done")
                            return report
                        patch = await asyncio.to_thread(subagent.collect_patch, src, copy, manifest)
                        if not patch["changes"]:
                            progress("terminado sin cambios", done=True, state="done")
                            return f"El ayudante no cambió ningún archivo.\n\n{report}"
                        pid_ = subagent.new_patch_id()
                        patches = _tc.state.setdefault("patches", {})
                        patches[pid_] = {"root": str(src), "changes": patch["changes"], "diff": patch["diff"]}
                        dropped = ""
                        while len(patches) > team.MAX_PATCHES:   # las propuestas antiguas se descartan (no crecen sin límite)
                            patches.pop(next(iter(patches)), None)
                            dropped = f"\n(Se descartó la propuesta más antigua: sólo se guardan {team.MAX_PATCHES}.)"
                        extra = f"\n(No se compararon por no ser texto: {', '.join(patch['skipped'])})" if patch["skipped"] else ""
                        progress("propuesta lista", done=True, state="done")
                        return (f"Informe del ayudante:\n{report}\n\nPropuesta {pid_} — {len(patch['changes'])} archivo(s):\n"
                                f"{patch['diff'][:12000]}{extra}{dropped}\n\nPara aplicarla usa apply_patch con id=\"{pid_}\".")
                    except asyncio.CancelledError:
                        raise
                    except Exception as e:  # noqa: BLE001  (un ayudante caído se explica y el turno sigue)
                        progress("falló", done=True, state="failed")
                        return f"Error: el ayudante no pudo terminar: {str(e)[:300]}"
                    finally:
                        if copy is not None:
                            await asyncio.to_thread(shutil.rmtree, copy, True)
                tc.subagent = run_subagent
            tc.diagnostics = lambda _pid=chosen_pid: diagnostics(local_in_use=_pid == LOCAL_PROVIDER)
            tc.conv_stats = lambda: (db.get_conversation(cid) or {}).get("messages", [])   # cifras de lectura del turno
            team_cfg = team.for_project(cfg["team"], cfg["teams"], project)
            if pcfg.get("team"):
                saved = next((x for x in _saved_teams()
                              if x.get("id") == pcfg["team"] or str(x.get("name", "")).lower() == pcfg["team"].lower()), None)
                if saved and saved.get("members"):
                    team_cfg = {"enabled": True, "name": saved.get("name"), "members": saved["members"],
                                "show_claude": bool(saved.get("show_claude", True))}
            # Equipo elegido en esta conversación: manda sobre el del proyecto y el general.
            if (conv or {}).get("team_id"):
                tid_conv = conv["team_id"]
                if tid_conv == "none":
                    team_cfg = None
                else:
                    saved_conv = next((x for x in _saved_teams() if x.get("id") == tid_conv), None)
                    if saved_conv and saved_conv.get("members"):
                        team_cfg = {"enabled": True, "name": saved_conv.get("name"), "members": saved_conv["members"],
                                    "show_claude": bool(saved_conv.get("show_claude", True))}
            if team_cfg:
                tc.team = team_cfg

                async def run_member(m: dict, task: str, *, depth: int = 1, chain: tuple = ()) -> str:
                    name = m["name"]
                    mpid, mmodel = m["model"].split("::", 1)
                    minutes = int(m.get("timeout_min") or team.DEFAULT_TIMEOUT)
                    started = time.time()
                    seen_names = tuple(chain) + (name.lower(),)

                    def progress(text: str, **extra) -> None:
                        emit_progress({"type": "member_progress", "name": name, "text": text,
                                       "secs": round(time.time() - started, 1), **extra})

                    # Cadena de respaldo: el modelo del miembro y sus fallbacks; el del director sólo como
                    # último recurso y únicamente si el fallo fue «modelo inexistente» (nunca por cuota).
                    note = ""
                    raw_fb = m.get("fallback") or []
                    if isinstance(raw_fb, str):
                        raw_fb = [raw_fb]
                    fb = [tuple(x.split("::", 1)) for x in raw_fb if isinstance(x, str) and "::" in x]
                    chain = [(mpid, mmodel)] + fb
                    uniq = []
                    for cand in chain:
                        if cand not in uniq:
                            uniq.append(cand)
                    chain = uniq

                    def _dir_cand() -> tuple[str, str] | None:
                        dpid, dmodel = tc.chat_provider, tc.chat_model
                        if (dpid and dmodel and f"{dpid}::{dmodel}" != m["model"]
                                and not _member_model_problem(dpid, dmodel)):
                            return dpid, dmodel
                        return None

                    async def call(pid: str, model: str) -> tuple[str, dict]:
                        if m.get("write_mode") == "diff" and getattr(tc, "subagent", None):
                            # Obrero que escribe: copia aislada con SU modelo (run_subagent parametrizado por pid/modelo
                            # del miembro); el resultado es una propuesta de diff para el Director, nunca un cambio directo.
                            # Ojo: run_subagent no lanza por cuota (lo devuelve como texto), así que si este modelo se queda
                            # sin cuota, la cadena de respaldo no reintenta el trabajo de escritura (sí el de solo lectura).
                            report = await run_subagent(task, True, _pid=pid, _model=model, _tc=tc)
                            return report, {"in": 0, "out": 0, "cost": 0.0, "reported": True}
                        sub = None
                        if m["tools"] in ("read", "mail") or (m.get("can_delegate") and m.get("delegates")):
                            # Sólo lectura y con las mismas carpetas que el director ve en esta conversación.
                            sub = ToolContext(ReadOnlyFiles(cfg, [str(r) for r in tc.files.roots]), cfg, None, agent=True,
                                              memory=None, source=None, state={}, perm_mode="plan",
                                              workdir=conv.get("workdir") or None)
                            sub.mail = mail_index if cfg["mail_enabled"] else None
                            sub.mail_read_ok = m["tools"] == "mail"
                            sub.unattended = True
                            sub.profile = profile_for(pid, model, pid == LOCAL_PROVIDER, cfg["agent_profile"] or "auto")
                            sub.compact_specs = pid == LOCAL_PROVIDER
                            if m.get("can_delegate") and m.get("delegates") and depth < team.MAX_DEPTH:
                                # Subdirector: puede encargar trabajo a SUS subordinados, que usan SU propio modelo
                                # y SU propia cuota (nunca se factura al director). Sin escritura: sólo coordina.
                                mine = [x for x in team_cfg["members"]
                                        if str(x.get("name", "")).lower() in {d.lower() for d in m["delegates"]}]
                                sub.team = {"enabled": True, "name": team_cfg.get("name"), "members": mine,
                                            "show_claude": False}

                                async def sub_runner(sm: dict, stask: str) -> str:
                                    if str(sm.get("name", "")).lower() in seen_names:
                                        return f"Error: {sm.get('name')} ya está trabajando en esta misma cadena."
                                    return await run_member(sm, stask, depth=depth + 1, chain=seen_names)
                                sub.team_runner = sub_runner
                        system = team.member_prompt(m) + ("\n\n" + sub.system_hint() if sub else "")
                        mopts = dict(opts)
                        if pid == LOCAL_PROVIDER:
                            mopts.update({"n_ctx": int((llama.params or {}).get("ctx") or 8192),
                                          "thinking": bool(cfg["local_thinking"])})
                        text = ""
                        usage = {"in": 0, "out": 0, "cost": 0.0, "reported": False}
                        async for ev in chat_stream(provider_for(pid), model,
                                                    [{"role": "system", "content": system},
                                                     {"role": "user", "content": task}], mopts, sub):
                            if ev["type"] == "content":
                                text += ev["text"]
                            elif ev["type"] == "retract" and text.endswith(ev["text"]):
                                text = text[: len(text) - len(ev["text"])]
                            elif ev["type"] == "usage":
                                usage["in"] += ev.get("input") or 0
                                usage["out"] += ev.get("output") or 0
                                if ev.get("cost") is not None:
                                    usage["cost"] += ev["cost"]
                                    usage["reported"] = True
                            elif ev["type"] == "tool_call":
                                progress(team.tool_phrase(ev.get("name", ""), ev.get("args")), tool=ev.get("name"))
                            elif ev["type"] == "member_progress":
                                emit_progress(dict(ev))   # progreso de un subordinado (Subdirector delegando): se reenvía tal cual a la UI
                        return text, usage

                    async def once(pid: str, model: str) -> tuple[str, dict]:
                        progress("empezando")
                        return await asyncio.wait_for(call(pid, model), minutes * 60)

                    async def run_chain() -> tuple[str, dict]:
                        nonlocal note, mpid, mmodel
                        last_err = None
                        last_reason = None
                        n = len(chain)
                        for i, (pid, model) in enumerate(chain):
                            prob = _member_model_problem(pid, model)
                            if prob:
                                last_reason = f"{model}: {prob}"
                                continue
                            mpid, mmodel = pid, model   # el modelo que se usa de verdad (para el informe y el coste)
                            try:
                                return await once(pid, model)
                            except (ProviderError, httpx.HTTPError, RuntimeError) as e:
                                s = str(e)
                                if not (_looks_like_quota(s) or _looks_like_missing_model(s)):
                                    raise
                                last_err = e
                                last_reason = f"{model} falló: {s[:140]}"
                                if i + 1 < n:
                                    note += f"({name} usó otro modelo porque {last_reason}.)\n"
                        # Último recurso: el director, sólo si el motivo no fue cuota (modelo inexistente o no disponible).
                        if last_err is None or _looks_like_missing_model(str(last_err)):
                            dc = _dir_cand()
                            if dc:
                                note += f"({name} usó {dc[1]} porque {last_reason or 'su modelo no estaba disponible'}.)\n"
                                mpid, mmodel = dc
                                return await once(*dc)
                        if last_err:
                            raise last_err
                        raise ProviderError(f"ningún modelo disponible para {name}")

                    try:
                        text, usage = await run_chain()
                    except asyncio.TimeoutError:
                        progress(f"sin respuesta en {minutes} min", done=True, state="timeout")
                        return f"{name} sin respuesta en {minutes} min (se canceló; su modelo puede estar saturado)."
                    except asyncio.CancelledError:
                        raise
                    except Exception as e:  # noqa: BLE001  (cualquier fallo del proveedor se explica, no tumba el turno)
                        progress("falló", done=True, state="failed")
                        return f"{name} falló: {str(e)[:300]}"
                    if not usage["reported"] and (usage["in"] or usage["out"]):
                        usage["cost"] = costs.cost_of(cfg, mpid, mmodel, usage["in"], usage["out"]) or 0.0
                    emit_progress({"type": "member_usage", "name": name, "provider": mpid, "model": mmodel, "in": usage["in"], "out": usage["out"],
                                   "cost": round(usage["cost"] or 0.0, 6), "secs": round(time.time() - started, 1)})
                    progress("terminado", done=True, state="done")
                    return (note + f"Informe de {name} ({mmodel}):\n"
                            + (text.strip()[-10000:] or "(no devolvió nada)"))
                tc.team_runner = run_member
            if chosen_pid == LOCAL_PROVIDER:  # ~1/4 del contexto (en tokens ≈ 4 caracteres) como máximo por resultado
                n_ctx = int((llama.params or {}).get("ctx") or 8192)
                tc.result_limit = max(3000, n_ctx)
            # Conversación LOCAL: el juego de herramientas se fija al crear el contexto (ya completo, con
            # subagent/diagnostics/equipo asignados) y no crece después: una detección tardía —pc_apps en
            # segundo plano— rompía la caché de prefijo y obligaba a releer todo el historial (con el escaneo
            # calentado al arrancar, run_app ya nace en el primer turno). En la nube NO se congela: manda la
            # capacidad inmediata. Cambiar Agente/Web a mitad vuelve a fijar el juego (la releectura la paga
            # la acción del usuario, no un proceso en segundo plano).
            if cid and chosen_pid == LOCAL_PROVIDER and not prewarm:
                _flags = [bool(agent), bool(tc.web)]
                _snap = tc.state.get("frozen_tools")
                if not _snap or _snap.get("flags") != _flags:
                    _snap = {"names": list(tc.names()), "flags": _flags}
                    tc.state["frozen_tools"] = _snap
                tc.frozen_names = list(_snap["names"])
            return tc

        async def turn_system(cpid: str, cmodel: str, shown: str):
            """(ctx, prompt de sistema) de este turno. Lo usan el turno real y la pre-lectura de adjuntos: si el prompt
            y las herramientas no fueran idénticos en los dos, la caché de prefijo del modelo local no serviría."""
            ctx = make_ctx(cpid, cmodel)
            frozen_key = None
            if cpid == LOCAL_PROVIDER and cid:
                # Sistema estable por conversación (modelo local): se arma la primera vez y se reutiliza idéntico en los
                # turnos siguientes y en la pre-lectura mientras no cambie algo que lo altera de verdad. Una memoria
                # guardada a mitad de conversación, un archivo del proyecto editado, etc. se aplican en la siguiente.
                frozen_key = json.dumps(
                    [cpid, shown, ctx.profile if ctx else None, perm_mode, conv.get("workdir"), conv.get("system"),
                     pcfg.get("instructions") or "", conv.get("project_id"), memory_for(cpid),
                     list(ctx.names()) if ctx else [], bool(ctx and ctx.agent), bool(ctx and ctx.web),
                     bool(ctx and ctx.full_control), int((llama.params or {}).get("ctx") or cfg["llama_ctx"] or 0),
                     local_setting("system_prompt") or "", time.strftime("%Y-%m-%d")], ensure_ascii=False, default=str)
                fz = state_for(cid, conv).get("frozen_system")
                if fz and fz.get("key") == frozen_key:
                    return ctx, fz["text"]
            mem_text = memory.prompt() if memory_for(cpid) else ""
            proj_text = ""
            if project or conv.get("workdir"):
                # Presupuesto: ~30 % del contexto en los modelos locales; 80 000 caracteres en las APIs
                n_ctx = int((llama.params or {}).get("ctx") or 8192)
                budget = int(n_ctx * 0.3 * 3) if cpid == LOCAL_PROVIDER else 80_000
                if project:
                    proj_text = await asyncio.to_thread(projects.context, project, files, budget)
                # AGENTS.md / HANDOFF.md de la carpeta de trabajo: lo primero que hay que saber del proyecto
                notes = await asyncio.to_thread(projects.notes_text, conv.get("workdir"), files, budget)
                if notes:
                    proj_text = (proj_text + "\n" + notes) if proj_text else notes
            skills_text = ""
            if ctx and "skill" in ctx.names():
                sk = plugins.skills()
                skills_text = ("## Habilidades instaladas (plugins)\nCuando la tarea encaje con una de estas habilidades, "
                               "cárgala primero con la herramienta skill y sigue sus instrucciones:\n"
                               + "\n".join(f"- {s['name']}: {s['description']}" for s in sk[:60]))
            system = compose_system(conv, cpid, ctx, mem_text, proj_text, skills_text, model=shown,
                                    persona_text=pcfg.get("instructions") or "")
            if frozen_key is not None:
                state_for(cid, conv)["frozen_system"] = {"key": frozen_key, "text": system}
            return ctx, system

        def local_run_opts(ctx) -> dict:
            """Opciones de la petición al modelo local (las mismas en el turno real y en la pre-lectura)."""
            run_opts = {**opts, "n_ctx": int((llama.params or {}).get("ctx") or 8192),
                        "thinking": bool(cfg["local_thinking"]) if think_opt is None else think_opt}
            model_temp = local_setting("temperature") if "temperature" not in body else None
            if model_temp is not None:
                run_opts["temperature"] = float(model_temp)
            if ctx is not None and "temperature" not in body:
                base_temp = float(model_temp if model_temp is not None else (opts.get("temperature") or 0.7))
                if turn_profile is None:
                    base_temp = min(base_temp, float(cfg["agent_temperature"] or 0.3))
                run_opts["temperature"] = base_temp
            return run_opts

        if prewarm:
            entry = body.get("_prewarm_entry") or {}
            cpid, cmodel, _ = candidates[0]
            shown = llama.status()["model"] or "local"
            ctx, system = await turn_system(cpid, cmodel, shown)
            history = []
            async for ev in builder.build(conv, cpid, cmodel, system, opts["max_tokens"] or 2048,
                                          tools_tokens=builder.tools_tokens(cpid, ctx)):
                if ev["type"] == "_history":
                    history = ev["messages"]
            if not history or history[-1]["role"] != "user" or not isinstance(history[-1]["content"], str):
                return {"ok": True, "started": False, "reason": "el último mensaje no es sólo texto"}
            msgs = ([{"role": "system", "content": system}] if system else []) + history
            run_opts = local_run_opts(ctx)
            entry["phase"] = "sending"
            await prewarm_send(provider_for(cpid), cmodel, msgs, run_opts, ctx)
            return {"ok": True, "started": True}

        async def auto_title(answer: str, title_pid: str, title_model: str) -> None:
            """Título y etiquetas de la primera respuesta, sin bloquearla (pequeña espera antes de empezar)."""
            await asyncio.sleep(titling.DELAY)
            try:
                cur = db.get_conversation(cid)
                if not cur or not (cur.get("messages") or []):
                    return
                if str(cur.get("title") or "").startswith(("🕒", "Claude:")):
                    return
                first_user = next((m["content"] for m in cur["messages"] if m["role"] == "user"), "")
                existing = sorted({str(t) for c in db.list_conversations() for t in (c.get("tags") or []) if str(t).strip()})
                choice = titling.cheapest(cfg, llama, title_pid, title_model)
                if not choice:
                    return
                wpid, wmodel = choice

                async def call(prompt_text: str) -> str:
                    return await complete(provider_for(wpid), wmodel, prompt_text, max_tokens=160)

                res = await titling.generate(call, first_user, answer, existing)
                db.set_generated_title(cid, res.get("title"), res.get("tags"))
            except (ProviderError, httpx.HTTPError, RuntimeError) as e:
                log.info("No se pudo titular la conversación %s: %s", cid, str(e)[:200])
            except Exception:  # noqa: BLE001  (titular nunca debe romper nada)
                log.debug("Fallo al generar el título", exc_info=True)

        async def gen():
            content, reasoning, trace, stats, route = "", "", [], {}, None
            turn_ctx = None      # contexto de la última ruta: de ahí salen las fuentes citables
            t_start, gen_log = time.time(), []     # registro de la respuesta (botón «Detalles»): qué pasó y cuándo

            def log_note(text: str):
                if len(gen_log) < 200:
                    gen_log.append({"t": round(time.time() - t_start, 1), "text": str(text)[:300]})

            if attach_meta:
                log_note(f"Adjuntos leídos en {attach_secs:.1f} s: " + ", ".join(
                    a["name"] + (" (OCR)" if a.get("kind") == "document" and "OCR" in attach_text[:2000] else "") for a in attach_meta))
            made: list[str] = []
            out_files: list[str] = []
            team_props: list[dict] = []
            card_props: list[dict] = []   # tarjetas con botones (propose_options y manage_models)
            gallery_items: list[dict] = []   # fotos de show_images ([{title, url, source}])
            todos: list = []
            finish = None
            wire_msgs: list | None = None   # mensajes exactos que añadió el turno local (para reenviarlos idénticos después)
            thinking_used = False                  # si la respuesta final vino de un modelo local que «pensó»
            forced_stop = False
            used_in = used_out = 0
            members_in = members_out = 0            # tokens de miembros y ayudantes (se suman al final)
            members_cost = None                     # su coste, ya estimado con el precio de su propio modelo
            cost_reported = False
            billed: dict = {}
            # Guardado incremental: el texto parcial se guarda en la conversación cada ~3 s para que, si el móvil
            # se queda sin red, al recargar no aparezca una respuesta vacía. Al terminar se limpia la marca.
            mid_partial = turn_mid or last_user_id
            last_save = time.time()

            def partial_meta() -> dict:
                # Se relee la meta actual: el constructor del historial puede añadir descripciones de imágenes.
                c = db.get_conversation(cid) or {}
                return dict(next((m.get("meta") or {} for m in (c.get("messages") or [])
                                  if m["id"] == mid_partial), {}))

            def mark_partial(text: str | None) -> None:
                if mid_partial is None:
                    return
                meta = partial_meta()
                if text is None:
                    meta.pop("streaming", None)
                else:
                    meta["streaming"] = {"text": text[:20000], "ts": time.time()}
                try:
                    db.update_message_meta(mid_partial, meta)
                except Exception:  # noqa: BLE001  (el guardado parcial nunca debe tumbar la respuesta)
                    log.debug("No se pudo actualizar el texto parcial", exc_info=True)

            def save_partial() -> None:
                nonlocal last_save
                now = time.time()
                if not content or now - last_save < 3:
                    return
                last_save = now
                mark_partial(content)

            providers_mod.SESSION.set(cid)      # cabecera de sesión de OpenCode Go (también en títulos y resúmenes)
            yield sse({"type": "start", "conversation_id": cid})
            if pid == LOCAL_PROVIDER and (autoload or not llama.ready):   # se escribió sin modelo cargado: se carga solo
                failed = False
                async for ev in ensure_local_loaded(autoload):
                    failed = failed or ev["type"] == "error"
                    yield sse(ev)
                if failed:
                    yield sse({"type": "done"})
                    return
            if direct_image is not None:  # «/imagen …»: sin pasar por el modelo de texto
                bs = costs.budget_block(cfg, db, "imagen", cfg["image_model"] or cfg["image_provider"])
                if bs["blocked"]:
                    yield sse({"type": "budget_stop", "message": bs["message"], "spent": round(bs["spent"], 2),
                               "limit": bs["limit"]})
                    yield sse({"type": "done", "budget_stopped": True})
                    return
                yield sse({"type": "status", "text": "🎨 Generando imagen…"})
                try:
                    path = await image_gen(direct_image)
                    made.append(str(path))
                    yield sse({"type": "image", "path": str(path)})
                    content = "Imagen generada."
                except images.ImageError as e:
                    content = f"No se pudo generar la imagen: {e}"
                yield sse({"type": "content", "text": content})
                meta = {"provider": "imagen", "model": cfg["image_model"] or cfg["image_provider"], "images": made}
                stats["message_id"] = db.add_message(cid, "assistant", content, None, meta)
                yield sse({"type": "done", **stats})
                return
            if agent and cfg["mcp_servers"]:
                try:
                    await asyncio.wait_for(mcp_mgr.refresh(), 45)
                except asyncio.TimeoutError:
                    pass
            try:
                for i, (cpid, cmodel, why) in enumerate(candidates):
                    bs = costs.budget_block(cfg, db, cpid, cmodel)
                    if bs["blocked"]:
                        yield sse({"type": "budget_stop", "message": bs["message"], "spent": round(bs["spent"], 2),
                                   "limit": bs["limit"]})
                        if i == len(candidates) - 1:
                            stats["budget_stopped"] = True
                            yield sse({"type": "done", **stats})
                            return
                        yield sse({"type": "route_fallback", "message": bs["message"]})
                        continue
                    p = provider_for(cpid)
                    shown = (llama.status()["model"] or "local") if cpid == LOCAL_PROVIDER else cmodel
                    route = {"provider": cpid, "model": shown, "reason": why}
                    log_note(f"Modelo: {shown} ({'local' if cpid == LOCAL_PROVIDER else cpid})" + (f" — {why}" if why else ""))
                    if why:
                        yield sse({"type": "route", **route})
                    ctx, system = await turn_system(cpid, cmodel, shown)
                    turn_ctx = ctx
                    try:
                        wire_msgs = None
                        if cpid == LOCAL_PROVIDER and turn_mid is not None:
                            # Una búsqueda previa guardada en este mismo mensaje (reintento o ruta alternativa) se rehace:
                            # si no, build() la incluiría y se añadiría una segunda.
                            pm = partial_meta()
                            if pm.pop("presearch_note", None) is not None:
                                db.update_message_meta(turn_mid, pm)
                        history = []
                        async for ev in builder.build(conv, cpid, cmodel, system, opts["max_tokens"] or 2048,
                                          tools_tokens=builder.tools_tokens(cpid, ctx)):
                            if ev["type"] == "_history":
                                history = ev["messages"]
                            else:
                                yield sse(ev)
                        prev_users, prev_was_web = [], False
                        if cpid == LOCAL_PROVIDER and web_on and text:
                            # Mensajes anteriores del usuario (sin el actual) para armar la consulta de la búsqueda previa
                            prev = [m for m in (conv.get("messages") or []) if m.get("role") in ("user", "assistant")]
                            if prev and prev[-1].get("role") == "user" and str(prev[-1].get("content")).strip() == text.strip():
                                prev = prev[:-1]
                            prev_users = [m["content"] if isinstance(m.get("content"), str) else
                                          " ".join(b.get("text", "") for b in m.get("content") or [] if isinstance(b, dict))
                                          for m in prev if m["role"] == "user"]
                            last_a = next((m for m in reversed(prev) if m["role"] == "assistant"), None)
                            prev_was_web = bool(last_a and any((t or {}).get("name") in ("web_search", "fetch_url")
                                                               for t in ((last_a.get("meta") or {}).get("tools") or []))
                                                ) or bool(prev_users and web.wants_search(prev_users[-1]))
                        if (cpid == LOCAL_PROVIDER and web_on and ctx and "web_search" in ctx.names() and text
                                and not body.get("continue") and history and history[-1]["role"] == "user"
                                and (web.wants_presearch(text) or web.is_doubt(text) and prev_was_web)):
                            # Los modelos locales pequeños a menudo no buscan aunque hagan falta datos actuales (o piden
                            # al usuario qué buscar): se busca ya con la pregunta y se les dan los resultados. Sólo
                            # cuando el mensaje lo pide o depende de información actual (heurística probada en web.py).
                            target = web.first_url(text)
                            sink: list[str] = []
                            if target:
                                async for ev in tool_events(ctx, "fetch_url", {"url": target}, sink):
                                    if ev["type"] in ("tool_call", "tool_result"):
                                        trace.append(ev)
                                    yield sse(ev)
                                heading = "Página abierta automáticamente con esta pregunta."
                            else:
                                squery = web.presearch_query(text, prev_users)
                                async for ev in tool_events(ctx, "web_search", {"query": squery}, sink):
                                    if ev["type"] in ("tool_call", "tool_result"):
                                        trace.append(ev)
                                    yield sse(ev)
                                heading = "Búsqueda web hecha automáticamente con esta pregunta."
                            if sink and sink[0].strip():
                                latest = ""
                                if not target and web.wants_latest(squery):
                                    latest = (" Prioriza las fuentes oficiales y las fechas más recientes; si las fuentes se "
                                              "contradicen, dilo; si los fragmentos no bastan, abre la fuente oficial con fetch_url.")
                                note = ("\n\n[" + heading + " Respóndela con estos "
                                        "resultados y cita las fuentes; si no bastan, busca otra cosa o abre una página con "
                                        "fetch_url." + latest + "\n" + sink[0][:6000] + "]")
                                last = history[-1]
                                if isinstance(last["content"], str):
                                    last["content"] += note
                                else:
                                    last["content"] = list(last["content"]) + [{"type": "text", "text": note}]
                                if turn_mid is not None:
                                    # Se guarda con el mensaje: en los turnos siguientes se reenvía idéntica (si no, ese
                                    # mensaje cambiaría y el servidor local releería todo desde ahí).
                                    pm = partial_meta()
                                    pm["presearch_note"] = note
                                    try:
                                        db.update_message_meta(turn_mid, pm)
                                    except Exception:  # noqa: BLE001
                                        log.debug("No se pudo guardar la búsqueda previa", exc_info=True)
                        msgs = ([{"role": "system", "content": system}] if system else []) + history
                        run_opts = opts
                        if cpid == LOCAL_PROVIDER:  # ajustes propios de los modelos locales
                            run_opts = local_run_opts(ctx)
                        thinking_used = bool(run_opts.get("thinking")) if cpid == LOCAL_PROVIDER else False
                        async for ev in with_keepalive(chat_stream(p, cmodel, msgs, run_opts, ctx)):
                            if ev is None:  # latido: evita que proxies/túneles cierren una conexión en silencio
                                yield ": ping\n\n"
                                continue
                            if ev["type"] == "usage":
                                used_in += ev["input"] or 0
                                used_out += ev["output"] or 0
                                for k in ("cost", "allowance", "list_cost"):
                                    if ev.get(k) is not None:
                                        billed[k] = billed.get(k, 0.0) + ev[k]
                                if ev.get("cost") is not None:
                                    cost_reported = True
                                if ev.get("billing"):
                                    billed["billing"] = ev["billing"]
                                continue
                            if ev["type"] == "wire":   # no es para la interfaz: se guarda con el mensaje
                                wire_msgs = ev.get("messages")
                                continue
                            if ev["type"] == "member_usage":
                                # Lo que gastan los miembros y ayudantes también cuenta en el turno (y se ve en su tarjeta)
                                members_in += ev.get("in") or 0
                                members_out += ev.get("out") or 0
                                if ev.get("cost"):
                                    members_cost = (members_cost or 0.0) + ev["cost"]
                                trace.append(ev)
                                yield sse(ev)
                                continue
                            if ev["type"] == "finish":
                                finish = ev["reason"]
                            elif ev["type"] == "retract":  # el modelo había escrito una llamada como texto
                                if content.endswith(ev["text"]):
                                    content = content[: len(content) - len(ev["text"])]
                            elif ev["type"] == "todos":
                                todos = ev["items"]
                            elif ev["type"] == "content":
                                content += ev["text"]
                                save_partial()
                            elif ev["type"] == "reasoning":
                                reasoning += ev["text"]
                            elif ev["type"] == "retract_reasoning":
                                reasoning = ""
                            elif ev["type"] in ("tool_call", "tool_result", "approval"):
                                if ev["type"] == "tool_call":
                                    ev["at"] = len(content)   # dónde iba el texto: el chat ordena texto y tarjetas
                                trace.append(ev)
                            elif ev["type"] == "approval_result":
                                # Las aprobaciones quedan en el historial (meta.tools) con su resultado final
                                for t in trace:
                                    if t.get("type") == "approval" and t.get("id") == ev.get("id"):
                                        t["state"] = ("approved" if ev.get("approved")
                                                      else "expired" if ev.get("timed_out") else "denied")
                                        break
                            elif ev["type"] == "member_progress":
                                trace.append(ev)             # se guarda para que la tarjeta conserve su estado al recargar
                            elif ev["type"] == "image":
                                made.append(ev["path"])
                            elif ev["type"] == "file":
                                out_files.append(ev["path"])
                            elif ev["type"] == "team_proposal":
                                team_props.append(ev["team"])
                            elif ev["type"] == "option_cards":
                                card_props.extend(ev["cards"])
                            elif ev["type"] == "images":
                                gallery_items.extend(ev.get("items") or [])
                            elif ev["type"] == "stats":
                                stats.update({k: v for k, v in ev.items() if v is not None and k != "type"})
                                if pid == LOCAL_PROVIDER:
                                    last_local_stats.update({k: v for k, v in ev.items()
                                                             if v is not None and k != "type"})
                                    llama.last_stats = dict(last_local_stats)
                            if ev["type"] == "status":
                                log_note(ev["text"])
                            elif ev["type"] == "tool_call":
                                log_note("Herramienta: " + str(ev.get("name")))
                            elif ev["type"] == "tool_result" and str(ev.get("result", "")).startswith(("Error", "Denegado", "El usuario")):
                                log_note(f"{ev.get('name')} → {str(ev.get('result'))[:160]}")
                            elif ev["type"] == "retract":
                                log_note("Se retiró texto del modelo (llamada escrita como texto o respuesta descontrolada)")
                            elif ev["type"] == "approval":
                                log_note("Pide permiso: " + str(ev.get("name")))
                            yield sse(ev)
                        log_note("Respuesta terminada" + (f" ({finish})" if finish and finish != "stop" else ""))
                        break
                    except (ProviderError, httpx.HTTPError, RuntimeError) as e:
                        msg = str(e) or type(e).__name__
                        if "asynchronous generator" in msg:   # cierre del generador al cancelar: no es un fallo del proveedor
                            log.debug("Chat: generador cerrado durante la cancelación (%s)", cid)
                            forced_stop = True
                            break
                        log.warning("Chat: fallo del proveedor %s::%s: %s", pid, model, msg[:300])
                        log_note("Error: " + msg)
                        offline_ev = None
                        if cpid != LOCAL_PROVIDER and isinstance(e, (httpx.ConnectError, httpx.ConnectTimeout)):
                            # Sin conexión con la nube: si hay un modelo local, la interfaz ofrece responder con él
                            # (no se cambia solo).
                            fb = offline_fallback_model()
                            if fb:
                                offline_ev = {"model": fb}
                            msg = "No hay conexión con el proveedor" + (f" ({msg})" if msg != type(e).__name__ else "") + "."
                        if content or trace or i == len(candidates) - 1:
                            ev_err = {"type": "error", "message": msg}
                            if offline_ev:
                                ev_err["offline_fallback"] = offline_ev
                            yield sse(ev_err)
                            break
                        yield sse({"type": "route_fallback", "message": f"{shown}: {msg}"})
            finally:
                mark_partial(None)                     # ya está el mensaje definitivo: no dejar el parcial
                try:   # al parar el turno, la respuesta queda marcada como incompleta («Continuar» en el chat)
                    if not finish and getattr(asyncio.current_task(), "cancelling", lambda: 0)():
                        finish = "stopped"
                except RuntimeError:
                    pass
                if denied_log:                         # acciones denegadas al trabajar sin supervisión (para task_runs)
                    stats["denied"] = [{"tool": d["tool"], "summary": d["summary"]} for d in denied_log]
                for ev in trace:                       # una aprobación sin respuesta no se queda «pendiente»
                    if ev.get("type") == "approval" and not ev.get("state"):
                        ev["state"] = "denied"         # (turno cancelado o caducado sin llegar approval_result)
                stats["tools_ok"] = sum(1 for ev in trace if ev["type"] == "tool_result"
                                        and not str(ev.get("result", "")).startswith(("Error", "Denegado", "El usuario",
                                                                                      "Bloqueado")))
                efectivas = WRITE_TOOLS | COMMAND_TOOLS   # herramientas con efectos (escritura, comandos…)
                stats["effect_ok"] = sum(1 for ev in trace if ev["type"] == "tool_result" and ev.get("name") in efectivas
                                         and not str(ev.get("result", "")).startswith(("Denegado", "Bloqueado")))
                stats["effect_total"] = sum(1 for ev in trace if ev["type"] == "tool_call"
                                            and ev.get("name") in efectivas)
                stats["effect_denied"] = sum(1 for d in denied_log if d.get("tool") in efectivas)
                if not run.get("deleted") and (content or reasoning or trace or made or team_props):
                    srcs = citations.shown(content, turn_ctx.sources) if turn_ctx is not None else []
                    # Coste del turno: lo que cobró (o estimó) el modelo del chat + lo de miembros y ayudantes,
                    # que ya viene calculado con el precio de su propio modelo.
                    dir_cost = billed["cost"] if "cost" in billed else costs.cost_of(
                        cfg, route["provider"] if route else pid, route["model"] if route else model, used_in, used_out)
                    turn_cost = (None if dir_cost is None and members_cost is None
                                 else (dir_cost or 0.0) + (members_cost or 0.0))
                    meta = {"provider": route["provider"] if route else pid,
                            "model": route["model"] if route else model,
                            "route": route.get("reason") if route else None,
                            "thinking": True if thinking_used else None,
                            "stats": stats, "tools": trace or None, "images": made or None,
                            "sources": srcs or None,
                            "files": [f for f in dict.fromkeys(out_files) if Path(f).is_file()] or None,
                            "team_proposals": team_props or None, "option_cards": card_props or None,
                            "gallery": gallery_items or None,
                            "todos": todos or None, "mode": perm_mode,
                            "finish": finish, "log": gen_log or None, "elapsed": round(time.time() - t_start, 1),
                            "usage": ({"in": used_in + members_in, "out": used_out + members_out,
                                       "cost": turn_cost,
                                       **({"reported": True} if cost_reported else {}),
                                       **{k: round(v, 6) if isinstance(v, float) else v for k, v in billed.items() if k != "cost"}}
                                      if (used_in or used_out or members_in or members_out) else None)}
                    # el modelo a veces imita el registro automático del historial: no se guarda como texto suyo
                    content = re.sub(r"\s*<registro_de_herramientas>.*?(?:</registro_de_herramientas>|$)", "", content, flags=re.S).rstrip()
                    if wire_msgs and (route or {}).get("provider", pid) == LOCAL_PROVIDER and finish in (None, "stop"):
                        meta["wire"] = wire_msgs
                        meta["wire_hash"] = wire_hash(content)
                    stats["message_id"] = db.add_message(cid, "assistant", content, reasoning or None, meta)
                    first_answer = not any(m["role"] == "assistant" for m in (conv.get("messages") or []))
                    if first_answer and content.strip():
                        # Título y etiquetas con el modelo más barato, después de responder (no bloquea).
                        asyncio.create_task(auto_title(content, route["provider"] if route else pid,
                                                       route["model"] if route else model))
            if forced_stop:
                yield sse({"type": "done", "stopped": True})
                return
            if costs.budget_limit(cfg):
                s = await asyncio.to_thread(costs.summary, db, cfg)
                for th in costs.check_thresholds(cfg, db):
                    yield sse({"type": "budget", "pct": s["budget_pct"], "threshold": th,
                               "cost": round(s["total"]["cost"], 2), "limit": s["budget"]})
                    app_notify(f"Gasto del mes al {th} %",
                               f"Llevas {s['total']['cost']:.2f} de {s['budget']:.2f}. Puedes cambiarlo en Ajustes → Gasto.",
                               cid)
            yield sse({"type": "done", **stats})

        # Tope de chats simultáneos (1 local + 3 nube): cada conversación tiene su propio run, así que
        block = concurrency_block(RUNS, pid, cid)
        if block:
            raise HTTPException(429, block)

        # La generación vive en su propia tarea: si el navegador se desconecta, sigue hasta el final y se guarda.
        prune_runs()
        previous = RUNS.get(cid)
        if previous and previous["task"] and not previous["task"].done():
            previous["task"].cancel()
        run = {"seq": 0, "events": deque(maxlen=5000), "done": False, "task": None,
               "started": time.time(), "finished": 0.0, "changed": asyncio.Event(),
               "title": conv["title"], "text": "", "text_seq": 0, "temp": conv.get("kind") == "temp",
               "viewers": 0, "deleted": False, "cid": cid, "provider": pid}
        RUNS[cid] = run

        def signal() -> None:
            run["changed"].set()
            run["changed"] = asyncio.Event()     # nueva señal: quien ya esperaba no se queda sin despertar

        def emit(ev: dict) -> None:
            run["seq"] += 1
            run["events"].append((run["seq"], ev))
            kind = ev.get("type")
            if kind == "content":
                run["text"] += ev.get("text") or ""
                run["text_seq"] = run["seq"]
            elif kind in ("done", "error"):
                if not run.get("deleted"):     # una conversación borrada no debe avisar al móvil
                    activity_add(kind, cid, run["title"], run["text"] if kind == "done" else (ev.get("message") or ""))
            signal()

        def emit_raw(chunk: str) -> None:
            run["events"].append((0, chunk))     # latidos: no tienen seq, no se reenvían al enganchar
            signal()

        async def produce() -> None:
            try:
                async for chunk in gen():
                    if chunk.startswith(": ping"):
                        continue                    # run_stream manda sus propios latidos: no llenar el registro
                    if chunk.startswith("data: "):
                        emit(json.loads(chunk[5:]))
                    else:
                        emit_raw(chunk)
            except asyncio.CancelledError:
                emit({"type": "done", "stopped": True})    # parar es una acción explícita, no una desconexión
            except Exception as e:  # noqa: BLE001
                log.exception("Fallo inesperado generando la respuesta de %s", cid)
                emit({"type": "error", "message": str(e)[:300]})
                emit({"type": "done"})
            finally:
                run["done"] = True
                run["finished"] = time.time()
                # Chat temporal abandonado (la pestaña se cerró a mitad): se borra al terminar el turno.
                if run.get("temp") and not run.get("deleted") and not run.get("viewers"):
                    try:
                        db.delete_conversation(cid)
                        run["deleted"] = True
                        RUNS.pop(cid, None)
                    except Exception:  # noqa: BLE001  (la limpieza no debe tumbar el turno)
                        log.debug("No se pudo borrar el chat temporal abandonado", exc_info=True)
                signal()

        run["task"] = asyncio.create_task(produce())
        return StreamingResponse(run_stream(cid, -1), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no",
                                          "X-Conversation-Id": cid})

    @app.post("/api/chat/compare")
    async def chat_compare(body: dict):
        """Genera la respuesta del último mensaje con dos modelos, en paralelo, para compararlas."""
        cid = str(body.get("conversation_id") or "")
        conv = db.get_conversation(cid) if cid else None
        if not conv:
            raise HTTPException(404, "No existe la conversación")
        if not any(m["role"] == "user" for m in conv.get("messages") or []):
            raise HTTPException(400, "Escribe primero un mensaje para poder comparar")
        wanted = body.get("models") or []
        if isinstance(wanted, str):
            wanted = [wanted]
        pairs: list[tuple[str, str]] = []
        for raw in list(wanted)[:2]:
            raw = str(raw or "")
            pid, sep, model = raw.partition("::")
            if not sep:
                pid, model = LOCAL_PROVIDER, raw
            if not pid or not model:
                continue
            provider_for(pid)
            pairs.append((pid, model))
        if len(pairs) < 2:
            raise HTTPException(400, "Elige dos modelos para comparar")
        project = db.get_project(conv["project_id"]) if conv.get("project_id") else None
        msgs_all = conv.get("messages") or []
        last_user = max((i for i, m in enumerate(msgs_all) if m["role"] == "user"), default=-1)
        base = {**conv, "messages": msgs_all[:last_user + 1]}   # la última pregunta, sin la respuesta que ya hubiera
        opts = {"temperature": body.get("temperature", cfg["temperature"]),
                "max_tokens": body.get("max_tokens", cfg["max_tokens"]),
                "reasoning_effort": cfg.get("reasoning_effort", "low")}

        async def prepare(pid: str, model: str) -> tuple[list, dict]:
            """Mensajes y opciones del proveedor para comparar (mismo historial en los dos paneles)."""
            mem_text = (memory.prompt()
                        if cfg["memory_enabled"] and conv.get("kind") != "temp"
                        and (pid == LOCAL_PROVIDER or cfg["memory_api"]) else "")
            proj_text = ""
            if project:
                n_ctx = int((llama.params or {}).get("ctx") or 8192)
                budget = int(n_ctx * 0.3 * 3) if pid == LOCAL_PROVIDER else 80_000
                proj_text = await asyncio.to_thread(projects.context, project, files, budget)
            shown = (llama.status()["model"] or "local") if pid == LOCAL_PROVIDER else model
            system = compose_system(conv, pid, None, mem_text, proj_text, model=shown)
            history: list = []
            async for ev in builder.build(base, pid, model, system, opts["max_tokens"] or 2048):
                if ev["type"] == "_history":
                    history = ev["messages"]
            msgs = ([{"role": "system", "content": system}] if system else []) + history
            run_opts = opts
            if pid == LOCAL_PROVIDER:
                run_opts = {**opts, "n_ctx": int((llama.params or {}).get("ctx") or 8192),
                            "thinking": bool(cfg["local_thinking"])}
            return msgs, run_opts

        async def one(pid: str, model: str) -> dict:
            t0 = time.time()
            result = {"provider": pid, "model": model, "text": "", "error": None,
                      "usage": {"in": 0, "out": 0, "cost": None}, "elapsed": 0.0}
            try:
                msgs, run_opts = await prepare(pid, model)
                text, used_in, used_out, cost = "", 0, 0, None
                async for ev in chat_stream(provider_for(pid), model, msgs, run_opts, None):
                    if ev["type"] == "content":
                        text += ev["text"]
                    elif ev["type"] == "usage":
                        used_in += ev.get("input") or 0
                        used_out += ev.get("output") or 0
                        if ev.get("cost") is not None:
                            cost = (cost or 0.0) + ev["cost"]
                if cost is None and (used_in or used_out):
                    cost = costs.cost_of(cfg, pid, model, used_in, used_out)
                result.update({"text": text, "usage": {"in": used_in, "out": used_out, "cost": cost}})
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001  (un modelo que falla no cancela el otro)
                result["error"] = str(e)[:400]
            result["elapsed"] = round(time.time() - t0, 1)
            return result

        results = await asyncio.gather(*(one(pid, model) for pid, model in pairs))
        return {"conversation_id": cid, "results": results}

    @app.post("/api/chat/compare/one")
    async def chat_compare_one(request: Request, body: dict):
        """Una respuesta de «Comparar» por SSE: cada panel se pinta al momento y se puede cancelar (cerrar la conexión)."""
        cid = str(body.get("conversation_id") or "")
        conv = db.get_conversation(cid) if cid else None
        if not conv:
            raise HTTPException(404, "No existe la conversación")
        if not any(m["role"] == "user" for m in conv.get("messages") or []):
            raise HTTPException(400, "Escribe primero un mensaje para poder comparar")
        raw = str(body.get("model") or "")
        pid, sep, model = raw.partition("::")
        if not sep:
            pid, model = LOCAL_PROVIDER, raw
        if not pid or not model:
            raise HTTPException(400, "Elige un modelo para comparar")
        provider_for(pid)
        project = db.get_project(conv["project_id"]) if conv.get("project_id") else None
        msgs_all = conv.get("messages") or []
        last_user = max((i for i, m in enumerate(msgs_all) if m["role"] == "user"), default=-1)
        base = {**conv, "messages": msgs_all[:last_user + 1]}
        opts = {"temperature": body.get("temperature", cfg["temperature"]),
                "max_tokens": body.get("max_tokens", cfg["max_tokens"]),
                "reasoning_effort": cfg.get("reasoning_effort", "low")}

        async def gen():
            t0, text, used_in, used_out, cost = time.time(), "", 0, 0, None
            try:
                mem_text = (memory.prompt()
                            if cfg["memory_enabled"] and conv.get("kind") != "temp"
                            and (pid == LOCAL_PROVIDER or cfg["memory_api"]) else "")
                proj_text = ""
                if project:
                    n_ctx = int((llama.params or {}).get("ctx") or 8192)
                    budget = int(n_ctx * 0.3 * 3) if pid == LOCAL_PROVIDER else 80_000
                    proj_text = await asyncio.to_thread(projects.context, project, files, budget)
                shown = (llama.status()["model"] or "local") if pid == LOCAL_PROVIDER else model
                system = compose_system(conv, pid, None, mem_text, proj_text, model=shown)
                history: list = []
                async for ev in builder.build(base, pid, model, system, opts["max_tokens"] or 2048):
                    if ev["type"] == "_history":
                        history = ev["messages"]
                msgs = ([{"role": "system", "content": system}] if system else []) + history
                run_opts = opts
                if pid == LOCAL_PROVIDER:
                    run_opts = {**opts, "n_ctx": int((llama.params or {}).get("ctx") or 8192),
                                "thinking": bool(cfg["local_thinking"])}
                async for ev in chat_stream(provider_for(pid), model, msgs, run_opts, None):
                    if await request.is_disconnected():
                        return                       # el panel se canceló: no se sigue gastando
                    if ev["type"] == "content":
                        text += ev["text"]
                        yield sse({"type": "delta", "text": ev["text"]})
                    elif ev["type"] == "usage":
                        used_in += ev.get("input") or 0
                        used_out += ev.get("output") or 0
                        if ev.get("cost") is not None:
                            cost = (cost or 0.0) + ev["cost"]
                if cost is None and (used_in or used_out):
                    cost = costs.cost_of(cfg, pid, model, used_in, used_out)
                yield sse({"type": "done", "result": {"provider": pid, "model": model, "text": text, "error": None,
                                                      "usage": {"in": used_in, "out": used_out, "cost": cost},
                                                      "elapsed": round(time.time() - t0, 1)}})
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001  (el panel muestra el error sin tumbar el otro)
                yield sse({"type": "error", "message": str(e)[:400]})

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.post("/api/conversations/{cid}/use-answer")
    async def use_compared_answer(cid: str, body: dict):
        """Deja como respuesta de la conversación la elegida al comparar (la otra queda como versión)."""
        conv = db.get_conversation(cid)
        if not conv:
            raise HTTPException(404, "No existe la conversación")
        content = str(body.get("content") or "").strip()
        if not content:
            raise HTTPException(400, "La respuesta elegida está vacía")
        last = conv["messages"][-1] if conv.get("messages") else None
        if last and last["role"] == "assistant":
            db.archive_from(cid, last["id"])       # la respuesta actual se conserva como rama
        usage = body.get("usage") if isinstance(body.get("usage"), dict) else None
        meta = {"provider": body.get("provider"), "model": body.get("model"),
                "usage": usage, "elapsed": body.get("elapsed"), "compared": True,
                "finish": None, "tools": None}
        db.add_message(cid, "assistant", content, body.get("reasoning") or None,
                       {k: v for k, v in meta.items() if v is not None})
        return db.get_conversation(cid)

    @app.get("/api/chat/{cid}/stream")
    async def chat_resume(cid: str, after: int = 0):
        """Engancharse a una respuesta en curso (o terminada hace menos de 10 minutos)."""
        prune_runs()
        if cid not in RUNS:
            return Response(status_code=204)
        return StreamingResponse(run_stream(cid, max(-1, after)), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.post("/api/chat/{cid}/stop")
    async def chat_stop(cid: str):
        """Parar la generación: sólo por una acción del usuario, nunca por desconectar el stream."""
        run = RUNS.get(cid)
        if not run or run["done"]:
            return {"ok": False}
        if run["task"] and not run["task"].done():
            run["task"].cancel()
        return {"ok": True}

    # --- Tarjetas con botones (propose_options / manage_models) -------------------------------------
    CARD_BUSY: set = set()   # tarjetas con una acción en curso (evita ejecutarla dos veces)

    @app.post("/api/chat/card-action")
    async def chat_card_action(body: dict):
        """El usuario pulsó un botón de una tarjeta del chat. Se ejecuta EXACTAMENTE la acción guardada en el
        mensaje (identificada por id de tarjeta + id de botón): lo que llegue aquí del cliente sólo son esos ids.
        Pulsar el botón ES la confirmación de esa acción, salvo «Borrar» fuera de Control total, que pide
        una confirmación aparte (esta misma llamada con confirm=true tras ver «confirm_required»)."""
        try:
            mid = int(body.get("message_id"))
        except (TypeError, ValueError):
            raise HTTPException(400, "Falta el identificador del mensaje.")
        data = await asyncio.to_thread(db.message_with_meta, mid)
        if not data:
            raise HTTPException(404, "Ese mensaje ya no existe.")
        cards = (data.get("meta") or {}).get("option_cards") or []
        card = next((c for c in cards if c.get("id") == str(body.get("card_id") or "")), None)
        if card is None:
            raise HTTPException(404, "Esa tarjeta ya no existe (¿se retiró con el mensaje?).")
        btn = next((b for b in card.get("buttons") or [] if b.get("id") == str(body.get("button_id") or "")), None)
        if btn is None:
            raise HTTPException(404, "Ese botón no existe en la tarjeta.")
        if card.get("chosen"):
            raise HTTPException(409, "Ya elegiste una opción en esta tarjeta: " + str(card["chosen"].get("label") or ""))

        def card_ctx() -> ToolContext:
            """Contexto mínimo para ejecutar la acción guardada, con los mismos datos que el chat."""
            tc = ToolContext(files, cfg, None, agent=True, source=data["conv_id"] or None)
            tc.models_hub = hub
            tc.models_llama = llama
            tc.hw_probe = hw_probe
            tc.conversation_update = conv_model_update
            return tc

        if btn.get("reply") and not btn.get("tool"):
            if not await asyncio.to_thread(db.mark_card_choice, mid, card["id"], btn["id"], btn["label"]):
                raise HTTPException(409, "Ya elegiste una opción en esta tarjeta.")
            return {"ok": True, "reply": btn["reply"], "label": btn["label"]}

        tool = str(btn.get("tool") or "")
        args = btn.get("args")
        if tool not in ("manage_models", "app_settings") or not isinstance(args, dict):
            raise HTTPException(400, "Ese botón no tiene una acción válida.")
        tc = card_ctx()
        if tool == "manage_models" and str(args.get("action")) == "delete" and not tc.full_control \
                and not body.get("confirm"):
            _what, _size = tc._model_action_info(args)
            return {"ok": False, "confirm_required": True, "what": _what or "borra el modelo",
                    "label": btn["label"]}
        try:
            err, strong, soft = await asyncio.to_thread(tc.precheck, tool, args)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, str(e)[:300]) from e
        if err:
            raise HTTPException(400, err)
        # El tamaño de una descarga se comprueba aquí (servidor, no cliente) para que el aviso del disco sea real.
        if tool == "manage_models" and str(args.get("action")) == "download":
            repo = str(args.get("repo") or "")
            fl = [str(f) for f in (args.get("files") or ([args.get("file")] if args.get("file") else [])) if f]
            if repo and fl and not tc._size_cache.get(repo):
                try:
                    size = await tc._download_size(repo, fl)
                    if size:
                        tc._remember_size(repo, size)
                except Exception:  # noqa: BLE001
                    pass
            err, strong, soft = await asyncio.to_thread(tc.precheck, tool, args)
            if err:
                raise HTTPException(400, err)
        # Los avisos fuertes (disco con menos de 5 GB, ajustes de seguridad…) piden confirmación aparte
        # aunque se haya pulsado el botón, igual que «Borrar».
        if strong and not body.get("confirm"):
            return {"ok": False, "confirm_required": True, "what": "; ".join(strong), "label": btn["label"]}
        # Dos pulsaciones seguidas no lanzan la acción dos veces; si la acción falla, la tarjeta NO queda
        # elegida (el usuario puede probar otra opción, p. ej. descargar antes de usar).
        busy_key = (mid, card["id"])
        if busy_key in CARD_BUSY:
            raise HTTPException(409, "Esa tarjeta ya está ejecutando una acción.")
        CARD_BUSY.add(busy_key)
        try:
            try:
                result = await tc.run(tool, args)
            except Exception as e:  # noqa: BLE001
                result = f"Error: la acción no pudo terminar: {str(e)[:300]}"
            if str(result).startswith("Error"):
                raise HTTPException(400, str(result)[:500].removeprefix("Error: "))
            if not await asyncio.to_thread(db.mark_card_choice, mid, card["id"], btn["id"], btn["label"]):
                raise HTTPException(409, "Ya elegiste una opción en esta tarjeta.")
        finally:
            CARD_BUSY.discard(busy_key)
        out: dict = {"ok": True, "result": str(result)[:2000], "label": btn["label"]}
        if tool == "manage_models":
            if str(args.get("action")) == "download":
                live = hub.find_live(str(args.get("repo") or ""), [str(f) for f in (
                    args.get("files") or ([args.get("file")] if args.get("file") else [])) if f])
                if live:
                    out["download"] = {"id": live.get("id"), "repo": live.get("repo"), "status": live.get("status"),
                                       "done": live.get("done") or 0, "total": live.get("total") or 0}
            if tc.pending_model_change:
                out["model"] = tc.pending_model_change
        return out

    @app.get("/api/activity")
    async def activity(since: int = 0):
        """Avisos para la app del móvil: respuestas terminadas y aprobaciones aún pendientes."""
        items = [dict(e) for e in ACTIVITY if e["type"] in ("done", "error") and e["ts"] > since]
        for ap in pending_approvals():
            cid = ap.get("cid") or ""
            title = (RUNS.get(cid) or {}).get("title") or (db.get_conversation(cid) or {}).get("title") or "Conversación"
            args = ap.get("args") or {}
            text = str(args.get("command") or args.get("path") or args.get("query") or ap.get("name") or "")
            items.append({"type": "approval", "cid": cid, "title": title, "text": text[:140],
                          "ts": int(ap["ts"] * 1000), "approval_id": ap["id"]})
        return {"now": int(time.time() * 1000), "running": sum(1 for r in RUNS.values() if not r["done"]),
                "items": items}

    # --- Memoria -------------------------------------------------------------------
    def mem_call(fn, *a):
        try:
            return fn(*a)
        except MemoryRejected as e:
            raise HTTPException(400, str(e)) from e

    @app.get("/api/memory")
    async def memory_list():
        return memory.list()

    @app.post("/api/memory")
    async def memory_add(body: dict):
        return mem_call(memory.add, body.get("content", ""), "manual")

    @app.put("/api/memory/{mid}")
    async def memory_update(mid: int, body: dict):
        return mem_call(memory.update, mid, body.get("content", ""))

    @app.delete("/api/memory/{mid}")
    async def memory_delete(mid: int):
        return {"ok": memory.delete(mid)}

    @app.delete("/api/memory")
    async def memory_clear():
        memory.clear()
        return {"ok": True}

    # --- Sincronización entre equipos -----------------------------------------------------------
    @app.post("/api/sync/exchange")
    async def sync_exchange(request: Request):
        try:
            data = await asyncio.to_thread(sync.handle, await request.body())
        except SyncError as e:
            raise HTTPException(403, str(e)) from e
        return Response(content=data, media_type="application/octet-stream")

    @app.get("/api/sync/status")
    async def sync_status():
        return {"device_id": cfg["device_id"], "has_key": bool(cfg["sync_key"]),
                "peers": [{k: p.get(k) for k in ("url", "name", "last_sent")} for p in cfg["sync_peers"] or []],
                "status": sync.status, "interval": SYNC_INTERVAL}

    @app.get("/api/sync/key")
    async def sync_key():
        return {"key": cfg["sync_key"]}

    @app.post("/api/sync/new-key")
    async def sync_new_key():
        key = new_sync_key()
        cfg.set("sync_key", key)
        return {"key": key}

    @app.post("/api/sync/now")
    async def sync_now():
        return await sync.sync_all()

    @app.post("/api/chat/approve")
    async def approve(body: dict):
        answer = body.get("answer") or ("yes" if body.get("approved") else "no")
        if not resolve_approval(str(body.get("id")), answer):
            raise HTTPException(404, "Esta solicitud ya no está pendiente")
        return {"ok": True}

    # --- Motor llama.cpp precompilado -------------------------------------------------
    def engine_of(kind: str) -> EngineInstaller:
        if kind not in engines:
            raise HTTPException(404, "Motor desconocido")
        return engines[kind]

    @app.get("/api/engine/assets")
    async def engine_assets(kind: str = "llama"):
        try:
            return await engine_of(kind).assets()
        except httpx.HTTPError as e:
            code = getattr(getattr(e, "response", None), "status_code", None)
            why = ("GitHub ha limitado las consultas desde tu conexión; vuelve a intentarlo en unos minutos"
                   if code in (403, 429) else "no hay conexión con GitHub")
            raise HTTPException(502, f"No se pudo comprobar qué versión descargar: {why}.") from e

    @app.post("/api/engine/install")
    async def engine_install(body: dict):
        url = str(body.get("url") or "").strip()
        name = str(body.get("name") or "").strip()
        if not url.startswith(("http://", "https://")) or not name or "/" in name or "\\" in name:
            raise HTTPException(400, "Indica el archivo del motor que quieres instalar.")
        clear_binary_cache()
        hardware._vulkan_cache["t"] = 0.0  # la recomendación vuelve a mirar si hay motor Vulkan
        return engine_of(body.get("kind", "llama")).start(url, name)

    @app.get("/api/engine/status")
    async def engine_status(kind: str = "llama"):
        return engine_of(kind).state

    # --- Hardware y recomendación --------------------------------------------------------------
    hw_cache: dict = {}

    @app.get("/api/hardware")
    async def hardware_info(refresh: bool = False):
        if refresh or "hw" not in hw_cache:
            hw_cache["hw"] = await asyncio.to_thread(hardware.detect)
        hw = hw_cache["hw"]
        rec = hardware.recommend(hw)
        local = [m for m in await asyncio.to_thread(hub.local_models) if not m["mmproj"] and not m.get("partial")]
        meta_cache: dict = {}
        for pk in rec.get("picks", []):      # ¿ya está descargado (por repo o por arquitectura y tamaño)?
            hit = next((m for m in local if m["repo"] == pk["repo"]), None) \
                or next((m for m in local if _same_pick(pk, m, meta_cache)), None)
            if hit:
                pk["path"] = hit["path"]
                pk["local_name"] = hit["name"]
        return {"hardware": hw, "recommendation": rec}

    QUANT_PREF = ["Q4_K_M", "Q4_K_S", "IQ4_XS", "Q4_0", "Q5_K_M", "Q3_K_M"]

    @app.post("/api/models/quick")
    async def models_quick(body: dict):
        """«Descargar y usar»: elige el archivo Q4_K_M (y el proyector de visión si hace falta) y lo descarga."""
        repo = body.get("repo")
        if not isinstance(repo, str) or not repo.strip():
            raise HTTPException(400, "Falta el repositorio del modelo (por ejemplo «Qwen/Qwen3-4B-GGUF»).")
        repo = repo.strip()
        from . import model_catalog
        known = {p[1] for p in hardware.PICKS.values()} | {m["repo"] for m in model_catalog.load().get("models", [])}
        if repo not in known and not body.get("any"):
            raise HTTPException(400, "Modelo no reconocido")
        try:
            groups = await hub.files(repo)
        except httpx.HTTPError as e:
            raise HTTPException(502, f"No se pudo consultar Hugging Face: {e}") from e
        models = [g for g in groups if not g["mmproj"]]
        main = next((g for q in QUANT_PREF for g in models if (g["quant"] or "").upper() == q), None) or (models[0] if models else None)
        if not main:
            raise HTTPException(404, "Ese repositorio no tiene modelos GGUF")
        files = list(main["files"])
        kind = "modelo"
        if body.get("vision"):
            proj = sorted([g for g in groups if g["mmproj"]], key=lambda g: ("f16" not in g["name"].lower(), g["size"]))
            if proj:
                files += proj[0]["files"]
                kind = "modelo con visión"
        dest = hub.models_dir / repo.replace("/", "__") / Path(main["files"][0]).name
        if all((hub.models_dir / repo.replace("/", "__") / Path(f).name).exists() for f in files):
            return {"id": None, "status": "done", "dest": str(dest)}
        d = hub.start(repo, files, kind=kind)
        d["dest"] = str(dest)
        return d

    @app.post("/api/hardware/apply")
    async def hardware_apply():
        if "hw" not in hw_cache:
            hw_cache["hw"] = await asyncio.to_thread(hardware.detect)
        rec = hardware.recommend(hw_cache["hw"])
        cfg.update_public(rec["settings"])
        return {"applied": rec["settings"]}

    # --- Ollama ---------------------------------------------------------------------------------
    olm = ollama.OllamaManager(cfg)

    @app.get("/api/ollama")
    async def ollama_info():
        st = await ollama.status(cfg)
        if "hw" not in hw_cache:
            hw_cache["hw"] = await asyncio.to_thread(hardware.detect)
        tier = hardware.recommend(hw_cache["hw"])["main"]["tier"]
        prov = cfg.provider("ollama") or {}
        return {**st, "job": olm.job, "suggestions": ollama.suggestions_for(tier), "tier": tier,
                "provider_enabled": bool(prov.get("enabled"))}

    @app.post("/api/ollama/install")
    async def ollama_install():
        return olm.install()

    @app.post("/api/ollama/start")
    async def ollama_start():
        try:
            return olm.start()
        except (RuntimeError, OSError) as e:
            raise HTTPException(400, str(e)) from e

    @app.post("/api/ollama/pull")
    async def ollama_pull(body: dict):
        name = str(body.get("name", "")).strip()
        if not re.fullmatch(r"[\w.\-/:]+", name):
            raise HTTPException(400, "Nombre de modelo no válido (p.ej. qwen3:4b)")
        return olm.pull(name)

    @app.post("/api/ollama/cancel")
    async def ollama_cancel():
        return olm.cancel()

    @app.delete("/api/ollama/models")
    async def ollama_delete(name: str):
        try:
            await olm.delete(name)
        except (RuntimeError, httpx.HTTPError) as e:
            raise HTTPException(400, str(e)) from e
        return {"ok": True}

    @app.post("/api/ollama/enable")
    async def ollama_enable(body: dict):
        """Activa (o desactiva) el proveedor «Ollama (local)» en el selector de modelos."""
        provs = cfg["providers"]
        prov = next((p for p in provs if p.get("id") == "ollama"), None)
        if prov is None:
            prov = dict(id="ollama", name="Ollama (local)", type="openai", api_key="")
            provs.insert(0, prov)
        prov["base_url"] = ollama.base_url(cfg) + "/v1"
        prov["enabled"] = bool(body.get("enabled", True))
        cfg.update_public({"providers": provs})
        return {"enabled": prov["enabled"]}

    # --- Herramientas de programación ------------------------------------------------------------
    devinst = devtools.DevEnvInstaller(cfg)

    @app.get("/api/devtools")
    async def devtools_info(refresh: bool = False):
        info = await asyncio.to_thread(devtools.detect, cfg, refresh)
        return {"tools": info, "installable": list(devtools.WINGET) if sys.platform == "win32" else [],
                "devenv": str(devtools.DEVENV), "state": devinst.state}

    @app.post("/api/devtools/install")
    async def devtools_install(body: dict):
        return devinst.start(str(body.get("what", "")))

    # --- Programas del PC ------------------------------------------------------------
    @app.get("/api/pcapps")
    async def pcapps_list(refresh: bool = False):
        apps = await asyncio.to_thread(pcapps.find, cfg, refresh)
        return {"apps": apps, "paths": dict(cfg["pc_apps_paths"] or {})}

    @app.put("/api/pcapps")
    async def pcapps_set(body: dict):
        recibidas = body.get("paths")
        if not isinstance(recibidas, dict):
            raise HTTPException(400, "paths debe ser un objeto {programa: ruta}.")
        limpias: dict[str, str] = {}
        for k, v in recibidas.items():
            k = str(k).strip().lower()
            v = str(v or "").strip()
            if k not in pcapps.PROGRAMS:
                continue
            if not v:
                continue   # vacío = quitar la ruta manual
            p = Path(os.path.expandvars(os.path.expanduser(v)))
            if not p.is_file():
                raise HTTPException(400, f"La ruta de {k} no existe: {v}")
            limpias[k] = str(p)
        cfg.set("pc_apps_paths", limpias)
        pcapps.invalidate()   # las rutas a mano cambian la detección: siguiente listado, escaneo nuevo
        apps = await asyncio.to_thread(pcapps.find, cfg, True)
        return {"paths": limpias, "apps": apps}

    # --- Imágenes -----------------------------------------------------------------------
    @app.get("/api/images/status")
    async def images_status():
        return {"provider": cfg["image_provider"], "model": cfg["image_model"],
                "sd_binary": images.find_sd(cfg), "sd_model": cfg["sd_model"],
                "dir": str(images.output_dir(cfg))}

    @app.post("/api/images/generate")
    async def images_generate(body: dict):
        try:
            path = await images.generate(cfg, provider_for, body.get("prompt", ""), body.get("size"))
        except images.ImageError as e:
            raise HTTPException(400, str(e)) from e
        return {"path": str(path)}

    # --- Música y vídeo ------------------------------------------------------------------
    @app.get("/api/media/status")
    async def media_status():
        from . import media
        return {k: {"available": media.available(cfg, k), "provider": media.provider(cfg, k),
                    "model": cfg[f"{k}_model"], "dir": str(media.output_dir(cfg, k))} for k in media.KINDS}

    @app.post("/api/media/generate")
    async def media_generate(body: dict):
        """Genera música o vídeo desde Ajustes («Probar») o el menú «+». Espera al resultado."""
        from . import media
        kind = str(body.get("kind") or "")
        if kind not in media.KINDS:
            raise HTTPException(400, "kind debe ser «music» o «video».")
        try:
            res = await media.generate(cfg, kind, str(body.get("prompt") or ""), body.get("duration"))
        except media.MediaError as e:
            raise HTTPException(400, str(e)) from e
        return res

    # --- Modelos locales / llama.cpp ---------------------------------------------------
    def llama_status_view() -> dict:
        """Estado del motor + aviso de poca memoria (sin bloquear nada) cuando, con el modelo cargado, quedan
        menos de 4 GB de RAM disponible: lo pinta Configuración → Modelos con sugerencias concretas."""
        st = llama.status()
        if st.get("state") == "ready":
            try:
                warn = hardware.low_memory_warning(hardware._ram_available(), st.get("params"))
            except Exception:  # noqa: BLE001  sin dato de memoria, no hay aviso
                warn = None
            if warn:
                st = {**st, "memory_warning": warn}
        return st

    @app.get("/api/models/local")
    async def local_models():
        """Lista de GGUF descargados con datos para el selector: nombre legible, si cabe en memoria
        («Cabe»/«Justo»/«No cabe» con la lógica de hardware.py), tok/s medidos si hay y si está cargado."""
        out = []
        loaded_paths = {str(Path(s.model_path).resolve()) for s in llama.slots
                        if s.model_path and s.state in ("ready", "loading")}
        hw = hw_cache.get("hw")
        for m in await asyncio.to_thread(hub.local_models):
            item = dict(m)
            stem = re.sub(r"\.gguf$", "", m["name"], flags=re.I)
            # Nombre legible: se corta en la marca de cuantización (…-Q4_K_M.gguf → «…») y se separa con espacios.
            pretty = re.sub(r"[-_.](?:i?q\d|f\d{1,2}|bf16).*$", "", stem, flags=re.I)
            item["label"] = (pretty or stem).replace("_", " ").replace("-", " ").strip() or stem
            item["loaded"] = str(Path(m["path"]).resolve()) in loaded_paths
            speed = (cfg.get("local_speed_tests") or {}).get(m["name"], {}) \
                if isinstance(cfg.get("local_speed_tests"), dict) else {}
            item["tps"] = speed.get("tps")
            item["speed"] = speed or None
            item["settings"] = dict((cfg["local_model_settings"] or {}).get(m["name"]) or {}) \
                if isinstance(cfg["local_model_settings"], dict) else {}
            item["family"] = _model_family(m["name"])
            try:
                # ¿Trae capa MTP dentro (predicción de varias palabras)? Sólo para GGUF que se puedan cargar.
                item["mtp"] = (not m["mmproj"] and not m.get("partial") and not m.get("incomplete")
                               and bool(await asyncio.to_thread(gguf_has_mtp, m["path"])))
            except Exception:  # noqa: BLE001  la lista no se rompe por un GGUF ilegible
                item["mtp"] = False
            if m["mmproj"] or m.get("partial") or m.get("incomplete"):
                item["fit"] = ""            # proyectores, descargas a medias y modelos divididos incompletos: sin insignia
                item["fit_code"] = "incomplete" if m.get("incomplete") else ""
            else:
                try:
                    if hw is None:
                        hw_cache["hw"] = hw = await asyncio.to_thread(hardware.detect)
                    own = str(Path(m["path"]).resolve())
                    loaded_size = sum(hardware.effective_model_bytes(p) for p in {s.model_path for s in llama.slots if s.model_path}
                                      if Path(p).is_file() and str(Path(p).resolve()) != own)
                    free = (hw.get("ram_free") or 0) - loaded_size
                    # Regla única (hardware.model_fit): tamaño efectivo (la tabla n-gram pesa poco) y etiqueta MoE.
                    fit = hardware.model_fit(m.get("size_effective") or m["size"], max(0, free), hw.get("ram") or 0,
                                             moe_ratio=hardware.local_moe_ratio(m["path"]))
                    item["fit"], item["fit_code"], item["fit_detail"] = fit["label"], fit["code"], fit["detail"]
                except Exception:  # noqa: BLE001  sin datos de memoria, la lista no se rompe
                    item["fit"] = ""
            item["fits"] = item.get("fit_code") in ("fits", "tight", "slow_moe")
            out.append(item)
        return out


    # --- Ajustes, velocidad y borrador por modelo local (lote 20c) ---------------------------------
    def _downloaded_model(name: str) -> dict:
        """Ficha del GGUF descargado con ese nombre de archivo (404 si no existe o es un proyector)."""
        name = str(name or "").strip()
        for m in hub.local_models():
            if m["name"] == name and not m["mmproj"] and not m.get("partial"):
                if m.get("incomplete"):
                    raise HTTPException(409, f"{m['name']}: {m['incomplete']}")
                return m
        raise HTTPException(404, "Ese modelo no está descargado.")

    def _model_family(name: str) -> str:
        """Familia por el prefijo del nombre («qwen3.5-9b-…» y «qwen3.5-0.8b-…» → «qwen3.5»)."""
        stem = re.sub(r"\.gguf$", "", name, flags=re.I)
        stem = re.sub(r"[-_.](?:i?q\d|f\d{1,2}|bf16).*$", "", stem, flags=re.I).lower()
        out = []
        for tok in re.split(r"[-_]", stem):
            if re.fullmatch(r"[ea]?\d+(?:\.\d+)?[bmk]", tok) or tok in ("it", "instruct", "chat"):
                break
            out.append(tok)
        return "-".join(out) or stem

    def _same_family(draft: str, target: str) -> bool:
        """¿`draft` vale como borrador de `target`? Misma familia, o un DSpark cuyo nombre base es el principio de la
        familia del modelo («dspark-Inkling-2-Mini-Q8_0» → «inkling-2-mini» vale para «Inkling-2-Mini-GSQ-RCO-IQ3_S»)."""
        fam_t, fam_d = _model_family(target), _model_family(draft)
        if fam_d == fam_t:
            return True
        if "dspark" in draft.lower():
            base = re.sub(r"(?i)^dspark[-_]|[-_]dspark(?=[-_.])", "", draft)
            fam_b = _model_family(base)
            return bool(fam_b) and (fam_t == fam_b or fam_t.startswith(fam_b + "-"))
        return False

    def _clean_model_settings(body: dict, current: dict) -> dict:
        """Valida los ajustes de un modelo; vacío o «auto» quita la clave. Lanza 400 con un mensaje claro."""
        out = dict(current)

        def empty(v) -> bool:
            return v is None or (isinstance(v, str) and v.strip().lower() in ("", "auto"))

        if "temperature" in body:
            v = body["temperature"]
            if empty(v):
                out.pop("temperature", None)
            else:
                try:
                    t = float(v)
                except (TypeError, ValueError):
                    raise HTTPException(400, "La temperatura debe ser un número entre 0 y 2.") from None
                if not 0 <= t <= 2:
                    raise HTTPException(400, "La temperatura debe estar entre 0 y 2.")
                out["temperature"] = round(t, 2)
        for key, lo, hi, label in (("ctx", 512, 4_194_304, "El contexto"), ("gpu_layers", 0, 999, "Las capas en la gráfica")):
            if key in body:
                v = body[key]
                if empty(v):
                    out.pop(key, None)
                else:
                    try:
                        n = int(str(v).strip())
                    except ValueError:
                        raise HTTPException(400, f"{label} debe ser «auto» o un número entero.") from None
                    if not lo <= n <= hi:
                        raise HTTPException(400, f"{label} debe estar entre {lo} y {hi}.")
                    out[key] = n
        if "system_prompt" in body:
            v = body["system_prompt"]
            if v is None or not str(v).strip():
                out.pop("system_prompt", None)
            else:
                if not isinstance(v, str):
                    raise HTTPException(400, "Las instrucciones deben ser texto.")
                if len(v) > 4000:
                    raise HTTPException(400, "Las instrucciones del modelo son demasiado largas (máximo 4000 caracteres).")
                out["system_prompt"] = v.strip()
        if "draft" in body and empty(body["draft"]):
            out.pop("draft", None)   # activar un borrador sólo se hace midiendo (POST /api/models/local/draft)
        if "mtp" in body:
            # «Acelerar con MTP» (lote 25): automático (sin clave), activado o desactivado. El «automático»
            # decide al medir (Medir velocidad o el botón «Acelerar con MTP»), nunca el ajuste a mano.
            v = body["mtp"]
            if empty(v):
                out.pop("mtp", None)
            else:
                out["mtp"] = bool(v is True or (isinstance(v, str) and v.strip().lower()
                                                in ("on", "true", "1", "sí", "si", "activado", "activada")))
        if "vision" in body:
            # «Visión» por modelo: activada por defecto (sin clave). Desactivada, el modelo carga sin --mmproj.
            if body["vision"] in (None, True, "on", "activada", ""):
                out.pop("vision", None)
            else:
                out["vision"] = False
        return out

    def _save_model_settings(name: str, st: dict) -> None:
        allm = dict(cfg["local_model_settings"] or {}) if isinstance(cfg["local_model_settings"], dict) else {}
        if st:
            allm[name] = st
        else:
            allm.pop(name, None)
        cfg.set("local_model_settings", allm)

    @app.get("/api/models/local/settings")
    async def local_model_settings_get(name: str):
        m = _downloaded_model(name)
        allm = cfg["local_model_settings"] if isinstance(cfg["local_model_settings"], dict) else {}
        loaded = any(s.model_path and Path(s.model_path).name == m["name"] and s.state in ("ready", "loading")
                     for s in llama.slots)
        return {"name": m["name"], "settings": dict(allm.get(m["name"]) or {}), "loaded": loaded}

    @app.put("/api/models/local/settings")
    async def local_model_settings_put(name: str, body: dict):
        m = _downloaded_model(name)
        allm = cfg["local_model_settings"] if isinstance(cfg["local_model_settings"], dict) else {}
        st = _clean_model_settings(body or {}, dict(allm.get(m["name"]) or {}))
        _save_model_settings(m["name"], st)
        loaded = any(s.model_path and Path(s.model_path).name == m["name"] and s.state in ("ready", "loading")
                     for s in llama.slots)
        return {"ok": True, "name": m["name"], "settings": st, "loaded": loaded,
                "message": ("Guardado. El contexto y la gráfica se aplican la próxima vez que se cargue el modelo."
                            if loaded else "Guardado.")}

    async def _local_ready(seconds: int = 240) -> bool:
        end = time.time() + seconds
        while time.time() < end:
            if llama.ready:
                return True
            if llama.state == "error":
                return False
            await asyncio.sleep(0.3)
        return llama.ready

    @app.post("/api/models/local/speed")
    async def local_model_speed(body: dict):
        """Mide los tok/s del modelo (lo carga si hace falta) y guarda el resultado para el selector."""
        m = _downloaded_model(body.get("name"))
        slot = llama.slot_of(m["path"])
        if slot and slot.ready:
            llama.active_idx = llama.slots.index(slot)
        else:
            await llama.load(m["path"])
            if not await _local_ready(240):
                raise HTTPException(409, f"No se pudo cargar el modelo para medirlo: {llama.error or 'tardó demasiado'}")
        # Escritura (64 tokens) y lectura de contexto (prefill con un prompt de ~2000 tokens, sin caché).
        bench = await llama.quick_bench(64, prefill_tokens=2000)
        if not bench:
            raise HTTPException(409, "No se pudo medir: el modelo no responde.")
        rec = {"tps": bench.get("tokens_per_second"),
               "prompt_tps": bench.get("prefill_per_second") or bench.get("prompt_per_second"),
               "prefill_tps": bench.get("prefill_per_second"),
               "date": time.strftime("%Y-%m-%d %H:%M"), "engine": bench.get("engine") or "cpu"}
        tests = dict(cfg["local_speed_tests"] or {}) if isinstance(cfg["local_speed_tests"], dict) else {}
        tests[m["name"]] = rec
        cfg.set("local_speed_tests", tests)
        out = {"ok": True, "name": m["name"], **rec}
        # MTP en automático (lote 25): si el modelo trae la capa, el motor la admite, no hay borrador y
        # todavía no se ha probado, se mide también con MTP y se decide (sólo se activa si mejora un 10 %).
        st = dict((cfg["local_model_settings"] or {}).get(m["name"]) or {}) \
            if isinstance(cfg["local_model_settings"], dict) else {}
        binary = find_llama_server(cfg["llama_server_path"])
        if st.get("mtp") is None and not st.get("draft") and binary \
                and await asyncio.to_thread(mtp_flags, binary) \
                and await asyncio.to_thread(gguf_has_mtp, m["path"]):
            out["mtp"] = await _mtp_measure(m, st)
        return out

    @app.get("/api/models/local/draft")
    async def local_model_draft_options(name: str):
        """Modelos de la misma familia, más pequeños, que valen como borrador; y si el motor lo admite."""
        m = _downloaded_model(name)
        fam = _model_family(m["name"])
        cands = [x["name"] for x in hub.local_models()
                 if not x["mmproj"] and not x.get("partial") and x["name"] != m["name"]
                 and x["size"] < m["size"] and _same_family(x["name"], m["name"])]
        binary = find_llama_server(cfg["llama_server_path"])
        supported = bool(binary and await asyncio.to_thread(draft_flags, binary))
        cur = ((cfg["local_model_settings"] or {}).get(m["name"]) or {}).get("draft") or ""
        return {"name": m["name"], "family": fam, "candidates": cands, "supported": supported, "current": cur}

    @app.post("/api/models/local/draft")
    async def local_model_draft(body: dict):
        """Prueba un modelo borrador: mide sin él y con él, y SÓLO lo activa si la escritura mejora un 10 % o más."""
        m = _downloaded_model(body.get("name"))
        draft = str(body.get("draft") or "").strip()
        allm = cfg["local_model_settings"] if isinstance(cfg["local_model_settings"], dict) else {}
        st = dict(allm.get(m["name"]) or {})
        if st.get("mtp") is True:
            raise HTTPException(409, "Este modelo tiene MTP activado y no puede usar además un modelo borrador. "
                                     "Pon «Acelerar con MTP» en automático o desactivado en «Ajustes de este modelo» "
                                     "y vuelve a probar.")
        if not draft:
            st.pop("draft", None)
            _save_model_settings(m["name"], st)
            return {"ok": True, "enabled": False, "message": "Borrador quitado."}
        d = _downloaded_model(draft)
        if not _same_family(d["name"], m["name"]) or d["size"] >= m["size"]:
            raise HTTPException(400, "El borrador debe ser un modelo más pequeño de la misma familia.")
        binary = find_llama_server(cfg["llama_server_path"])
        if not binary or not await asyncio.to_thread(draft_flags, binary):
            raise HTTPException(409, "El motor llama.cpp instalado no admite modelo borrador. Actualízalo en Modelos → Motor.")
        previous = st.get("draft") or ""

        fail: list[str] = []

        async def measure(use: str) -> float | None:
            await llama.load(m["path"], draft=use)
            if not await _local_ready(240):
                # Antes de recargar sin borrador (que borra el registro): qué dijo el motor.
                lines = [ln for ln in list(llama.logs)[-40:] if any(k in ln.lower() for k in
                                                                ("error", "failed", "unknown", "invalid", "abort"))]
                fail.append(str(llama.error or "") or " | ".join(lines[-4:]) or "el motor no arrancó")
                log.warning("Borrador %s para %s: %s", use, m["name"], fail[-1][:800])
                return None
            r = await llama.quick_bench(64)
            return float((r or {}).get("tokens_per_second") or 0) or None

        base = await measure("")
        with_draft = await measure(d["name"]) if base else None
        enabled = bool(base and with_draft and with_draft >= base * 1.10)
        if enabled:
            st["draft"] = d["name"]
            _save_model_settings(m["name"], st)
            message = f"Activado: {with_draft:.1f} tok/s con borrador frente a {base:.1f} sin él."
        else:
            await llama.load(m["path"], draft=previous or "")   # se deja el modelo como estaba
            if base is None or with_draft is None:
                message = "No se pudo medir con el borrador; no se activa." + (
                    f" El motor dijo: {fail[-1][:300]}" if fail else "")
            else:
                message = f"No mejora ({with_draft:.1f} vs {base:.1f} tok/s); no se activa."
        return {"ok": True, "enabled": enabled, "message": message, "base_tps": base, "draft_tps": with_draft}

    @app.delete("/api/models/local/draft")
    async def local_model_draft_delete(name: str):
        m = _downloaded_model(name)
        allm = cfg["local_model_settings"] if isinstance(cfg["local_model_settings"], dict) else {}
        st = dict(allm.get(m["name"]) or {})
        st.pop("draft", None)
        _save_model_settings(m["name"], st)
        return {"ok": True, "message": "Borrador quitado."}

    async def _mtp_measure(m: dict, st: dict) -> dict:
        """Mide el modelo sin MTP y con MTP (la capa de predicción que trae dentro) y decide: sólo se activa
        si la escritura mejora un 10 % o más; si no, se guarda desactivado. Guarda el ajuste («mtp») y devuelve
        {"enabled", "message", "base_tps", "mtp_tps"}. Con MTP activado deja el modelo cargado con él.

        `st` son los ajustes actuales del modelo (se le añade «mtp»); nunca lleva borrador: son excluyentes."""
        fail: list[str] = []

        async def measure(use_mtp: bool) -> float | None:
            await llama.load(m["path"], draft="", mtp=use_mtp)
            if not await _local_ready(240):
                # Antes de recargar sin MTP (que borra el registro): qué dijo el motor.
                lines = [ln for ln in list(llama.logs)[-40:] if any(k in ln.lower() for k in
                                                                    ("error", "failed", "unknown", "invalid", "abort"))]
                fail.append(str(llama.error or "") or " | ".join(lines[-4:]) or "el motor no arrancó")
                log.warning("MTP para %s: %s", m["name"], fail[-1][:800])
                return None
            r = await llama.quick_bench(64)
            return float((r or {}).get("tokens_per_second") or 0) or None

        base = await measure(False)
        with_mtp = await measure(True) if base else None
        enabled = bool(base and with_mtp and with_mtp >= base * 1.10)
        st2 = dict(st)
        st2["mtp"] = enabled
        _save_model_settings(m["name"], st2)
        if enabled:
            message = f"Activado: {with_mtp:.1f} tok/s con MTP frente a {base:.1f} sin él."
        elif base is None or with_mtp is None:
            await llama.load(m["path"], draft="", mtp=False)   # se deja el modelo como estaba: sin MTP
            vision = ""
            if m.get("vision") and st2.get("vision") is not False:
                vision = (" Puede ser la visión: el proyector --mmproj puede no ir con MTP en esta versión del motor; "
                          "desactívala en «Ajustes de este modelo» y prueba otra vez.")
            message = "No se pudo medir con MTP; no se activa." + (
                f" El motor dijo: {fail[-1][:300]}" if fail else "") + vision
        else:
            await llama.load(m["path"], draft="", mtp=False)   # se deja el modelo como estaba: sin MTP
            message = f"No mejora ({with_mtp:.1f} vs {base:.1f} tok/s); no se activa."
        return {"enabled": enabled, "message": message, "base_tps": base, "mtp_tps": with_mtp}

    @app.post("/api/models/local/mtp")
    async def local_model_mtp(body: dict):
        """Prueba el MTP del propio modelo (botón «Acelerar con MTP»): mide sin y con, y SÓLO lo activa
        si la escritura mejora un 10 % o más."""
        m = _downloaded_model(body.get("name"))
        st = dict((cfg["local_model_settings"] or {}).get(m["name"]) or {}) \
            if isinstance(cfg["local_model_settings"], dict) else {}
        if st.get("draft"):
            raise HTTPException(409, "Este modelo ya usa un modelo borrador y MTP es excluyente con él. "
                                     "Quita el borrador («Acelerar con modelo borrador») y vuelve a probar.")
        binary = find_llama_server(cfg["llama_server_path"])
        if not binary or not await asyncio.to_thread(mtp_flags, binary):
            raise HTTPException(409, "El motor llama.cpp instalado no admite MTP (--spec-type draft-mtp). "
                                     "Actualízalo en Modelos → Motor.")
        if not await asyncio.to_thread(gguf_has_mtp, m["path"]):
            raise HTTPException(409, "Este modelo no trae capa MTP dentro (metadatos nextn_predict_layers).")
        out = await _mtp_measure(m, st)
        return {"ok": True, "name": m["name"], **out}

    @app.delete("/api/models/local")
    async def delete_local(path: str):
        slot = llama.slot_of(path)
        if slot:
            await slot.unload()   # sólo la ranura de ese modelo: el otro cargado sigue vivo
        try:
            hub.delete_local(path)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        return {"ok": True}

    @app.get("/api/llama/status")
    async def llama_status():
        return llama_status_view()

    @app.get("/api/llama/logs")
    async def llama_logs():
        return {"lines": list(llama.logs)}

    @app.post("/api/llama/load")
    async def llama_load(body: dict):
        raw = body.get("path")
        if not isinstance(raw, str) or not raw.strip():
            raise HTTPException(400, "Indica la ruta del modelo (.gguf) que quieres cargar.")
        path = Path(raw).expanduser()
        if not path.is_file():
            raise HTTPException(400, f"No existe el modelo: {raw}")
        rp = path.resolve()
        allowed = rp.is_relative_to(hub.models_dir.resolve())
        if not allowed:
            try:
                files.resolve(str(rp))          # dentro de las carpetas visibles y no protegida
                allowed = True
            except FileAccessError:
                allowed = False
        if not allowed:
            raise HTTPException(400, "Esa ruta no está en la carpeta de modelos ni en las carpetas visibles "
                                     "de Ajustes → Archivos.")
        try:
            ctx = _parse_int(body.get("ctx"), "contexto", None, 512, 1_048_576)
            threads = _parse_int(body.get("threads"), "hilos", None, 1, 1024)
            gl = body.get("gpu_layers")
            gpu_layers = gl if isinstance(gl, str) and gl.strip().lower() == "auto" else \
                _parse_int(gl, "capas en GPU", None, 0, 99)   # «auto» lo resuelve llama.load según el motor
            extra = body.get("extra_args")
            if extra is not None and not isinstance(extra, str):
                raise ValueError("«Argumentos extra» debe ser texto.")
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        # «exclusive» (selector del chat y Configuración → Modelos): un modelo local a la vez, siempre.
        try:
            return await llama.load(str(path), ctx, threads, gpu_layers, extra, exclusive=bool(body.get("exclusive")))
        except ModelIncompleteError as e:     # antes de liberar nada: el modelo cargado sigue como estaba
            raise HTTPException(409, str(e)) from e

    @app.post("/api/llama/selftest")
    async def llama_selftest():
        """Comprueba cómo trabaja el modelo local cargado con el agente: ¿llama herramientas?, ¿a qué velocidad?"""
        if not llama.ready:
            raise HTTPException(409, "Carga primero un modelo local")
        ctx = ToolContext(files, cfg, None, agent=True, perm_mode="plan")
        ctx.profile = profile_for(LOCAL_PROVIDER, llama.status()["model"] or "", True, cfg["agent_profile"] or "auto")
        ctx.compact_specs = True
        system = ctx.system_hint()
        msgs = [{"role": "system", "content": system},
                {"role": "user", "content": "Prueba de herramientas: llama a list_dir sin ruta y dime cuántos elementos hay."}]
        opts = {"temperature": float(cfg["agent_temperature"] or 0.3), "max_tokens": 600,
                "n_ctx": int((llama.params or {}).get("ctx") or 8192), "thinking": bool(cfg["local_thinking"])}
        called = rescued = False
        tps = ptps = None
        err = None
        t0 = time.time()
        try:
            async def run():
                nonlocal called, rescued, tps, ptps
                async for ev in chat_stream(provider_for(LOCAL_PROVIDER), "local", msgs, opts, ctx):
                    if ev["type"] == "tool_call":
                        called = True
                    elif ev["type"] == "retract":
                        rescued = True
                    elif ev["type"] == "stats":
                        tps = ev.get("tokens_per_second") or tps
            await asyncio.wait_for(run(), 240)
        except asyncio.TimeoutError:
            err = "El modelo tardó más de 4 minutos en responder."
        except (ProviderError, httpx.HTTPError, RuntimeError) as e:
            err = str(e)
        secs = round(time.time() - t0, 1)
        if err:
            verdict, msg = "error", err
        elif called and not rescued:
            verdict, msg = "ok", "Llama a las herramientas correctamente: puede trabajar como agente."
        elif called:
            verdict, msg = "text", ("Escribe las llamadas como texto en vez de usar el formato de herramientas; G3 las rescata "
                                    "y funciona, pero con menos fiabilidad. Un modelo con plantilla de herramientas va mejor.")
        else:
            verdict, msg = "none", ("No llamó a ninguna herramienta: sirve para charlar, pero no para el modo agente. "
                                    "Prueba uno con soporte de herramientas (p. ej. Qwen2.5/Qwen3, Llama 3.1+, Mistral).")
        if tps and tps < 5 and verdict != "error":
            msg += f" Va lento ({tps:.1f} tok/s): prueba un modelo más pequeño, la cuantización Q4_K_M o activa la gráfica."
        return {"verdict": verdict, "message": msg, "seconds": secs, "tokens_per_second": tps,
                "profile": ctx.profile, "context": opts["n_ctx"], "tools_sent": len(ctx.names()),
                "system_tokens_est": int(len(system) / 3.5)}

    @app.post("/api/llama/unload")
    async def llama_unload():
        return await llama.unload()

    @app.get("/api/llama/diagnose")
    async def llama_diagnose():
        """M1 «¿Por qué va lento?»: tok/s reales, motor/dispositivo, contexto y memoria."""
        st = llama.status()
        mem = meminfo()
        pid = llama.proc.pid if llama.proc and llama.proc.poll() is None else 0
        proc_ram = await asyncio.to_thread(_process_ram, pid)
        hw = hw_cache.get("hw") or {}
        gpus = hw.get("gpus") or []
        integrated = next((g for g in gpus if not g.get("dedicated")), None)
        binary = st.get("binary") or ""
        device = "Vulkan (gráfica)" if st.get("engine") == "vulkan" else "CPU (procesador)"
        params = st.get("params") or {}
        stats = dict(last_local_stats or llama.last_stats or {})
        layers = int(params.get("gpu_layers") or 0)
        ctx = int(params.get("ctx") or 0)
        actions = []
        if layers > 0:
            actions.append({"id": "layers", "label": f"Bajar capas GPU ({layers} → {max(0, layers - 10)})",
                            "gpu_layers": max(0, layers - 10)})
        if ctx > 8192:
            actions.append({"id": "ctx", "label": f"Bajar contexto ({ctx // 1024} K → {max(4, ctx // 2048)} K)",
                            "ctx": max(4096, ctx // 2)})
        if st.get("state") == "ready":
            actions.append({"id": "vulkan", "label": "Comparar procesador y gráfica"})
        return {
            "state": st.get("state"), "model": st.get("model"), "engine": st.get("engine") or "cpu",
            "device": device, "binary": binary,
            "gpu": (integrated or (gpus[0] if gpus else {})).get("name"),
            "tokens_per_second": stats.get("tokens_per_second"),
            "prompt_tokens_per_second": stats.get("prompt_tokens_per_second"),
            "ctx": ctx or None, "threads": params.get("threads"), "gpu_layers": layers,
            "ram_total": mem.get("total") or 0, "ram_free": mem.get("available") or 0,
            "process_ram": proc_ram,
            "actions": actions[:3],
        }

    @app.post("/api/llama/vulkan-test")
    async def llama_vulkan_test():
        """Prueba A/B del motor para iGPU: mide una generación corta con CPU y con Vulkan y deja el ganador."""
        if not llama.ready or not llama.model_path:
            raise HTTPException(409, "Carga primero un modelo local.")
        path = llama.model_path
        extra = str((llama.params or {}).get("extra_args") or "")
        current_layers = int((llama.params or {}).get("gpu_layers") or 0)
        gpu_bin = find_llama_server(cfg["llama_server_path"], prefer_gpu=True)
        if gpu_bin and "vulkan" not in Path(gpu_bin).parent.name.lower() and not extras.summary().get("llama_vulkan"):
            gpu_bin = None
        if not gpu_bin:
            raise HTTPException(409, "No hay motor Vulkan instalado. Descárgalo en Modelos → Motor llama.cpp.")

        async def wait_ready(seconds: int = 240) -> bool:
            end = time.time() + seconds
            while time.time() < end:
                if llama.ready:
                    return True
                if llama.state == "error":
                    return False
                await asyncio.sleep(0.5)
            return False

        first = await llama.quick_bench()
        other_layers = 0 if current_layers > 0 else 99
        await llama.load(path, gpu_layers=other_layers, extra_args=extra)
        if not await wait_ready():
            # No se pudo cargar la otra variante: se vuelve a la que había.
            await llama.load(path, gpu_layers=current_layers, extra_args=extra)
            await wait_ready()
            raise HTTPException(409, f"No se pudo cargar el motor alternativo: {llama.error or 'error desconocido'}")
        second = await llama.quick_bench()
        results = [r for r in (first, second) if r]
        winner = max(results, key=lambda r: r.get("tokens_per_second") or 0)
        use_vulkan = winner.get("engine") == "vulkan"
        await llama.load(path, gpu_layers=99 if use_vulkan else 0, extra_args=extra)
        await wait_ready()
        cfg.set("llama_gpu_layers", 99 if use_vulkan else 0)
        message = (f"Gana {'Vulkan (gráfica)' if use_vulkan else 'CPU'}: "
                   + " · ".join(f"{r['engine'].upper()} {r['tokens_per_second']:.1f} tok/s" for r in results)
                   + ". Se ha dejado aplicado el más rápido.")
        return {"cpu": next((r for r in results if r["engine"] == "cpu"), None),
                "vulkan": next((r for r in results if r["engine"] == "vulkan"), None),
                "winner": "vulkan" if use_vulkan else "cpu", "message": message}

    # --- Hugging Face -------------------------------------------------------------------
    @app.get("/api/hub/search")
    async def hub_search(q: str, sort: str = "downloads"):
        try:
            return await hub.search(q, sort)
        except httpx.HTTPError as e:
            raise HTTPException(502, f"No se pudo contactar con Hugging Face: {e}") from e

    @app.get("/api/hub/files")
    async def hub_files(repo: str, budget_gb: float | None = None):
        try:
            return await hub.files(repo, budget_gb)
        except httpx.HTTPError as e:
            raise HTTPException(502, f"Error de Hugging Face: {e}") from e

    @app.get("/api/hub/search/filtered")
    async def hub_search_filtered(request: Request):
        """Buscador con filtros (funciona con el cuadro vacío). Devuelve una página y su cursor."""
        qp = request.query_params

        def number(name: str):
            value = qp.get(name)
            try:
                return float(value) if value not in (None, "") else None
            except (TypeError, ValueError):
                return None

        filters = {
            "q": qp.get("q", ""), "sort": qp.get("sort", "downloads"),
            "author": qp.get("author", ""), "family": qp.get("family", ""),
            "size": [s for s in qp.get("size", "").split(",") if s],
            "type": qp.get("type", ""), "capabilities": [c for c in qp.get("cap", "").split(",") if c],
            "quant": qp.get("quant", ""), "license": qp.get("license", ""),
            "language": qp.get("language", ""), "updated": qp.get("updated", ""),
            "fits": qp.get("fits") in ("1", "true", "si", "sí"), "gb_min": number("gb_min"),
            "gb_max": number("gb_max"), "budget_gb": number("budget_gb"),
        }
        try:
            page = max(1, int(qp.get("page") or 1))
            return await hub.search_filtered(filters, page=page, cursor=qp.get("cursor") or None)
        except httpx.HTTPError as e:
            raise HTTPException(502, f"No se pudo contactar con Hugging Face: {e}") from e

    @app.get("/api/models/catalog")
    async def models_catalog():
        """Catálogo de recomendados en uso; lanza la actualización diaria sin bloquear la respuesta."""
        from . import model_catalog
        asyncio.create_task(asyncio.to_thread(model_catalog.refresh))
        return {"catalog": model_catalog.load(), **model_catalog.info()}

    # --- Dictado por voz ----------------------------------------------------------------
    @app.get("/api/voice")
    async def voice_status():
        from . import voice
        return await asyncio.to_thread(voice.status, cfg)

    @app.post("/api/voice/setup")
    async def voice_setup(body: dict | None = None):
        """Descarga el modelo de voz elegido (o el recomendado) con el gestor de descargas de modelos."""
        from . import voice
        name = (body or {}).get("model") or cfg["voice_model"] or voice.DEFAULT_MODEL
        if name not in voice.MODELS:
            raise HTTPException(400, "Modelo de voz desconocido")
        cfg.set("voice_model", name)
        return hub.start(voice.WHISPER_REPO, [name], kind="voz")

    @app.post("/api/voice/transcribe")
    async def voice_transcribe(request: Request):
        from . import voice
        if request.headers.get("content-type", "").startswith("multipart/form-data"):
            form = await request.form()          # la app Android sube el WAV como audio.wav
            up = form.get("audio.wav") or form.get("file")
            wav = await up.read() if hasattr(up, "read") else b""
        else:
            wav = await request.body()           # el navegador envía el WAV crudo como audio/wav
        if len(wav) > 50_000_000:
            raise HTTPException(413, "Grabación demasiado larga")
        try:
            return await voice.transcribe(cfg, wav)
        except voice.VoiceError as e:
            raise HTTPException(409, str(e)) from e
        except httpx.HTTPError as e:
            raise HTTPException(502, f"No se pudo contactar con el servicio de transcripción: {e}") from e

    @app.post("/api/hub/download")
    async def hub_download(body: dict):
        repo = body.get("repo")
        files = body.get("files")
        if not isinstance(repo, str) or not repo.strip() or "/" not in repo:
            raise HTTPException(400, "Falta el repositorio del modelo (por ejemplo «Qwen/Qwen3-4B-GGUF»).")
        if not isinstance(files, list) or not files:
            raise HTTPException(400, "Indica al menos un archivo (.gguf) que descargar.")
        clean = []
        for f in files:
            if not isinstance(f, str) or not f.strip() or f.startswith(("/", "\\")) or ".." in Path(f).parts:
                raise HTTPException(400, "Nombre de archivo no válido.")
            clean.append(f.strip())
        if hub.find_live(repo.strip(), clean):
            raise HTTPException(409, "Esa descarga ya está en curso.")
        kind = "proyector" if all("mmproj" in Path(f).name.lower() for f in clean) else "modelo"
        return hub.start(repo.strip(), clean, kind=kind)

    @app.get("/api/hub/downloads")
    async def hub_downloads():
        return list(hub.downloads.values())

    @app.delete("/api/hub/downloads/{did}")
    async def hub_cancel(did: str):
        hub.cancel(did)
        return {"ok": True}

    # --- Archivos ---------------------------------------------------------------------
    def fa(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except FileAccessError as e:
            raise HTTPException(403, str(e)) from e

    @app.get("/api/files/roots")
    async def file_roots():
        return [str(r) for r in files.roots]

    @app.get("/api/files/list")
    async def file_list(path: str = "", hidden: bool = False):
        return fa(files.list_dir, path, hidden)

    @app.get("/api/files/read")
    async def file_read(path: str):
        return fa(files.read_text, path)

    @app.get("/api/files/search")
    async def file_search(q: str, path: str = ""):
        return await asyncio.to_thread(fa, files.search, q, path)

    @app.get("/api/files/download")
    async def file_download(path: str, inline: bool = False):
        p = fa(files.resolve, path)
        if not p.is_file():
            raise HTTPException(404, "No es un archivo")
        resp = FileResponse(p, filename=p.name, content_disposition_type="inline" if inline else "attachment")
        # Un HTML/SVG/XHTML/XML servido en línea corre en el origen de la app (con la sesión): se encierra en un
        # «sandbox» sin permisos y se impide que el navegador adivine otro tipo.
        if inline and p.suffix.lower() in (".html", ".htm", ".svg", ".xhtml", ".xml"):
            resp.headers["Content-Security-Policy"] = "sandbox; default-src 'none'"
            resp.headers["X-Content-Type-Options"] = "nosniff"
        return resp

    @app.post("/api/files/open")
    async def file_open(request: Request, body: dict):
        """Abre un archivo con su programa (Excel, Word, visor de PDF…) o muestra su carpeta. Sólo desde este mismo
        equipo: desde el móvil no tendría sentido abrir algo en la pantalla del PC."""
        host = request.client.host if request.client else ""
        # Además de venir del propio equipo, el Host tiene que ser local: si no, un sitio web puede apuntar su
        # dominio a 127.0.0.1 (DNS rebinding) y abrir archivos en la pantalla del usuario. El TestClient de
        # Starlette usa «testclient» como cliente y «testserver» como Host: se acepta sólo para las pruebas.
        host_local = local_host(request) or (request.url.hostname or "").lower() == "testserver"
        if host not in ("127.0.0.1", "::1", "localhost", "testclient") or not host_local:
            raise HTTPException(403, "Sólo se puede abrir desde el propio equipo; desde aquí, descárgalo.")
        p = fa(files.resolve, body.get("path"))
        if not p.exists():
            raise HTTPException(404, "Ese archivo ya no existe")
        reveal = bool(body.get("reveal"))
        import subprocess
        try:
            if sys.platform == "win32":
                if reveal:
                    subprocess.Popen(["explorer", "/select,", str(p)])
                else:
                    os.startfile(str(p))  # noqa: S606  (abre con el programa asociado)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", "-R", str(p)] if reveal else ["open", str(p)])
            else:
                subprocess.Popen(["xdg-open", str(p.parent if reveal else p)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as e:
            raise HTTPException(500, f"No se pudo abrir: {e}") from e
        return {"ok": True}

    # --- Navegador del agente y extensión del navegador ---------------------------------------
    @app.get("/api/browser/status")
    async def browser_status():
        """Estado del navegador del agente y de la extensión de Chrome/Edge (para Ajustes → Conectores)."""
        from . import browser as B
        return {"playwright": B.available(),
                "extension_dir": str(B.extension_dir()),
                "extension_installed": (B.extension_dir() / "manifest.json").is_file(),
                "profile": str(B.profile_dir())}

    @app.post("/api/browser/extension/open")
    async def browser_extension_open(request: Request):
        """Abre la carpeta de la extensión en el explorador (para cargarla descomprimida). Sólo desde este equipo."""
        from . import browser as B
        host = request.client.host if request.client else ""
        host_local = local_host(request) or (request.url.hostname or "").lower() == "testserver"
        if host not in ("127.0.0.1", "::1", "localhost", "testclient") or not host_local:
            raise HTTPException(403, "Sólo se puede abrir desde el propio equipo.")
        d = B.extension_dir()
        if not (d / "manifest.json").is_file():
            raise HTTPException(404, f"No se encuentra la carpeta de la extensión ({d}).")
        import subprocess
        try:
            if sys.platform == "win32":
                os.startfile(str(d))  # noqa: S606  (abre el explorador de archivos)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(d)])
            else:
                subprocess.Popen(["xdg-open", str(d)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as e:
            raise HTTPException(500, f"No se pudo abrir: {e}") from e
        return {"ok": True, "path": str(d)}

    @app.post("/api/files/upload")
    async def file_upload(request: Request, dir: str = Form(""), file: UploadFile = File(...)):
        target = fa(files.safe_child, dir, file.filename or "archivo")
        max_mb = int(cfg["upload_max_mb"] or 0)
        limit = max_mb * 1024 * 1024
        # Rechazo rápido si la petición ya declara más de lo permitido (1 MB de margen para el formulario).
        declared = request.headers.get("content-length") or ""
        if limit and declared.isdigit() and int(declared) > limit + (1 << 20):
            raise HTTPException(413, f"El archivo supera el máximo de {max_mb} MB.")
        # Se escribe en un temporal: si se pasa del tope no queda ningún archivo a medias.
        tmp: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(delete=False, dir=str(target.parent),
                                             prefix=target.name + ".", suffix=".part") as out:
                tmp = Path(out.name)
                size = 0
                while chunk := await file.read(1 << 20):
                    size += len(chunk)
                    if limit and size > limit:
                        raise HTTPException(413, f"El archivo supera el máximo de {max_mb} MB.")
                    out.write(chunk)
            os.replace(tmp, target)
        except BaseException:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
            raise
        return {"path": str(target), "name": target.name, "size": target.stat().st_size}

    @app.post("/api/files/write")
    async def file_write(body: dict):
        return fa(files.write_text, body["path"], body.get("content", ""), "ai_write")

    @app.post("/api/files/mkdir")
    async def file_mkdir(body: dict):
        p = fa(files.resolve, body["path"])
        p.mkdir(parents=True, exist_ok=True)
        return {"path": str(p)}

    @app.get("/api/files/exists")
    async def file_exists(path: str):
        try:
            p = files.resolve(path)
        except FileAccessError:
            return {"exists": False, "path": path}
        return {"exists": p.exists(), "is_dir": p.is_dir(), "path": str(p)}

    @app.post("/api/files/rename")
    async def file_rename(body: dict):
        """Renombra un archivo o carpeta dentro de las carpetas que la IA puede modificar."""
        old = fa(files.resolve, body.get("path"), "ai_write")
        name = Path(str(body.get("name") or "")).name.strip()
        if not name or name in (".", ".."):
            raise HTTPException(400, "Escribe un nombre válido")
        target = fa(files.resolve, str(old.parent / name), "ai_write")
        if target.exists() and target != old:
            raise HTTPException(409, f"Ya existe «{target.name}» en esa carpeta")
        try:
            old.rename(target)
        except OSError as e:
            raise HTTPException(400, f"No se pudo renombrar: {e}") from e
        return {"path": str(target), "name": target.name}

    @app.post("/api/files/delete")
    async def file_delete(body: dict):
        """Borra (mueve a la papelera «G3G3AI-papelera» de la carpeta, desde donde se puede recuperar)."""
        p = fa(files.resolve, body.get("path"), "ai_write")
        if any(p == r for r in files.write_roots):
            raise HTTPException(400, "No se puede borrar una carpeta de trabajo completa")
        trash = p.parent / "G3G3AI-papelera"
        dest = trash / p.name
        if dest.exists():
            dest = trash / f"{p.stem}-{time.strftime('%Y%m%d-%H%M%S')}{p.suffix}"
        try:
            trash.mkdir(parents=True, exist_ok=True)
            shutil.move(str(p), str(dest))
        except OSError as e:
            raise HTTPException(400, f"No se pudo borrar: {e}") from e
        return {"ok": True, "trash": str(dest),
                "detail": "Movido a G3G3AI-papelera: puedes recuperarlo desde el explorador de archivos."}

    # --- API compatible con OpenAI (para usar el modelo local desde otras apps) -----------------
    proxy_client = httpx.AsyncClient(timeout=httpx.Timeout(30, read=600))

    @app.api_route("/v1/{path:path}", methods=["GET", "POST"])
    async def openai_proxy(path: str, request: Request):
        if llama.state != "ready":
            return JSONResponse({"error": {"message": "No hay modelo local cargado"}}, status_code=503)
        req = proxy_client.build_request(
            request.method, f"{llama.base_url}/v1/{path}", content=await request.body(),
            headers={"content-type": request.headers.get("content-type", "application/json")},
            params=request.query_params,
        )
        r = await proxy_client.send(req, stream=True)
        return StreamingResponse(r.aiter_raw(), status_code=r.status_code,
                                 media_type=r.headers.get("content-type"), background=BackgroundTask(r.aclose))

    # --- Interfaz ---------------------------------------------------------------------
    @app.get("/")
    async def index():
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/quick")
    async def quick():
        """Ventana ligera de pregunta rápida (la abre el atajo global de la app de escritorio)."""
        return FileResponse(STATIC / "quick.html", headers={"Cache-Control": "no-cache"})

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/manifest.webmanifest")
    async def manifest():
        return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json")

    @app.get("/sw.js")
    async def sw():
        return FileResponse(STATIC / "sw.js", media_type="application/javascript")

    app.state.find_llama = find_llama_server
    return app
