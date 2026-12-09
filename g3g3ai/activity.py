"""Actividad reciente para el «Resumen de mi día».

`recent_activity` es una herramienta de sólo lectura que devuelve ya agregados, en una sola llamada:
- correo reciente de las últimas 24 h (remitente, asunto y fragmento),
- ejecuciones de tareas programadas de ayer (fallidas, terminadas o denegadas),
- archivos cambiados ayer en las carpetas de trabajo.

Así un modelo local (con contexto corto) no necesita encadenar veinte búsquedas para preparar el resumen.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

SKIP_DIRS = {".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv", "env", ".tox", ".mypy_cache",
             ".pytest_cache", "dist", "build", ".idea", ".vscode", "AppData"}
MAX_FILES = 5000
MAX_RESULTS = 40


def _start_of_day(ts: float) -> float:
    t = time.localtime(ts)
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))


def _files_changed(roots, start: float, end: float) -> list[dict]:
    out, scanned = [], 0
    for root in roots or []:
        try:
            base = Path(os.path.expandvars(os.path.expanduser(str(root)))).resolve()
        except (OSError, RuntimeError):
            continue
        if not base.is_dir():
            continue
        for cur, dirs, names in os.walk(base):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
            for name in names:
                if name.startswith("."):
                    continue
                scanned += 1
                if scanned > MAX_FILES:
                    return out
                p = Path(cur) / name
                try:
                    mtime = p.stat().st_mtime
                except OSError:
                    continue
                if start <= mtime < end:
                    out.append({"path": str(p), "name": p.name, "mtime": mtime,
                                "size": p.stat().st_size if p.exists() else 0})
                    if len(out) >= MAX_RESULTS:
                        return out
    return out


def collect(cfg, db, task_store=None, mail=None, days: int = 1, now: float | None = None) -> dict:
    """Datos agregados de los últimos `days` días (por defecto ayer). Nunca lanza: lo que falle se omite."""
    now = time.time() if now is None else now
    days = max(1, min(int(days or 1), 30))
    today = _start_of_day(now)
    start = _start_of_day(today - days * 86400)
    data = {"from": start, "to": today, "now": now, "mail": [], "tasks": [], "files": []}

    if mail is not None and cfg.get("mail_enabled"):
        try:
            since = time.strftime("%Y-%m-%d", time.localtime(start))
            rows = mail.search(since=since, limit=25)
            data["mail"] = [{
                "id": r.get("id"),
                "date": r.get("ts"),
                "sender": r.get("sender") or "",
                "subject": r.get("subject") or "(sin asunto)",
                "snippet": " ".join(str(r.get("body") or "").split())[:200],
                "folder": r.get("folder") or "",
            } for r in rows]
        except Exception:  # noqa: BLE001  (un índice a medias no debe romper el resumen)
            data["mail"] = []

    try:
        rows = db._q(
            "SELECT r.id, r.started, r.finished, r.status, r.summary, r.conv_id, t.name AS task_name "
            "FROM task_runs r LEFT JOIN tasks t ON t.id = r.task_id "
            "WHERE r.started >= ? AND r.started < ? ORDER BY r.started",
            (start, today)).fetchall()
        data["tasks"] = [dict(r) for r in rows]
    except Exception:  # noqa: BLE001  (base de datos antigua sin task_runs)
        data["tasks"] = []

    try:
        data["files"] = _files_changed(cfg.get("write_roots") or [], start, today)
    except Exception:  # noqa: BLE001
        data["files"] = []
    return data


def format(data: dict) -> str:
    """Texto compacto en español para el modelo (con el correo agrupado por remitente y asunto)."""
    lines = ["Actividad de ayer y de las últimas 24 horas."]

    mail = data.get("mail") or []
    if mail:
        lines.append(f"\n## Correo reciente ({len(mail)})")
        by_sender: dict[str, list] = {}
        for m in mail:
            by_sender.setdefault(m.get("sender") or "(remitente desconocido)", []).append(m)
        for sender, items in list(by_sender.items())[:15]:
            subjects = " · ".join(str(i.get("subject") or "")[:90] for i in items[:6])
            lines.append(f"- {sender}: {subjects}" + (f" (+{len(items) - 6})" if len(items) > 6 else ""))
    else:
        lines.append("\n## Correo reciente\nSin correo nuevo en las últimas 24 h (o el correo no está activado).")

    tasks = data.get("tasks") or []
    if tasks:
        lines.append(f"\n## Tareas programadas de ayer ({len(tasks)})")
        for t in tasks[:20]:
            name = t.get("task_name") or "tarea"
            when = time.strftime("%H:%M", time.localtime(t.get("started") or 0))
            summary = " ".join(str(t.get("summary") or "").split())[:160]
            lines.append(f"- {when} · {name} · {t.get('status')}" + (f": {summary}" if summary else ""))
    else:
        lines.append("\n## Tareas programadas de ayer\nNo hubo ejecuciones.")

    files = data.get("files") or []
    if files:
        lines.append(f"\n## Archivos cambiados ayer ({len(files)})")
        for f in files[:30]:
            when = time.strftime("%H:%M", time.localtime(f.get("mtime") or 0))
            lines.append(f"- {when} · {f.get('path')}")
        if len(files) > 30:
            lines.append(f"… y {len(files) - 30} más.")
    else:
        lines.append("\n## Archivos cambiados ayer\nNinguno en las carpetas de trabajo.")
    return "\n".join(lines)
