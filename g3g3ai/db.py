"""Historial de conversaciones en SQLite."""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
import unicodedata
import time
import uuid
from pathlib import Path

log = logging.getLogger("g3g3ai.db")

# Columnas añadidas después de la primera versión del esquema (ALTER TABLE). Se aplican al abrir la base de datos.
MIGRATIONS = (
    ("conversations", "summary TEXT"), ("conversations", "summary_upto INTEGER"),
    ("messages", "uid TEXT"), ("conversations", "workdir TEXT"),
    ("conversations", "project_id TEXT"), ("projects", "team_id TEXT"),
    ("conversations", "pinned REAL"), ("conversations", "favorite INTEGER"),
    ("conversations", "marked REAL"), ("conversations", "kind TEXT"),
    ("conversations", "profile TEXT"), ("conversations", "tags TEXT"), ("conversations", "archived REAL"),
    ("conversations", "team_id TEXT"),
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    provider TEXT,
    model TEXT,
    system TEXT,
    created REAL NOT NULL,
    updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conv_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    reasoning TEXT,
    meta TEXT,
    created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conv_id, id);
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    instructions TEXT NOT NULL DEFAULT '',
    files TEXT NOT NULL DEFAULT '[]',
    created REAL NOT NULL,
    updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS branches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conv_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    born REAL NOT NULL,
    data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_branches_conv ON branches(conv_id, position);
