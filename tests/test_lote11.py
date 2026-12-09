"""Lote 11: perfiles de uso, títulos/etiquetas, archivado, citas y resumen diario."""
from __future__ import annotations

import asyncio
import os
import sqlite3
import time
from pathlib import Path

from test_app import auth, env, load_model, sse  # noqa: F401  (fixture y ayudantes compartidos)

from g3g3ai import activity, citations, personas, titling
from g3g3ai.db import DB
from g3g3ai.sync import Sync


def _yesterday_noon():
    t = time.localtime()
    today = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 12, 0, 0, 0, 0, -1))
    return today, time.mktime(time.localtime(today - 86400)[:3] + (10, 0, 0, 0, 0, -1))


def test_profiles_crud_and_sync(env):
    client, cfg, *_ = env
    h = auth(cfg)
    items = client.get("/api/profiles", headers=h).json()
    names = {p["name"] for p in items}
    assert {"Correo", "Programador", "Investigador", "Privado"} <= names

    r = client.post("/api/profiles", headers=h, json={
        "name": "Docente", "emoji": "🎓", "instructions": "Explica con ejemplos sencillos.",
        "temperature": 0.5, "mode": "chat", "web": True})
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["id"] == "docente" and p["web"] is True

    patched = client.patch(f"/api/profiles/{p['id']}", headers=h, json={
        "name": "Docente de mates", "mail": True, "folders": ["C:/clase"]}).json()
    assert patched["name"] == "Docente de mates" and patched["mail"] is True and patched["folders"] == ["C:/clase"]

    dup = client.post(f"/api/profiles/{p['id']}/duplicate", headers=h).json()
    assert dup["id"] != p["id"] and dup["name"].endswith("(copia)")
    assert client.delete(f"/api/profiles/{dup['id']}", headers=h).status_code == 200
    assert not any(x["id"] == dup["id"] for x in client.get("/api/profiles", headers=h).json())

    # Los perfiles viajan con la sincronización (ajustes comunes).
    sync = Sync(cfg, client.app.state.db, None)
    changes = sync.export(0)
    assert "profiles" in changes["settings"]["values"]
    assert any(x["id"] == "docente" for x in changes["settings"]["values"]["profiles"])

    # @perfil al principio y aplicación de sus valores.
    assert personas.parse_mention("@Programador arregla esto") == ("Programador", "arregla esto")
    found = personas.find(items, "investigador")
    eff = personas.effective(items, {"profile": "privado"}, None)
    assert eff["id"] == "privado"
    st = personas.settings(found)
    assert st["web"] is True and st["mode"] == "chat"


def test_profile_is_remembered_by_conversation(env, tmp_path):
    client, cfg, home, tmp = env
    h = auth(cfg)
    log = tmp / "llama.jsonl"
    os.environ["FAKE_LLAMA_LOG"] = str(log)
    load_model(client, h)

    evs = sse(client.post("/api/chat", headers=h, json={"message": "@Programador arregla el bug", "use_tools": False}))
    cid = next(e["conversation_id"] for e in evs if e["type"] == "start")
    conv = client.get(f"/api/conversations/{cid}", headers=h).json()
    assert conv["profile"] == "programador"
    assert conv["messages"][0]["content"] == "arregla el bug"          # la mención no se guarda como texto

    # Segundo turno sin indicar perfil: la conversación lo recuerda (instrucciones en el sistema).
    sse(client.post("/api/chat", headers=h, json={"conversation_id": cid, "message": "otra cosa"}))
    lines = [l for l in log.read_text("utf-8").splitlines() if l.strip()]
    systems = []
    for line in lines:
        import json
        req = json.loads(line)
        sysmsg = next((m.get("content") for m in req.get("messages") or [] if m.get("role") == "system"), "")
        if sysmsg:
            systems.append(sysmsg)
    assert any("Eres un programador experto" in s for s in systems)
    assert len(systems) >= 2
    os.environ.pop("FAKE_LLAMA_LOG", None)


