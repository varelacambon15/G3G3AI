"""Lote 9: plantillas de instrucciones, chat temporal, comparación de modelos y búsqueda en proyectos."""
from __future__ import annotations

import asyncio
import time
from pathlib import Path

from test_app import auth, env, load_model, sse  # noqa: F401  (fixture y ayudantes compartidos)

from g3g3ai import project_index, prompts
from g3g3ai.files import Files
from g3g3ai.tools import ALL_SPECS, ToolContext


def test_prompt_library_crud_and_variables(env):
    client, cfg, home, tmp = env
    h = auth(cfg)
    items = client.get("/api/prompts", headers=h).json()
    names = {p["name"] for p in items}
    assert {"Responder correo formal", "Resumen ejecutivo", "Informe semanal", "Corregir y mejorar texto",
            "Traducir", "Extraer tareas y fechas"} <= names

    r = client.post("/api/prompts", headers=h, json={
        "name": "Saludo rápido", "shortcut": "/saludo", "description": "Un saludo con el nombre",
        "text": "Hola {nombre}, hoy es {fecha}. {texto}"})
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["shortcut"] == "saludo" and p["name"] == "Saludo rápido"

    # El atajo no se puede repetir
    assert client.post("/api/prompts", headers=h, json={"name": "Otra", "text": "x", "shortcut": "saludo"}).status_code == 400

    patched = client.patch(f"/api/prompts/{p['id']}", headers=h, json={"description": "Saludo breve"}).json()
    assert patched["description"] == "Saludo breve"
    dup = client.post(f"/api/prompts/{p['id']}/duplicate", headers=h).json()
    assert dup["id"] != p["id"] and dup["shortcut"] == "saludo-copia"
    assert client.delete(f"/api/prompts/{dup['id']}", headers=h).status_code == 200
    assert not any(x["id"] == dup["id"] for x in client.get("/api/prompts", headers=h).json())

    # Expansión de variables y del comando, también desde el encargo de una tarea
    db = client.app.state.db
    assert prompts.expand("Hola {nombre}", {"nombre": "Ana"}) == "Hola Ana"
    expanded = prompts.expand_command(db, "/saludo Buenas tardes")
    assert expanded.startswith("Hola ,") and "Buenas tardes" in expanded
    assert prompts.variables("Hola {nombre}, {texto} y {NOMBRE}") == ["nombre", "texto"]

    # Una tarea programada con «/atajo …» guarda el encargo ya expandido en su conversación
    load_model(client, h)
    task = client.post("/api/tasks", headers=h, json={
        "name": "Saludo programado", "prompt": "/saludo Tarea automática",
        "schedule": {"kind": "interval", "minutes": 60}, "provider": "local", "model": "local"}).json()
    before = {c["id"] for c in client.get("/api/conversations", headers=h).json()}
    assert client.post(f"/api/tasks/{task['id']}/run", headers=h).status_code == 200
    cid = None
    for _ in range(80):
        new = [c for c in client.get("/api/conversations", headers=h).json() if c["id"] not in before]
        if new:
            cid = new[0]["id"]
            break
        time.sleep(0.1)
    assert cid, "la tarea no creó su conversación"
    conv = client.get(f"/api/conversations/{cid}", headers=h).json()
    first = next(m for m in conv["messages"] if m["role"] == "user")
    assert first["content"].startswith("Hola ,") and "Tarea automática" in first["content"]
    assert client.delete(f"/api/tasks/{task['id']}", headers=h).status_code == 200


def test_temporary_chat_is_not_persisted_or_searchable(env):
    client, cfg, home, tmp = env
    h = auth(cfg)
    load_model(client, h)
    db = client.app.state.db

    evs = sse(client.post("/api/chat", headers=h, json={"message": "berenjena temporal secreta", "temporary": True}))
    cid = next(e["conversation_id"] for e in evs if e["type"] == "start")
    assert db.get_conversation(cid)["kind"] == "temp"
    assert cid not in {c["id"] for c in client.get("/api/conversations", headers=h).json()}
    assert client.get("/api/search", headers=h, params={"q": "berenjena"}).json() == []
    assert client.get(f"/api/conversations/{cid}/export", headers=h).status_code == 404
    # Al cerrar o reiniciar no queda nada
    assert db.prune_temp(0) == 1
    assert db.get_conversation(cid) is None


