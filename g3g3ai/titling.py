"""Títulos y etiquetas automáticos de una conversación.

Tras la primera respuesta se pide al modelo más barato disponible (el
rápido del router o el del chat, nunca el local) un título de hasta 6 palabras en el idioma del usuario y 1-3 etiquetas
cortas. No bloquea la respuesta: el servidor lanza esta tarea después de terminar de escribirla.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

DELAY = 1.5      # segundos antes de empezar: deja terminar la respuesta y no gasta una llamada si se cierra

MAX_TAGS = 3
TAG_LEN = 24


def merge_tags(tags, existing) -> list[str]:
    """Normaliza y reutiliza la grafía de una etiqueta que ya exista (p. ej. «Correo» → «correo»)."""
    existing = [str(x).strip() for x in (existing or []) if str(x).strip()]
    by_low = {x.lower(): x for x in existing}
    out, seen = [], set()
    for raw in tags or []:
        t = re.sub(r"^[#\s]+|[#\s]+$", "", str(raw or "").strip().lower())
        t = re.sub(r"[^\wáéíóúüñ.-]+", "-", t, flags=re.I).strip("-")
        if not t or t in seen:
            continue
        t = by_low.get(t, t)[:TAG_LEN]
        seen.add(t.lower())
        out.append(t)
        if len(out) >= MAX_TAGS:
            break
    return out


def fallback_title(text: str) -> str:
    """Primeras palabras del mensaje (si el modelo no devuelve un JSON válido)."""
    words = " ".join(str(text or "").split()).strip(" .,:;!?¿¡").split()
    return " ".join(words[:6])[:60] or "Nueva conversación"


def parse_reply(raw: str, user_text: str, existing_tags=None) -> dict:
    """Extrae {"title", "tags"} de la respuesta del modelo; si no se puede, usa el mensaje del usuario."""
    text = str(raw or "").strip()
    obj = None
    m = re.search(r"\{.*\}", text, re.S)
    if m:
        try:
            obj = json.loads(m.group(0))
        except json.JSONDecodeError:
            fixed = re.sub(r",\s*([}\]])", r"\1", m.group(0))
            try:
                obj = json.loads(fixed)
            except json.JSONDecodeError:
                obj = None
    title = str((obj or {}).get("title") or "").strip()
    if not title:
        # Sólo se acepta una línea explícita «Título: …»; una respuesta cualquiera del modelo no es un título.
        line = next((l for l in text.splitlines() if re.match(r"^\s*(t[ií]tulo|title)\s*[:：]", l, re.I)), "")
        title = re.sub(r"^(t[ií]tulo|title)\s*[:：]\s*", "", line, flags=re.I).strip(' "') if line else ""
    if not title:
        title = fallback_title(user_text)
    title = " ".join(title.split())
    if len(title.split()) > 8:                 # el modelo se alarga: se queda con lo esencial
        title = " ".join(title.split()[:6])
    title = title[:60].strip(" .,:;!?¿¡") or fallback_title(user_text)
    tags = (obj or {}).get("tags") or []
    if isinstance(tags, str):
        tags = re.split(r"[,;]", tags)
    return {"title": title, "tags": merge_tags(tags, existing_tags)}


def prompt(user_text: str, answer: str, existing_tags=None, language: str = "") -> str:
    tags = ", ".join(sorted({str(t) for t in (existing_tags or []) if str(t).strip()})[:60])
    lang = f" en {language}" if language else " en el mismo idioma del mensaje del usuario"
    return (
        "Pon título y etiquetas a esta conversación. Devuelve SÓLO un objeto JSON válido, sin explicaciones:\n"
        '{"title": "hasta 6 palabras", "tags": ["1 a 3 etiquetas cortas en minúsculas"]}\n'
        f"El título debe estar{lang}, resumir el tema y no llevar comillas ni punto final. "
        "Las etiquetas son temas (trabajo, correo, código, hogar…). Si encaja alguna de las que ya existen, "
        f"reutilízala tal cual. Etiquetas existentes: {tags or '(ninguna)'}.\n\n"
        f"Mensaje del usuario:\n{str(user_text or '')[:1500]}\n\n"
        f"Primera respuesta de la IA:\n{str(answer or '')[:1500]}\n"
    )


def cheapest(cfg, llama, chat_pid: str, chat_model: str):
    """Modelo más barato disponible para titular: (proveedor, modelo) o None."""
    # El principal local no se usa para titular (una llamada aparte le borra la caché de la conversación),
    # pero con dos modelos cargados el segundo («ayudante») sí puede hacerlo sin molestar al chat,
    # sólo si el usuario activó `local_helper_for_small`. Es la última opción: antes los modelos de la nube.
    fast = str(cfg.get("router_fast") or "").strip()
    if "::" in fast:
        pid, model = fast.split("::", 1)
        if pid and model and pid != "local":
            return (pid, model)
    if chat_pid and chat_model and chat_pid not in ("auto", "local"):
        return (chat_pid, chat_model)
    try:
        helper = llama.small_slot() if hasattr(llama, "small_slot") else None
    except Exception:  # noqa: BLE001
        helper = None
    if helper:
        return ("local-helper", Path(helper.model_path or "").name or "local")
    return None


async def generate(complete, user_text: str, answer: str, existing_tags=None, language: str = "") -> dict:
    """Pide título y etiquetas. `complete` es una función async (prompt) -> texto."""
    try:
        raw = await complete(prompt(user_text, answer, existing_tags, language))
    except Exception:  # noqa: BLE001  (un fallo al titular nunca debe afectar a la conversación)
        raw = ""
    return parse_reply(raw, user_text, existing_tags)
