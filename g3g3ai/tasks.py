"""Tareas programadas: el agente trabaja sin ventana abierta, solo y sin supervisión.

Cada tarea guarda un encargo (prompt), cuándo se ejecuta y con qué modelo. Al llegar la hora, el servidor lanza una
conversación nueva («🕒 nombre») con el agente en modo SIN SUPERVISIÓN: nadie puede aprobar acciones, así que todo
lo que pediría permiso se deniega (comandos que no estén en «Comandos permitidos», MCP, escritura en GitHub…).
Por defecto sólo lee; con «puede editar archivos» las ediciones dentro de las carpetas permitidas se aplican solas.
El resultado queda en la conversación y la interfaz avisa al terminar.

Programaciones: {"kind": "interval", "minutes": N} · {"kind": "daily", "time": "HH:MM"} · {"kind": "once", "at": epoch}
(la hora es la del equipo que ejecuta G3). Los intervalos admiten además «days» (días de la semana) y «window»
({"from": "HH:MM", "to": "HH:MM"}): los huecos que caen fuera se saltan.

Fiabilidad: cada ejecución queda en la tabla `task_runs` (historial persistente, con estado, duración, coste y
acciones denegadas). Al empezar se guarda la fila «running» y se avanza `next_run` ANTES de ejecutar (en cuanto
se decide ejecutar, antes incluso de esperar turno), de modo que un corte de luz o un reinicio no repite la tarea:
la fila pasa a «interrupted» al arrancar de nuevo. Una tarea vencida se ejecuta una vez si aún está dentro de su
ventana de recuperación (daily: 12 h; interval: un intervalo; once: 24 h): de las diarias y «una vez» perdidas
queda un «skipped» informativo (con `seen=1`, no cuenta como fallo) y las de intervalo sólo recalculan su
siguiente hueco, sin aviso. Las ejecuciones nunca se solapan consigo mismas y hay un máximo de 2 a la vez (el
semáforo se suelta mientras se espera un reintento).
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import time
import uuid
from pathlib import Path

log = logging.getLogger("g3g3ai.tasks")

CHECK_EVERY = 20      # segundos entre comprobaciones del planificador
MIN_INTERVAL = 5      # minutos: mínimo del intervalo «cada N minutos»
MAX_TIMEOUT = 240     # minutos: tiempo máximo de una ejecución
DEFAULT_TIMEOUT = 30  # minutos
DEFAULT_KEEP_RUNS = 20   # conversaciones 🕒 que se conservan por tarea
MAX_RUNS = 50         # ejecuciones que se conservan en el historial por tarea
RETRY_DELAYS = (120, 600)   # segundos antes del 1.º y 2.º reintento (sólo errores transitorios)
STOP_WAIT = 10        # segundos máximos de espera a que una ejecución cancelada llegue a pararse de verdad
BAD_STATUSES = ("error", "denied", "timeout", "interrupted")   # los que cuentan en el punto rojo («skipped» no)

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, prompt TEXT NOT NULL, schedule TEXT NOT NULL,
  provider TEXT, model TEXT, workdir TEXT, mode TEXT DEFAULT 'plan', enabled INTEGER DEFAULT 1,
  next_run REAL, last_run REAL, last_status TEXT, last_conv TEXT, created REAL
);
CREATE TABLE IF NOT EXISTS task_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id TEXT NOT NULL,
  started REAL NOT NULL,
  finished REAL,
  status TEXT NOT NULL DEFAULT 'running',
  conv_id TEXT,
  summary TEXT,
  tokens_in INTEGER DEFAULT 0,
  tokens_out INTEGER DEFAULT 0,
  cost REAL DEFAULT 0,
  denied_count INTEGER DEFAULT 0,
  denied_detail TEXT,
  manual INTEGER DEFAULT 0,
  seen INTEGER DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_task_runs_task ON task_runs(task_id, id);
"""


LEVELS = ("manual", "semi", "auto")   # permisos propios de la tarea (ver ToolContext.task_level)


class TaskError(Exception):
    pass


def validate_schedule(s) -> dict:
    if not isinstance(s, dict):
        raise TaskError("Programación no válida")
    kind = s.get("kind")
    if kind == "interval":
        try:
            n = int(s.get("minutes"))
        except (TypeError, ValueError):
            raise TaskError("Indica cada cuántos minutos")
        if n < MIN_INTERVAL:
            raise TaskError(f"El intervalo mínimo es {MIN_INTERVAL} minutos")
        out = {"kind": "interval", "minutes": n}
        days = _validate_days(s.get("days"))
        if days:
            out["days"] = days
        win = _validate_window(s.get("window"))
        if win:
            out["window"] = win
        return out
    if kind == "daily":
        m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", str(s.get("time", "")))
        if not m:
            raise TaskError("La hora debe ser HH:MM")
        out = {"kind": "daily", "time": f"{int(m.group(1)):02d}:{m.group(2)}"}
        days = _validate_days(s.get("days"))
        if days:                                   # días de la semana: 0 = lunes … 6 = domingo
            out["days"] = days
        return out
    if kind == "once":
        try:
            at = float(s.get("at"))
        except (TypeError, ValueError):
            raise TaskError("Indica la fecha y la hora")
        return {"kind": "once", "at": at}
    raise TaskError("Tipo de programación desconocido")


def _validate_days(days) -> list[int] | None:
    if not days:
        return None
    try:
        d = sorted({int(x) for x in days})
    except (TypeError, ValueError):
        raise TaskError("Días de la semana no válidos")
    if not d or any(x < 0 or x > 6 for x in d):
        raise TaskError("Días de la semana no válidos")
    return d if len(d) < 7 else None


