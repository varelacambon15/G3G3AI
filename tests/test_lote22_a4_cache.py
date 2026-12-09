"""Lote 22 A4: memoria de conversación (append-only) para modelos locales.

Con memoria híbrida/recurrente llama-server no puede rebobinar su caché: si una petición difiere de la anterior en
cualquier punto que no sea el final, relee todo. Estas pruebas comprueban que, con el proveedor local, cada petición
(siguiente paso de herramientas o siguiente turno) empieza EXACTAMENTE por la anterior."""
from __future__ import annotations

import asyncio
import json
import os
import time

import pytest

from test_app import _load_ctx, auth, env, load_model, sse  # noqa: F401  (env es un fixture)


def _wait_log(path, n, secs=20):
    t0 = time.time()
    while time.time() - t0 < secs:
        if path.exists():
            lines = [json.loads(l) for l in path.read_text("utf-8").splitlines() if l.strip()]
            if len(lines) >= n:
                return lines
        time.sleep(0.1)
    raise AssertionError("el modelo no recibió las peticiones esperadas")


def _big_xlsx(path, rows=30):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Enero"
    ws.append(["Nombre", "Importe"])
    for r in range(rows):
        ws.append([f"Trabajador {r}", 1000 + r])
    wb.save(path)


def _starts_with(longer: list, shorter: list) -> bool:
    return longer[:len(shorter)] == shorter


# (i) Dos turnos seguidos con un adjunto -----------------------------------------------------------------------

