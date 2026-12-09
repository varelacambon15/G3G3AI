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


_GLUED = re.compile(r"(?<![\w])\[(\d{2,12})\]")


def _split_digits(digits: str, valid: set[int]) -> list[int] | None:
    """Parte «7891011» en [7, 8, 9, 10, 11] si son números consecutivos y todos existen; si no, None."""
    for size in range(1, 4):
        if size >= len(digits):
            break
        n = int(digits[:size])
        parts, joined = [n], str(n)
        while len(joined) < len(digits):
            n += 1
            parts.append(n)
            joined += str(n)
        if joined == digits and len(parts) >= 2 and all(p in valid for p in parts):
            return parts
    return None


def split_glued(text: str, valid_numbers) -> str:
    """Separa citas pegadas: «[7891011]» -> «[7][8][9][10][11]» si 7..11 son fuentes consecutivas existentes.

    Una cita legítima (p. ej. «[12]» con la fuente 12 existente) no se toca.
    """
    valid = {int(v) for v in valid_numbers or ()}
    if not valid:
        return str(text or "")

    def fix(m: re.Match) -> str:
        digits = m.group(1)
        if int(digits) in valid:
            return m.group(0)
        parts = _split_digits(digits, valid)
        return "".join(f"[{p}]" for p in parts) if parts else m.group(0)

    return _GLUED.sub(fix, str(text or ""))


def resolve(text: str, sources) -> list[dict]:
    """Fuentes realmente citadas en el texto, en el orden en que aparecen sus números."""
    by_n = {s["n"]: s for s in normalize(sources)}
    out, seen = [], set()
    for m in re.finditer(r"(?<![\w])\[(\d{1,3})\]", split_glued(text, by_n)):
        n = int(m.group(1))
        src = by_n.get(n)
        if src and n not in seen:
            seen.add(n)
            out.append(src)
    return out


def shown(text: str, sources) -> list[dict]:
    """Fuentes que se muestran bajo la respuesta: sólo las citadas; si no cita ninguna, las consultadas."""
    return resolve(text, sources) or normalize(sources)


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
