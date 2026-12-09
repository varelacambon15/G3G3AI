"""Lote 22 A1: adjuntos grandes como vista previa, herramienta read_table y pre-lectura del adjunto (modelo local)."""
from __future__ import annotations

import asyncio
import json
import time

from test_app import auth, env, load_model, sse  # noqa: F401  (env es un fixture)


def _big_xlsx(path, rows=400, sheets=("Enero", "Febrero")):
    import openpyxl
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name in sheets:
        ws = wb.create_sheet(name)
        ws.append(["Nombre", "DNI", "Obra", "Importe", "Notas"])
        for r in range(rows):
            ws.append([f"Trabajador {r}", f"1234{r:04d}X", "obra 26227" if r % 2 else "obra 11111", 1000 + r,
                       "relleno de la fila " * 3])
    wb.save(path)


# --- read_table --------------------------------------------------------------------------------

def test_read_table_xlsx_rows_columns_filter_and_sheet(env):
    client, cfg, home, tmp = env
    from g3g3ai.files import Files
    from g3g3ai.tools import ToolContext
    p = home / "pagos.xlsx"
    _big_xlsx(p)
    ctx = ToolContext(Files(cfg), cfg, agent=True)
    assert "read_table" in ctx.names()
    r = asyncio.run(ctx.run("read_table", {"path": str(p)}))
    assert "Cabecera: Nombre | DNI | Obra | Importe | Notas" in r
    assert "filas 1-50 de 400" in r and "50: Trabajador 49" in r and "51: Trabajador 50" not in r
    assert "«Enero» (400 filas)" in r and "«Febrero»" in r          # lista las demás hojas
    r = asyncio.run(ctx.run("read_table", {"path": str(p), "sheet": "febrero", "rows": "10-12", "columns": ["Nombre", "d"]}))
    assert "hoja «Febrero»" in r and "filas 10-12 de 400" in r
    assert "Cabecera: Nombre | Importe" in r and "10: Trabajador 9 | 1009" in r and "DNI" not in r   # nombre y letra (D)
    r = asyncio.run(ctx.run("read_table", {"path": str(p), "columns": ["Inexistente"]}))
    assert r.startswith("Error") and "A=Nombre" in r
    r = asyncio.run(ctx.run("read_table", {"path": str(p), "filter": "1234 0399".replace(" ", "")}))
    assert "filas 1-1 de 1 que contienen" in r and "Trabajador 399" in r
    r = asyncio.run(ctx.run("read_table", {"path": str(p), "sheet": "Marzo"}))
    assert r.startswith("Error") and "«Enero»" in r
    r = asyncio.run(ctx.run("read_table", {"path": str(p), "rows": "5000-5010"}))
    assert "ninguna fila" in r and "hay 400" in r


def test_read_table_csv_delimiters_encodings_and_access(env):
    client, cfg, home, tmp = env
    from g3g3ai.files import Files
    from g3g3ai.tools import ToolContext
    (home / "a.csv").write_bytes("﻿nombre;ciudad;total\nAna;Málaga;10\nLuis;Sevilla;20\n".encode("utf-8"))
    (home / "b.csv").write_bytes("nombre,ciudad\nÁngel,Cádiz\nMaría,León\n".encode("latin-1"))
    (home / "c.tsv").write_text("x\ty\n1\t2\n3\t4\n", "utf-8")
    ctx = ToolContext(Files(cfg), cfg, agent=True)
    r = asyncio.run(ctx.run("read_table", {"path": str(home / "a.csv"), "filter": "sevilla"}))
    assert "Cabecera: nombre | ciudad | total" in r and "2: Luis | Sevilla | 20" in r and "filas 1-1 de 1" in r
    r = asyncio.run(ctx.run("read_table", {"path": str(home / "b.csv"), "columns": "B"}))
    assert "Cabecera: ciudad" in r and "Cádiz" in r and "León" in r
    r = asyncio.run(ctx.run("read_table", {"path": str(home / "c.tsv"), "rows": "2"}))
    assert "2: 3 | 4" in r and "1: 1 | 2" not in r
    # Mismo control de acceso que read_file: fuera de las carpetas permitidas, no
    (tmp / "fuera.csv").write_text("a,b\n1,2\n", "utf-8")
    assert asyncio.run(ctx.run("read_table", {"path": str(tmp / "fuera.csv")})).startswith("Error")
    assert asyncio.run(ctx.run("read_table", {"path": str(home / "hola.txt")})).startswith("Error")   # no es una tabla


def test_read_table_in_small_tools_and_relevant():
    from g3g3ai import profiles
    from g3g3ai.tools import ALL_SPECS, ToolContext, PARALLEL_TOOLS
    assert "read_table" in profiles.SMALL_TOOLS and "read_table" in ALL_SPECS and "read_table" in PARALLEL_TOOLS
    for g, _rx in ToolContext.TOOL_GROUPS:
        assert "read_table" not in g          # como read_file: nunca se esconde a los modelos locales