def test_title_and_tags_generation(env, monkeypatch):
    import importlib
    client, cfg, home, tmp = env
    h = auth(cfg)
    load_model(client, h)
    tl = importlib.import_module("g3g3ai.titling")   # el fixture recarga los módulos: se usa el vivo

    async def fake_complete(prompt_text):
        assert "mensaje del usuario" in prompt_text.lower()
        return '{"title": "Revisar la nómina", "tags": ["Correo", "trabajo"]}'

    res = asyncio.run(tl.generate(fake_complete, "revisa la nómina de enero", "Hecho",
                                  existing_tags=["correo"]))
    assert res["title"] == "Revisar la nómina"
    assert res["tags"] == ["correo", "trabajo"]        # reutiliza la grafía existente

    assert tl.merge_tags(["Correo", "correo", "TRABAJO"], ["correo"]) == ["correo", "trabajo"]
    assert tl.fallback_title("una dos tres cuatro cinco seis siete ocho") == "una dos tres cuatro cinco seis"

    # El servidor titula en segundo plano (no bloquea la respuesta).
    async def fake_generate(call, user, answer, existing=None, language=""):
        return {"title": "Título generado", "tags": ["prueba"]}

    # Nunca se titula con el modelo local (le borraría la caché de la conversación): sin nube, no hay llamada.
    assert tl.cheapest({"router_fast": "local::x"}, type("L", (), {"ready": True})(), "local", "local") is None
    assert tl.cheapest({}, None, "openai", "gpt-x") == ("openai", "gpt-x")
    monkeypatch.setattr(tl, "cheapest", lambda *a, **k: ("nube", "barato"))
    monkeypatch.setattr(tl, "DELAY", 0.05)
    monkeypatch.setattr(tl, "generate", fake_generate)
    evs = sse(client.post("/api/chat", headers=h, json={
        "message": "una dos tres cuatro cinco seis siete ocho", "provider": "local", "model": "local"}))
    cid = next(e["conversation_id"] for e in evs if e["type"] == "start")
    assert evs[-1]["type"] == "done"
    for _ in range(30):
        conv = client.get(f"/api/conversations/{cid}", headers=h).json()
        if conv["title"] == "Título generado":
            break
        time.sleep(0.1)
    assert conv["title"] == "Título generado" and conv["tags"] == ["prueba"]


def test_tags_archive_and_migration(env):
    client, cfg, *_ = env
    h = auth(cfg)
    a = client.post("/api/conversations", headers=h, json={}).json()
    b = client.post("/api/conversations", headers=h, json={}).json()
    client.patch(f"/api/conversations/{a['id']}", headers=h, json={"tags": ["Trabajo", "correo"]})
    client.patch(f"/api/conversations/{b['id']}", headers=h, json={"archived": True})

    items = {c["id"]: c for c in client.get("/api/conversations", headers=h).json()}
    assert items[a["id"]]["tags"] == ["Trabajo", "correo"]
    assert bool(items[b["id"]]["archived"]) is True

    assert a["id"] in {c["id"] for c in client.get("/api/conversations", headers=h, params={"archived": "false"}).json()}
    assert b["id"] not in {c["id"] for c in client.get("/api/conversations", headers=h, params={"archived": "false"}).json()}
    assert {c["id"] for c in client.get("/api/conversations", headers=h, params={"tag": "trabajo"}).json()} == {a["id"]}

    # Archivado automático por inactividad.
    db = client.app.state.db
    db._q("UPDATE conversations SET updated=? WHERE id=?", (time.time() - 90 * 86400, a["id"]))
    assert db.auto_archive_before(time.time() - 30 * 86400) >= 1
    assert db.get_conversation(a["id"])["archived"]

    # Migración segura de una base de datos existente sin las columnas nuevas.
    old = Path(env[3]) / "vieja.db"
    conn = sqlite3.connect(old)
    conn.execute("CREATE TABLE conversations (id TEXT PRIMARY KEY, title TEXT NOT NULL, provider TEXT, model TEXT, "
                 "system TEXT, created REAL NOT NULL, updated REAL NOT NULL)")
    conn.execute("INSERT INTO conversations VALUES ('v1','Antigua',NULL,NULL,NULL,1,1)")
    conn.commit(); conn.close()
    db2 = DB(old)
    assert {"profile", "tags", "archived"} <= db2._columns("conversations")
    assert db2.get_conversation("v1")["title"] == "Antigua"


