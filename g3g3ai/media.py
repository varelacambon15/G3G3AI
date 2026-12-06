"""Generación de música y vídeo (trabajos largos: enviar → consultar estado → descargar).

Proveedores (todos opcionales; se eligen en Ajustes → Multimedia):
  - «replicate»: https://api.replicate.com/v1 — modelo «propietario/nombre» (modelo oficial) o
    «propietario/nombre:versión» (id de versión de 64 caracteres). Clave en `replicate_api_key`.
  - «fal»: cola de fal.ai (https://queue.fal.run/<modelo>). Clave en `fal_api_key`.
  - «local» (sólo música): un comando del usuario que recibe la descripción y escribe un archivo. Plantilla en
    `music_command` con {prompt}, {output} y {duration}; se ejecuta SIN shell (cada parte es un argumento).
El vídeo local no se genera con IA: el montaje (imágenes + audio → vídeo) se hace con FFmpeg vía `run_app`.

Las API se comprobaron en la documentación oficial (Replicate «HTTP API», fal.ai «Queue»). El formato de la
salida cambia según el modelo, así que se busca la primera URL de audio/vídeo en la respuesta.
Las claves nunca se escriben en logs ni en mensajes de error.
"""
from __future__ import annotations

import asyncio
import json
import re
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable

import httpx

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
KINDS = ("music", "video")
PROVIDERS = ("replicate", "fal", "local")
REPLICATE = "https://api.replicate.com/v1"
FAL_QUEUE = "https://queue.fal.run"
POLL = 2.0                     # segundos entre consultas de estado (los tests lo bajan)
AUDIO_EXTS = (".mp3", ".wav", ".ogg", ".flac", ".m4a", ".aac", ".opus")
VIDEO_EXTS = (".mp4", ".webm", ".mov", ".mkv", ".gif")
LABEL = {"music": "música", "video": "vídeo"}


class MediaError(Exception):
    pass


class Cancelled(MediaError):
    pass


def provider(cfg, kind: str) -> str:
    p = str(cfg[f"{kind}_provider"] or "").strip().lower()
    if kind == "video" and p == "local":
        return ""             # vídeo local = montaje con FFmpeg (run_app), no una herramienta de generación
    return p if p in PROVIDERS else ""


def available(cfg, kind: str) -> bool:
    """¿Está configurado lo necesario para generar `kind`? (las herramientas sólo se ofrecen entonces)."""
    p = provider(cfg, kind)
    if p == "replicate":
        return bool(cfg["replicate_api_key"] and cfg[f"{kind}_model"])
    if p == "fal":
        return bool(cfg["fal_api_key"] and cfg[f"{kind}_model"])
    if p == "local":
        return bool(str(cfg["music_command"] or "").strip())
    return False


def output_dir(cfg, kind: str) -> Path:
    custom = str(cfg[f"{kind}_dir"] or "").strip()
    if custom:
        p = Path(custom).expanduser()
    else:   # por defecto, dentro de la carpeta de imágenes (ya visible para el chat)
        from . import images
        p = images.output_dir(cfg) / ("musica" if kind == "music" else "videos")
    p.mkdir(parents=True, exist_ok=True)
    return p


def _target(cfg, kind: str, prompt: str, ext: str) -> Path:
    slug = re.sub(r"[^a-zA-Z0-9áéíóúñü]+", "-", prompt.lower()).strip("-")[:40] or LABEL[kind]
    base = output_dir(cfg, kind) / f"{time.strftime('%Y%m%d-%H%M%S')}-{slug}"
    out, n = base.with_suffix(ext), 2
    while out.exists():
        out, n = Path(f"{base}-{n}{ext}"), n + 1
    return out


def _extra_input(cfg, kind: str) -> dict:
    raw = str(cfg[f"{kind}_input"] or "").strip()
    if not raw:
        return {}
    try:
        v = json.loads(raw)
    except ValueError as e:
        raise MediaError(f"Los parámetros extra de {LABEL[kind]} no son JSON válido: {e}") from e
    if not isinstance(v, dict):
        raise MediaError(f"Los parámetros extra de {LABEL[kind]} deben ser un objeto JSON {{…}}.")
    return v