def _validate_window(w) -> dict | None:
    """Ventana horaria opcional de los intervalos: {"from": "HH:MM", "to": "HH:MM"} (desde < hasta)."""
    if not w:
        return None
    if not isinstance(w, dict):
        raise TaskError("La ventana horaria debe tener «desde» y «hasta» (HH:MM)")
    def hhmm(v):
        m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", str(v or ""))
        if not m:
            raise TaskError("La ventana horaria debe ser HH:MM")
        return int(m.group(1)) * 60 + int(m.group(2))
    f, t = hhmm(w.get("from")), hhmm(w.get("to"))
    if f >= t:
        raise TaskError("La ventana horaria debe empezar antes de terminar")
    return {"from": f"{f // 60:02d}:{f % 60:02d}", "to": f"{t // 60:02d}:{t % 60:02d}"}


def _window_minutes(s: dict) -> tuple[int, int]:
    w = s.get("window") or {}
    f = w.get("from", "00:00")
    t = w.get("to", "24:00")
    fh, fm = (int(x) for x in f.split(":"))
    th, tm = (int(x) for x in t.split(":"))
    return fh * 60 + fm, th * 60 + tm


def next_run(s: dict, after: float) -> float | None:
    """Próxima ejecución estrictamente posterior a `after`, o None si ya no hay (tarea de una sola vez).

    En los intervalos con días o ventana horaria, los huecos fuera de ellos se saltan (la cadencia sigue contando
    desde `after`: no se ejecuta más veces para ponerse al día)."""
    if s["kind"] == "interval":
        cand = after + s["minutes"] * 60
        if not s.get("days") and not s.get("window"):
            return cand
        days = set(s.get("days") or range(7))
        f_min, t_min = _window_minutes(s)
        for _ in range(20000):                    # cota: más de un mes de huecos con el intervalo mínimo
            t = time.localtime(cand)
            hm = t.tm_hour * 60 + t.tm_min
            if t.tm_wday in days and f_min <= hm < t_min:
                return cand
            cand += s["minutes"] * 60
        return cand
    if s["kind"] == "once":
        return s["at"] if s["at"] > after else None
    hh, mm = (int(x) for x in s["time"].split(":"))
    t = time.localtime(after)
    days = set(s.get("days") or range(7))
    for add in range(0, 8):
        cand = time.mktime((t.tm_year, t.tm_mon, t.tm_mday + add, hh, mm, 0, 0, 0, -1))
        if cand > after and time.localtime(cand).tm_wday in days:
            return cand
    return None


def catch_up_window(s: dict) -> float:
    """Segundos durante los que una ejecución vencida se recupera al arrancar o tras un apagón.

    Fuera de esta ventana se registra «skipped» y la tarea pasa al siguiente hueco."""
    if s["kind"] == "daily":
        return 12 * 3600
    if s["kind"] == "once":
        return 24 * 3600
    return s["minutes"] * 60


def task_timeout(task: dict) -> float:
    """Segundos máximos de una ejecución completa (campo timeout_min, por defecto 30 min, máx. 240)."""
    try:
        m = float(task.get("timeout_min") or DEFAULT_TIMEOUT)
    except (TypeError, ValueError):
        m = float(DEFAULT_TIMEOUT)
    return max(0.1, min(m, MAX_TIMEOUT)) * 60


def validate_timeout(v) -> float | None:
    if v is None or v == "":
        return None
    try:
        m = float(v)
    except (TypeError, ValueError):
        raise TaskError("El tiempo máximo debe ser un número de minutos")
    if not 0 < m <= MAX_TIMEOUT:
        raise TaskError(f"El tiempo máximo debe ser de hasta {MAX_TIMEOUT} minutos")
    return m


def validate_keep_runs(v) -> int | None:
    if v is None or v == "":
        return None
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise TaskError("Las conversaciones a conservar deben ser un número")
    if not 1 <= n <= 50:
        raise TaskError("Conserva entre 1 y 50 conversaciones")
    return n


_DAY_PHRASE = {0: "los lunes", 1: "los martes", 2: "los miércoles", 3: "los jueves", 4: "los viernes",
               5: "los sábados", 6: "los domingos"}


def _days_phrase(d: list[int] | None) -> str | None:
    if not d:
        return None
    if d == [0, 1, 2, 3, 4]:
        return "de lunes a viernes"
    if d == [5, 6]:
        return "los fines de semana"
    return "los " + ", ".join(_DAY_PHRASE[x][4:] for x in d)


def describe(s: dict) -> str:
    if s["kind"] == "interval":
        parts = [f"cada {s['minutes']} min"]
        ph = _days_phrase(s.get("days"))
        if ph:
            parts.append(ph)
        if s.get("window"):
            parts.append(f"de {s['window']['from']} a {s['window']['to']}")
        return ", ".join(parts)
    if s["kind"] == "daily":
        ph = _days_phrase(s.get("days"))
        return f"{ph} a las {s['time']}" if ph else f"cada día a las {s['time']}"
    return "una vez, " + time.strftime("%d/%m/%Y %H:%M", time.localtime(s["at"]))


_DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
          "noviembre", "diciembre")


def render_prompt(text: str, now: float | None = None) -> str:
    """Sustituye las variables del encargo al ejecutar la tarea:
    {fecha} (hoy, dd/mm/aaaa) · {ayer} · {hora} (HH:MM) · {dia_semana} · {semana} (nº de semana ISO) · {mes}."""
    now = time.time() if now is None else now
    t = time.localtime(now)
    vals = {
        "fecha": time.strftime("%d/%m/%Y", t),
        "ayer": time.strftime("%d/%m/%Y", time.localtime(now - 86400)),
        "hora": time.strftime("%H:%M", t),
        "dia_semana": _DIAS[t.tm_wday],
        "semana": str(int(time.strftime("%V", t))),
        "mes": _MESES[t.tm_mon - 1],
    }
    return re.sub(r"\{(fecha|ayer|hora|dia_semana|semana|mes)\}",
                  lambda m: vals[m.group(1).lower()], str(text or ""), flags=re.I)


