"""Biblioteca de plantillas de instrucciones («Mis instrucciones»).

Cada plantilla tiene un nombre, un atajo (`/correo-formal`), un texto con variables entre llaves
(`{texto}`, `{tono}`, `{fecha}`…) y una descripción corta. Se guardan en la base de datos para que
viajen con la sincronización entre equipos, como los proyectos.

En el chat se eligen escribiendo `/` en el cuadro de mensaje; las tareas programadas pueden empezar
su encargo con `/atajo` y se expande al ejecutarse.
"""
from __future__ import annotations

import re
import time

VAR_RX = re.compile(r"\{([a-záéíóúñ_][a-z0-9áéíóúñ_]*)\}", re.I)

DEFAULT_PROMPTS: list[dict] = [
    {
        "name": "Responder correo formal",
        "shortcut": "correo-formal",
        "description": "Redacta una respuesta educada y clara a un correo.",
        "text": "Redacta una respuesta formal y educada a este correo. Tono: {tono}. "
                "Mantén el asunto y firma con un cierre cordial.\n\nCorreo:\n{texto}",
    },
    {
        "name": "Resumen ejecutivo",
        "shortcut": "resumen-ejecutivo",
        "description": "Resume un texto o documento en lo esencial para decidir.",
        "text": "Haz un resumen ejecutivo de este contenido: idea principal, datos clave y decisiones "
                "o riesgos. Máximo 10 líneas, con viñetas.\n\n{texto}",
    },
    {
        "name": "Informe semanal",
        "shortcut": "informe-semanal",
        "description": "Convierte tus notas de la semana en un informe ordenado.",
        "text": "Con estas notas, redacta el informe semanal de la semana del {fecha}. Estructura: "
                "avances, pendientes, riesgos y próximos pasos. Sé concreto y breve.\n\nNotas:\n{texto}",
    },
    {
        "name": "Corregir y mejorar texto",
        "shortcut": "corregir",
        "description": "Corrige ortografía, gramática y estilo sin cambiar el significado.",
        "text": "Corrige y mejora este texto (ortografía, gramática, claridad y estilo {tono}). "
                "Devuelve primero la versión corregida y después una lista breve de los cambios.\n\n{texto}",
    },
    {
        "name": "Traducir",
        "shortcut": "traducir",
        "description": "Traduce un texto conservando el tono y los términos técnicos.",
        "text": "Traduce este texto a {idioma}. Conserva el tono, los nombres propios y los términos "
                "técnicos; si algo es ambiguo, indícalo al final.\n\n{texto}",
    },
    {
        "name": "Extraer tareas y fechas",
        "shortcut": "tareas-fechas",
        "description": "Saca de un texto las tareas, responsables y fechas límite.",
        "text": "Extrae de este texto todas las tareas y fechas límite. Devuélvelas en una tabla con "
                "columnas: tarea, responsable (si aparece), fecha y prioridad. Hoy es {fecha}.\n\n{texto}",
    },
]


def shortcut_taken(db, shortcut: str, exclude: str = "") -> bool:
    """¿Hay otra plantilla con ese atajo? (para no tener dos «/correo-formal»)."""
    key = str(shortcut or "").strip().lstrip("/").lower().replace(" ", "-")
    if not key:
        return False
    p = db.find_prompt(key)
    return bool(p and p.get("id") != exclude)


def variables(text: str) -> list[str]:
    """Nombres de variable de una plantilla, en orden de aparición y sin repetir."""
    seen: list[str] = []
    for m in VAR_RX.finditer(text or ""):
        key = m.group(1).lower()
        if key not in seen:
            seen.append(key)
    return seen


def expand(text: str, values: dict | None = None) -> str:
    """Sustituye las variables. Si falta una, `{fecha}` toma la fecha de hoy y el resto queda vacío."""
    values = {str(k).lower(): v for k, v in (values or {}).items()}

    def sub(m: re.Match) -> str:
        key = m.group(1).lower()
        if key in values:
            return str(values[key])
        if key == "fecha":
            return time.strftime("%Y-%m-%d")
        return ""

    return VAR_RX.sub(sub, text or "")


def expand_command(db, text: str) -> str:
    """Expande un encargo de tarea que empieza por `/atajo`.

    El texto que sigue al atajo ocupa la primera variable `{texto}`; el resto de variables usan su
    valor por defecto (la fecha, vacío). Si el atajo no existe, devuelve el encargo tal cual.
    """
    text = str(text or "").strip()
    m = re.match(r"^/([^\s/]+)(?:\s+([\s\S]*))?$", text)
    if not m:
        return text
    prompt = db.find_prompt(m.group(1))
    if not prompt:
        return text
    rest = (m.group(2) or "").strip()
    values: dict[str, str] = {}
    used_text = False
    for key in variables(prompt["text"]):
        if key == "texto" and not used_text:
            values[key] = rest
            used_text = True
    if rest and "texto" not in values:
        # Sin `{texto}`: el texto extra se añade al final para no perderlo.
        return expand(prompt["text"], values) + "\n\n" + rest
    return expand(prompt["text"], values)


def seed(db) -> None:
    """Crea las plantillas de ejemplo la primera vez (si la biblioteca está vacía)."""
    try:
        if db._q("SELECT COUNT(*) FROM prompts").fetchone()[0]:
            return
        if db._q("SELECT COUNT(*) FROM tombstones WHERE kind='prompt'").fetchone()[0]:
            return   # había plantillas y se borraron: no se vuelven a crear solas
        for p in DEFAULT_PROMPTS:
            db.create_prompt(p["name"], p["text"], p["shortcut"], p["description"])
    except Exception:  # noqa: BLE001  (una biblioteca que no se puede sembrar no impide arrancar)
        pass