def test_citations_resolve_saved_sources():
    sources = citations.normalize([
        {"url": "https://ejemplo.es/a", "title": "Noticia A", "snippet": "Algo"},
        {"path": "C:/docs/informe.pdf", "title": "Informe", "page": 3, "snippet": "Datos"},
        {"url": "https://ejemplo.es/a", "title": "Repetida"},
    ])
    assert [s["n"] for s in sources] == [1, 2]
    used = citations.resolve("Como dice [1] y también [2], pero no [9]; otra vez [2].", sources)
    assert [s["n"] for s in used] == [1, 2]
    assert citations.label(sources[1]) == "C:/docs/informe.pdf (pág. 3)"


def test_recent_activity_aggregates(env):
    client, cfg, home, tmp = env
    db = client.app.state.db
    now = time.time()
    today, yesterday = _yesterday_noon()
    cfg.data["mail_enabled"] = True

    class FakeMail:
        def search(self, **kw):
            assert kw.get("since")
            return [{"id": 7, "ts": yesterday + 3600, "sender": "Ana <ana@example.com>",
                     "subject": "Presupuesto", "body": "Te envío el presupuesto revisado", "folder": "Inbox"}]

    db._q("INSERT INTO tasks (id,name,prompt,schedule,enabled,next_run,created) VALUES (?,?,?,?,1,?,?)",
          ("t1", "Revisar correo", "x", "{}", today, now))
    db._q("INSERT INTO task_runs (task_id,started,finished,status,summary,conv_id) VALUES (?,?,?,?,?,?)",
          ("t1", yesterday + 7200, yesterday + 7260, "error", "Falló la conexión", "c1"))
    p = home / "informe.txt"
    p.write_text("datos")
    os.utime(p, (yesterday + 3600, yesterday + 3600))

    data = activity.collect(cfg, db, None, FakeMail(), days=1, now=today + 3600)
    assert data["mail"][0]["subject"] == "Presupuesto"
    assert data["tasks"][0]["status"] == "error"
    assert any(Path(f["path"]).name == "informe.txt" for f in data["files"])
    text = activity.format(data)
    assert "Correo reciente" in text and "Tareas programadas" in text and "Archivos cambiados" in text


def test_daily_brief_endpoint(env):
    client, cfg, *_ = env
    h = auth(cfg)
    db = client.app.state.db
    t = time.localtime()
    today = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 8, 0, 0, 0, 0, -1))
    db._q("INSERT INTO tasks (id,name,prompt,schedule,enabled,next_run,created) VALUES (?,?,?,?,1,?,?)",
          ("brief", "Resumen de mi día", "x", "{}", today, today))
    db._q("INSERT INTO task_runs (task_id,started,finished,status,summary,conv_id,seen) VALUES (?,?,?,?,?,?,0)",
          ("brief", today, today + 60, "ok", "Correo: 2 · Tareas: 0 · Archivos: 1", "conv-resumen"))

    r = client.get("/api/daily-brief", headers=h).json()
    assert r["available"] is True and r["conversation_id"] == "conv-resumen" and r["seen"] is False
    client.post("/api/daily-brief/seen", headers=h, json={"run_id": r["run_id"]})
    assert client.get("/api/daily-brief", headers=h).json()["seen"] is True
