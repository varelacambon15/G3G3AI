"""Proyectos: conversaciones agrupadas que comparten instrucciones y documentos de referencia.

El contexto del proyecto se añade al mensaje del sistema de cada conversación que pertenece a él.
Los documentos se incluyen enteros mientras quepan en el presupuesto del modelo; los que no caben se
listan con su ruta para que la IA los lea con sus herramientas si los necesita.
"""
from __future__ import annotations

from pathlib import Path

from . import documents as D

_cache: dict[tuple[str, float], str] = {}


def doc_text(files, path: str) -> str:
    """Texto de un documento (PDF, Word, Excel…) o archivo de texto, respetando las carpetas permitidas."""
    p = files.resolve(path)
    key = (str(p), p.stat().st_mtime)
    if key not in _cache:
        if D.kind_of(p) == "document":
            text = D.extract_text(p)
        elif D.kind_of(p) == "image":
            text = ""
        else:
            text = files.read_text(str(p), 400_000)["content"]
        if len(_cache) > 64:
            _cache.clear()
        _cache[key] = text
    return _cache[key]


def notes_text(workdir: str | None, files, budget_chars: int) -> str:
    """AGENTS.md (entero, acotado) y el principio de HANDOFF.md de la carpeta de trabajo, si existen.

    Es lo primero que un agente de código debe saber de un proyecto (convenciones, trampas, estado):
    se inyecta solo, sin que el usuario tenga que adjuntar los archivos a mano. Respeta las carpetas
    permitidas (files.resolve) y el presupuesto; un archivo ilegible no impide el turno.
    """
    if not workdir:
        return ""
    parts: list[str] = []
    left = max(0, budget_chars)
    for name, cap in (("AGENTS.md", 6000), ("HANDOFF.md", 3000)):
        if left <= 200:
            break
        try:
            p = files.resolve(str(Path(workdir) / name))
            if not p.is_file():
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001  (fuera de las carpetas permitidas o ilegible: se omite en silencio)
            continue
        text = text.strip()
        if not text:
            continue
        take = min(len(text), cap, left)
        cuts = "\n…(recortado: usa read_file para el resto)" if len(text) > take else ""
        parts.append(f"### {name}\n```\n{text[:take]}{cuts}\n```")
        left -= take + 200
    if not parts:
        return ""
    return "\n## Notas del proyecto (AGENTS.md / HANDOFF.md)\n" + "\n".join(parts)


def context(project: dict, files, budget_chars: int) -> str:
    out = [f"# Proyecto: {project['name']}",
           "Esta conversación pertenece a este proyecto. Ten en cuenta sus instrucciones y documentos en todas tus respuestas."]
    if project.get("instructions", "").strip():
        out += ["", "## Instrucciones del proyecto", project["instructions"].strip()]
    left = max(0, budget_chars - sum(len(x) for x in out))
    included, skipped = [], []
    for path in project.get("files") or []:
        try:
            text = doc_text(files, path)
        except Exception as e:  # noqa: BLE001  (un documento ilegible no impide usar el proyecto)
            skipped.append(f"- `{path}` (no se pudo leer: {e})")
            continue
        if not text.strip():
            skipped.append(f"- `{path}` (sin texto: imagen o PDF escaneado)")
        elif len(text) + 200 <= left:
            included.append(f"### {Path(path).name}\nRuta: `{path}`\n```\n{text}\n```")
            left -= len(text) + 200
        else:
            skipped.append(f"- `{path}` ({len(text):,} caracteres; no cabe entero: usa project_search para "
                           f"buscar los fragmentos que necesites, o read_file si prefieres leerlo completo)")
    if included:
        out += ["", "## Documentos del proyecto", *included]
    if skipped:
        out += ["", "## Otros documentos del proyecto", *skipped]
    if skipped:
        out += ["", "Cuando la respuesta salga de un documento grande, búscalo con `project_search` y cita el "
                    "archivo y la página con el formato «(archivo, pág. N)». No inventes datos que no hayas encontrado."]
    return "\n".join(out)