def classify_failure(code: int | None, text: str) -> str:
    """Clasifica un error de la API: «quota» (cuota agotada: no se reintenta), «transient» (429/5xx/red: se
    reintenta) o «fatal» (el resto, tampoco se reintenta)."""
    low = str(text or "").lower()
    if re.search(r"cuota|quota|insufficient|billing|cr[eé]ditos?|saldo", low):
        return "quota"
    if code == 429 or (code is not None and 500 <= code <= 599):
        return "transient"
    if re.search(r"\b(429|5\d\d)\b|timeout|timed out|connection|conexi[oó]n|tempora[lr]|reset|network", low):
        return "transient"
    return "fatal"


def run_outcome(text: str, error: str | None, denied_count: int, tools_ok: int,
                all_effect_denied: bool = False) -> str:
    """Estado final de una ejecución: «error» si hubo error (aunque haya texto parcial), «denied» si las
    denegaciones impidieron completar nada o si TODAS las acciones con efecto que intentó fueron denegadas
    (aunque el modelo haya escrito texto), y «ok» (con aviso) en el resto."""
    if error:
        return "error"
    if all_effect_denied:
        return "denied"
    if denied_count and not str(text or "").strip() and not tools_ok:
        return "denied"
    return "ok"


def denied_note(denied: list[dict]) -> str:
    """«⚠ N acciones necesitaban permiso y no se hicieron: …» (se añade al final del resultado)."""
    items = "; ".join((f"{d.get('tool', '?')} ({d['summary']})" if d.get("summary") else str(d.get("tool", "?")))
                      for d in denied[:5])
    more = f" y {len(denied) - 5} más" if len(denied) > 5 else ""
    return f"⚠ {len(denied)} acciones necesitaban permiso y no se hicieron: {items}{more}"


def validate_write_roots(roots) -> list[str]:
    """Valida y resuelve la lista de carpetas de escritura propias de una tarea.

    Devuelve la lista de rutas absolutas resueltas. Lanza TaskError si alguna no cumple las reglas.
    """
    if roots is None:
        return []
    if not isinstance(roots, (list, tuple)):
        raise TaskError("Las carpetas de escritura deben ser una lista")
    out: list[str] = []
    seen: set[str] = set()
    home = Path.home().resolve()
    for raw in roots:
        if not isinstance(raw, str) or not raw.strip():
            raise TaskError("Cada carpeta de escritura debe ser una ruta de texto")
        p0 = Path(raw.strip())
        if not p0.is_absolute():
            raise TaskError(f"La carpeta de escritura debe ser absoluta: {raw}")
        try:
            p = p0.resolve()
        except (OSError, RuntimeError):
            raise TaskError(f"No se pudo resolver la carpeta: {raw}")
        # raíz de unidad
        if p == Path(p.anchor) or p.parent == p:
            raise TaskError(f"No se puede usar la raíz de una unidad como carpeta de escritura: {p}")
        # carpeta personal del usuario
        if p == home:
            raise TaskError(f"No se puede usar la carpeta personal del usuario como carpeta de escritura: {p}")
        # debe existir o poder crearse
        if p.exists():
            if not p.is_dir():
                raise TaskError(f"No es una carpeta: {p}")
        else:
            cur = p
            while cur != cur.parent and not cur.exists():
                cur = cur.parent
            if not cur.exists() or not cur.is_dir():
                raise TaskError(f"La carpeta no existe ni se puede crear: {p}")
        key = str(p)
        if key not in seen:
            seen.add(key)
            out.append(key)
    return out