def test_agent_prompt_mentions_read_table():
    from g3g3ai import agent_prompt
    assert "read_table" in open(agent_prompt.__file__, encoding="utf-8").read()


# --- Vista previa de adjuntos grandes ----------------------------------------------------------

def test_large_attachment_preview_only_with_tools(env):
    client, cfg, home, tmp = env
    h = auth(cfg)
    load_model(client, h)
    p = home / "nomina.xlsx"
    _big_xlsx(p)
    (home / "largo.txt").write_text("linea de texto largo\n" * 2000, "utf-8")

    def expanded(use_tools):
        r = client.post("/api/chat", headers=h, json={"message": "mira esto", "use_tools": use_tools,
                                                      "attachments": [str(p), str(home / "largo.txt")]})
        sse(r)
        cid = r.headers["X-Conversation-Id"]
        msg = next(m for m in client.get(f"/api/conversations/{cid}", headers=h).json()["messages"] if m["role"] == "user")
        return msg["meta"]

    m = expanded(True)
    text = m["expanded"]
    assert all(a.get("preview") for a in m["attachments"])
    assert "Vista previa: el archivo completo tiene 800 filas" in text and "read_table" in text
    assert "Hoja «Enero»: 400 filas de datos, 5 columnas" in text and "Cabecera: Nombre | DNI | Obra | Importe | Notas" in text
    assert "15: Trabajador 14" in text and "16: Trabajador 15" not in text
    assert "read_file con este path (y start_line)" in text and len(text) < 20_000
    m = expanded(False)                                  # sin herramientas: el texto completo, como antes
    assert not any(a.get("preview") for a in m["attachments"]) and len(m["expanded"]) > 40_000
    assert "Trabajador 399" in m["expanded"]


def test_small_attachment_not_summarized(env):
    client, cfg, home, tmp = env
    h = auth(cfg)
    load_model(client, h)
    r = client.post("/api/chat", headers=h, json={"message": "lee", "use_tools": True, "attachments": [str(home / "hola.txt")]})
    sse(r)
    cid = r.headers["X-Conversation-Id"]
    msg = next(m for m in client.get(f"/api/conversations/{cid}", headers=h).json()["messages"] if m["role"] == "user")
    assert "preview" not in msg["meta"]["attachments"][0] and "contenido secreto" in msg["meta"]["expanded"]


# --- Pre-lectura (prewarm) ---------------------------------------------------------------------

def _wait_log(path, n, secs=20):
    t0 = time.time()
    while time.time() - t0 < secs:
        if path.exists():
            lines = [json.loads(l) for l in path.read_text("utf-8").splitlines() if l.strip()]
            if len(lines) >= n:
                return lines
        time.sleep(0.1)
    raise AssertionError("el modelo no recibió las peticiones esperadas")


def test_prewarm_not_started_cases(env):
    client, cfg, home, tmp = env
    h = auth(cfg)
    r = client.post("/api/chat/prewarm", headers=h, json={"provider": "local", "attachments": [], "prewarm_key": "x"}).json()
    assert r["ok"] and r["started"] is False
    r = client.post("/api/chat/prewarm", headers=h, json={"provider": "openai", "attachments": [str(home / "hola.txt")],
                                                           "prewarm_key": "x"}).json()
    assert r["started"] is False
    r = client.post("/api/chat/prewarm", headers=h, json={"provider": "local", "attachments": [str(home / "hola.txt")],
                                                           "prewarm_key": "x"}).json()
    assert r["started"] is False and "cargado" in r["reason"]      # sin modelo cargado nunca se carga uno por esto