def build_input(cfg, kind: str, prompt: str, duration: float | None) -> dict:
    inp = {"prompt": prompt}
    if duration:
        inp["duration"] = int(duration) if float(duration).is_integer() else float(duration)
    inp.update(_extra_input(cfg, kind))          # lo que el usuario fija en Ajustes manda
    return inp


_URL_KEYS = ("video", "audio", "audio_url", "video_url", "audio_file", "output", "url", "file", "files")


def find_url(out, kind: str) -> str | None:
    """Primera URL de resultado en la salida de un modelo (str, lista u objeto con url/video/audio…)."""
    exts = VIDEO_EXTS if kind == "video" else AUDIO_EXTS
    found: list[str] = []

    def walk(v, depth=0):
        if depth > 6:
            return
        if isinstance(v, str):
            if v.startswith(("http://", "https://", "data:")):
                found.append(v)
        elif isinstance(v, list):
            for x in v:
                walk(x, depth + 1)
        elif isinstance(v, dict):
            for k in _URL_KEYS:
                if k in v:
                    walk(v[k], depth + 1)
            for k, x in v.items():
                if k not in _URL_KEYS:
                    walk(x, depth + 1)
    walk(out)
    for u in found:                               # preferir la que tenga la extensión esperada
        if urlpath_ext(u) in exts:
            return u
    return found[0] if found else None


def urlpath_ext(url: str) -> str:
    if url.startswith("data:"):
        head = url[5:url.find(",")]
        sub = head.split(";")[0].split("/")[-1]
        return "." + {"mpeg": "mp3", "x-wav": "wav", "quicktime": "mov"}.get(sub, sub)
    return Path(httpx.URL(url).path).suffix.lower()


def _clean(text: str, cfg) -> str:
    """Quita las claves de un texto de error (por si un proveedor las repite)."""
    for k in ("replicate_api_key", "fal_api_key"):
        v = str(cfg[k] or "")
        if v:
            text = text.replace(v, "***")
    return text[:400]


