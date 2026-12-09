"""Plantillas de tareas programadas: incluidas (solo lectura) y del usuario (CRUD)."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from .config import DATA_DIR

# Carpeta de plantillas incluidas (solo lectura)
INCLUDED_DIR = Path(__file__).parent / "automation_templates"
# Carpeta de plantillas del usuario (CRUD)
USER_DIR = DATA_DIR / "task_templates"
# Índice de borrados {id: momento} para la sincronización: delete() no tiene acceso a la base de datos
# (las lápidas SQLite de sync.py), así que se registra aquí y sync.py lo exporta/aplica.
TOMBSTONES_FILE = DATA_DIR / "task_templates_tombstones.json"

# Validaciones
VALID_KINDS = {"daily", "interval"}
VALID_WHAT = {"read", "create", "edit", "editcmd"}
VALID_FIELD_TYPES = {"text", "folder", "list", "number"}


class TemplateError(Exception):
    """Error al validar o procesar una plantilla."""
    pass


def _slugify(name: str) -> str:
    """Convierte un nombre en un id válido: minúsculas, sin espacios ni caracteres raros."""
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return slug or "plantilla"


def _validate_template(tpl: dict) -> None:
    """Valida los campos obligatorios y tipos de una plantilla."""
    if not tpl.get("name"):
        raise TemplateError("El nombre es obligatorio")
    if not tpl.get("prompt"):
        raise TemplateError("El prompt es obligatorio")
    
    kind = tpl.get("kind")
    if kind not in VALID_KINDS:
        raise TemplateError(f"kind debe ser uno de: {', '.join(VALID_KINDS)}")
    
    what = tpl.get("what")
    if what not in VALID_WHAT:
        raise TemplateError(f"what debe ser uno de: {', '.join(VALID_WHAT)}")
    
    # Validar campos
    fields = tpl.get("fields", [])
    seen_keys = set()
    for field in fields:
        key = field.get("key", "")
        if not key:
            raise TemplateError("Cada campo debe tener una clave")
        if key in seen_keys:
            raise TemplateError(f"Clave duplicada: {key}")
        if not re.match(r"^[a-z0-9_]+$", key):
            raise TemplateError(f"Clave inválida (solo minúsculas, números y _): {key}")
        seen_keys.add(key)
        
        ftype = field.get("type", "text")
        if ftype not in VALID_FIELD_TYPES:
            raise TemplateError(f"Tipo de campo inválido: {ftype}")


def list_included() -> list[dict]:
    """Lista las plantillas incluidas (solo lectura)."""
    templates = []
    if not INCLUDED_DIR.exists():
        return templates
    
    for path in sorted(INCLUDED_DIR.glob("*.json")):
        try:
            tpl = json.loads(path.read_text(encoding="utf-8"))
            tpl["included"] = True
            templates.append(tpl)
        except (json.JSONDecodeError, OSError):
            continue
    
    return templates


def list_user() -> list[dict]:
    """Lista las plantillas del usuario."""
    templates = []
    if not USER_DIR.exists():
        return templates
    
    for path in sorted(USER_DIR.glob("*.json")):
        try:
            tpl = json.loads(path.read_text(encoding="utf-8"))
            tpl["included"] = False
            templates.append(tpl)
        except (json.JSONDecodeError, OSError):
            continue
    
    return templates


def list_all() -> list[dict]:
    """Lista todas las plantillas (incluidas + usuario)."""
    return list_included() + list_user()


def get(id: str) -> dict | None:
    """Obtiene una plantilla por su id."""
    # Buscar en incluidas
    for tpl in list_included():
        if tpl["id"] == id:
            return tpl
    
    # Buscar en usuario
    for tpl in list_user():
        if tpl["id"] == id:
            return tpl
    
    return None


def save(tpl: dict) -> dict:
    """Guarda una plantilla del usuario. Si el id es de una incluida, crea una copia."""
    _validate_template(tpl)
    
    # Generar id: siempre a partir del nombre, nunca usar el id del body (seguridad)
    id = _slugify(tpl["name"])
    # Asegurar que no exista ya
    base_id = id
    counter = 1
    while (USER_DIR / f"{id}.json").exists():
        id = f"{base_id}_{counter}"
        counter += 1
    
    tpl["id"] = id
    
    # Guardar
    USER_DIR.mkdir(parents=True, exist_ok=True)
    path = USER_DIR / f"{id}.json"
    path.write_text(json.dumps(tpl, ensure_ascii=False, indent=2), encoding="utf-8")
    
    return tpl


def _tombstones() -> dict:
    """Índice de borrados {id: momento} que usa la sincronización (sync.py)."""
    try:
        data = json.loads(TOMBSTONES_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _record_tombstone(id: str, when: float) -> None:
    """Anota un borrado (conserva siempre el momento más reciente)."""
    tombs = _tombstones()
    try:
        prev = float(tombs.get(id, 0) or 0)
    except (TypeError, ValueError):
        prev = 0.0
    if when <= prev:
        return
    tombs[id] = when
    TOMBSTONES_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOMBSTONES_FILE.write_text(json.dumps(tombs, ensure_ascii=False, indent=2), encoding="utf-8")


def delete(id: str) -> bool:
    """Borra una plantilla del usuario. Las incluidas no se pueden borrar."""
    # Verificar que no sea incluida
    included_ids = {t["id"] for t in list_included()}
    if id in included_ids:
        raise TemplateError("Las plantillas incluidas no se pueden borrar")
    
    path = USER_DIR / f"{id}.json"
    if not path.exists():
        return False
    
    path.unlink()
    _record_tombstone(id, time.time())   # para que la sincronización no la resucite
    return True


def fill(id: str, values: dict[str, Any]) -> dict:
    """Rellena una plantilla sustituyendo {{clave}} por los valores."""
    tpl = get(id)
    if not tpl:
        raise TemplateError(f"Plantilla no encontrada: {id}")
    
    # Verificar campos obligatorios
    fields = tpl.get("fields", [])
    for field in fields:
        if field.get("required", False):
            key = field["key"]
            if key not in values or not values[key]:
                raise TemplateError(f"Falta el campo obligatorio: {field.get('label', key)}")
    
    # Sustituir {{clave}} en prompt y write_roots
    prompt = tpl["prompt"]
    write_roots = tpl.get("write_roots", "")
    
    for key, value in values.items():
        prompt = prompt.replace(f"{{{{{key}}}}}", str(value))
        write_roots = write_roots.replace(f"{{{{{key}}}}}", str(value))
    
    return {
        "name": tpl["name"],
        "prompt": prompt,
        "kind": tpl["kind"],
        "when": tpl["when"],
        "days": tpl.get("days", []),
        "what": tpl["what"],
        "write_roots": write_roots,
    }