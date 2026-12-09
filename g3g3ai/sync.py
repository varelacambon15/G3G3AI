"""Sincronización entre equipos con G3 (p.ej. PC ↔ portátil).

- Los equipos se emparejan con una **clave de sincronización** común (se genera en uno y se pega en el otro)
  y la dirección del otro equipo.
- Todo lo que viaja va cifrado y autenticado con esa clave (Fernet = AES + HMAC). Sin la clave no se puede
  leer ni enviar nada, aunque se esté en la misma red.
- Se sincronizan conversaciones, memoria, los ajustes comunes (proveedores con sus claves API, modo Auto,
  imágenes, web, instrucciones…) y las plantillas de tareas del usuario (las incluidas no viajan).
  Lo propio de cada equipo (carpetas, modelos locales, puerto, contraseña) no se toca.
- Regla de conflictos: gana el cambio más reciente. Los borrados también se sincronizan.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import secrets
import socket
import time
import uuid

import httpx

SYNC_KEYS = [
    "providers", "default_system_prompt", "temperature", "max_tokens",
    "router_mode", "router_fast", "router_strong", "ai_write", "ai_commands", "publish_confirm",
    "web_provider", "web_api_key", "web_mode", "voice_engine", "voice_language", "voice_model", "hf_token", "github_token", "agent_profile", "agent_temperature", "local_thinking", "local_kv_q8", "local_only", "command_allow", "commands_trusted", "team", "teams", "model_prices", "monthly_budget_usd", "memory_enabled", "memory_auto", "memory_api",
    "vision_fallback", "context_budget", "image_provider", "image_model", "image_mode", "image_size",
    "music_provider", "music_model", "music_input", "video_provider", "video_model", "video_input",
    "video_confirm", "media_timeout_min", "replicate_api_key", "fal_api_key",
    "sd_steps", "sd_cfg", "model_favorites", "model_hidden", "profiles", "archive_after_days",
]
INTERVAL = 120  # segundos entre sincronizaciones automáticas
SALT = b"g3g3ai-sync-v1"


class SyncError(Exception):
    pass


def remote_error_text(status: int, text: str) -> str:
    """Mensaje en español para un error HTTP del otro equipo (sin devolver HTML de un proxy)."""
    import re
    clean = " ".join(re.sub(r"<[^>]+>", " ", text or "").split())[:160]
    base = {
        400: "El otro equipo no entendió la petición",
        401: "El otro equipo pide otra contraseña de acceso",
        403: "El otro equipo tiene otra clave de sincronización (o no la tiene configurada)",
        404: "La dirección del otro equipo no corresponde a G3",
        409: "El otro equipo está ocupado; inténtalo de nuevo en un momento",
        429: "El otro equipo ha recibido demasiadas peticiones; espera un poco",
        500: "El otro equipo falló al procesar la sincronización",
        502: "Un proxy o túnel del otro equipo devolvió un error",
        503: "El otro equipo no está disponible ahora mismo",
        504: "El otro equipo no respondió a tiempo",
    }.get(status, f"El otro equipo respondió con un error ({status})")
    return base + (f": {clean}" if clean else "")


def new_key() -> str:
    """Clave legible para copiar a mano: 6 grupos de 4 caracteres."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    raw = "".join(secrets.choice(alphabet) for _ in range(24))
    return "-".join(raw[i:i + 4] for i in range(0, 24, 4))


def _fernet(key: str):
    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    norm = "".join(key.upper().split()).replace("-", "")
    if len(norm) < 12:
        raise SyncError("La clave de sincronización es demasiado corta.")
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=SALT, iterations=200_000)
    return Fernet(base64.urlsafe_b64encode(kdf.derive(norm.encode())))


