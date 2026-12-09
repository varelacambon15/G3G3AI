"""Índice por fragmentos de los documentos de un proyecto (búsqueda dentro de documentos grandes).

Los documentos del proyecto se dividen en fragmentos de ~1.500 caracteres con solape, con su archivo y
su página. Con SQLite FTS5 la búsqueda es por texto completo; si FTS5 no está disponible, se usan
palabras clave sobre la tabla normal de fragmentos. Así, cuando los documentos no caben enteros en el
contexto del modelo, la IA busca los fragmentos que necesita con la herramienta `project_search`.
"""
from __future__ import annotations

import re
from pathlib import Path

from . import projects as P
from .db import norm

CHUNK = 1_500
OVERLAP = 250
MAX_CHUNKS = 40_000          # tope de seguridad por proyecto
PAGE_RX = re.compile(r"^---\s*Página\s+(\d+)\s*---\s*$", re.I | re.M)


def _pages(text: str) -> list[tuple[int, str]]:
    """Divide el texto por las marcas «--- Página N ---» de los PDF; si no hay, una sola página."""
    marks = list(PAGE_RX.finditer(text))
    if not marks:
        return [(1, text)]
    out: list[tuple[int, str]] = []
    for i, m in enumerate(marks):
        start = m.end()
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        out.append((int(m.group(1)), text[start:end]))
    return out


def chunks_of(text: str) -> list[tuple[int | None, int, str]]:
    """[(página, orden, texto)] de un documento."""
    out: list[tuple[int | None, int, str]] = []
    ord_ = 0
    for page, body in _pages(text):
        body = body.strip()
        if not body:
            continue
        start = 0
        while start < len(body):
            end = min(len(body), start + CHUNK)
            frag = body[start:end].strip()
            if frag:
                out.append((page, ord_, frag))
                ord_ += 1
            if end >= len(body):
                break
            start = max(end - OVERLAP, start + 1)
    return out


def _drop_path(db, pid: str, path: str) -> None:
    db._q("DELETE FROM project_chunks WHERE project_id=? AND path=?", (pid, path))
    if db.fts5:
        try:
            db._q("DELETE FROM project_fts WHERE project_id=? AND path=?", (pid, path))
        except Exception:  # noqa: BLE001  (un índice FTS roto no debe impedir la búsqueda de respaldo)
            pass


def _replace_path(db, pid: str, path: str, text: str) -> None:
    _drop_path(db, pid, path)
    name = Path(path).name
    for page, ord_, frag in chunks_of(text)[:MAX_CHUNKS]:
        cur = db._q("INSERT INTO project_chunks (project_id, path, page, ord, title, text) VALUES (?,?,?,?,?,?)",
                    (pid, path, page, ord_, name, frag))
        if db.fts5:
            try:
                db._q("INSERT INTO project_fts (rowid, project_id, path, page, ord, title, text) VALUES (?,?,?,?,?,?,?)",
                      (cur.lastrowid, pid, path, page, ord_, name, frag))
            except Exception:  # noqa: BLE001
                pass


def sync(db, files, project: dict) -> None:
    """Pone al día el índice del proyecto: añade, cambia o quita solo lo necesario."""
    pid = project["id"]
    current: list[str] = []
    for raw in project.get("files") or []:
        try:
            current.append(str(files.resolve(str(raw))))
        except Exception:  # noqa: BLE001  (una ruta retirada o no permitida no rompe el índice)
            current.append(str(raw))
    try:
        known = {r["path"]: (r["mtime"], r["size"]) for r in
                 db._q("SELECT path, mtime, size FROM project_files WHERE project_id=?", (pid,)).fetchall()}
    except Exception:  # noqa: BLE001
        known = {}
    for path in list(known):
        if path not in current:
            _drop_path(db, pid, path)
            db._q("DELETE FROM project_files WHERE project_id=? AND path=?", (pid, path))
            known.pop(path, None)
    for path in current:
        try:
            p = files.resolve(path)
            st = p.stat()
        except Exception:  # noqa: BLE001  (un documento ilegible no rompe el proyecto)
            continue
        if known.get(str(p)) == (st.st_mtime, st.st_size):
            continue
        try:
            text = P.doc_text(files, str(p))
        except Exception:  # noqa: BLE001
            continue
        _replace_path(db, pid, str(p), text)
        db._q("INSERT OR REPLACE INTO project_files (project_id, path, mtime, size) VALUES (?,?,?,?)",
              (pid, str(p), st.st_mtime, st.st_size))


def _fts_query(words: list[str]) -> str:
    return " AND ".join('"' + w.replace('"', '""') + '"' for w in words)


def search(db, files, project: dict, query: str, limit: int = 8) -> list[dict]:
    """Mejores fragmentos del proyecto para una consulta, con archivo y página."""
    sync(db, files, project)
    pid = project["id"]
    words = [w for w in norm(query).split() if w][:12]
    if not words:
        return []
    rows: list = []
    if db.fts5:
        for expr in (_fts_query(words), " OR ".join(f'"{w}"' for w in words)):
            try:
                rows = db._q(
                    "SELECT path, page, ord, title, text, bm25(project_fts) AS rank FROM project_fts "
                    "WHERE project_fts MATCH ? AND project_id=? ORDER BY rank LIMIT ?",
                    (expr, pid, int(limit))).fetchall()
            except Exception:  # noqa: BLE001  (consulta FTS no válida → respaldo)
                rows = []
            if rows:
                break
    if not rows:  # respaldo por palabras clave (FTS5 no disponible o sin coincidencias)
        like = [f"%{w.replace('%', '').replace('_', '')}%" for w in words]
        where = " OR ".join("norm(text) LIKE ?" for _ in like)
        cand = db._q(f"SELECT path, page, ord, title, text FROM project_chunks WHERE project_id=? AND ({where})",
                     (pid, *like)).fetchall()
        scored = []
        for r in cand:
            n = norm(r["text"])
            score = sum(n.count(w) for w in words)
            if score:
                scored.append((score, dict(r)))
        scored.sort(key=lambda x: -x[0])
        rows = [dict(r) for _, r in scored[:limit]]
    return [{"path": r["path"], "page": r["page"], "title": r["title"], "text": r["text"]} for r in rows]


def format_results(query: str, results: list[dict]) -> str:
    """Texto para la IA. Cada fragmento lleva la cita «(archivo, pág. N)»."""
    if not results:
        return (f"No se encontró nada sobre «{query}» en los documentos del proyecto. Prueba otras palabras "
                "clave o lee el archivo completo con read_file.")
    lines = [f"Fragmentos de los documentos del proyecto para «{query}»:"]
    for r in results:
        page = r.get("page")
        cite = f"({Path(r['path']).name}, pág. {page})" if page else f"({Path(r['path']).name})"
        lines.append(f"{cite}\n{r['text']}")
    lines.append("Cita siempre el archivo y la página, con el formato «(archivo, pág. N)».")
    return "\n\n---\n\n".join(lines)


def drop_project(db, pid: str) -> None:
    db._q("DELETE FROM project_chunks WHERE project_id=?", (pid,))
    db._q("DELETE FROM project_files WHERE project_id=?", (pid,))
    if db.fts5:
        try:
            db._q("DELETE FROM project_fts WHERE project_id=?", (pid,))
        except Exception:  # noqa: BLE001
            pass