CREATE TABLE IF NOT EXISTS tombstones (
    kind TEXT NOT NULL,
    uid TEXT NOT NULL,
    deleted REAL NOT NULL,
    PRIMARY KEY (kind, uid)
);
CREATE TABLE IF NOT EXISTS prompts (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    shortcut TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created REAL NOT NULL,
    updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS project_chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL,
    path TEXT NOT NULL,
    page INTEGER,
    ord INTEGER NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chunks_project ON project_chunks(project_id, path, ord);
CREATE TABLE IF NOT EXISTS project_files (
    project_id TEXT NOT NULL,
    path TEXT NOT NULL,
    mtime REAL NOT NULL,
    size INTEGER NOT NULL,
    PRIMARY KEY (project_id, path)
);
CREATE TABLE IF NOT EXISTS conv_allow (
    conv_id TEXT NOT NULL,
    tool TEXT NOT NULL,
    created REAL NOT NULL,
    PRIMARY KEY (conv_id, tool)
);
"""


def norm(s: str | None) -> str:
    s = unicodedata.normalize("NFD", (s or "").lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def snippet(text: str, words: list[str], width: int = 160) -> str:
    """Fragmento alrededor de la primera coincidencia (la posición se calcula sobre el texto normalizado,
    que tiene la misma longitud que el original salvo en casos raros de Unicode)."""
    n = norm(text)
    pos = min((n.find(w) for w in words if n.find(w) >= 0), default=0)
    if len(n) != len(text):
        pos = 0
    start = max(0, pos - width // 3)
    frag = " ".join(text[start:start + width].split())
    return ("…" if start else "") + frag + ("…" if start + width < len(text) else "")


class _Result:
    """Resultado ya leído de una consulta (con la misma interfaz que el cursor que se usaba)."""
    __slots__ = ("lastrowid", "rowcount", "_rows")

    def __init__(self, cur, rows):
        self.lastrowid, self.rowcount, self._rows = cur.lastrowid, cur.rowcount, rows or []

    def fetchall(self):
        return list(self._rows)

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def __iter__(self):
        return iter(self._rows)


class DB:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        existed = path.exists() and path.stat().st_size > 0  # ¿había datos que se puedan perder al migrar?
        self.conn = sqlite3.connect(path, check_same_thread=False, timeout=30)   # otra G3 escribiendo: esperar, no fallar
        self.conn.row_factory = sqlite3.Row
        self.conn.create_function("norm", 1, norm, deterministic=True)   # búsqueda sin tildes ni mayúsculas
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.ok = self._quick_check()
        self.conn.executescript(SCHEMA)
        # Índice de texto completo para los documentos de los proyectos. Si SQLite no trae FTS5, se usa la
        # búsqueda por palabras clave sobre `project_chunks` (ver project_index.py).
        try:
            self.conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS project_fts USING fts5("
                              "project_id UNINDEXED, path UNINDEXED, page UNINDEXED, ord UNINDEXED, title, text)")
            self.fts5 = True
        except sqlite3.OperationalError:
            self.fts5 = False
        # Índice de los mensajes para la búsqueda de conversaciones. Con el tokenizador «trigram» una consulta
        # LIKE '%palabra%' usa el índice (mismos resultados que antes, sin recorrer todos los mensajes). Si SQLite
        # no trae FTS5 se sigue usando la búsqueda directa de siempre.
        self.fts_messages = False
        for spec in ("fts5(content, tokenize='trigram')", "fts5(content)"):
            try:
                self.conn.execute(f"CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING {spec}")
                self.fts_messages = True
                break
            except sqlite3.OperationalError:
                continue
        if self.fts_messages:
            for name, body in (
                ("messages_fts_ai", "INSERT INTO messages_fts(rowid, content) VALUES (new.id, norm(new.content));"),
                ("messages_fts_ad", "DELETE FROM messages_fts WHERE rowid=old.id;"),
                ("messages_fts_au", "DELETE FROM messages_fts WHERE rowid=old.id; "
                                    "INSERT INTO messages_fts(rowid, content) VALUES (new.id, norm(new.content));"),
            ):
                event = {"messages_fts_ai": "AFTER INSERT ON messages", "messages_fts_ad": "AFTER DELETE ON messages",
                         "messages_fts_au": "AFTER UPDATE OF content ON messages"}[name]
                try:
                    self.conn.execute(f"CREATE TRIGGER IF NOT EXISTS {name} {event} BEGIN {body} END")
                except sqlite3.OperationalError:
                    pass
            # Relleno inicial (o reparación si el índice quedó a medias).
            try:
                n_msg = self.conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
                n_fts = self.conn.execute("SELECT COUNT(*) FROM messages_fts").fetchone()[0]
                if n_msg != n_fts:
                    self.conn.execute("DELETE FROM messages_fts")
                    self.conn.execute("INSERT INTO messages_fts(rowid, content) SELECT id, norm(content) FROM messages")
            except sqlite3.OperationalError:
                self.fts_messages = False
        pending = [(t, c) for t, c in MIGRATIONS if c.split()[0] not in self._columns(t)]
        if pending and existed:  # sólo se copia si de verdad hay algo que migrar y datos que conservar
            self._backup(path)
        for table, col in MIGRATIONS:  # columnas añadidas después
            try:
                self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {col}")
                if col == "kind TEXT":   # las conversaciones que ya tenían carpeta de trabajo se crearon en Code
                    self.conn.execute("UPDATE conversations SET kind='code' WHERE workdir IS NOT NULL AND workdir != ''")
            except sqlite3.OperationalError:
                pass
        # Identificador global de cada mensaje (para sincronizar entre equipos)
        for (mid,) in self.conn.execute("SELECT id FROM messages WHERE uid IS NULL").fetchall():
            self.conn.execute("UPDATE messages SET uid=? WHERE id=?", (uuid.uuid4().hex, mid))
        self.conn.commit()
        self.lock = threading.Lock()

    def _columns(self, table: str) -> set[str]:
        return {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}

    def _quick_check(self) -> bool:
        """Comprobación rápida de integridad (no bloquea el arranque: sólo se deja constancia)."""
        try:
            rows = [str(r[0]) for r in self.conn.execute("PRAGMA quick_check")]
        except sqlite3.DatabaseError as e:
            log.error("La base de datos no pasó la comprobación de integridad: %s", e)
            return False
        if rows != ["ok"]:
            log.error("La base de datos no pasó la comprobación de integridad: %s", "; ".join(rows[:5]))
            return False
        return True

    def _backup(self, path: Path) -> None:
        """Copia consistente de la base de datos antes de aplicarle migraciones (API de backup de sqlite3)."""
        dest = path.with_name(f"{path.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
        try:
            dst = sqlite3.connect(dest)
            try:
                self.conn.backup(dst)
            finally:
                dst.close()
        except sqlite3.Error as e:
            log.error("No se pudo copiar la base de datos antes de migrar: %s", e)
            return
        copies = sorted(path.parent.glob(f"{path.name}.bak-*"))
        for old in copies[:-3]:  # se conservan las 3 más recientes
            try:
                old.unlink()
            except OSError:
                pass
        log.info("Copia de seguridad de la base de datos antes de migrar: %s", dest.name)

    def _q(self, sql, args=()):
        # Todo, también leer las filas, dentro del candado: la conexión es compartida entre hilos y algunas consultas
        # llaman a funciones de Python (norm); leer fuera del candado bloqueaba la app con dos búsquedas a la vez.
        with self.lock:
            cur = self.conn.execute(sql, args)
            rows = cur.fetchall() if cur.description else None
            self.conn.commit()
            return _Result(cur, rows)

    # Conversaciones ---------------------------------------------------------
    @staticmethod
    def _conv_out(row) -> dict:
        """Fila de conversación para la API: `tags` como lista (en SQLite se guarda como JSON)."""
        d = dict(row)
        tags = d.get("tags")
        if isinstance(tags, str):
            try:
                d["tags"] = json.loads(tags) if tags else []
            except (ValueError, TypeError):
                d["tags"] = [t.strip() for t in tags.split(",") if t.strip()]
        elif tags is None:
            d["tags"] = []
        return d

    def list_conversations(self) -> list[dict]:
        rows = self._q(
            "SELECT id, title, provider, model, updated, project_id, pinned, favorite, kind, workdir, "
            "profile, tags, archived FROM conversations "
            "WHERE COALESCE(kind, '') != 'temp' ORDER BY updated DESC"
        ).fetchall()
        return [self._conv_out(r) for r in rows]

    def search(self, query: str, limit: int = 30) -> list[dict]:
        """Conversaciones cuyo título o mensajes contienen todas las palabras (sin tildes ni mayúsculas)."""
        words = [w for w in norm(query).split() if w][:8]
        if not words:
            return []
        like = [f"%{w.replace('%', '').replace('_', '')}%" for w in words]
        where = " AND ".join("f.content LIKE ?" for _ in words)
        if self.fts_messages and all(len(w) >= 3 for w in words):
            # El tokenizador trigram permite que el LIKE use el índice; los resultados son los mismos.
            rows = self._q(
                f"SELECT m.id, m.conv_id, m.role, m.content, c.title, c.updated, c.kind FROM messages_fts f "
                f"JOIN messages m ON m.id = f.rowid JOIN conversations c ON c.id = m.conv_id "
                f"WHERE m.role IN ('user','assistant') AND COALESCE(c.kind, '') != 'temp' AND {where} "
                f"ORDER BY c.updated DESC, m.id LIMIT 400", like).fetchall()
        else:
            where = " AND ".join("norm(m.content) LIKE ?" for _ in words)
            rows = self._q(
                f"SELECT m.id, m.conv_id, m.role, m.content, c.title, c.updated, c.kind FROM messages m "
                f"JOIN conversations c ON c.id = m.conv_id WHERE m.role IN ('user','assistant') "
                f"AND COALESCE(c.kind, '') != 'temp' AND {where} "
                f"ORDER BY c.updated DESC, m.id LIMIT 400", like).fetchall()
        out: dict[str, dict] = {}
        for r in rows:
            o = out.setdefault(r["conv_id"], {"id": r["conv_id"], "title": r["title"], "updated": r["updated"], "kind": r["kind"],
                                              "hits": 0, "message_id": r["id"], "role": r["role"],
                                              "snippet": snippet(r["content"], words)})
            o["hits"] += 1
        twhere = " AND ".join("norm(title) LIKE ?" for _ in words)
        for r in self._q(f"SELECT id, title, updated, kind FROM conversations WHERE COALESCE(kind, '') != 'temp' "
                         f"AND {twhere} ORDER BY updated DESC LIMIT 50", like):
            out.setdefault(r["id"], {"id": r["id"], "title": r["title"], "updated": r["updated"], "kind": r["kind"], "hits": 0,
                                     "message_id": None, "role": None, "snippet": ""})
        return sorted(out.values(), key=lambda o: -o["updated"])[:limit]

    def create_conversation(self, title="Nueva conversación", provider=None, model=None, system=None,
                            project_id=None, kind: str | None = None, team_id: str | None = None) -> dict:
        cid = uuid.uuid4().hex[:12]
        now = time.time()
        self._q(
            "INSERT INTO conversations (id, title, provider, model, system, created, updated, project_id, kind, team_id) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (cid, title, provider, model, system, now, now, project_id,
             kind if kind in ("code", "temp") else None, team_id),
        )
        return self.get_conversation(cid)

    def get_conversation(self, cid: str, wire: bool = False) -> dict | None:
        """`wire`: incluir `meta.wire` (mensajes exactos de los pasos de un turno local, hasta cientos de KB por respuesta).
        Sólo lo necesita el constructor del historial; la interfaz y las demás rutas no lo reciben."""
        row = self._q("SELECT * FROM conversations WHERE id=?", (cid,)).fetchone()
        if not row:
            return None
        conv = self._conv_out(row)
        msgs = self._q(
            "SELECT id, uid, role, content, reasoning, meta, created FROM messages WHERE conv_id=? ORDER BY id", (cid,)
        ).fetchall()
        conv["messages"] = [
            {**dict(m), "meta": json.loads(m["meta"]) if m["meta"] else None} for m in msgs
        ]
        if not wire:
            for m in conv["messages"]:
                if m["meta"] and "wire" in m["meta"]:
                    m["meta"].pop("wire", None)
                    m["meta"]["has_wire"] = True
        conv["branches"] = self.branch_info(cid, conv["messages"])
        return conv

    # Ramas: al editar o regenerar, el final de la conversación se guarda como alternativa ----------
    def branch_info(self, cid: str, messages: list[dict]) -> dict:
        """{posición: {"n": total, "i": índice de la actual}} para cada punto con alternativas."""
        rows = self._q("SELECT position, born FROM branches WHERE conv_id=?", (cid,)).fetchall()
        out: dict[int, list[float]] = {}
        for r in rows:
            out.setdefault(r["position"], []).append(r["born"])
        info = {}
        for pos, borns in out.items():
            if pos >= len(messages):
                cur = None
            else:
                cur = messages[pos]["created"]
            allb = sorted(borns + ([cur] if cur is not None else []))
            info[str(pos)] = {"n": len(allb), "i": allb.index(cur) if cur is not None else -1}
        return info

    def archive_from(self, cid: str, message_id: int) -> int:
        """Guarda como rama alternativa el mensaje `message_id` y los siguientes (con sus propias ramas) y los quita."""
        pos = self._q("SELECT COUNT(*) FROM messages WHERE conv_id=? AND id<?", (cid, message_id)).fetchone()[0]
        tail = self._q("SELECT uid, role, content, reasoning, meta, created FROM messages WHERE conv_id=? AND id>=? ORDER BY id",
                       (cid, message_id)).fetchall()
        if tail:
            sub = self._q("SELECT position, born, data FROM branches WHERE conv_id=? AND position>?", (cid, pos)).fetchall()
            data = {"messages": [dict(r) for r in tail], "sub": [dict(r) for r in sub]}
            self._q("DELETE FROM branches WHERE conv_id=? AND position>?", (cid, pos))
            self._q("INSERT INTO branches (conv_id, position, born, data) VALUES (?,?,?,?)",
                    (cid, pos, tail[0]["created"], json.dumps(data, ensure_ascii=False)))
        self.delete_messages_from(cid, message_id, keep_branch_at=pos)
        return pos

    def switch_branch(self, cid: str, position: int, step: int) -> None:
        """Cambia el final de la conversación desde `position` por la rama anterior (-1) o siguiente (+1)."""
        msgs = self._q("SELECT id, created FROM messages WHERE conv_id=? ORDER BY id", (cid,)).fetchall()
        rows = self._q("SELECT id, born FROM branches WHERE conv_id=? AND position=?", (cid, position)).fetchall()
        cur = msgs[position]["created"] if position < len(msgs) else None
        order = sorted([(r["born"], r["id"]) for r in rows] + ([(cur, None)] if cur is not None else []))
        idx = next((i for i, (b, rid) in enumerate(order) if rid is None), -1)
        target = idx + step if idx >= 0 else (len(order) - 1 if step < 0 else 0)
        if not 0 <= target < len(order) or order[target][1] is None:
            return
        row = self._q("SELECT data FROM branches WHERE id=?", (order[target][1],)).fetchone()
        if position < len(msgs):
            self.archive_from(cid, msgs[position]["id"])
        data = json.loads(row["data"])
        self._q("DELETE FROM branches WHERE id=?", (order[target][1],))
        for m in data["messages"]:
            self._q("INSERT INTO messages (conv_id, uid, role, content, reasoning, meta, created) VALUES (?,?,?,?,?,?,?)",
                    (cid, m["uid"] or uuid.uuid4().hex, m["role"], m["content"], m["reasoning"], m["meta"], m["created"]))
        for b in data.get("sub", []):
            self._q("INSERT INTO branches (conv_id, position, born, data) VALUES (?,?,?,?)",
                    (cid, b["position"], b["born"], b["data"]))
        self._q("UPDATE conversations SET summary=NULL, summary_upto=NULL, updated=? WHERE id=?", (time.time(), cid))

    def mark_proposal_saved(self, mid: int, prop_id: str | None, team_id: str, project_id: str | None) -> None:
        row = self._q("SELECT meta FROM messages WHERE id=?", (mid,)).fetchone()
        if not row:
            return
        meta = json.loads(row["meta"] or "{}")
        for p in meta.get("team_proposals") or []:
            if p.get("id") == prop_id:
                p["saved_as"] = team_id
                if project_id:
                    p["project_id"] = project_id
        self._q("UPDATE messages SET meta=? WHERE id=?", (json.dumps(meta, ensure_ascii=False), mid))

    def mark_conversation(self, cid: str, pinned: bool | None = None, favorite: bool | None = None,
                          tags: list | None = None, archived: bool | None = None) -> None:
        """Fijar / favorito / etiquetas / archivar: no cambia «updated» (la conversación no salta en la lista),
        pero sí «marked» para sincronizar."""
        sets, args = [], []
        if pinned is not None:
            sets.append("pinned=?")
            args.append(time.time() if pinned else None)
        if favorite is not None:
            sets.append("favorite=?")
            args.append(1 if favorite else 0)
        if tags is not None:
            clean = list(dict.fromkeys(str(t).strip()[:24] for t in (tags or []) if str(t).strip()))[:12]
            sets.append("tags=?")
            args.append(json.dumps(clean, ensure_ascii=False) if clean else None)
        if archived is not None:
            sets.append("archived=?")
            args.append(time.time() if archived else None)
        if sets:
            self._q(f"UPDATE conversations SET {', '.join(sets)}, marked=? WHERE id=?", (*args, time.time(), cid))

    def set_generated_title(self, cid: str, title: str | None = None, tags: list | None = None) -> None:
        """Título/etiquetas automáticos: no reordena la lista (no toca «updated»), pero marca para sincronizar."""
        sets, args = [], []
        if title:
            sets.append("title=?")
            args.append(" ".join(str(title).split())[:60])
        if tags is not None:
            clean = list(dict.fromkeys(str(t).strip()[:24] for t in (tags or []) if str(t).strip()))[:12]
            sets.append("tags=?")
            args.append(json.dumps(clean, ensure_ascii=False) if clean else None)
        if sets:
            self._q(f"UPDATE conversations SET {', '.join(sets)}, marked=? WHERE id=?", (*args, time.time(), cid))

    def auto_archive_before(self, cutoff: float) -> int:
        """Archiva las conversaciones sin actividad desde `cutoff` (no toca las temporales ni las ya archivadas)."""
        cur = self._q(
            "UPDATE conversations SET archived=?, marked=? WHERE updated < ? AND archived IS NULL "
            "AND COALESCE(kind, '') != 'temp'", (time.time(), time.time(), cutoff))
        return cur.rowcount or 0

    def update_conversation(self, cid: str, **fields) -> None:
        keys = [k for k in ("title", "provider", "model", "system", "workdir", "project_id", "profile", "team_id")
                if k in fields]
        if not keys:
            return
        sets = ", ".join(f"{k}=?" for k in keys)
        self._q(
            f"UPDATE conversations SET {sets}, updated=? WHERE id=?",
            (*[fields[k] for k in keys], time.time(), cid),
        )

    # Proyectos -------------------------------------------------------------
    def _project(self, row) -> dict:
        p = dict(row)
        p["files"] = json.loads(p.get("files") or "[]")
        return p

    def list_projects(self) -> list[dict]:
        rows = self._q("SELECT p.*, (SELECT COUNT(*) FROM conversations c WHERE c.project_id = p.id "
                       "AND COALESCE(c.kind, '') != 'temp') AS conversations, "
                       "(SELECT MAX(c.updated) FROM conversations c WHERE c.project_id = p.id "
                       "AND COALESCE(c.kind, '') != 'temp') AS last_used "
                       "FROM projects p").fetchall()
        return sorted((self._project(r) for r in rows), key=lambda p: -(p["last_used"] or p["updated"]))

    def get_project(self, pid: str) -> dict | None:
        row = self._q("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
        return self._project(row) if row else None

    def create_project(self, name: str, instructions: str = "", files: list | None = None) -> dict:
        pid, now = uuid.uuid4().hex[:12], time.time()
        self._q("INSERT INTO projects (id, name, instructions, files, created, updated) VALUES (?,?,?,?,?,?)",
                (pid, name, instructions, json.dumps(files or [], ensure_ascii=False), now, now))
        return self.get_project(pid)

    def update_project(self, pid: str, **fields) -> dict | None:
        sets, args = [], []
        for k in ("name", "instructions", "files", "team_id"):
            if k in fields:
                sets.append(f"{k}=?")
                args.append(json.dumps(fields[k], ensure_ascii=False) if k == "files" else fields[k])
        if sets:
            self._q(f"UPDATE projects SET {', '.join(sets)}, updated=? WHERE id=?", (*args, time.time(), pid))
        return self.get_project(pid)

    def delete_project(self, pid: str) -> None:
        """Borra el proyecto; sus conversaciones se conservan, sin proyecto."""
        self._q("UPDATE conversations SET project_id=NULL WHERE project_id=?", (pid,))
        self._q("DELETE FROM projects WHERE id=?", (pid,))
        self._q("DELETE FROM project_chunks WHERE project_id=?", (pid,))
        self._q("DELETE FROM project_files WHERE project_id=?", (pid,))
        if getattr(self, "fts5", False):
            try:
                self._q("DELETE FROM project_fts WHERE project_id=?", (pid,))
            except sqlite3.OperationalError:
                pass
        self.tombstone("project", pid)

    # Plantillas de instrucciones («Mis instrucciones») -------------------------
    def list_prompts(self) -> list[dict]:
        rows = self._q("SELECT * FROM prompts ORDER BY name COLLATE NOCASE").fetchall()
        return [dict(r) for r in rows]

    def get_prompt(self, pid: str) -> dict | None:
        row = self._q("SELECT * FROM prompts WHERE id=?", (pid,)).fetchone()
        return dict(row) if row else None

    def find_prompt(self, shortcut: str) -> dict | None:
        key = str(shortcut or "").strip().lstrip("/").lower().replace(" ", "-")
        if not key:
            return None
        for p in self.list_prompts():
            if (p.get("shortcut") or "").strip().lstrip("/").lower().replace(" ", "-") == key:
                return p
        return None

    def create_prompt(self, name: str, text: str, shortcut: str = "", description: str = "") -> dict:
        pid, now = uuid.uuid4().hex[:12], time.time()
        key = str(shortcut or "").strip().lstrip("/").lower().replace(" ", "-")
        self._q("INSERT INTO prompts (id, name, shortcut, text, description, created, updated) VALUES (?,?,?,?,?,?,?)",
                (pid, name.strip()[:80], key, text, description.strip(), now, now))
        return self.get_prompt(pid)

    def update_prompt(self, pid: str, **fields) -> dict | None:
        sets, args = [], []
        for k in ("name", "text", "shortcut", "description"):
            if k in fields and fields[k] is not None:
                value = fields[k]
                if k == "shortcut":
                    value = str(value).strip().lstrip("/").lower().replace(" ", "-")
                elif k == "name":
                    value = str(value).strip()[:80]
                elif k == "description":
                    value = str(value).strip()
                sets.append(f"{k}=?")
                args.append(value)
        if sets:
            self._q(f"UPDATE prompts SET {', '.join(sets)}, updated=? WHERE id=?", (*args, time.time(), pid))
        return self.get_prompt(pid)

    def delete_prompt(self, pid: str) -> None:
        self._q("DELETE FROM prompts WHERE id=?", (pid,))
        self.tombstone("prompt", pid)

    def prune_temp(self, max_age: float = 24 * 3600, skip: set[str] | tuple = ()) -> int:
        """Borra las conversaciones temporales sin actividad en `max_age` segundos (todas si es 0).

        `skip` son las que tienen una generación en curso: no se borran en ese momento."""
        cutoff = time.time() - max_age if max_age > 0 else time.time() + 1
        rows = self._q("SELECT id FROM conversations WHERE kind='temp' AND updated<?", (cutoff,)).fetchall()
        skip = set(skip or ())
        ids = [r["id"] for r in rows if r["id"] not in skip]
        for cid in ids:
            self.delete_conversation(cid)
        return len(ids)

    def clear_streaming(self) -> int:
        """Quita las marcas de «respuesta en curso» que quedaron de un cierre a mitad de proceso."""
        rows = self._q("SELECT id, meta FROM messages WHERE meta LIKE '%\"streaming\"%'").fetchall()
        n = 0
        for r in rows:
            try:
                meta = json.loads(r["meta"])
            except (TypeError, ValueError):
                continue
            if isinstance(meta, dict) and meta.pop("streaming", None) is not None:
                self.update_message_meta(r["id"], meta)
                n += 1
        return n

    def delete_conversation(self, cid: str) -> None:
        row = self._q("SELECT kind FROM conversations WHERE id=?", (cid,)).fetchone()
        self._q("DELETE FROM messages WHERE conv_id=?", (cid,))
        self._q("DELETE FROM branches WHERE conv_id=?", (cid,))
        self._q("DELETE FROM conversations WHERE id=?", (cid,))
        self.clear_conv_allow(cid)
        if not row or row["kind"] != "temp":   # lo temporal no viaja a otros equipos
            self.tombstone("conversation", cid)

    # «Permitir siempre aquí» por conversación (sobrevive a los reinicios; nunca ampara rutas protegidas
    # ni acciones sensibles: eso se pregunta siempre, ver tools.py).
    def conv_allow(self, cid: str) -> set[str]:
        return {r[0] for r in self._q("SELECT tool FROM conv_allow WHERE conv_id=?", (cid,)).fetchall()}

    def add_conv_allow(self, cid: str, tool: str) -> None:
        if not cid or not tool:
            return
        self._q("INSERT OR IGNORE INTO conv_allow (conv_id, tool, created) VALUES (?,?,?)",
                (cid, tool, time.time()))

    def clear_conv_allow(self, cid: str) -> None:
        self._q("DELETE FROM conv_allow WHERE conv_id=?", (cid,))

    def tombstone(self, kind: str, uid: str, when: float | None = None) -> None:
        self._q("INSERT OR REPLACE INTO tombstones (kind, uid, deleted) VALUES (?,?,?)", (kind, uid, when or time.time()))

    def prune_tombstones(self, days: int = 180) -> int:
        """Elimina las lápidas de borrado antiguas (el resto de equipos ya sincronizó de sobra esos cambios)."""
        if days <= 0:
            return 0
        cutoff = time.time() - days * 86400
        cur = self._q("DELETE FROM tombstones WHERE deleted < ?", (cutoff,))
        return cur.rowcount or 0

    # Mensajes ---------------------------------------------------------------
    def add_message(self, cid: str, role: str, content: str, reasoning: str | None = None, meta: dict | None = None) -> int:
        now = time.time()
        cur = self._q(
            "INSERT INTO messages (conv_id, uid, role, content, reasoning, meta, created) VALUES (?,?,?,?,?,?,?)",
            (cid, uuid.uuid4().hex, role, content, reasoning, json.dumps(meta, ensure_ascii=False) if meta else None, now),
        )
        self._q("UPDATE conversations SET updated=? WHERE id=?", (now, cid))
        return cur.lastrowid

    def assistant_usage(self, since: float) -> list[dict]:
        rows = self._q("SELECT meta, created FROM messages WHERE role='assistant' AND created>=? AND meta LIKE '%\"usage\"%'",
                       (since,)).fetchall()
        return [{"meta": json.loads(r["meta"]), "created": r["created"]} for r in rows]

    def delete_messages_from(self, cid: str, message_id: int, keep_branch_at: int | None = None) -> None:
        """Borra un mensaje y todos los posteriores (para editar/regenerar o volver atrás).

        Las ramas que apuntaban a posiciones ya inexistentes se descartan (si no, al seguir escribiendo se
        ofrecerían versiones viejas mezcladas con los mensajes nuevos). `keep_branch_at` conserva la rama
        recién creada al editar/regenerar, que vive justo en la nueva longitud."""
        self._q("DELETE FROM messages WHERE conv_id=? AND id>=?", (cid, message_id))
        n = self._q("SELECT COUNT(*) FROM messages WHERE conv_id=?", (cid,)).fetchone()[0]
        if keep_branch_at is None:
            self._q("DELETE FROM branches WHERE conv_id=? AND position>=?", (cid, n))
        else:
            self._q("DELETE FROM branches WHERE conv_id=? AND position>=? AND position!=?", (cid, n, keep_branch_at))
        self._q("UPDATE conversations SET updated=? WHERE id=?", (time.time(), cid))
        # Si el resumen cubría mensajes borrados, se descarta
        self._q("UPDATE conversations SET summary=NULL, summary_upto=NULL WHERE id=? AND summary_upto>=?",
                (cid, message_id))

    def update_message_meta(self, message_id: int, meta: dict) -> None:
        self._q("UPDATE messages SET meta=? WHERE id=?", (json.dumps(meta, ensure_ascii=False), message_id))

    def message_with_meta(self, message_id: int) -> dict | None:
        """(conv_id, meta) de un mensaje concreto, para las tarjetas con botones del chat."""
        row = self._q("SELECT conv_id, meta FROM messages WHERE id=?", (message_id,)).fetchone()
        if not row:
            return None
        return {"conv_id": row["conv_id"], "meta": json.loads(row["meta"] or "{}")}

    def mark_card_choice(self, message_id: int, card_id: str, button_id: str, label: str) -> bool:
        """Guarda qué opción eligió el usuario en una tarjeta (sobrevive al reabrir la conversación).

        Devuelve False si la tarjeta o el botón no existen o si esa tarjeta ya tenía una opción elegida."""
        row = self._q("SELECT meta FROM messages WHERE id=?", (message_id,)).fetchone()
        if not row:
            return False
        meta = json.loads(row["meta"] or "{}")
        for card in meta.get("option_cards") or []:
            if card.get("id") != card_id:
                continue
            if card.get("chosen"):
                return False
            if not any(b.get("id") == button_id for b in card.get("buttons") or []):
                return False
            card["chosen"] = {"button": button_id, "label": str(label or "")[:80], "at": time.time()}
            self._q("UPDATE messages SET meta=? WHERE id=?", (json.dumps(meta, ensure_ascii=False), message_id))
            return True
        return False

    def set_summary(self, cid: str, summary: str, upto: int) -> None:
        self._q("UPDATE conversations SET summary=?, summary_upto=? WHERE id=?", (summary, upto, cid))
