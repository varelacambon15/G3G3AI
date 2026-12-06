"""Búsqueda y descarga de modelos GGUF desde Hugging Face."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
import uuid
from pathlib import Path

import httpx

from .config import DATA_DIR

HF = "https://huggingface.co"
SPLIT_RE = re.compile(r"^(.*)-(\d{5})-of-(\d{5})\.gguf$")
log = logging.getLogger("g3g3ai.hub")
DOWNLOAD_DIR = DATA_DIR / "downloads"
RETRY_DELAYS = (5, 15, 45)


def _is_gguf(path: Path) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(4) == b"GGUF"
    except OSError:
        return False


def _hash_file(path: Path, sha) -> None:
    with open(path, "rb") as src:
        for chunk in iter(lambda: src.read(1 << 20), b""):
            sha.update(chunk)


def _sha_matches(path: Path, expected: str) -> bool:
    sha = hashlib.sha256()
    _hash_file(path, sha)
    return sha.hexdigest().lower() == expected.lower()


def _headers(token: str | None) -> dict:
    h = {"User-Agent": "g3g3ai/0.1"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


# --- Análisis de nombres y etiquetas de modelos ------------------------------------------------
MOE_RE = re.compile(r"(\d+(?:\.\d+)?)[bB][-_.]?[aA](\d+(?:\.\d+)?)[bB]")          # 30B-A3B
EXPERTS_RE = re.compile(r"(\d+)x(\d+(?:\.\d+)?)[bB](?![a-z])")                       # 8x7B
SIZE_RE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*[bB](?![a-zA-Z])")                  # 4B, 0.6B, 8b
CAPS = {
    "vision": re.compile(r"(\bvl\b|-vl|vision|llava|pixtral|minicpm-v|gemma-?3(?!.*\b1b\b)|gemma-?4|"
                         r"moondream|smolvlm|internvl|image-text)", re.I),
    "code": re.compile(r"(coder|codestral|devstral|starcoder|codegemma|codellama|\bcode\b)", re.I),
    "reasoning": re.compile(r"(\br1\b|-r1|reason|think|qwq|magistral|\bo1\b)", re.I),
    "image": re.compile(r"(stable-?diffusion|sd-?turbo|sdxl|sd3|\bflux\b|sd1\.5|sd-?1)", re.I),
}
Q4_GB_PER_B = 0.6  # Q4_K_M ≈ 4,8 bits por parámetro
# Tamaño aproximado (GB por mil millones de parámetros) según la cuantización del archivo.
QUANT_GB_PER_B = {"Q8": 1.08, "Q6": 0.85, "Q5": 0.72, "Q4": 0.6, "Q3": 0.44, "Q2": 0.34,
                  "F16": 2.1, "BF16": 2.1, "F32": 4.2}


def gb_per_billion(filename: str) -> float:
    """GB por mil millones de parámetros para la cuantización que aparezca en el nombre (Q4 por defecto)."""
    q = quant_of(filename)
    for prefix, factor in QUANT_GB_PER_B.items():
        if q.startswith(prefix):
            return factor
    return Q4_GB_PER_B


def analyze(repo_id: str, tags=(), pipeline: str | None = None) -> dict:
    """Tamaño (en miles de millones de parámetros), MoE y capacidades a partir del nombre y las etiquetas."""
    name = repo_id.split("/")[-1]
    text = " ".join([name, pipeline or "", *[t for t in tags if ":" not in t]])
    params = active = None
    moe = False
    if (m := MOE_RE.search(name)):
        params, active, moe = float(m.group(1)), float(m.group(2)), True
    elif (m := EXPERTS_RE.search(name)):
        params, moe = round(int(m.group(1)) * float(m.group(2)) * 0.8, 1), True
    else:
        sizes = [float(x) for x in SIZE_RE.findall(name) if 0.05 <= float(x) <= 1000]
        params = sizes[0] if sizes else None
    caps = [k for k, rx in CAPS.items() if rx.search(text)]
    if pipeline == "image-text-to-text" and "vision" not in caps:
        caps.append("vision")
    factor = gb_per_billion(name)
    return {"params": params, "active": active, "moe": moe, "caps": caps,
            "est_gb": round(params * factor + 0.3, 1) if params and "image" not in caps else None}


QUANT_INFO = [  # (prefijo, descripción, nivel de calidad 1-6)
    ("F32", "Original sin comprimir (enorme)", 6), ("BF16", "Original (enorme)", 6), ("F16", "Original (enorme)", 6),
    ("Q8", "Casi sin pérdida, grande", 5), ("Q6", "Muy alta calidad", 5), ("Q5", "Alta calidad", 4),
    ("Q4_K_M", "Equilibrio recomendado", 3), ("IQ4", "Buena calidad, algo más pequeño", 3),
    ("Q4", "Buena calidad, algo más pequeño", 3), ("IQ3", "Pequeño, pierde algo de calidad", 2),
    ("Q3", "Pequeño, pierde algo de calidad", 2), ("IQ2", "Mínimo: calidad baja", 1), ("Q2", "Mínimo: calidad baja", 1),
    ("IQ1", "Mínimo: calidad muy baja", 1),
]


def quant_info(quant: str) -> tuple[str, int]:
    q = (quant or "").upper()
    for prefix, label, level in QUANT_INFO:
        if q.startswith(prefix):
            return label, level
    return "", 0


def quant_of(filename: str) -> str:
    m = re.search(r"(IQ\d_\w+|Q\d_K_[SML]|Q\d_K|Q\d_\d|Q\d|F16|BF16|F32)", filename, re.I)
    return m.group(1).upper() if m else ""


class Hub:
    def __init__(self, cfg):
        self.cfg = cfg
        self.downloads: dict[str, dict] = {}
        self._tasks: dict[str, asyncio.Task] = {}
        self.on_complete = None      # la app de escritorio lo usa para el aviso nativo
        self._local_cache: tuple[tuple, float, list[dict]] | None = None

    @property
    def models_dir(self) -> Path:
        p = Path(self.cfg["models_dir"]).expanduser()
        p.mkdir(parents=True, exist_ok=True)
        return p

    # Búsqueda -----------------------------------------------------------------
    SORTS = {"downloads": "downloads", "likes": "likes", "updated": "lastModified", "trending": "trendingScore"}

    async def _list_models(self, query: str, sort: str, limit: int) -> list[dict]:
        base = [("search", query), ("filter", "gguf"), ("sort", self.SORTS.get(sort, "downloads")),
                ("direction", "-1"), ("limit", str(limit))]
        expand = [("expand[]", f) for f in ("downloads", "likes", "lastModified", "tags", "pipeline_tag", "trendingScore")]
        async with httpx.AsyncClient(timeout=20, headers=_headers(self.cfg["hf_token"])) as c:
            r = await c.get(f"{HF}/api/models", params=base + expand)
            if r.status_code == 400:  # por si la API no acepta «expand»: búsqueda básica
                r = await c.get(f"{HF}/api/models", params=base)
            r.raise_for_status()
        return r.json()

    async def search(self, query: str, sort: str = "downloads", limit: int = 60) -> list[dict]:
        local = {m["repo"] for m in await asyncio.to_thread(self.local_models)}
        out = []
        for m in await self._list_models(query, sort, limit):
            rid = m.get("id") or m.get("modelId")
            if not rid:
                continue
            info = analyze(rid, m.get("tags") or [], m.get("pipeline_tag"))
            out.append({"id": rid, "author": rid.split("/")[0], "name": rid.split("/")[-1],
                        "downloads": m.get("downloads", 0), "likes": m.get("likes", 0),
                        "updated": m.get("lastModified"), "trending": m.get("trendingScore"),
                        "pipeline": m.get("pipeline_tag"), "downloaded": rid in local,
                        "url": f"{HF}/{rid}", **info})
        return out

    async def files(self, repo: str) -> list[dict]:
        async with httpx.AsyncClient(timeout=20, headers=_headers(self.cfg["hf_token"])) as c:
            r = await c.get(f"{HF}/api/models/{repo}/tree/main", params={"recursive": "true"})
            r.raise_for_status()
        groups: dict[str, dict] = {}
        for f in r.json():
            path = f.get("path", "")
            if f.get("type") != "file" or not path.lower().endswith(".gguf"):
                continue
            size = (f.get("lfs") or {}).get("size") or f.get("size") or 0
            m = SPLIT_RE.match(path)
            key = m.group(1) + ".gguf" if m else path
            g = groups.setdefault(key, {"name": key, "files": [], "size": 0, "quant": quant_of(key)})
            g["files"].append(path)
            g["size"] += size
        out = sorted(groups.values(), key=lambda g: g["size"])
        dest = self.models_dir / repo.replace("/", "__")
        for g in out:
            g["files"].sort()
            g["mmproj"] = "mmproj" in g["name"].lower()
            g["quality"], g["level"] = quant_info(g["quant"]) if not g["mmproj"] else ("Proyector de visión", 0)
            g["downloaded"] = all((dest / Path(f).name).exists() for f in g["files"])
            g["partial"] = (not g["downloaded"] and
                            any((dest / (Path(f).name + ".part")).exists() for f in g["files"]))
        return out

    # Descargas ----------------------------------------------------------------
    def find_live(self, repo: str, files: list[str]) -> dict | None:
        """Descarga viva que ya toca alguno de estos archivos (para no duplicarla)."""
        wanted = set(files or [])
        for d in self.downloads.values():
            if d.get("status") in ("pending", "downloading", "retrying") and d.get("repo") == repo \
                    and wanted & set(d.get("files") or []):
                return d
        return None

    def start(self, repo: str, files: list[str], kind: str = "modelo") -> dict:
        if not repo or not files:
            raise ValueError("Falta el repositorio o los archivos que descargar.")
        existing = self.find_live(repo, files)
        if existing is not None:
            existing["reused"] = True
            return existing
        did = uuid.uuid4().hex[:10]
        dest_dir = self.models_dir / repo.replace("/", "__")
        d = {
            "id": did, "repo": repo, "files": list(files), "kind": kind,
            "dest": str(dest_dir / Path(files[0]).name),
            "total": 0, "done": 0, "speed": 0.0, "status": "pending", "error": None, "started": time.time(),
        }
        self.downloads[did] = d
        self._persist(d, dest_dir)
        self._tasks[did] = asyncio.create_task(self._run(d, dest_dir))
        return d

    # Descargas persistentes: un JSON junto a la carpeta de modelos permite reanudarlas al arrancar.
    @staticmethod
    def _persist_path(did: str) -> Path:
        return DOWNLOAD_DIR / f"{did}.json"

    def _persist(self, d: dict, dest_dir: Path) -> None:
        try:
            DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
            self._persist_path(d["id"]).write_text(json.dumps({
                "id": d["id"], "repo": d["repo"], "files": d["files"], "kind": d.get("kind") or "modelo",
                "dest_dir": str(dest_dir), "started": d.get("started") or time.time(),
            }, ensure_ascii=False), encoding="utf-8")
        except OSError:
            log.debug("Hub: no se pudo guardar el estado de la descarga", exc_info=True)

    def _forget(self, did: str) -> None:
        try:
            self._persist_path(did).unlink(missing_ok=True)
        except OSError:
            pass

    def resume(self) -> int:
        """Relanza las descargas que quedaron a medias (tras reiniciar la app)."""
        if not DOWNLOAD_DIR.is_dir():
            return 0
        n = 0
        for path in sorted(DOWNLOAD_DIR.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                repo, files = str(data.get("repo") or ""), [str(f) for f in (data.get("files") or [])]
            except (OSError, ValueError):
                repo, files = "", []
            if not repo or not files:
                path.unlink(missing_ok=True)
                continue
            self.start(repo, files, kind=str(data.get("kind") or "modelo"))
            path.unlink(missing_ok=True)  # el estado se reescribe con el id nuevo
            n += 1
        return n

    async def _run(self, d: dict, dest_dir: Path):
        dest_dir.mkdir(parents=True, exist_ok=True)
        d["status"] = "downloading"
        attempt = 0
        while True:
            try:
                await self._download_all(d, dest_dir)
                d["status"], d["error"] = "done", None
                self._forget(d["id"])
                self._notify_complete(d)
                return
            except asyncio.CancelledError:
                d["status"] = "cancelled"
                self._forget(d["id"])
                raise
            except Exception as e:  # noqa: BLE001
                msg = self._translate_error(e)
                if attempt < len(RETRY_DELAYS):
                    delay = RETRY_DELAYS[attempt]
                    attempt += 1
                    d["status"], d["error"], d["retry_in"] = "retrying", msg, delay
                    log.warning("Hub: fallo de descarga de %s (intento %s/4): %s", d["repo"], attempt, msg)
                    await asyncio.sleep(delay)
                    d["status"], d["retry_in"] = "downloading", 0
                    continue
                d["status"], d["error"] = "error", msg
                self._forget(d["id"])
                self._notify_complete(d)
                log.warning("Hub: falló la descarga de %s: %s", d["repo"], msg[:300])
                return

    async def _download_all(self, d: dict, dest_dir: Path) -> None:
        d["done"], d["total"] = 0, 0
        async with httpx.AsyncClient(timeout=httpx.Timeout(30, read=120), follow_redirects=True,
                                     headers=_headers(self.cfg["hf_token"])) as c:
            sizes: dict[str, int | None] = {}
            for f in d["files"]:
                r = await c.head(f"{HF}/{d['repo']}/resolve/main/{f}")
                size = int(r.headers.get("content-length") or r.headers.get("x-linked-size") or 0)
                sizes[f] = size or None  # sin tamaño publicado no se puede validar por longitud
                d["total"] += size or 0
            hashes = await self._remote_hashes(c, d["repo"])
            for f in d["files"]:
                await self._download_one(c, d, f, dest_dir / Path(f).name, hashes.get(f), sizes.get(f))

    @staticmethod
    def _translate_error(e: Exception) -> str:
        """Mensajes en español para los fallos habituales de red (antes se veía el texto crudo en inglés)."""
        if isinstance(e, httpx.HTTPStatusError):
            code = e.response.status_code
            if code in (401, 403):
                return "Este modelo necesita un token de Hugging Face (Ajustes → Hugging Face)."
            if code == 404:
                return "Ese archivo ya no está en el repositorio de Hugging Face."
            if code == 429:
                return "Hugging Face ha limitado las descargas desde tu conexión; espera unos minutos."
            return f"Hugging Face respondió con un error {code}."
        if isinstance(e, httpx.TransportError):
            return "Se cortó la conexión con Hugging Face; la descarga continúa donde estaba."
        if isinstance(e, OSError):
            return f"No se pudo escribir el archivo en el disco: {e.strerror or e}"
        return str(e) or type(e).__name__

    def _notify_complete(self, d: dict) -> None:
        cb = self.on_complete
        if not callable(cb):
            return
        try:
            cb(d)
        except Exception:  # noqa: BLE001  (un aviso no debe romper la descarga)
            log.debug("Hub: falló el aviso de descarga", exc_info=True)

    async def _remote_hashes(self, c: httpx.AsyncClient, repo: str) -> dict[str, str]:
        """SHA-256 que publica Hugging Face para los archivos LFS (vacío si no lo da: se descarga igual)."""
        try:
            r = await c.get(f"{HF}/api/models/{repo}/tree/main", params={"recursive": "true"})
            r.raise_for_status()
            out = {}
            for f in r.json():
                lfs = f.get("lfs") or {}
                digest = str(lfs.get("sha256") or lfs.get("oid") or "")
                if digest.startswith("sha256:"):
                    digest = digest[7:]
                if digest and f.get("path"):
                    out[f["path"]] = digest
            return out
        except Exception:  # noqa: BLE001  (sin hashes no se puede verificar, pero no se impide la descarga)
            return {}

    async def _download_one(self, c: httpx.AsyncClient, d: dict, f: str, target: Path,
                            expected: str | None = None, size: int | None = None):
        part = target.with_name(target.name + ".part")
        if target.exists():
            have = target.stat().st_size
            good_magic = await asyncio.to_thread(_is_gguf, target)
            fits = size is None or have == size
            if good_magic and fits:
                if expected and not await asyncio.to_thread(_sha_matches, target, expected):
                    target.unlink(missing_ok=True)
                else:
                    d["done"] += have
                    return
            elif not good_magic or (size is not None and have > size):
                target.unlink(missing_ok=True)
            elif part.exists() and part.stat().st_size >= have:
                target.unlink(missing_ok=True)  # ya hay un .part igual o más avanzado
            else:
                target.replace(part)
        have = part.stat().st_size if part.exists() else 0
        headers = {"Range": f"bytes={have}-"} if have else {}
        url = f"{HF}/{d['repo']}/resolve/main/{f}"
        sha = hashlib.sha256()

        def check() -> None:
            """Compara con el hash publicado; si no coincide, borra el archivo para poder reintentarlo."""
            if expected and sha.hexdigest().lower() != expected.lower():
                target.unlink(missing_ok=True)
                part.unlink(missing_ok=True)
                raise ValueError("El archivo descargado está dañado (hash distinto). Vuelve a descargarlo.")

        async with c.stream("GET", url, headers=headers) as r:
            if r.status_code == 416:  # ya completo
                if expected:
                    await asyncio.to_thread(_hash_file, part, sha)
                part.rename(target)
                check()
                d["done"] += have
                return
            r.raise_for_status()
            if have and r.status_code != 206:
                have = 0  # el servidor no admite reanudar
            if have and expected:  # el hash debe cubrir el archivo entero: recalcula lo ya descargado
                await asyncio.to_thread(_hash_file, part, sha)
            d["done"] += have
            t0, b0 = time.time(), d["done"]
            with open(part, "ab" if have else "wb") as out:
                async for chunk in r.aiter_bytes(1 << 20):
                    out.write(chunk)
                    if expected:
                        sha.update(chunk)  # sin hash publicado no se gasta CPU en hashear 18 GB
                    d["done"] += len(chunk)
                    dt = time.time() - t0
                    if dt > 1:
                        d["speed"] = (d["done"] - b0) / dt
                        t0, b0 = time.time(), d["done"]
        part.rename(target)
        check()
        if size is not None and target.stat().st_size != size:
            raise ValueError("La descarga quedó incompleta; se reanudará donde estaba.")

    def cancel(self, did: str) -> None:
        t = self._tasks.get(did)
        if t and not t.done():
            t.cancel()
        elif did in self.downloads:
            del self.downloads[did]

    # Modelos locales -------------------------------------------------------------
    def _signature(self) -> tuple:
        """Firma barata del contenido de la carpeta de modelos (caché de `local_models`)."""
        base = self.models_dir
        try:
            dirs = [base] + [p for p in base.iterdir() if p.is_dir()]
            return tuple(sorted((str(p), p.stat().st_mtime_ns) for p in dirs))
        except OSError:
            return ()

    def local_models(self) -> list[dict]:
        sig = self._signature()
        now = time.time()
        if self._local_cache and self._local_cache[0] == sig and now - self._local_cache[1] < 5:
            return [dict(m) for m in self._local_cache[2]]
        out = []
        for p in sorted(self.models_dir.rglob("*.gguf")):
            m = SPLIT_RE.match(p.name)
            if m and m.group(2) != "00001":
                continue  # sólo mostramos la primera parte de modelos divididos
            size = p.stat().st_size
            if m:
                size = sum(x.stat().st_size for x in p.parent.glob(f"{m.group(1)}-*-of-{m.group(3)}.gguf"))
            rel = p.relative_to(self.models_dir)
            is_mmproj = "mmproj" in p.name.lower()
            out.append({
                "name": p.name, "path": str(p), "size": size,
                "repo": rel.parts[0].replace("__", "/") if len(rel.parts) > 1 else "",
                "quant": quant_of(p.name), "mmproj": is_mmproj,
                "vision": not is_mmproj and any(p.parent.glob("*mmproj*.gguf")),
                "partial": False,
            })
        for part in sorted(self.models_dir.rglob("*.gguf.part")):
            target = part.with_name(part.name[:-5])
            if target.exists():
                continue
            rel = part.relative_to(self.models_dir)
            out.append({
                "name": target.name, "path": str(target), "size": part.stat().st_size,
                "repo": rel.parts[0].replace("__", "/") if len(rel.parts) > 1 else "",
                "quant": quant_of(target.name), "mmproj": "mmproj" in target.name.lower(),
                "vision": False, "partial": True,
            })
        self._local_cache = (sig, now, [dict(m) for m in out])
        return out

    def delete_local(self, path: str) -> None:
        p = Path(path).resolve()
        if not p.is_relative_to(self.models_dir.resolve()) or p.suffix != ".gguf":
            raise ValueError("Ruta no válida")
        m = SPLIT_RE.match(p.name)
        targets = list(p.parent.glob(f"{m.group(1)}-*-of-{m.group(3)}.gguf")) if m else [p]
        for t in targets:
            t.unlink(missing_ok=True)
            t.with_name(t.name + ".part").unlink(missing_ok=True)
        try:
            p.parent.rmdir()  # borra la carpeta si quedó vacía
        except OSError:
            pass
