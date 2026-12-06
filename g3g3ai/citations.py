"""Fuentes y citas de una respuesta.

El agente apunta cada fuente que ve en un turno (resultados de búsqueda, páginas, documentos del proyecto,
archivos leídos, correos). Al guardar el mensaje se numeran y la interfaz convierte `[1]`, `[2]`… en chips
que muestran título, origen y fragmento. Este módulo es la parte sin interfaz: normaliza y resuelve.
"""
from __future__ import annotations

import re


def _key(src: dict) -> str:
    if src.get("url"):
        return "url:" + str(src["url"])
    if src.get("path"):
        return "file:" + str(src["path"])
    if src.get("mail_id") is not None:
        return "mail:" + str(src["mail_id"])
    return "title:" + str(src.get("title") or src.get("name") or "")


def normalize(sources) -> list[dict]:
    """Lista deduplicada y numerada (1..N), con los campos que usa la interfaz."""
    out, seen = [], set()
    for raw in sources or []:
        if not isinstance(raw, dict):
            continue
        src = dict(raw)
        key = _key(src)
        if key in seen:
            continue
        seen.add(key)
        kind = src.get("kind") or ("url" if src.get("url") else "file" if src.get("path") else "other")
        title = str(src.get("title") or src.get("name") or src.get("path") or src.get("url") or "").strip()
        item = {
            "n": len(out) + 1,
            "kind": kind,
            "title": title[:300],
            "snippet": re.sub(r"\s+", " ", str(src.get("snippet") or "")).strip()[:500],
        }
        if src.get("url"):
            item["url"] = str(src["url"])
        if src.get("path"):
            item["path"] = str(src["path"])
        if src.get("lines"):
            item["lines"] = str(src["lines"])[:40]
        if src.get("page") not in (None, ""):
            item["page"] = src["page"]
        if src.get("mail_id") is not None:
            item["mail_id"] = src["mail_id"]
        out.append(item)
    return out


def resolve(text: str, sources) -> list[dict]:
    """Fuentes realmente citadas en el texto, en el orden en que aparecen sus números."""
    by_n = {s["n"]: s for s in normalize(sources)}
    out, seen = [], set()
    for m in re.finditer(r"(?<![\w])\[(\d{1,3})\]", str(text or "")):
        n = int(m.group(1))
        src = by_n.get(n)
        if src and n not in seen:
            seen.add(n)
            out.append(src)
    return out


def label(src: dict) -> str:
    """Texto corto del origen (URL, archivo con líneas o correo)."""
    if src.get("url"):
        return str(src["url"])
    if src.get("path"):
        extra = []
        if src.get("page") not in (None, ""):
            extra.append(f"pág. {src['page']}")
        if src.get("lines"):
            extra.append(f"líneas {src['lines']}")
        return str(src["path"]) + (" (" + ", ".join(extra) + ")" if extra else "")
    if src.get("mail_id") is not None:
        return f"correo #{src['mail_id']}"
    return src.get("title") or "fuente"