class TaskStore:
    def __init__(self, db):
        self.db = db
        for stmt in SCHEMA.strip().split(";"):
            if stmt.strip():
                db._q(stmt)
        try:   # nivel de permisos propio de cada tarea (manual | semi | auto); vacío = el del chat
            db._q("ALTER TABLE tasks ADD COLUMN level TEXT")
        except Exception:  # noqa: BLE001  (ya existe)
            pass
        try:   # carpetas de escritura propias de la tarea
            db._q("ALTER TABLE tasks ADD COLUMN write_roots TEXT")
        except Exception:  # noqa: BLE001  (ya existe)
            pass
        try:   # «solo crear»: no sobrescribe ni edita
            db._q("ALTER TABLE tasks ADD COLUMN create_only INTEGER DEFAULT 0")
        except Exception:  # noqa: BLE001  (ya existe)
            pass
        try:   # tiempo máximo de cada ejecución (minutos)
            db._q("ALTER TABLE tasks ADD COLUMN timeout_min REAL")
        except Exception:  # noqa: BLE001  (ya existe)
            pass
        try:   # conversaciones 🕒 que se conservan por tarea
            db._q("ALTER TABLE tasks ADD COLUMN keep_runs INTEGER")
        except Exception:  # noqa: BLE001  (ya existe)
            pass
        self._mark_interrupted()

    def _mark_interrupted(self) -> None:
        """Al arrancar, la ejecución que se quedó a medias (la aplicación se cerró) pasa a «interrupted»:
        queda constancia, pero NO se repite sola. La tarea también queda marcada con ese último estado."""
        now = time.time()
        rows = self.db._q("SELECT id, task_id FROM task_runs WHERE status='running'").fetchall()
        for rid, tid in rows:
            self.db._q("UPDATE task_runs SET status='interrupted', finished=?, summary=?, seen=0 WHERE id=?",
                       (now, "La aplicación se cerró durante la ejecución", rid))
            self.db._q("UPDATE tasks SET last_status=? WHERE id=?",
                       ("Interrumpida: La aplicación se cerró durante la ejecución", tid))

    def _row(self, r) -> dict:
        d = dict(r)
        d["schedule"] = json.loads(d["schedule"])
        d["enabled"] = bool(d["enabled"])
        wr = d.get("write_roots")
        if isinstance(wr, str):
            try:
                wr = json.loads(wr)
            except (ValueError, TypeError):
                wr = None
        if not wr:
            wr = None
        else:
            wr = [str(x) for x in wr]
        d["write_roots"] = wr
        d["create_only"] = bool(d.get("create_only"))
        try:
            d["timeout_min"] = float(d.get("timeout_min") or DEFAULT_TIMEOUT)
        except (TypeError, ValueError):
            d["timeout_min"] = float(DEFAULT_TIMEOUT)
        d["keep_runs"] = int(d.get("keep_runs") or DEFAULT_KEEP_RUNS)
        d["when"] = describe(d["schedule"])
        return d

    def list(self) -> list[dict]:
        return [self._row(r) for r in self.db._q("SELECT * FROM tasks ORDER BY created").fetchall()]

    def get(self, tid: str) -> dict | None:
        r = self.db._q("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
        return self._row(r) if r else None

    def create(self, name: str, prompt: str, schedule, provider: str | None, model: str | None,
               workdir: str | None, mode: str, level: str | None = None,
               write_roots=None, create_only: bool = False, timeout_min=None, keep_runs=None) -> dict:
        if not name.strip() or not prompt.strip():
            raise TaskError("Falta el nombre o el encargo")
        sch = validate_schedule(schedule)
        nxt = next_run(sch, time.time())
        if nxt is None:
            raise TaskError("Esa fecha ya pasó")
        wr = validate_write_roots(write_roots) if write_roots else None
        if not wr:
            wr = None
        tm = validate_timeout(timeout_min)
        kr = validate_keep_runs(keep_runs)
        tid = uuid.uuid4().hex[:10]
        self.db._q("INSERT INTO tasks (id,name,prompt,schedule,provider,model,workdir,mode,enabled,next_run,created,"
                   "write_roots,create_only,timeout_min,keep_runs) VALUES (?,?,?,?,?,?,?,?,1,?,?,?,?,?,?)",
                   (tid, name.strip()[:80], prompt.strip(), json.dumps(sch), provider, model, workdir or None,
                    mode if mode in ("plan", "edits") else "plan", nxt, time.time(),
                    json.dumps(wr) if wr is not None else None, 1 if create_only else 0, tm, kr))
        if level in LEVELS:
            self.db._q("UPDATE tasks SET level=? WHERE id=?", (level, tid))
        return self.get(tid)

    def update(self, tid: str, **f) -> dict | None:
        cur = self.get(tid)
        if not cur:
            return None
        sets, args = [], []
        for k in ("name", "prompt", "provider", "model", "workdir"):
            if k in f:
                sets.append(f"{k}=?")
                args.append(f[k])
        if "mode" in f:                      # normaliza: sólo «plan» o «edits»
            sets.append("mode=?")
            args.append(f["mode"] if f["mode"] in ("plan", "edits") else "plan")
        if "level" in f:                     # normaliza: manual | semi | auto; otro valor = sin nivel propio
            sets.append("level=?")
            args.append(f["level"] if f["level"] in LEVELS else None)
        if "write_roots" in f:
            wr = f["write_roots"]
            wr = validate_write_roots(wr) if wr else None
            if not wr:
                wr = None
            sets.append("write_roots=?")
            args.append(json.dumps(wr) if wr is not None else None)
        if "create_only" in f:
            sets.append("create_only=?")
            args.append(1 if f["create_only"] else 0)
        if "timeout_min" in f:
            sets.append("timeout_min=?")
            args.append(validate_timeout(f["timeout_min"]))
        if "keep_runs" in f:
            sets.append("keep_runs=?")
            args.append(validate_keep_runs(f["keep_runs"]))
        if "schedule" in f:
            sch = validate_schedule(f["schedule"])
            nxt = next_run(sch, time.time())
            if nxt is None:
                raise TaskError("Esa fecha ya pasó: edítala")
            sets += ["schedule=?", "next_run=?"]
            args += [json.dumps(sch), nxt]
        if "enabled" in f:
            sets.append("enabled=?")
            args.append(1 if f["enabled"] else 0)
            if f["enabled"] and "schedule" not in f:
                nxt = next_run(cur["schedule"], time.time())
                if nxt is None:
                    raise TaskError("Esa fecha ya pasó: edítala")
                sets.append("next_run=?")
                args.append(nxt)
        if sets:
            self.db._q(f"UPDATE tasks SET {', '.join(sets)} WHERE id=?", (*args, tid))
        return self.get(tid)

    def delete(self, tid: str, with_convs: bool = False) -> int:
        """Borra la tarea (y su historial). Con `with_convs` borra también las conversaciones 🕒 que dejó
        (el número se muestra en la confirmación de la interfaz). Devuelve las conversaciones borradas."""
        convs = self.conv_ids(tid) if with_convs else []
        self.db._q("DELETE FROM task_runs WHERE task_id=?", (tid,))
        self.db._q("DELETE FROM tasks WHERE id=?", (tid,))
        for cid in convs:
            try:
                self.db.delete_conversation(cid)
            except Exception:  # noqa: BLE001  (una conversación ya borrada no debe tumbar el borrado de la tarea)
                log.exception("No se pudo borrar la conversación %s de la tarea %s", cid, tid)
        return len(convs)

    def conv_ids(self, tid: str) -> list[str]:
        """Conversaciones 🕒 que ha dejado esta tarea (las que aún existen en la base de datos)."""
        return [r[0] for r in self.db._q(
            "SELECT DISTINCT conv_id FROM task_runs WHERE task_id=? AND conv_id IS NOT NULL", (tid,)).fetchall()]

    def due(self, now: float) -> list[dict]:
        return [self._row(r) for r in self.db._q(
            "SELECT * FROM tasks WHERE enabled=1 AND next_run IS NOT NULL AND next_run<=?", (now,)).fetchall()]

    # Ejecuciones (historial) ------------------------------------------------------------
    def runs(self, tid: str, limit: int = 10) -> list[dict]:
        rows = self.db._q("SELECT * FROM task_runs WHERE task_id=? ORDER BY id DESC LIMIT ?", (tid, limit)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["manual"] = bool(d.get("manual"))
            out.append(d)
        return out

    def start_run(self, task: dict, manual: bool = False, now: float | None = None, advance: bool = True) -> int:
        """Al empezar: se guarda la fila «running» y se avanza next_run ANTES de ejecutar (salvo las manuales,
        que no tocan la programación, y salvo que quien llama ya lo haya avanzado con `advance=False`). Así,
        un corte no repite la tarea ni se ejecuta dos veces."""
        now = time.time() if now is None else now
        cur = self.db._q("INSERT INTO task_runs (task_id, started, status, manual) VALUES (?,?, 'running', ?)",
                         (task["id"], now, 1 if manual else 0))
        if not manual and advance:
            self.advance_next(task, now)
        return cur.lastrowid

    def attach_conv(self, run_id, conv_id: str) -> None:
        """Guarda la conversación de una ejecución en cuanto nace (la fila ya existe, en «running»): aunque
        la aplicación se cierre o la ejecución se cancele a medias, se sabe qué conversación mirar."""
        if not run_id:
            return
        self.db._q("UPDATE task_runs SET conv_id=? WHERE id=? AND conv_id IS NULL", (conv_id, run_id))

    def mark_run_seen(self, run_id: int) -> None:
        """Marca una ejecución como vista (la tarjeta del resumen diario deja de aparecer)."""
        try:
            self.db._q("UPDATE task_runs SET seen=1 WHERE id=?", (int(run_id),))
        except (TypeError, ValueError):
            return

    def advance_next(self, task: dict, now: float | None = None) -> None:
        """Próxima ejecución desde la hora programada; si la ejecución dura más que el intervalo (o se empezó
        tarde), se salta al siguiente hueco futuro sin encadenar ejecuciones."""
        now = time.time() if now is None else now
        base = task["next_run"] or now
        nxt = next_run(task["schedule"], base)
        while nxt is not None and nxt <= now:
            nxt = next_run(task["schedule"], nxt)
        self.db._q("UPDATE tasks SET next_run=? WHERE id=?", (nxt, task["id"]))

    def finish_run(self, run_id: int, result: dict, task: dict | None = None) -> None:
        """Cierra una ejecución con su resultado estructurado {status, conv, summary, tokens_in, tokens_out,
        cost, denied_count, denied_detail} y actualiza la tarea (última ejecución y retención).

        Robusto ante fallos de la base de datos: se reintenta una vez y, si vuelve a fallar, se fuerza el cierre
        mínimo de la fila (nunca se queda «running») y se registra el error."""
        try:
            self._finish_run(run_id, result, task)
        except Exception:  # noqa: BLE001  (un fallo puntual de la BD no debe dejar la ejecución «running»)
            log.exception("No se pudo cerrar la ejecución %s de tareas; se reintenta", run_id)
            try:
                self._finish_run(run_id, result, task)
            except Exception:  # noqa: BLE001
                log.exception("Segundo intento fallido al cerrar la ejecución %s de tareas", run_id)
                self._force_close(run_id, result)

    def _finish_run(self, run_id: int, result: dict, task: dict | None = None) -> None:
        row = self.db._q("SELECT task_id, started FROM task_runs WHERE id=?", (run_id,)).fetchone()
        if not row:
            return
        tid = row["task_id"]
        if task is None:
            task = self.get(tid)
        status = str(result.get("status") or "ok")
        summary = " ".join(str(result.get("summary") or "").split())[:300]
        conv = result.get("conv") or None
        now = time.time()
        seen = 0 if status in BAD_STATUSES else 1
        self.db._q("UPDATE task_runs SET finished=?, status=?, conv_id=?, summary=?, tokens_in=?, tokens_out=?, "
                   "cost=?, denied_count=?, denied_detail=?, seen=? WHERE id=?",
                   (now, status, conv, summary, int(result.get("tokens_in") or 0), int(result.get("tokens_out") or 0),
                    float(result.get("cost") or 0.0), int(result.get("denied_count") or 0),
                    result.get("denied_detail") or None, seen, run_id))
        text = {"ok": "Terminada", "error": "Falló", "denied": "Denegada", "timeout": "Tiempo agotado",
                "skipped": "Saltada", "interrupted": "Interrumpida"}.get(status, status.capitalize())
        self.db._q("UPDATE tasks SET last_run=?, last_status=?, last_conv=? WHERE id=?",
                   (now, (f"{text}: {summary}" if summary else text)[:300], conv, tid))
        self._trim(tid)
        if task:
            self.prune_convs(task)

    def _force_close(self, run_id: int, result: dict) -> None:
        """Último recurso cuando la base de datos falla: quita el estado «running» de la fila aunque el resto
        del resultado no se pueda guardar (se registra el error en su resumen)."""
        try:
            self.db._q("UPDATE task_runs SET status=?, finished=?, summary=? WHERE id=? AND status='running'",
                       (str(result.get("status") or "error"), time.time(),
                        "No se pudo guardar el resultado completo de la ejecución", run_id))
        except Exception:  # noqa: BLE001  (si ni esto funciona, ya queda el log del error)
            log.exception("No se pudo cerrar la ejecución %s de tareas ni siquiera de forma mínima", run_id)

    def record_skip(self, task: dict, summary: str, now: float | None = None, manual: bool = False) -> int:
        """Registra una ejecución que no se hizo («skipped»: informativa, `seen=1`, no cuenta como fallo) y,
        si es programada, avanza next_run. También poda las conversaciones, como el resto de cierres."""
        now = time.time() if now is None else now
        cur = self.db._q("INSERT INTO task_runs (task_id, started, finished, status, summary, manual, seen) "
                         "VALUES (?,?,?,?,?,?,1)", (task["id"], now, now, "skipped", summary[:300], 1 if manual else 0))
        if not manual:
            self.advance_next(task, now)
        self.db._q("UPDATE tasks SET last_run=?, last_status=? WHERE id=?",
                   (now, f"Saltada: {summary}"[:300], task["id"]))
        self._trim(task["id"])
        self.prune_convs(task)
        return cur.lastrowid

    def _trim(self, tid: str) -> None:
        """Conserva sólo las últimas MAX_RUNS ejecuciones por tarea."""
        self.db._q("DELETE FROM task_runs WHERE task_id=? AND id NOT IN "
                   "(SELECT id FROM task_runs WHERE task_id=? ORDER BY id DESC LIMIT ?)", (tid, tid, MAX_RUNS))

    def prune_convs(self, task: dict) -> None:
        """Retención: las conversaciones 🕒 de una tarea se limitan a las últimas `keep_runs` (por defecto 20);
        las antiguas se borran con su tombstone, como al borrar una conversación."""
        try:
            keep = int(task.get("keep_runs") or DEFAULT_KEEP_RUNS)
        except (TypeError, ValueError):
            keep = DEFAULT_KEEP_RUNS
        rows = self.db._q("SELECT id, conv_id FROM task_runs WHERE task_id=? AND conv_id IS NOT NULL "
                          "ORDER BY id DESC", (task["id"],)).fetchall()
        for r in rows[keep:]:
            try:
                self.db.delete_conversation(r["conv_id"])
            except Exception:  # noqa: BLE001  (una conversación ya borrada no debe tumbar la ejecución)
                log.exception("No se pudo borrar la conversación antigua de la tarea «%s»", task.get("name"))
            self.db._q("UPDATE task_runs SET conv_id=NULL WHERE id=?", (r["id"],))

    def unseen_failures(self) -> int:
        """Ejecuciones con error, denegadas, agotadas o interrumpidas que aún no se han visto. Las «skipped»
        (p. ej. «El equipo estaba apagado») son informativas y no cuentan en el punto rojo."""
        marks = ",".join("?" for _ in BAD_STATUSES)
        return self.db._q(f"SELECT COUNT(*) FROM task_runs WHERE seen=0 AND status IN ({marks})",
                          BAD_STATUSES).fetchone()[0]

    def mark_seen(self) -> None:
        self.db._q("UPDATE task_runs SET seen=1 WHERE seen=0")


async def chat_attempt(app, token: str, body: dict, track: dict | None = None,
                       on_start=None) -> dict:
    """Una ejecución contra el propio /api/chat (herramientas, memoria, uso…). Devuelve
    {code, conv, text, error, denied, tools_ok, effect_ok, effect_total, effect_denied}. `track["conv"]` guarda
    la conversación en cuanto nace (para poder cancelarla si se agota el tiempo) y `on_start(cid)` se llama al
    crearla. Los `effect_*` cuentan las herramientas con efectos (escritura, comandos…): `effect_ok` las que
    llegaron a ejecutarse, `effect_denied` las denegadas y `effect_total` todas las que se intentaron. Se cuentan
    EN CUANTO LLEGA cada evento (y el `done` los confirma): si el stream se corta a mitad, la ejecución sabe que
    ya hizo cambios y no reintenta sobre ellos."""
    import httpx
    from .tools import COMMAND_TOOLS, WRITE_TOOLS   # herramientas con efectos (escritura, comandos…)
    efectivas = WRITE_TOOLS | COMMAND_TOOLS
    out = {"code": None, "conv": None, "text": "", "error": None, "denied": [], "tools_ok": 0,
           "effect_ok": 0, "effect_total": 0, "effect_denied": 0}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://tarea",
                                 timeout=3600) as c:
        async with c.stream("POST", "/api/chat", json=body, headers={"Authorization": f"Bearer {token}"}) as r:
            out["code"] = r.status_code
            if r.status_code >= 400:
                detail = (await r.aread()).decode("utf-8", "replace")
                try:
                    detail = json.loads(detail).get("detail", detail)
                except ValueError:
                    pass
                out["error"] = str(detail)
                return out
            async for line in r.aiter_lines():
                if not line.startswith("data:"):
                    continue
                ev = json.loads(line[5:])
                if ev["type"] == "start":
                    out["conv"] = ev["conversation_id"]
                    if track is not None:
                        track["conv"] = ev["conversation_id"]
                    if on_start:
                        on_start(ev["conversation_id"])
                elif ev["type"] == "content":
                    out["text"] += ev["text"]
                elif ev["type"] == "error":
                    out["error"] = ev["message"]
                elif ev["type"] == "tool_call" and ev.get("name") in efectivas:
                    out["effect_total"] += 1    # se cuenta AL LLEGAR: si el stream cae a mitad, no se reintenta
                elif ev["type"] == "tool_result" and ev.get("name") in efectivas:
                    res = str(ev.get("result") or "")
                    if res.startswith(("Denegado", "Bloqueado")):
                        out["effect_denied"] += 1
                    elif not res.startswith(("Error", "El usuario")):
                        out["effect_ok"] += 1
                elif ev["type"] == "done":
                    out["denied"] = ev.get("denied") or []
                    out["tools_ok"] = int(ev.get("tools_ok") or 0)
                    for k in ("effect_ok", "effect_total", "effect_denied"):
                        out[k] = int(ev.get(k) or 0)
    return out


class RunSlot:
    """Permiso del semáforo de ejecuciones simultáneas. Se suelta durante las esperas largas (los reintentos)
    para no bloquear a las demás tareas y se vuelve a pedir al terminar la espera."""

    def __init__(self, sem: asyncio.Semaphore):
        self._sem = sem
        self.held = False

    async def acquire(self) -> None:
        await self._sem.acquire()
        self.held = True

    def release(self) -> None:
        if self.held:
            self.held = False
            self._sem.release()


class Scheduler:
    """Bucle que ejecuta las tareas vencidas (hasta 2 a la vez; nunca una tarea consigo misma).

    `runner(task) -> dict` con {status, conv, summary, tokens_in, tokens_out, cost, denied_count, denied_detail}.

    `stop_run(task)` (opcional) para la ejecución de una tarea (su generación incluida) y espera su final real:
    se llama al agotarse el tiempo o cancelarse, ANTES de soltar el semáforo, para que la ejecución no siga
    corriendo con las herramientas sin límite por detrás.

    `daily` (opcional) es una función sin argumentos que se ejecuta al arrancar y cada 24 horas en un hilo aparte
    (por ejemplo, la limpieza de las copias de «deshacer»).

    `hourly` (opcional) se ejecuta cada hora en un hilo aparte (por ejemplo, podar los chats temporales)."""

    def __init__(self, store: TaskStore, runner, daily=None, stop_run=None, hourly=None):
        self.store, self.runner, self.daily, self.stop_run, self.hourly = store, runner, daily, stop_run, hourly
        self.running: set[str] = set()
        self.paused = False
        self._task: asyncio.Task | None = None
        self._locks: dict[str, asyncio.Lock] = {}
        self._sem = asyncio.Semaphore(2)   # máximo de ejecuciones simultáneas
        self._spawned: set[asyncio.Task] = set()

    def pause(self) -> None:
        self.paused = True

    def resume(self) -> None:
        self.paused = False

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    def stop(self) -> None:
        if self._task:
            self._task.cancel()
        for t in list(self._spawned):
            t.cancel()

    def busy(self, tid: str) -> bool:
        """¿Hay una ejecución de esta tarea en curso o esperando turno?"""
        lock = self._locks.get(tid)
        return tid in self.running or bool(lock and lock.locked())

    async def _loop(self) -> None:
        next_daily = 0.0  # 0 = toca ya (al arrancar)
        next_hourly = time.time() + 3600   # el arranque ya hace su propia limpieza
        while True:
            try:
                if not self.paused:
                    for t in self.store.due(time.time()):
                        self._spawn(t)
                if self.hourly and time.time() >= next_hourly:
                    next_hourly = time.time() + 3600
                    await asyncio.to_thread(self.hourly)   # en un hilo: no retrasa ni bloquea el servidor
                if self.daily and time.time() >= next_daily:
                    next_daily = time.time() + 86400
                    await asyncio.to_thread(self.daily)   # en un hilo: no retrasa ni bloquea el servidor
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001  (una tarea que falla no debe parar el planificador)
                log.exception("Error en el bucle del planificador de tareas")
            await asyncio.sleep(CHECK_EVERY)

    def _spawn(self, task: dict, manual: bool = False) -> None:
        """Lanza una ejecución sin bloquear al resto de tareas del planificador."""
        t = asyncio.create_task(self.run_now(task, manual=manual))
        self._spawned.add(t)
        t.add_done_callback(self._spawned.discard)

    def spawn_manual(self, task: dict) -> None:
        """«Ejecutar ahora»: queda guardada en `_spawned`, para que `stop()` también la cancele al cerrar."""
        self._spawn(task, manual=True)

    async def _stop_and_wait(self, task: dict) -> None:
        """Para la ejecución de la tarea (generación incluida) y espera a que termine de verdad, con tope corto.
        Hay que hacerlo antes de soltar el semáforo; si no, la generación seguiría corriendo sin límite."""
        if not self.stop_run:
            return
        try:
            await asyncio.wait_for(self.stop_run(task), STOP_WAIT)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001  (el tope está para no bloquear al resto de tareas)
            log.exception("No se pudo parar del todo la ejecución de la tarea «%s»", task.get("name"))

    async def run_now(self, task: dict, manual: bool = False, now: float | None = None) -> None:
        now = time.time() if now is None else now
        tid = task["id"]
        lock = self._locks.setdefault(tid, asyncio.Lock())
        if self.busy(tid):
            # la misma tarea nunca se solapa consigo misma: si le toca mientras la anterior está de verdad en
            # curso, se registra «skipped»; si la anterior sólo espera turno, ya hay una ejecución suya en cola
            # y no se registra nada (si no, sería un «skipped» falso)
            if not manual and tid in self.running:
                self.store.record_skip(task, "Se seguía ejecutando la anterior", now)
            return
        async with lock:
            try:
                if not manual and task.get("next_run"):
                    lag = now - task["next_run"]
                    if lag > catch_up_window(task["schedule"]):
                        if task["schedule"]["kind"] == "interval":
                            # un hueco perdido de un intervalo no es un fallo: se recalcula el siguiente, sin aviso
                            self.store.advance_next(task, now)
                        else:
                            hhmm = time.strftime("%H:%M", time.localtime(task["next_run"]))
                            self.store.record_skip(task, f"El equipo estaba apagado (tocaba a las {hhmm})", now)
                        return
                if not manual:
                    # «en cola»: se avanza la programación en cuanto se decide ejecutarla, ANTES de esperar el
                    # semáforo; si no, la tarea seguiría vencida mientras espera turno y se registraría un
                    # «skipped» falso. El cierre ya no debe volver a avanzarla (start_run con advance=False).
                    self.store.advance_next(task, now)
                slot = RunSlot(self._sem)
                await slot.acquire()
                try:
                    # antes de ejecutar (y de crear filas) se vuelve a leer la tarea: puede haberse pausado,
                    # borrado o editada mientras esperaba turno
                    fresh = self.store.get(tid)
                    if fresh is None:
                        return                       # borrada: nunca se crean filas de una tarea que ya no existe
                    if not fresh["enabled"] and task.get("enabled"):
                        return                       # la pausaron mientras esperaba turno
                    fresh["_slot"] = slot            # para soltar el semáforo durante la espera de un reintento
                    self.running.add(tid)
                    run_id = self.store.start_run(fresh, manual=manual, now=now, advance=False)
                    fresh["_run_id"] = run_id        # para guardar la conversación en la fila en cuanto nazca
                    result: dict | None = None
                    try:
                        result = await asyncio.wait_for(self.runner(fresh), task_timeout(fresh))
                    except asyncio.TimeoutError:
                        result = {"status": "timeout", "conv": fresh.get("_conv"),
                                  "summary": f"Tiempo agotado (máximo {round(task_timeout(fresh) / 60)} min): "
                                             "se canceló la ejecución"}
                        await self._stop_and_wait(fresh)   # pararla y esperar su final real
                    except asyncio.CancelledError:
                        result = {"status": "interrupted", "conv": fresh.get("_conv"),
                                  "summary": "Se canceló la ejecución"}
                        with contextlib.suppress(asyncio.CancelledError, Exception):
                            await self._stop_and_wait(fresh)
                        raise
                    except Exception as e:  # noqa: BLE001  (una tarea que falla no debe parar el planificador)
                        log.exception("Falló la ejecución de la tarea «%s»", task.get("name"))
                        result = {"status": "error", "conv": fresh.get("_conv"), "summary": f"Falló: {e}"}
                    finally:
                        if result is not None:        # nunca se queda la fila en «running»
                            self.store.finish_run(run_id, result, fresh)
                finally:
                    self.running.discard(tid)
                    slot.release()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001  (una tarea que falla no debe tumbar el planificador)
                log.exception("Falló al programar la ejecución de la tarea «%s»", task.get("name"))


# --- Instancia única por carpeta de datos -------------------------------------------------------
# Dos procesos con el mismo DATA_DIR tendrían cada uno su planificador y ejecutarían las mismas tareas a la vez
# (el solape sólo se evita dentro de cada proceso). Al arrancar se toma un archivo de bloqueo con el PID: si otra
# instancia viva lo tiene, esta no arranca el planificador y lo deja escrito en el log. Las pruebas usan carpetas
# de datos temporales distintas, así que nunca se bloquean entre sí.

_LOCK_HELD: Path | None = None


def instance_lock_path() -> Path:
    from .config import DATA_DIR
    return Path(DATA_DIR) / "scheduler.lock"


def _pid_alive(pid: int) -> bool:
    """¿Existe ese proceso? En Windows no vale os.kill(pid, 0): Terminaría el proceso."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        k32 = ctypes.windll.kernel32
        handle = k32.OpenProcess(0x00100000 | 0x1000, False, int(pid))   # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            return k32.WaitForSingleObject(handle, 0) == 258             # WAIT_TIMEOUT: sigue vivo
        finally:
            k32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:            # PermissionError: existe, pero es de otro usuario
        return True
    return True


def acquire_instance_lock() -> bool:
    """Toma el bloqueo de instancia única de la carpeta de datos. False si otra instancia viva ya lo tiene."""
    global _LOCK_HELD
    path = instance_lock_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return True                        # sin carpeta de datos no hay nada que proteger
    for _ in range(3):
        try:
            with open(path, "x", encoding="utf-8") as fh:
                fh.write(str(os.getpid()))
            _LOCK_HELD = path
            return True
        except FileExistsError:
            try:
                other = int((path.read_text(encoding="utf-8") or "0").strip() or "0")
            except (OSError, ValueError):
                other = 0
            if other and other != os.getpid() and _pid_alive(other):
                log.warning("Otra instancia de G3 (PID %d) ya usa esta carpeta de datos: esta instancia no "
                            "arranca su planificador de tareas para no duplicar ejecuciones.", other)
                return False
            try:
                path.unlink()              # bloqueo caducado (o de este mismo proceso): se toma de nuevo
            except OSError:
                return False
        except OSError:
            return True                    # no se pudo escribir el archivo: no se bloquea nada
    return False


def release_instance_lock() -> None:
    """Suelta el bloqueo al apagar (sólo si el archivo sigue siendo nuestro)."""
    global _LOCK_HELD
    if _LOCK_HELD is None:
        return
    try:
        if int((_LOCK_HELD.read_text(encoding="utf-8") or "0").strip() or "0") == os.getpid():
            _LOCK_HELD.unlink()
    except (OSError, ValueError):
        pass
    _LOCK_HELD = None
