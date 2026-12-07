"""Catálogo de modelos recomendados: incluido en el paquete y actualizable desde GitHub.

El catálogo es un JSON pequeño (`g3g3ai/model_catalog.json`) con los modelos que la app
ofrece con un clic. Se puede actualizar sin sacar versión: como mucho una vez al día se
descarga la copia del repositorio del proyecto y se usa si su esquema es válido y su
`version` no es menor que la incluida. Si la descarga falla, manda la copia local.

`load()` devuelve siempre un catálogo válido (nunca lanza): el incluido, la última copia
descargada o, en el peor caso, una lista mínima de emergencia.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path

import httpx

from .config import DATA_DIR

log = logging.getLogger("g3g3ai.model_catalog")

CATALOG_FILE = Path(__file__).with_name("model_catalog.json")
CACHE_FILE = DATA_DIR / "model_catalog_cache.json"
CHECK_EVERY = 24 * 3600          # una descarga al día como mucho
TIMEOUT = 5.0                    # no debe retrasar la interfaz

# Campos obligatorios de cada modelo del catálogo.
REQUIRED = ("id", "name", "repo", "file", "bytes", "gb", "params", "family", "license",
            "caps", "languages", "released", "why", "min_ram_gb", "tier", "rank")

# Catálogo mínimo por si el JSON incluido falta o está dañado (la app sigue funcionando).
FALLBACK = {
    "version": 0,
    "updated": "",
    "models": [
        {"id": "gemma4-e2b", "name": "Gemma 4 E2B · ve imágenes", "repo": "unsloth/gemma-4-E2B-it-GGUF",
         "file": "gemma-4-E2B-it-Q4_K_M.gguf", "bytes": 3106738272, "mmproj": "mmproj-F16.gguf",
         "gb": 2.89, "params": 2.0, "active": None, "moe": False, "family": "gemma",
         "license": "Apache 2.0", "caps": ["chat", "tools", "vision"], "languages": ["es", "en"],
         "released": "2026-04-01", "why": "El más ligero con visión.", "min_ram_gb": 6,
         "tier": "4b", "rank": 4.6, "default": True},
    ],
}

_state: dict = {"included": None, "catalog": None, "source": "included", "checked": 0.0, "error": ""}
_refresh_lock = threading.Lock()


def remote_url() -> str:
    """URL de la copia remota del catálogo (rama `main` del repositorio del updater)."""
    try:
        from .updater import REPO
    except Exception:  # noqa: BLE001  (sin updater se usa el repositorio conocido)
        REPO = "varelacambon15/G3G3AI"
    return f"https://raw.githubusercontent.com/{REPO}/main/g3g3ai/model_catalog.json"


def validate(data) -> bool:
    """¿Tiene el esquema mínimo que la app necesita para usar el catálogo?"""
    if not isinstance(data, dict):
        return False
    version = data.get("version")
    if not isinstance(version, int) or version < 1:
        return False
    if not isinstance(data.get("updated"), str) or not data["updated"].strip():
        return False
    models = data.get("models")
    if not isinstance(models, list) or not models:
        return False
    seen: set[str] = set()
    for m in models:
        if not isinstance(m, dict) or any(k not in m for k in REQUIRED):
            return False
        if not isinstance(m["id"], str) or not m["id"] or m["id"] in seen:
            return False
        seen.add(m["id"])
        if not isinstance(m["repo"], str) or "/" not in m["repo"]:
            return False
        if not isinstance(m["file"], str) or not m["file"].lower().endswith(".gguf"):
            return False
        if not isinstance(m["bytes"], int) or m["bytes"] <= 0:
            return False
        if not isinstance(m["gb"], (int, float)) or m["gb"] <= 0:
            return False
        if not isinstance(m["caps"], list) or not all(isinstance(c, str) for c in m["caps"]):
            return False
        if not isinstance(m["languages"], list):
            return False
        if m.get("tier") is not None and not isinstance(m["tier"], str):
            return False
        if m.get("files") is not None and (not isinstance(m["files"], list)
                                           or not all(isinstance(f, str) for f in m["files"])):
            return False
    return True


def _read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _included() -> dict:
    if _state["included"] is None:
        data = _read_json(CATALOG_FILE)
        _state["included"] = data if validate(data) else dict(FALLBACK)
        if data is not None and not validate(data):
            log.warning("Catálogo incluido inválido: se usa el de emergencia")
    return _state["included"]


def _cached() -> tuple[dict | None, float]:
    data = _read_json(CACHE_FILE)
    if not isinstance(data, dict):
        return None, 0.0
    catalog = data.get("catalog")
    checked = data.get("checked")
    if not validate(catalog):
        return None, 0.0
    return catalog, float(checked or 0)


def _save_cache(catalog: dict, checked: float) -> None:
    try:
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        CACHE_FILE.write_text(json.dumps({"checked": checked, "catalog": catalog}, ensure_ascii=False),
                              encoding="utf-8")
    except OSError:
        log.debug("No se pudo guardar la copia del catálogo", exc_info=True)


def _pick_best() -> dict:
    """El catálogo válido más nuevo entre el incluido y la copia descargada."""
    included = _included()
    cached, checked = _cached()
    if cached and cached["version"] >= included["version"]:
        _state.update(catalog=cached, source="cache", checked=checked)
        return cached
    _state.update(catalog=included, source="included", checked=0.0)
    return included


def load() -> dict:
    """Catálogo que debe usar la app ahora mismo (incluido, copia descargada o emergencia)."""
    if _state["catalog"] is None:
        _pick_best()
    return _state["catalog"]


def info() -> dict:
    """Datos para la interfaz: versión, fecha de actualización y origen."""
    cat = load()
    return {"version": cat.get("version"), "updated": cat.get("updated"), "source": _state.get("source"),
            "checked": _state.get("checked") or 0, "error": _state.get("error") or "",
            "url": remote_url(), "count": len(cat.get("models") or [])}


def _fetch(url: str) -> dict:
    """Descarga el catálogo remoto (función aparte para poder simularla en los tests)."""
    r = httpx.get(url, timeout=TIMEOUT, follow_redirects=True, headers={"User-Agent": "g3g3ai/0.1"})
    r.raise_for_status()
    return r.json()


def refresh(force: bool = False) -> dict:
    """Intenta actualizar el catálogo remoto (como mucho una vez al día).

    Nunca lanza y nunca bloquea más de `TIMEOUT` segundos. Devuelve el catálogo que hay
    que usar y, en `error`, el motivo si la descarga no sirvió.
    """
    best = _pick_best()
    cached, checked = _cached()
    now = time.time()
    if not force and ((cached is not None and now - checked < CHECK_EVERY)
                      or (_state.get("checked") and now - _state["checked"] < CHECK_EVERY)):
        return best
    if not _refresh_lock.acquire(blocking=False):
        return best  # ya hay otra comprobación en marcha: no se descarga dos veces
    try:
        url = remote_url()
        error = ""
        try:
            remote = _fetch(url)
        except Exception as e:  # noqa: BLE001  (red, JSON, HTTP: siempre se sigue con el incluido)
            remote, error = None, str(e) or type(e).__name__
        if remote is not None:
            if not validate(remote):
                error = "El catálogo remoto no tiene un esquema válido."
            elif remote["version"] < _included()["version"]:
                error = "El catálogo remoto es más antiguo que el incluido."
            else:
                _state.update(catalog=remote, source="remote", error="", checked=now)
                _save_cache(remote, now)
                return remote
        _state["error"] = error
        _save_cache(best, now)  # marca la comprobación aunque falle: no reintentar hasta mañana
        _state["catalog"], _state["checked"] = best, now
        return best
    finally:
        _refresh_lock.release()


def get(model_id: str) -> dict | None:
    """Un modelo del catálogo por su identificador (o None si no está)."""
    return next((m for m in load().get("models", []) if m.get("id") == model_id), None)


def by_tier(tier: str) -> list[dict]:
    """Modelos asignados a un nivel de memoria («4b», «8b», «14b», «moe»…)."""
    return [m for m in load().get("models", []) if m.get("tier") == tier]
