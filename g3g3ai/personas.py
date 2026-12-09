"""Perfiles de uso («personas»): cómo quieres que responda la IA según la tarea.

Un perfil guarda nombre, icono, modelo, instrucciones, temperatura, modo (chat/agente con su nivel de
permisos), si puede buscar en la web o en el correo, carpetas propias y un equipo opcional. Se guardan en
la configuración (`profiles`) y viajan con la sincronización.

Ojo: este módulo NO es `profiles.py` (perfiles de capacidad del modelo: pequeño/mediano/grande).
"""
from __future__ import annotations

import copy
import re

MODES = ("chat", "agent")
PERMISSIONS = ("normal", "plan", "edits")
MAX_PROFILES = 30


DEFAULT_PROFILES = [
    {
        "id": "correo",
        "name": "Correo",
        "emoji": "✉️",
        "model": "",
        "instructions": ("Responde con un tono formal, cordial y claro, como un asistente de correo. "
                         "Resume y redacta mensajes breves; no envíes nada ni des por hecho un envío sin pedirlo."),
        "temperature": 0.4,
        "mode": "chat",
        "permissions": "normal",
        "web": False,
        "mail": True,
        "folders": [],
        "team": "",
    },
    {
        "id": "programador",
        "name": "Programador",
        "emoji": "💻",
        "model": "",
        "instructions": ("Eres un programador experto. Antes de tocar el código, léelo; haz cambios pequeños y "
                         "comprueba el resultado con las pruebas o ejecutando el programa."),
        "temperature": 0.2,
        "mode": "agent",
        "permissions": "edits",
        "web": False,
        "mail": False,
        "folders": [],
        "team": "",
    },
    {
        "id": "investigador",
        "name": "Investigador",
        "emoji": "🔎",
        "model": "",
        "instructions": ("Investiga con fuentes verificables. Cita los datos con [1], [2]… en el mismo orden en que "
                         "aparecen las fuentes y termina con una lista «Fuentes». Distingue lo confirmado de lo dudoso."),
        "temperature": 0.5,
        "mode": "chat",
        "permissions": "normal",
        "web": True,
        "mail": False,
        "folders": [],
        "team": "",
    },
    {
        "id": "privado",
        "name": "Privado",
        "emoji": "🔒",
        "model": "local::local",
        "instructions": ("Trabaja sólo con información local. No busques en internet ni propongas enviar nada fuera de "
                         "este ordenador."),
        "temperature": 0.6,
        "mode": "chat",
        "permissions": "normal",
        "web": False,
        "mail": False,
        "folders": [],
        "team": "",
    },
]


def slug(text: str) -> str:
    """Identificador estable a partir del nombre (sin tildes ni símbolos)."""
    base = re.sub(r"[^a-z0-9]+", "-", str(text or "").strip().lower())
    return base.strip("-")[:32]


def _num(value, default: float) -> float:
    try:
        return max(0.0, min(2.0, float(value)))
    except (TypeError, ValueError):
        return default


def normalize(p: dict, used: set | None = None) -> dict:
    """Valida y completa un perfil. `used` evita identificadores repetidos."""
    p = p if isinstance(p, dict) else {}
    used = used if used is not None else set()
    name = re.sub(r"\s+", " ", str(p.get("name") or "Perfil").strip())[:40] or "Perfil"
    pid = slug(p.get("id") or name) or "perfil"
    base, n = pid, 2
    while pid in used:
        pid = f"{base}-{n}"
        n += 1
    used.add(pid)
    folders = []
    for f in p.get("folders") or []:
        f = str(f or "").strip()
        if f and f not in folders:
            folders.append(f)
    return {
        "id": pid,
        "name": name,
        "emoji": str(p.get("emoji") or "").strip()[:8],
        "model": str(p.get("model") or "").strip()[:200],
        "instructions": str(p.get("instructions") or "").strip()[:6000],
        "temperature": _num(p.get("temperature"), 0.7),
        "mode": p.get("mode") if p.get("mode") in MODES else "chat",
        "permissions": p.get("permissions") if p.get("permissions") in PERMISSIONS else "normal",
        "web": bool(p.get("web", False)),
        "mail": bool(p.get("mail", False)),
        "folders": folders[:12],
        "team": str(p.get("team") or "").strip()[:32],
    }


def defaults() -> list[dict]:
    """Copia nueva de los cuatro perfiles de ejemplo (para DEFAULTS de la configuración)."""
    out, used = [], set()
    for p in copy.deepcopy(DEFAULT_PROFILES):
        out.append(normalize(p, used))
    return out


def clean_list(items) -> list[dict]:
    """Normaliza la lista completa, sin identificadores repetidos y con un máximo prudente."""
    out, used = [], set()
    for p in (items or [])[:MAX_PROFILES]:
        if isinstance(p, dict):
            out.append(normalize(p, used))
    return out


def find(items, key) -> dict | None:
    """Busca un perfil por id o por nombre (sin distinguir mayúsculas ni tildes)."""
    key = str(key or "").strip()
    if not key:
        return None
    low = key.lower()
    for p in items or []:
        if p.get("id") == key or str(p.get("name", "")).lower() == low:
            return p
    norm = lambda s: re.sub(r"[\W_]+", "", str(s or "").lower())
    for p in items or []:
        if norm(p.get("name")) == norm(key) or norm(p.get("id")) == norm(key):
            return p
    return None


_MENTION = re.compile(r"^\s*@([\wáéíóúüñ.-]{1,40})(?=\s|$)\s*", re.I)


def parse_mention(text: str) -> tuple[str | None, str]:
    """`@perfil` al principio del mensaje: devuelve (nombre, texto sin la mención)."""
    text = str(text or "")
    m = _MENTION.match(text)
    if not m:
        return None, text
    return m.group(1), text[m.end():].lstrip()


def effective(items, conversation: dict | None = None, requested=None) -> dict | None:
    """Perfil de este turno: el pedido explícitamente o, si no, el que recuerda la conversación."""
    p = find(items, requested) if requested else None
    if p is not None:
        return p
    return find(items, (conversation or {}).get("profile"))


def settings(profile: dict | None) -> dict:
    """Campos que el chat aplica de un perfil (vacío si no hay perfil)."""
    if not profile:
        return {}
    return {
        "profile": profile.get("id"),
        "model": profile.get("model") or "",
        "instructions": profile.get("instructions") or "",
        "temperature": profile.get("temperature"),
        "mode": profile.get("mode") or "chat",
        "permissions": profile.get("permissions") or "normal",
        "web": bool(profile.get("web")),
        "mail": bool(profile.get("mail")),
        "folders": list(profile.get("folders") or []),
        "team": profile.get("team") or "",
    }