class Job:
    """Un trabajo: progreso (callback de texto), cancelación (threading.Event) y tiempo máximo."""

    def __init__(self, progress: Callable[[str], None] | None = None, cancel: threading.Event | None = None,
                 timeout: float = 900):
        self.progress = progress or (lambda _t: None)
        self.cancel = cancel or threading.Event()
        self.deadline = time.monotonic() + max(5.0, float(timeout))
        self.timeout = timeout
        self.last = ""

    def say(self, text: str) -> None:
        if text != self.last:
            self.last = text
            self.progress(text + "\n")

    def check(self) -> None:
        if self.cancel.is_set():
            raise Cancelled("Cancelado.")
        if time.monotonic() > self.deadline:
            raise MediaError(f"Se agotó el tiempo máximo ({int(self.timeout // 60)} min).")

    async def wait(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while True:
            self.check()
            left = end - time.monotonic()
            if left <= 0:
                return
            await asyncio.sleep(min(0.2, left))


async def _download(c: httpx.AsyncClient, url: str, dest_base: Path, headers: dict | None, kind: str) -> Path:
    ext = urlpath_ext(url)
    if ext not in AUDIO_EXTS + VIDEO_EXTS:
        ext = ".mp4" if kind == "video" else ".mp3"
    dest = dest_base.with_suffix(ext)
    if url.startswith("data:"):
        import base64
        dest.write_bytes(base64.b64decode(url.split(",", 1)[1]))
        return dest
    r = await c.get(url, headers=headers or {})
    if r.status_code >= 400:
        raise MediaError(f"No se pudo descargar el resultado (HTTP {r.status_code}).")
    dest.write_bytes(r.content)
    return dest


async def _replicate(cfg, kind, prompt, duration, job: Job, c: httpx.AsyncClient) -> tuple[str, dict, float | None]:
    model = str(cfg[f"{kind}_model"] or "").strip()
    h = {"Authorization": f"Bearer {cfg['replicate_api_key']}", "Content-Type": "application/json"}
    body = {"input": build_input(cfg, kind, prompt, duration)}
    if ":" in model:
        body["version"] = model
        url = f"{REPLICATE}/predictions"
    else:
        if model.count("/") != 1:
            raise MediaError("El modelo de Replicate se escribe «propietario/nombre» (p. ej. meta/musicgen).")
        url = f"{REPLICATE}/models/{model}/predictions"
    r = await c.post(url, headers=h, json=body)
    if r.status_code >= 400:
        raise MediaError(f"Replicate rechazó el trabajo (HTTP {r.status_code}): {_clean(r.text, cfg)}")
    pred = r.json()
    get_url = (pred.get("urls") or {}).get("get") or f"{REPLICATE}/predictions/{pred.get('id')}"
    cancel_url = (pred.get("urls") or {}).get("cancel") or f"{REPLICATE}/predictions/{pred.get('id')}/cancel"
    t0 = time.monotonic()
    try:
        while pred.get("status") not in ("succeeded", "failed", "canceled"):
            job.say(f"Replicate: {'en cola' if pred.get('status') == 'starting' else 'generando'}… "
                    f"({int(time.monotonic() - t0)} s)")
            await job.wait(POLL)
            r = await c.get(get_url, headers=h)
            if r.status_code >= 400:
                raise MediaError(f"Replicate: error al consultar el estado (HTTP {r.status_code}).")
            pred = r.json()
    except (Cancelled, MediaError):
        try:
            await c.post(cancel_url, headers=h)
        except httpx.HTTPError:
            pass
        raise
    if pred.get("status") != "succeeded":
        raise MediaError(f"Replicate: el trabajo terminó como «{pred.get('status')}»: "
                         f"{_clean(str(pred.get('error') or 'sin detalle'), cfg)}")
    url = find_url(pred.get("output"), kind)
    if not url:
        raise MediaError("Replicate terminó pero no devolvió ningún archivo.")
    secs = (pred.get("metrics") or {}).get("predict_time")
    return url, {"Authorization": h["Authorization"]}, secs


async def _fal(cfg, kind, prompt, duration, job: Job, c: httpx.AsyncClient) -> tuple[str, dict, float | None]:
    model = str(cfg[f"{kind}_model"] or "").strip().strip("/")
    if "/" not in model:
        raise MediaError("El modelo de fal.ai se escribe como en su web (p. ej. fal-ai/stable-audio).")
    h = {"Authorization": f"Key {cfg['fal_api_key']}", "Content-Type": "application/json"}
    r = await c.post(f"{FAL_QUEUE}/{model}", headers=h, json=build_input(cfg, kind, prompt, duration))
    if r.status_code >= 400:
        raise MediaError(f"fal.ai rechazó el trabajo (HTTP {r.status_code}): {_clean(r.text, cfg)}")
    sub = r.json()
    rid = sub.get("request_id") or ""
    app = "/".join(model.split("/")[:2])          # las URL de estado usan sólo propietario/app
    status_url = sub.get("status_url") or f"{FAL_QUEUE}/{app}/requests/{rid}/status"
    response_url = sub.get("response_url") or f"{FAL_QUEUE}/{app}/requests/{rid}"
    cancel_url = sub.get("cancel_url") or f"{FAL_QUEUE}/{app}/requests/{rid}/cancel"
    t0 = time.monotonic()
    st: dict = {}
    try:
        while True:
            r = await c.get(status_url, headers=h)
            if r.status_code >= 400:
                raise MediaError(f"fal.ai: error al consultar el estado (HTTP {r.status_code}).")
            st = r.json()
            s = st.get("status")
            if st.get("error"):
                raise MediaError(f"fal.ai: {_clean(str(st.get('error')), cfg)}")
            if s == "COMPLETED":
                break
            pos = st.get("queue_position")
            job.say("fal.ai: " + (f"en cola (posición {pos})" if s == "IN_QUEUE" and pos is not None
                                  else "en cola" if s == "IN_QUEUE" else "generando")
                    + f"… ({int(time.monotonic() - t0)} s)")
            await job.wait(POLL)
    except (Cancelled, MediaError):
        try:
            await c.put(cancel_url, headers=h)
        except httpx.HTTPError:
            pass
        raise
    r = await c.get(response_url, headers=h)
    if r.status_code >= 400:
        raise MediaError(f"fal.ai: no se pudo leer el resultado (HTTP {r.status_code}): {_clean(r.text, cfg)}")
    url = find_url(r.json(), kind)
    if not url:
        raise MediaError("fal.ai terminó pero no devolvió ningún archivo.")
    secs = (st.get("metrics") or {}).get("inference_time")
    return url, {}, secs                           # los archivos de fal.media son públicos (caducan)


def local_command(cfg, prompt: str, output: Path, duration: float | None) -> list[str]:
    tpl = str(cfg["music_command"] or "").strip()
    if not tpl:
        raise MediaError("Falta el comando de música local (Ajustes → Multimedia → Música).")
    parts = shlex.split(tpl, posix=sys.platform != "win32")
    if not parts:
        raise MediaError("El comando de música local está vacío.")
    vals = {"prompt": prompt, "output": str(output), "duration": str(int(duration or 10))}
    # Cada marcador se sustituye DENTRO de su argumento: la descripción nunca se interpreta como comando.
    out = [re.sub(r"\{(prompt|output|duration)\}", lambda m: vals[m.group(1)], p.strip('"')) for p in parts]
    if "{output}" not in tpl:
        raise MediaError("El comando de música local debe incluir {output} (ruta del archivo que escribe).")
    return out


def _run_local(cfg, prompt: str, duration: float | None, job: Job) -> Path:
    out = _target(cfg, "music", prompt, ".wav")
    argv = local_command(cfg, prompt, out, duration)
    job.say("Generando música en este equipo…")
    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=NO_WINDOW,
                            text=True, errors="replace")
    lines: list[str] = []

    def reader():
        assert proc.stdout
        for line in proc.stdout:
            lines.append(line)
    t = threading.Thread(target=reader, daemon=True)
    t.start()
    try:
        while proc.poll() is None:
            try:
                job.check()
            except MediaError:
                _kill(proc)
                raise
            time.sleep(0.2)
    finally:
        t.join(2)
    produced = out if out.exists() else next((p for p in sorted(out.parent.glob(out.stem + ".*"))
                                               if p.suffix.lower() in AUDIO_EXTS), None)
    if proc.returncode != 0 or not produced:
        tail = "".join(lines[-8:]).strip()
        raise MediaError(f"El comando de música falló (código {proc.returncode})" + (f":\n{tail}" if tail else "."))
    return produced