def test_dos_turnos_con_adjunto_son_append_only(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    log = tmp / "peticiones.jsonl"
    monkeypatch.setenv("FAKE_LLAMA_LOG", str(log))
    load_model(client, h)
    p = home / "nomina.xlsx"
    _big_xlsx(p)
    body = {"provider": "local", "model": "local", "use_tools": True}
    evs = sse(client.post("/api/chat", headers=h, json={**body, "message": "lista lo que hay", "attachments": [str(p)]}))
    cid = next(e["conversation_id"] for e in evs if e["type"] == "start")
    assert any(e["type"] == "tool_call" and e["name"] == "list_dir" for e in evs)
    sse(client.post("/api/chat", headers=h, json={**body, "conversation_id": cid, "message": "gracias, dime algo más"}))
    reqs = _wait_log(log, 3)
    assert len(reqs) == 3                                  # turno 1: herramienta + respuesta; turno 2: respuesta
    last_t1, t2 = reqs[1], reqs[2]
    assert last_t1["messages"][-1]["role"] == "tool"
    # El turno 2 empieza por TODOS los mensajes de la última petición del turno 1 (mismo sistema) + la respuesta del asistente
    assert _starts_with(t2["messages"], last_t1["messages"])
    assert t2["messages"][0]["role"] == "system" and t2["messages"][0] == last_t1["messages"][0]
    assert t2["tools"] == last_t1["tools"] == reqs[0]["tools"] and t2["tools"]
    answer = t2["messages"][len(last_t1["messages"])]
    assert answer["role"] == "assistant" and answer["content"].startswith("Veo:")
    assert t2["messages"][-1] == {"role": "user", "content": "gracias, dime algo más"}
    assert len(t2["messages"]) == len(last_t1["messages"]) + 2
    # Y no se reescribió como registro compacto
    assert not any("<registro_de_herramientas>" in str(m.get("content")) for m in t2["messages"] if m["role"] == "assistant")
    # El wire se guardó con el mensaje pero no llega a la interfaz
    conv = client.get(f"/api/conversations/{cid}", headers=h).json()
    asst = [m for m in conv["messages"] if m["role"] == "assistant"]
    assert asst[0]["meta"].get("has_wire") and "wire" not in asst[0]["meta"]
    full = client.app.state.db.get_conversation(cid, wire=True) if hasattr(client.app.state, "db") else None
    if full:
        w = next(m for m in full["messages"] if m["role"] == "assistant")["meta"]["wire"]
        assert [x["role"] for x in w] == ["assistant", "tool", "assistant"] and w[0]["tool_calls"]


# (ii) Un turno con varios pasos de herramientas ---------------------------------------------------------------

@pytest.mark.xfail(strict=False, reason="Hallazgo real pendiente de decisión: el escaneo de programas del PC (pc_apps) "
                          "termina en segundo plano y entonces run_app y su sección del system prompt entran a mitad "
                          "de la conversación (el turno siguiente ya no empieza por el anterior y se rompe la caché "
                          "de prefijo). Congelar el juego de herramientas por conversación o asumir el coste: lo "
                          "decide el usuario (docs/FASE5_SANDBOX_2026-12-10.md).")
def test_pasos_de_herramientas_son_append_only(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    log = tmp / "peticiones.jsonl"
    monkeypatch.setenv("FAKE_LLAMA_LOG", str(log))
    paths = []
    for n in range(3):
        f = home / f"acta-{n}.txt"
        f.write_text("\n".join(f"linea {i:04d} del acta numero {n} " + "x" * 40 for i in range(1, 400)))
        paths.append(str(f))
    monkeypatch.setenv("FAKE_READ_PATHS", os.pathsep.join(paths))
    _load_ctx(client, h, 32768)
    evs = sse(client.post("/api/chat", headers=h, json={"message": "lecturas_grandes", "use_tools": True}))
    cid = next(e["conversation_id"] for e in evs if e["type"] == "start")
    assert "".join(e["text"] for e in evs if e["type"] == "content").endswith("archivos.")
    reqs = _wait_log(log, 4)
    assert len(reqs) == 4                                  # 3 lecturas + informe
    for a, b in zip(reqs, reqs[1:]):                       # SIN ninguna ruptura (ni recorte de pasos anteriores)
        assert _starts_with(b["messages"], a["messages"]) and b["tools"] == a["tools"]
    # Los resultados de los pasos anteriores llegan enteros hasta el final
    tools_txt = [m["content"] for m in reqs[-1]["messages"] if m["role"] == "tool"]
    assert len(tools_txt) == 3 and all("recortado" not in t[:400] for t in tools_txt)
    # Y el turno siguiente sigue empezando por todo lo anterior
    sse(client.post("/api/chat", headers=h, json={"conversation_id": cid, "message": "gracias", "use_tools": True}))
    nxt = _wait_log(log, 5)[4]
    assert _starts_with(nxt["messages"], reqs[-1]["messages"])


def test_resultado_enorme_se_recorta_una_vez_al_crearlo(env, monkeypatch):
    """El recorte de un resultado enorme ocurre al crearlo (result_limit), no después: el texto que se envía en el paso
    siguiente es idéntico al del paso en que se creó."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    log = tmp / "peticiones.jsonl"
    monkeypatch.setenv("FAKE_LLAMA_LOG", str(log))
    f = home / "enorme.txt"
    f.write_text("\n".join(f"fila {i:06d} " + "y" * 60 for i in range(1, 3000)))
    monkeypatch.setenv("FAKE_READ_PATHS", str(f) + os.pathsep + str(f))
    _load_ctx(client, h, 32768)
    sse(client.post("/api/chat", headers=h, json={"message": "lecturas_grandes", "use_tools": True}))
    reqs = _wait_log(log, 3)
    t = [m["content"] for m in reqs[1]["messages"] if m["role"] == "tool"][0]
    t_later = [m["content"] for m in reqs[2]["messages"] if m["role"] == "tool"][0]
    assert t == t_later and len(t) <= 33000


# (iii) El conjunto de herramientas no depende del texto -------------------------------------------------------

def test_herramientas_fijas_en_local_sea_cual_sea_el_mensaje(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    log = tmp / "peticiones.jsonl"
    monkeypatch.setenv("FAKE_LLAMA_LOG", str(log))
    load_model(client, h)
    sse(client.post("/api/chat", headers=h, json={"message": "resume este excel", "use_tools": True}))
    sse(client.post("/api/chat", headers=h, json={"message": "elimina las conversaciones", "use_tools": True}))
    sse(client.post("/api/chat", headers=h, json={"message": "hola, qué tal", "use_tools": True}))
    reqs = _wait_log(log, 3)
    names = [[t["function"]["name"] for t in r["tools"]] for r in reqs]
    assert names[0] == names[1] == names[2]
    assert {"app_settings", "create_document", "propose_options", "read_file"} <= set(names[0])
    # El sistema (que depende de las herramientas) también es el mismo en conversaciones distintas
    assert reqs[0]["messages"][0] == reqs[1]["messages"][0] == reqs[2]["messages"][0]


def test_contexto_de_usar_la_misma_lista_que_el_chat(env):
    """El medidor de contexto cuenta las mismas herramientas que se envían (conjunto fijo en local)."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    load_model(client, h)
    evs = sse(client.post("/api/chat", headers=h, json={"message": "hola", "use_tools": True}))
    cid = next(e["conversation_id"] for e in evs if e["type"] == "start")
    u = client.get(f"/api/conversations/{cid}/context", headers=h,
                   params={"provider": "local", "agent": "true"}).json()
    assert u["used"] > 0


# Sistema estable por conversación -----------------------------------------------------------------------------

def test_sistema_congelado_por_conversacion(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    log = tmp / "peticiones.jsonl"
    monkeypatch.setenv("FAKE_LLAMA_LOG", str(log))
    load_model(client, h)
    evs = sse(client.post("/api/chat", headers=h, json={"message": "hola"}))
    cid = next(e["conversation_id"] for e in evs if e["type"] == "start")
    # Una memoria guardada a mitad de conversación NO cambia el sistema de ésta…
    evs = sse(client.post("/api/chat", headers=h, json={"conversation_id": cid, "message": "recuerda que le gusta el té verde"}))
    assert any(e["type"] == "tool_call" and e["name"] == "memory_save" for e in evs)
    evs = sse(client.post("/api/chat", headers=h, json={"conversation_id": cid, "message": "qué sabes de mí"}))
    assert "té verde" not in "".join(e["text"] for e in evs if e["type"] == "content")
    reqs = _wait_log(log, 3)
    assert reqs[0]["messages"][0] == reqs[1]["messages"][0] == reqs[-1]["messages"][0]
    # …y se aplica en la siguiente conversación.
    evs = sse(client.post("/api/chat", headers=h, json={"message": "qué sabes de mí"}))
    assert "té verde" in "".join(e["text"] for e in evs if e["type"] == "content")


def test_sistema_se_rehace_si_cambia_el_modo(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    log = tmp / "peticiones.jsonl"
    monkeypatch.setenv("FAKE_LLAMA_LOG", str(log))
    load_model(client, h)
    evs = sse(client.post("/api/chat", headers=h, json={"message": "hola", "use_tools": True}))
    cid = next(e["conversation_id"] for e in evs if e["type"] == "start")
    sse(client.post("/api/chat", headers=h, json={"conversation_id": cid, "message": "otra vez", "use_tools": True,
                                                  "mode": "plan"}))
    reqs = _wait_log(log, 2)
    assert reqs[0]["messages"][0] != reqs[1]["messages"][0]     # un modo distinto sí cambia el sistema (a propósito)
    assert "MODO PLAN" in reqs[1]["messages"][0]["content"]


# (iv) cache_n llega a la meta ---------------------------------------------------------------------------------

def test_cache_n_llega_a_la_meta_y_a_la_interfaz(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    monkeypatch.setenv("FAKE_CACHE_N", "1234")
    load_model(client, h)
    evs = sse(client.post("/api/chat", headers=h, json={"message": "hola"}))
    assert any(e["type"] == "stats" and e.get("cache_n") == 1234 for e in evs)
    cid = next(e["conversation_id"] for e in evs if e["type"] == "start")
    msg = next(m for m in client.get(f"/api/conversations/{cid}", headers=h).json()["messages"] if m["role"] == "assistant")
    assert msg["meta"]["stats"]["cache_n"] == 1234
    js = open(os.path.join(os.path.dirname(__file__), "..", "g3g3ai", "static", "js", "chat.js"), encoding="utf-8").read()
    assert "reaprovechó" in js and "Reaprovechado de la caché" in js and "cache_n" in js


# (v) Con APIs no cambia nada ----------------------------------------------------------------------------------

def test_con_apis_sigue_el_registro_compacto(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    log = tmp / "peticiones.jsonl"
    monkeypatch.setenv("FAKE_LLAMA_LOG", str(log))
    load_model(client, h)
    s = client.get("/api/settings", headers=h).json()
    s["providers"].append({"id": "api", "name": "API", "type": "openai", "enabled": True,
                           "base_url": f"http://127.0.0.1:{cfg['llama_port']}/v1", "api_key": "x"})
    client.put("/api/settings", headers=h, json=s)
    body = {"provider": "api", "model": "m", "use_tools": True}
    evs = sse(client.post("/api/chat", headers=h, json={**body, "message": "lista mis archivos"}))
    cid = next(e["conversation_id"] for e in evs if e["type"] == "start")
    evs = sse(client.post("/api/chat", headers=h, json={**body, "conversation_id": cid, "message": "recuerda qué hiciste"}))
    text = "".join(e["text"] for e in evs if e["type"] == "content")
    assert "REGISTRO:" in text and "list_dir" in text
    last = _wait_log(log, 3)[-1]["messages"]
    assert not any(m["role"] == "tool" or m.get("tool_calls") for m in last)      # nada de wire: sólo el registro compacto
    assert any("<registro_de_herramientas>" in str(m.get("content")) for m in last if m["role"] == "assistant")
    full = client.app.state.db.get_conversation(cid, wire=True) if hasattr(client.app.state, "db") else None
    if full:
        assert not any("wire" in (m["meta"] or {}) for m in full["messages"])


# Reorganización inevitable (el historial no cabe) --------------------------------------------------------------

class _FakeLlama:
    vision = False
    ready = False
    params = {"ctx": 2048}

    def status(self):
        return {"model": "m"}


class _FakeDB:
    def __init__(self):
        self.summary = None

    def set_summary(self, cid, summary, upto):
        self.summary = (summary, upto)

    def update_message_meta(self, mid, meta):
        pass


def _builder(db):
    from g3g3ai.context import HistoryBuilder

    async def complete(p, model, msgs, n):
        return "resumen de lo anterior"
    cfg = {"vision_fallback": "", "llama_ctx": 2048, "context_budget": 60000}
    return HistoryBuilder(db, cfg, _FakeLlama(), lambda pid: {"type": "openai"}, lambda pid: True, complete)


def _conv(n_pairs, wire_chars):
    from g3g3ai.context import wire_hash
    msgs, i = [], 0
    for k in range(n_pairs):
        i += 1
        msgs.append({"id": i, "role": "user", "content": f"pregunta {k}", "meta": None})
        i += 1
        text = f"respuesta {k}"
        wire = [{"role": "assistant", "content": None, "tool_calls": [{"id": f"c{k}", "type": "function",
                                                                     "function": {"name": "read_file", "arguments": "{}"}}]},
                {"role": "tool", "tool_call_id": f"c{k}", "content": "r" * wire_chars},
                {"role": "assistant", "content": text}]
        msgs.append({"id": i, "role": "assistant", "content": text,
                     "meta": {"wire": wire, "wire_hash": wire_hash(text),
                              "tools": [{"type": "tool_call", "name": "read_file", "args": "{}"},
                                        {"type": "tool_result", "name": "read_file", "result": "ok"}]}})
    msgs.append({"id": i + 1, "role": "user", "content": "siguiente", "meta": None})
    return {"id": "c1", "messages": msgs, "summary": None, "summary_upto": 0}


def _run(builder, conv, **kw):
    async def go():
        return [ev async for ev in builder.build(conv, "local", "m", "sistema", 512, **kw)]
    return asyncio.run(go())


def test_historial_local_reenvia_wire_si_cabe():
    evs = _run(_builder(_FakeDB()), _conv(2, 200))
    assert [e["type"] for e in evs] == ["_history"]
    hist = evs[-1]["messages"]
    assert [m["role"] for m in hist] == ["user", "assistant", "tool", "assistant", "user", "assistant", "tool", "assistant", "user"]
    assert hist[1]["tool_calls"][0]["id"] == "c0" and hist[2]["content"] == "r" * 200


def test_historial_local_con_wire_editado_usa_el_registro():
    conv = _conv(1, 200)
    conv["messages"][1]["content"] = "texto editado por el usuario"     # el wire ya no corresponde a lo que se ve
    hist = _run(_builder(_FakeDB()), conv)[-1]["messages"]
    assert [m["role"] for m in hist] == ["user", "assistant", "user"]
    assert "<registro_de_herramientas>" in hist[1]["content"]


def test_historial_local_que_no_cabe_avisa_y_resume():
    db = _FakeDB()
    evs = _run(_builder(db), _conv(8, 3000))
    status = [e["text"] for e in evs if e["type"] == "status"]
    assert any("Reorganizando la conversación" in t and "se relee una vez" in t for t in status)
    assert any(e["type"] == "compacted" for e in evs) and db.summary
    hist = evs[-1]["messages"]
    assert hist[0]["content"].startswith("[Resumen de la conversación anterior]")


def test_historial_con_apis_no_usa_wire():
    from g3g3ai.context import HistoryBuilder  # noqa: F401
    b = _builder(_FakeDB())

    async def go():
        return [ev async for ev in b.build(_conv(2, 200), "api", "m", "sistema", 512)]
    hist = asyncio.run(go())[-1]["messages"]
    assert [m["role"] for m in hist] == ["user", "assistant", "user", "assistant", "user"]
    assert "<registro_de_herramientas>" in hist[1]["content"]


# Búsqueda previa persistida ----------------------------------------------------------------------------------

def test_nota_de_busqueda_previa_se_reenvia_identica():
    conv = _conv(1, 100)
    conv["messages"][0]["meta"] = {"presearch_note": "\n\n[Búsqueda web hecha automáticamente: resultado X]"}
    hist = _run(_builder(_FakeDB()), conv)[-1]["messages"]
    assert hist[0]["content"] == "pregunta 0\n\n[Búsqueda web hecha automáticamente: resultado X]"


# Puntos de control del motor ---------------------------------------------------------------------------------

def test_build_cmd_puntos_de_control_segun_el_help(monkeypatch):
    from g3g3ai import llama as L
    monkeypatch.setattr(L, "llama_help_text", lambda b: "--ctx-checkpoints N  max\n--checkpoint-every-n-tokens N  cada")
    cmd = L.build_cmd("bin", "m.gguf", 1, 4096, 4, 0, "", None)
    assert cmd[cmd.index("--ctx-checkpoints") + 1] == "32"
    assert cmd[cmd.index("--checkpoint-every-n-tokens") + 1] == "2048"
    # Los argumentos extra del usuario mandan
    cmd = L.build_cmd("bin", "m.gguf", 1, 4096, 4, 0, "--ctx-checkpoints 8 --checkpoint-every-n-tokens 512", None)
    assert cmd.count("--ctx-checkpoints") == 1 and cmd.count("--checkpoint-every-n-tokens") == 1
    monkeypatch.setattr(L, "llama_help_text", lambda b: "--checkpoint-every-nb N  cada")
    cmd = L.build_cmd("bin", "m.gguf", 1, 4096, 4, 0, "", None)
    assert "--ctx-checkpoints" not in cmd and "--checkpoint-every-nb" in cmd
    monkeypatch.setattr(L, "llama_help_text", lambda b: "--otra-cosa")
    cmd = L.build_cmd("bin", "m.gguf", 1, 4096, 4, 0, "", None)
    assert not any("checkpoint" in c for c in cmd)                 # motor sin la opción: no se pasa