def test_compare_generates_two_responses_and_keeps_the_chosen_one(env):
    client, cfg, home, tmp = env
    h = auth(cfg)
    load_model(client, h)
    evs = sse(client.post("/api/chat", headers=h, json={"message": "pregunta para comparar"}))
    cid = next(e["conversation_id"] for e in evs if e["type"] == "start")

    r = client.post("/api/chat/compare", headers=h, json={"conversation_id": cid,
                                                          "models": ["local::local", "local::local"]})
    assert r.status_code == 200, r.text
    results = r.json()["results"]
    assert len(results) == 2 and all(x["text"].strip() for x in results)
    assert all("elapsed" in x and x["usage"]["out"] >= 0 for x in results)

    chosen = results[1]
    conv = client.post(f"/api/conversations/{cid}/use-answer", headers=h, json={
        "content": chosen["text"], "provider": chosen["provider"], "model": chosen["model"],
        "usage": chosen["usage"], "elapsed": chosen["elapsed"]}).json()
    last = conv["messages"][-1]
    assert last["role"] == "assistant" and last["content"] == chosen["text"].strip()
    assert conv["messages"][-2]["role"] == "user"
    assert any(b["n"] >= 2 for b in conv["branches"].values())   # la respuesta anterior queda como versión


def test_project_documents_are_indexed_and_searchable(env):
    client, cfg, home, tmp = env
    h = auth(cfg)
    root = Path(cfg["write_roots"][0])
    completo = root / "contrato.txt"
    completo.write_text("--- Página 1 ---\nTexto de introducción sin nada importante.\n"
                        "--- Página 2 ---\nLa cláusula TOPO-9911 fija el plazo en 30 días.\n", encoding="utf-8")
    resumen = root / "resumen.md"
    resumen.write_text("Notas sueltas con la palabra GIRASOL-55 y poco más.\n", encoding="utf-8")

    p = client.post("/api/projects", headers=h, json={"name": "Expediente", "files": [str(completo)]}).json()
    r = client.get(f"/api/projects/{p['id']}/search", headers=h, params={"q": "TOPO"}).json()
    assert r["results"], r
    hit = r["results"][0]
    assert hit["path"].endswith("contrato.txt") and hit["page"] == 2 and "TOPO-9911" in hit["text"]
    assert "(contrato.txt, pág. 2)" in project_index.format_results("TOPO", r["results"])

    # La herramienta del agente devuelve los fragmentos con su cita
    assert "project_search" in ALL_SPECS
    tc = ToolContext(Files(cfg), cfg, agent=True)
    tc.project_search = lambda q, limit=8: project_index.format_results(
        q, project_index.search(client.app.state.db, Files(cfg), client.get(f"/api/projects/{p['id']}",
                                                                            headers=h).json(), q, limit))
    out = asyncio.run(tc.run("project_search", {"query": "TOPO", "limit": 3}))
    assert "TOPO-9911" in out and "pág. 2" in out
    assert "project_search" in tc.names()

    # Añadir un documento lo indexa y quitarlo lo saca del índice
    client.patch(f"/api/projects/{p['id']}", headers=h, json={"files": [str(completo), str(resumen)]})
    assert client.get(f"/api/projects/{p['id']}/search", headers=h, params={"q": "GIRASOL"}).json()["results"]
    client.patch(f"/api/projects/{p['id']}", headers=h, json={"files": [str(resumen)]})
    assert client.get(f"/api/projects/{p['id']}/search", headers=h, params={"q": "TOPO"}).json()["results"] == []

    # Cambiar el contenido de un documento también se refleja (sin duplicar)
    resumen.write_text("Ahora habla de MARGARITA-2026.\n", encoding="utf-8")
    client.patch(f"/api/projects/{p['id']}", headers=h, json={"files": [str(resumen)]})
    got = client.get(f"/api/projects/{p['id']}/search", headers=h, params={"q": "MARGARITA"}).json()["results"]
    assert got and "MARGARITA-2026" in got[0]["text"]
    assert client.get(f"/api/projects/{p['id']}/search", headers=h, params={"q": "GIRASOL"}).json()["results"] == []