def _kill(proc: subprocess.Popen) -> None:
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True,
                           creationflags=NO_WINDOW, timeout=10)
        else:
            proc.kill()
    except (OSError, subprocess.SubprocessError):
        pass


async def generate(cfg, kind: str, prompt: str, duration: float | None = None,
                   progress: Callable[[str], None] | None = None, cancel: threading.Event | None = None,
                   transport: httpx.AsyncBaseTransport | None = None) -> dict:
    """Genera `kind` («music» | «video»). Devuelve {"path", "seconds", "provider", "model"}."""
    if kind not in KINDS:
        raise MediaError(f"Tipo desconocido: {kind}")
    prompt = (prompt or "").strip()
    if not prompt:
        raise MediaError(f"Falta la descripción de la {LABEL[kind]}." if kind == "music"
                         else "Falta la descripción del vídeo.")
    p = provider(cfg, kind)
    if not p or not available(cfg, kind):
        raise MediaError(f"No hay proveedor de {LABEL[kind]} configurado (Ajustes → Multimedia).")
    if duration is not None:
        try:
            duration = max(1.0, min(float(duration), 600.0))
        except (TypeError, ValueError):
            duration = None
    timeout = float(cfg["media_timeout_min"] or 15) * 60
    job = Job(progress, cancel, timeout)
    if p == "local":
        path = await asyncio.to_thread(_run_local, cfg, prompt, duration, job)
        return {"path": str(path), "seconds": None, "provider": "local", "model": ""}
    async with httpx.AsyncClient(timeout=httpx.Timeout(30, read=120), follow_redirects=True,
                                 transport=transport) as c:
        try:
            fn = _replicate if p == "replicate" else _fal
            url, dl_headers, secs = await fn(cfg, kind, prompt, duration, job, c)
            job.say("Descargando el resultado…")
            base = _target(cfg, kind, prompt, ".tmp").with_suffix("")
            path = await _download(c, url, base, dl_headers, kind)
        except httpx.HTTPError as e:
            raise MediaError(f"Error de red con {p}: {type(e).__name__}") from e
    return {"path": str(path), "seconds": secs, "provider": p, "model": str(cfg[f"{kind}_model"] or "")}