def test_prewarm_prefix_matches_real_send(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    log = tmp / "peticiones.jsonl"
    monkeypatch.setenv("FAKE_LLAMA_LOG", str(log))
    load_model(client, h)
    p = home / "nomina.xlsx"
    _big_xlsx(p)
    body = {"provider": "local", "model": "local", "attachments": [str(p)], "use_tools": True, "mode": "normal"}

    # 1) Chat nuevo: la pre-lectura no guarda nada
    n_conv = len(client.get("/api/conversations", headers=h).json())
    res = client.post("/api/chat/prewarm", headers=h, json={**body, "prewarm_key": "k1"}).json()
    assert res == {"ok": True, "started": True}
    pre = _wait_log(log, 1)[0]
    assert len(client.get("/api/conversations", headers=h).json()) == n_conv
    # El envío real, con texto (que además menciona un correo: aquí se ve el límite documentado, así que se usa uno neutro)
    r = client.post("/api/chat", headers=h, json={**body, "message": "resume la hoja de enero", "prewarm_key": "k1"})
    sse(r)
    cid = r.headers["X-Conversation-Id"]
    real = _wait_log(log, 2)[1]
    assert pre["tools"] == real["tools"] and pre["tools"]
    assert pre["messages"][:-1] == real["messages"][:-1]            # mismo sistema e historial
    a, b = pre["messages"][-1], real["messages"][-1]
    assert a["role"] == b["role"] == "user" and a["content"].startswith("Documento adjunto")
    assert b["content"].startswith(a["content"]) and b["content"].endswith("resume la hoja de enero")
    assert b["content"][len(a["content"]):] == "\n\n" + "resume la hoja de enero"

    # 2) Conversación ya empezada (con historial): misma garantía
    p2 = home / "otra.xlsx"
    _big_xlsx(p2, sheets=("Marzo",))
    body2 = {**body, "attachments": [str(p2)], "conversation_id": cid}
    assert client.post("/api/chat/prewarm", headers=h, json=body2).json()["started"] is True
    n = len(_wait_log(log, 3))
    r = client.post("/api/chat", headers=h, json={**body2, "message": "y esta otra"})
    sse(r)
    lines = _wait_log(log, n + 1)
    pre2, real2 = lines[n - 1], lines[n]
    assert pre2["tools"] == real2["tools"]
    assert pre2["messages"][:-1] == real2["messages"][:-1] and len(real2["messages"]) > 3
    assert real2["messages"][-1]["content"].startswith(pre2["messages"][-1]["content"])
    # la pre-lectura no dejó el mensaje a medias en la conversación
    msgs = client.get(f"/api/conversations/{cid}", headers=h).json()["messages"]
    assert [m["role"] for m in msgs].count("user") == 2


def test_prewarm_tool_groups_sticky_for_new_chat(env, monkeypatch):
    """Un adjunto cuyo nombre activa un grupo de herramientas (p. ej. «excel»): la pre-lectura lo deja fijo y el turno real
    de un chat nuevo (aún sin id en la pre-lectura) lo hereda por prewarm_key."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    log = tmp / "peticiones.jsonl"
    monkeypatch.setenv("FAKE_LLAMA_LOG", str(log))
    load_model(client, h)
    p = home / "tabla_correo.xlsx"          # «correo» en el nombre activa el grupo de correo
    _big_xlsx(p, rows=30)
    cfg.data["mail_enabled"] = True
    body = {"provider": "local", "model": "local", "attachments": [str(p)], "use_tools": True}
    assert client.post("/api/chat/prewarm", headers=h, json={**body, "prewarm_key": "k9"}).json()["started"] is True
    pre = _wait_log(log, 1)[0]
    r = client.post("/api/chat", headers=h, json={**body, "message": "gracias", "prewarm_key": "k9"})
    sse(r)
    real = _wait_log(log, 2)[1]
    assert pre["tools"] == real["tools"]


def test_prewarm_keeps_saved_permissions_of_conversation(env, monkeypatch):
    """La pre-lectura de una conversación que aún no se ha usado desde que se abrió G3 no debe dejar vacío su
    «permitir siempre aquí»: el envío real tiene que recuperar los permisos guardados."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    monkeypatch.setenv("FAKE_LLAMA_LOG", str(tmp / "peticiones.jsonl"))
    load_model(client, h)
    db = client.app.state.db
    conv = db.create_conversation(provider="local", model="local")
    db.add_conv_allow(conv["id"], "run_command")
    p = home / "datos.xlsx"
    _big_xlsx(p, rows=30)
    body = {"provider": "local", "model": "local", "attachments": [str(p)], "use_tools": True, "conversation_id": conv["id"]}
    assert client.post("/api/chat/prewarm", headers=h, json=body).json()["started"] is True
    _wait_log(tmp / "peticiones.jsonl", 1)
    assert conv["id"] not in client.app.state.session_allow       # la pre-lectura no toca el registro compartido
    sse(client.post("/api/chat", headers=h, json={**body, "message": "hola"}))
    assert "run_command" in client.app.state.session_allow[conv["id"]]


def test_prewarm_base_prompt_for_new_chat_without_attachments(env, monkeypatch):
    """Chat nuevo sin adjuntos: se pre-leen sistema y herramientas; el envío real comparte ese prefijo."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    log = tmp / "peticiones.jsonl"
    monkeypatch.setenv("FAKE_LLAMA_LOG", str(log))
    load_model(client, h)
    body = {"provider": "local", "model": "local", "attachments": [], "use_tools": True, "mode": "normal"}
    assert client.post("/api/chat/prewarm", headers=h, json={**body, "prewarm_key": "b1"}).json()["started"] is True
    pre = _wait_log(log, 1)[0]
    r = client.post("/api/chat", headers=h, json={**body, "message": "Hola", "prewarm_key": "b1"})
    sse(r)
    real = _wait_log(log, 2)[1]
    assert pre["tools"] == real["tools"] and pre["messages"][:-1] == real["messages"][:-1]
    # en una conversación ya empezada, sin adjuntos no se pre-lee (el prefijo ya está en caché)
    r2 = client.post("/api/chat/prewarm", headers=h,
                     json={**body, "conversation_id": r.headers["X-Conversation-Id"]}).json()
    assert r2["started"] is False