class Sync:
    def __init__(self, cfg, db, memory):
        self.cfg = cfg
        self.db = db
        self.memory = memory
        self.status: dict[str, dict] = {}   # url -> {ok, when, message, received, sent}
        self.last_applied: dict[str, int] = {"conversations": 0, "memories": 0, "projects": 0, "prompts": 0,
                                             "task_templates": 0, "settings": 0, "providers": 0}
        self._task: asyncio.Task | None = None
        self._lock = asyncio.Lock()
        self._fernet_cache: tuple[str, object] | None = None
        if not cfg["device_id"]:
            cfg.set("device_id", uuid.uuid4().hex[:12])

    # Cifrado ----------------------------------------------------------------------
    def fernet(self):
        key = self.cfg["sync_key"] or ""
        if not key:
            raise SyncError("No hay clave de sincronización.")
        if not self._fernet_cache or self._fernet_cache[0] != key:
            self._fernet_cache = (key, _fernet(key))
        return self._fernet_cache[1]

    def seal(self, obj) -> bytes:
        return self.fernet().encrypt(json.dumps(obj, ensure_ascii=False).encode())

    def open(self, token: bytes) -> dict:
        from cryptography.fernet import InvalidToken
        try:
            return json.loads(self.fernet().decrypt(token, ttl=600))
        except InvalidToken as e:
            raise SyncError("No se pudo descifrar la respuesta del otro equipo: revisa que la clave de "
                            "sincronización sea la misma y que la hora de los dos equipos esté bien.") from e

    # Exportar / importar ------------------------------------------------------------
    def export(self, since: float) -> dict:
        q = self.db._q
        convs = []
        for row in q("SELECT * FROM conversations WHERE (updated > ? OR COALESCE(marked, 0) > ?) "
                     "AND COALESCE(kind, '') != 'temp'", (since, since)).fetchall():
            c = dict(row)
            msgs = q("SELECT id, uid, role, content, reasoning, meta, created FROM messages WHERE conv_id=? ORDER BY id",
                     (c["id"],)).fetchall()
            upto_uid = None
            for m in msgs:
                if c.get("summary_upto") and m["id"] == c["summary_upto"]:
                    upto_uid = m["uid"]
            c["summary_upto_uid"] = upto_uid
            c.pop("summary_upto", None)
            c["messages"] = [{k: m[k] for k in ("uid", "role", "content", "reasoning", "meta", "created")} for m in msgs]
            c["branches"] = [dict(r) for r in q("SELECT position, born, data FROM branches WHERE conv_id=? "
                                                "ORDER BY position, born", (c["id"],)).fetchall()]
            convs.append(c)
        mems = [dict(r) for r in q("SELECT uid, content, source, created, updated FROM memories WHERE updated > ?",
                                   (since,)).fetchall()]
        tombs = [dict(r) for r in q("SELECT kind, uid, deleted FROM tombstones WHERE deleted > ?", (since,)).fetchall()]
        projs = [dict(r) for r in q("SELECT * FROM projects WHERE updated > ?", (since,)).fetchall()]
        prs = [dict(r) for r in q("SELECT * FROM prompts WHERE updated > ?", (since,)).fetchall()]
        out = {"conversations": convs, "memories": mems, "tombstones": tombs, "projects": projs, "prompts": prs,
               "task_templates": self._export_task_templates(since)}
        stamps = dict(self.cfg.data.get("settings_stamps") or {})
        if (self.cfg["settings_updated"] or 0) > since or any(float(t or 0) > since for t in stamps.values()):
            out["settings"] = {"updated": self.cfg["settings_updated"] or 0,
                               "values": {k: self.cfg[k] for k in SYNC_KEYS},
                               "stamps": stamps}
        return out

    def apply(self, ch: dict) -> int:
        """Aplica cambios recibidos. Devuelve cuántos elementos se actualizaron."""
        q, n = self.db._q, 0
        self.last_applied = {"conversations": 0, "memories": 0, "projects": 0, "prompts": 0,
                             "task_templates": 0, "settings": 0, "providers": 0}
        tomb = {(t["kind"], t["uid"]): t["deleted"]
                for t in (dict(r) for r in q("SELECT kind, uid, deleted FROM tombstones").fetchall())}
        for t in ch.get("tombstones", []):
            key = (t["kind"], t["uid"])
            if t["deleted"] <= tomb.get(key, 0):
                continue
            if t["kind"] == "conversation":
                row = q("SELECT updated FROM conversations WHERE id=?", (t["uid"],)).fetchone()
                if row and row["updated"] < t["deleted"]:
                    q("DELETE FROM messages WHERE conv_id=?", (t["uid"],))
                    q("DELETE FROM branches WHERE conv_id=?", (t["uid"],))
                    q("DELETE FROM conversations WHERE id=?", (t["uid"],))
                    n += 1
            elif t["kind"] == "memory":
                row = q("SELECT updated FROM memories WHERE uid=?", (t["uid"],)).fetchone()
                if row and row["updated"] < t["deleted"]:
                    q("DELETE FROM memories WHERE uid=?", (t["uid"],))
                    n += 1
            elif t["kind"] == "project":
                row = q("SELECT updated FROM projects WHERE id=?", (t["uid"],)).fetchone()
                if row and row["updated"] < t["deleted"]:
                    q("UPDATE conversations SET project_id=NULL WHERE project_id=?", (t["uid"],))
                    q("DELETE FROM projects WHERE id=?", (t["uid"],))
                    n += 1
            elif t["kind"] == "prompt":
                row = q("SELECT updated FROM prompts WHERE id=?", (t["uid"],)).fetchone()
                if row and row["updated"] < t["deleted"]:
                    q("DELETE FROM prompts WHERE id=?", (t["uid"],))
                    n += 1
            self.db.tombstone(t["kind"], t["uid"], t["deleted"])
            tomb[key] = t["deleted"]

        for c in ch.get("conversations", []):
            if tomb.get(("conversation", c["id"]), 0) >= c["updated"]:
                continue
            row = q("SELECT updated, marked FROM conversations WHERE id=?", (c["id"],)).fetchone()
            if row and (c.get("marked") or 0) > (row["marked"] or 0):    # fijada / favorita / etiqueta / archivada en el otro equipo
                q("UPDATE conversations SET pinned=?, favorite=?, marked=?, tags=?, archived=? WHERE id=?",
                  (c.get("pinned"), c.get("favorite"), c["marked"], c.get("tags"), c.get("archived"), c["id"]))
            if row and row["updated"] >= c["updated"]:
                continue
            with self.db.lock:
                conn = self.db.conn
                conn.execute("DELETE FROM messages WHERE conv_id=?", (c["id"],))
                conn.execute("DELETE FROM branches WHERE conv_id=?", (c["id"],))
                old = conn.execute("SELECT pinned, favorite, marked, tags, archived FROM conversations WHERE id=?",
                                   (c["id"],)).fetchone()
                flags = (c.get("pinned"), c.get("favorite"), c.get("marked"))
                tags, archived = c.get("tags"), c.get("archived")
                if old and (old["marked"] or 0) > (c.get("marked") or 0):
                    flags = (old["pinned"], old["favorite"], old["marked"])
                    tags, archived = old["tags"], old["archived"]
                conn.execute("INSERT OR REPLACE INTO conversations (id, title, provider, model, system, created, updated,"
                             " summary, summary_upto, project_id, pinned, favorite, marked, kind, profile, tags, archived,"
                             " workdir)"
                             " VALUES (?,?,?,?,?,?,?,?,NULL,?,?,?,?,?,?,?,?,?)",
                             (c["id"], c["title"], c.get("provider"), c.get("model"), c.get("system"), c["created"],
                              c["updated"], c.get("summary"), c.get("project_id"), *flags, c.get("kind"),
                              c.get("profile"), tags, archived, c.get("workdir")))
                upto = None
                for m in c["messages"]:
                    cur = conn.execute("INSERT INTO messages (conv_id, uid, role, content, reasoning, meta, created) "
                                       "VALUES (?,?,?,?,?,?,?)",
                                       (c["id"], m["uid"], m["role"], m["content"], m.get("reasoning"), m.get("meta"),
                                        m["created"]))
                    if m["uid"] == c.get("summary_upto_uid"):
                        upto = cur.lastrowid
                for b in c.get("branches") or []:
                    conn.execute("INSERT INTO branches (conv_id, position, born, data) VALUES (?,?,?,?)",
                                 (c["id"], b["position"], b["born"], b["data"]))
                if upto:
                    conn.execute("UPDATE conversations SET summary_upto=? WHERE id=?", (upto, c["id"]))
                conn.commit()
            n += 1
            self.last_applied["conversations"] += 1

        for m in ch.get("memories", []):
            if tomb.get(("memory", m["uid"]), 0) >= m["updated"]:
                continue
            row = q("SELECT updated FROM memories WHERE uid=?", (m["uid"],)).fetchone()
            if row and row["updated"] >= m["updated"]:
                continue
            if row:
                q("UPDATE memories SET content=?, source=?, updated=? WHERE uid=?",
                  (m["content"], m.get("source"), m["updated"], m["uid"]))
            else:
                q("INSERT INTO memories (uid, content, source, created, updated) VALUES (?,?,?,?,?)",
                  (m["uid"], m["content"], m.get("source"), m["created"], m["updated"]))
            n += 1
            self.last_applied["memories"] += 1

        for p in ch.get("projects", []):   # proyectos: gana la versión más reciente
            if tomb.get(("project", p["id"]), 0) >= p["updated"]:
                continue
            row = q("SELECT updated FROM projects WHERE id=?", (p["id"],)).fetchone()
            if row and row["updated"] >= p["updated"]:
                continue
            q("INSERT OR REPLACE INTO projects (id, name, instructions, files, created, updated, team_id) VALUES (?,?,?,?,?,?,?)",
              (p["id"], p["name"], p.get("instructions") or "", p.get("files") or "[]", p["created"], p["updated"],
               p.get("team_id")))
            n += 1
            self.last_applied["projects"] += 1

        for p in ch.get("prompts", []):   # plantillas: gana la versión más reciente
            if tomb.get(("prompt", p["id"]), 0) >= p["updated"]:
                continue
            row = q("SELECT updated FROM prompts WHERE id=?", (p["id"],)).fetchone()
            if row and row["updated"] >= p["updated"]:
                continue
            q("INSERT OR REPLACE INTO prompts (id, name, shortcut, text, description, created, updated) "
              "VALUES (?,?,?,?,?,?,?)",
              (p["id"], p["name"], p.get("shortcut") or "", p.get("text") or "", p.get("description") or "",
               p.get("created") or 0, p["updated"]))
            n += 1
            self.last_applied["prompts"] += 1

        n += self._apply_task_templates(ch.get("task_templates") or {})

        st = ch.get("settings")
        if st:
            n += self._apply_settings(st)
        return n

    # Plantillas de tareas del usuario ----------------------------------------------
    def _export_task_templates(self, since: float) -> dict:
        """Plantillas de tareas del usuario: archivos JSON en task_templates.USER_DIR (las incluidas no viajan).

        Como no viven en SQLite, la marca de versión es el mtime del archivo (solo viajan los de mtime > since).
        Los borrados usan un índice JSON propio (task_templates_tombstones.json, {id: momento}) que actualiza
        task_templates.delete(): la tabla SQLite de lápidas no es accesible desde ese módulo, así que se eligió
        el índice JSON como la opción más simple que encaja con el código existente.
        """
        from . import task_templates as tt
        tpls = []
        if tt.USER_DIR.exists():
            for path in sorted(tt.USER_DIR.glob("*.json")):
                try:
                    mtime = path.stat().st_mtime
                    if mtime <= since:
                        continue
                    tpl = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                if not isinstance(tpl, dict) or not tpl.get("id"):
                    continue
                tpl["updated"] = mtime
                tpls.append(tpl)
        tombs = {}
        for tid, when in tt._tombstones().items():
            try:
                when = float(when)
            except (TypeError, ValueError):
                continue
            if when > since:
                tombs[tid] = when
        return {"templates": tpls, "tombstones": tombs}

    def _apply_task_templates(self, ch: dict) -> int:
        """Aplica plantillas recibidas: gana la versión más reciente (mtime) y los borrados no resucitan.

        Una plantilla inválida se ignora sin tumbar el apply (mismo espíritu que el resto de categorías).
        Al escribir se fija el mtime del archivo al updated recibido (os.utime) para no reenviarla en bucle.
        """
        from . import task_templates as tt
        n = 0
        tombs = tt._tombstones()
        for tid, deleted in (ch.get("tombstones") or {}).items():
            if not isinstance(tid, str) or not re.fullmatch(r"[a-z0-9_]+", tid):
                continue    # id seguro para nombre de archivo (nada de ../)
            try:
                deleted = float(deleted)
            except (TypeError, ValueError):
                continue
            try:
                prev = float(tombs.get(tid, 0) or 0)
            except (TypeError, ValueError):
                prev = 0.0
            if deleted <= prev:
                continue
            path = tt.USER_DIR / f"{tid}.json"
            try:
                if path.exists() and path.stat().st_mtime < deleted:
                    path.unlink()
                    n += 1
            except OSError:
                pass
            tt._record_tombstone(tid, deleted)   # se propaga al siguiente export y bloquea resucitaciones
            tombs[tid] = deleted
        for tpl in ch.get("templates") or []:
            if not isinstance(tpl, dict):
                continue
            tpl = dict(tpl)
            tid = tpl.get("id") or ""
            if not isinstance(tid, str) or not re.fullmatch(r"[a-z0-9_]+", tid):
                continue
            try:
                updated = float(tpl.pop("updated", 0) or 0)
                prev = float(tombs.get(tid, 0) or 0)
            except (TypeError, ValueError):
                continue
            if prev >= updated:
                continue    # borrada aquí después de esa versión: no resucita
            path = tt.USER_DIR / f"{tid}.json"
            try:
                if path.exists() and path.stat().st_mtime >= updated:
                    continue    # lo local es igual o más reciente
                tt._validate_template(tpl)
                tt.USER_DIR.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(tpl, ensure_ascii=False, indent=2), encoding="utf-8")
                os.utime(path, (updated, updated))
            except (tt.TemplateError, OSError):
                continue
            n += 1
            self.last_applied["task_templates"] += 1
        return n

    @staticmethod
    def _empty(value) -> bool:
        return not str(value or "").strip()

    @staticmethod
    def _blank(value) -> bool:
        """Sin valor de verdad: "", None, [] o {} (para el modo conservador con remotos antiguos)."""
        if value is None:
            return True
        if isinstance(value, str):
            return not value.strip()
        if isinstance(value, (list, dict, tuple, set)):
            return len(value) == 0
        return False

    def _apply_settings(self, st: dict) -> int:
        """Mezcla los ajustes remotos clave por clave (nunca pierde una clave API).

        - Remoto NUEVO (`st` trae `stamps`, aunque esté vacío): cada clave y cada proveedor se compara con su
          marca; una clave que el otro equipo no tocó tiene marca 0 y nunca gana por la fecha global.
        - Remoto ANTIGUO (sin `stamps`) en un equipo ya sincronizado: modo conservador, sólo rellena huecos.
        """
        from .config import SECRET_KEYS
        values = st.get("values") or {}
        r_upd = float(st.get("updated") or 0)
        remote_new = "stamps" in st                       # versión nueva: marcas por clave (aunque vengan vacías)
        r_stamps = dict(st.get("stamps") or {}) if remote_new else {}
        if not r_upd and not r_stamps:
            return 0           # el otro equipo no traía ajustes propios: sus valores por defecto no mandan
        l_stamps = dict(self.cfg.data.get("settings_stamps") or {})
        l_upd = float(self.cfg["settings_updated"] or 0)
        fresh = not bool(self.cfg.data.get("settings_synced"))     # este equipo aún no ha recibido ajustes
        cautious = not fresh and not remote_new                    # remoto antiguo: no sobrescribir nada

        def remote_stamp(key: str) -> float:
            """Cuándo cambió el otro equipo esa clave (0 = nunca, en un remoto con marcas)."""
            return float(r_stamps.get(key, 0) or 0) if remote_new else r_upd

        changed = 0
        for k in SYNC_KEYS:
            if k == "providers" or k not in values:
                continue
            rt = remote_stamp(k)
            lt = float(l_stamps.get(k, l_upd) or 0)
            remote_v, local_v = values[k], self.cfg[k]
            if k in SECRET_KEYS and self._empty(remote_v) and not self._empty(local_v):
                l_stamps[k] = max(lt, rt)          # un valor vacío nunca borra una clave que ya hay
                continue
            if cautious:
                if not self._blank(local_v) or self._blank(remote_v):
                    continue                        # remoto antiguo: sólo rellena lo que aquí falta
                self.cfg.data[k] = remote_v
                l_stamps[k] = max(lt, rt)
                changed += 1
                continue
            if not (fresh or rt > lt):
                continue
            l_stamps[k] = max(lt, rt)
            if local_v != remote_v:
                self.cfg.data[k] = remote_v
                changed += 1
        remote_provs = values.get("providers")
        if isinstance(remote_provs, list):
            locals_ = [p for p in (self.cfg.data.get("providers") or []) if isinstance(p, dict) and p.get("id")]
            lp_by = {p["id"]: p for p in locals_}
            rp_by = {p["id"]: p for p in remote_provs if isinstance(p, dict) and p.get("id")}
            if cautious:
                remote_side = False                       # remoto antiguo: el local manda el orden, los nuevos al final
            elif fresh:
                remote_side = True
            else:
                remote_side = any(
                    float(r_stamps.get(f"providers:{pid}", 0) or 0) >
                    float(l_stamps.get(f"providers:{pid}", l_upd) or 0)
                    for pid in rp_by)
            base = list(rp_by.values()) if remote_side else locals_
            other = locals_ if remote_side else list(rp_by.values())
            merged, seen = [], set()
            for p in base:
                pid = p["id"]
                rp, lp = rp_by.get(pid), lp_by.get(pid)
                if rp is not None and lp is not None:
                    if cautious:
                        chosen = dict(lp)
                        for fk, fv in rp.items():
                            if fk == "enabled":
                                continue                       # no se toca un proveedor existente
                            if self._blank(chosen.get(fk)) and not self._blank(fv):
                                chosen[fk] = fv                # sólo rellena campos vacíos
                    else:
                        rt = remote_stamp(f"providers:{pid}")
                        lt = float(l_stamps.get(f"providers:{pid}", l_upd) or 0)
                        remote_wins = fresh or rt > lt
                        chosen = dict(rp) if remote_wins else dict(lp)
                        other_key = lp.get("api_key") if remote_wins else rp.get("api_key")
                        if self._empty(chosen.get("api_key")) and not self._empty(other_key):
                            chosen["api_key"] = other_key             # una clave vacía nunca borra la que había
                        l_stamps[f"providers:{pid}"] = max(lt, rt)
                elif rp is not None:
                    chosen = dict(rp)
                    if not cautious:
                        l_stamps[f"providers:{pid}"] = max(
                            float(l_stamps.get(f"providers:{pid}", l_upd) or 0), remote_stamp(f"providers:{pid}"))
                else:
                    chosen = dict(lp)
                merged.append(chosen)
                seen.add(pid)
            for p in other:
                if p["id"] not in seen:
                    merged.append(dict(p))
                    seen.add(p["id"])
            if merged != locals_:
                self.cfg.data["providers"] = merged
                changed += 1
            self.last_applied["providers"] = len(rp_by)
        self.cfg.data["settings_stamps"] = l_stamps
        if r_upd > 0 or r_stamps:            # no marcar «sincronizado» por un remoto que no traía ajustes
            self.cfg.data["settings_synced"] = True
        self.cfg.data["settings_updated"] = max(l_upd, r_upd)
        self.last_applied["settings"] = changed
        self.cfg.save()
        return 1 if changed else 0

    # Protocolo ----------------------------------------------------------------------
    def _status(self, key: str, value: dict) -> None:
        """Guarda el estado de un equipo y mantiene la tarjeta acotada (no crece sin fin con los años)."""
        self.status[key] = value
        while len(self.status) > 20:
            self.status.pop(next(iter(self.status)))

    def handle(self, token: bytes) -> bytes:
        """Lado servidor: recibe cambios de otro equipo y devuelve los propios."""
        req = self.open(token)
        if req.get("device") == self.cfg["device_id"]:
            raise SyncError("Es este mismo equipo.")
        now = time.time()
        received = self.apply(req.get("changes") or {})
        changes = self.export(float(req.get("since") or 0))
        self._status(f"recibido de {req.get('name') or req.get('device')}",
                     {"ok": True, "when": now, "message": "", "received": received,
                      "sent": len(changes["conversations"]) + len(changes["memories"])})
        return self.seal({"device": self.cfg["device_id"], "name": socket.gethostname(), "now": now,
                          "changes": changes})

    async def sync_peer(self, peer: dict) -> dict:
        url = peer["url"].rstrip("/")
        started = time.time()
        changes = self.export(float(peer.get("last_sent") or 0))
        body = self.seal({"device": self.cfg["device_id"], "name": socket.gethostname(),
                          "since": peer.get("last_recv") or 0, "changes": changes})
        async with httpx.AsyncClient(timeout=60, trust_env=False) as c:
            r = await c.post(f"{url}/api/sync/exchange", content=body,
                             headers={"Content-Type": "application/octet-stream"})
        if r.status_code == 403:
            raise SyncError("El otro equipo tiene otra clave de sincronización (o no la tiene configurada).")
        if r.status_code >= 400:
            raise SyncError(remote_error_text(r.status_code, r.text))
        resp = self.open(r.content)
        received = self.apply(resp.get("changes") or {})
        peer["last_sent"] = started
        peer["last_recv"] = resp["now"]
        peer["name"] = peer.get("name") or resp.get("name")
        return {"ok": True, "when": time.time(), "message": "", "received": received,
                "sent": len(changes["conversations"]) + len(changes["memories"]) + (1 if "settings" in changes else 0),
                "remote": resp.get("name")}

    async def sync_all(self) -> dict:
        async with self._lock:
            if not self.cfg["sync_key"]:
                return self.status
            peers = self.cfg["sync_peers"] or []
            for peer in peers:
                try:
                    self._status(peer["url"], await self.sync_peer(peer))
                except (SyncError, httpx.HTTPError, ValueError, KeyError) as e:
                    self._status(peer["url"], {"ok": False, "when": time.time(),
                                               "message": str(e) or type(e).__name__})
            self.cfg.data["sync_peers"] = peers
            self.cfg.save()
            return self.status

    def start(self):
        async def loop():
            while True:
                await asyncio.sleep(INTERVAL)
                try:
                    await self.sync_all()
                except Exception:  # noqa: BLE001 — el bucle no debe morir
                    pass
        self._task = asyncio.create_task(loop())

    def stop(self):
        if self._task:
            self._task.cancel()
