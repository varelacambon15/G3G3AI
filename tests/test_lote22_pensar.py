"""Lote 22 G3: «Pensar» por mensaje.

El botón del compositor manda `think: true|false` en el cuerpo de /api/chat (sólo si difiere del ajuste
general) y el texto también puede activarlo («piénsalo bien», «razona paso a paso»…). El override dura
UN turno: no cambia el ajuste `local_thinking`, no toca el sistema ni las herramientas, y sólo cambia
`chat_template_kwargs` en la petición al modelo local (la pre-lectura incluida).
"""
from __future__ import annotations

import json
import time

from test_app import auth, env, load_model, sse  # noqa: F401  (env es un fixture)

from g3g3ai.thinking import wants


# --- Detección en el texto (función pura) ------------------------------------------------------

def test_deteccion_activa_con_frases_expresas():
    for t in ["piénsalo bien", "PIENSA BIEN", "Razónalo", "razona paso a paso", "tómate tu tiempo",
              "Think step by step", "THINK CAREFULLY", "piensalo bien, ¿cuánto es 2+2?",
              "@experto piénsalo bien y dime la causa"]:
        assert wants(t), t


def test_deteccion_no_se_activa_con_frases_normales():
    for t in ["no lo pienses mucho, responde rápido", "piensa en un nombre para el proyecto",
              "dame un número sin pensar", "hola, ¿qué tal?", "piensa en un color", "resume el archivo", ""]:
        assert not wants(t), t


# --- El flag llega al modelo local -------------------------------------------------------------

def _wait_log(path, n, secs=20):
    t0 = time.time()
    while time.time() - t0 < secs:
        if path.exists():
            lines = [json.loads(l) for l in path.read_text("utf-8").splitlines() if l.strip()]
            if len(lines) >= n:
                return lines
        time.sleep(0.1)
    raise AssertionError("el modelo no recibió las peticiones esperadas")


def _pensando(req) -> bool:
    """En la petición al modelo local, «pensar» activo = SIN chat_template_kwargs (o sin enable_thinking=False)."""
    kw = req.get("chat_template_kwargs") or {}
    return kw.get("enable_thinking") is not False


def test_think_true_llega_al_modelo_y_queda_en_la_meta(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    log = tmp / "peticiones.jsonl"
    monkeypatch.setenv("FAKE_LLAMA_LOG", str(log))
    load_model(client, h)
    evs = sse(client.post("/api/chat", headers=h, json={"provider": "local", "model": "local",
                                                        "message": "piénsalo bien: ¿cuánto es 2+2?"}))
    cid = next(e["conversation_id"] for e in evs if e["type"] == "start")
    req = _wait_log(log, 1)[0]
    assert _pensando(req)                                   # enable_thinking true (no se manda el apagado)
    msg = next(m for m in client.get(f"/api/conversations/{cid}", headers=h).json()["messages"]
               if m["role"] == "assistant")
    assert msg["meta"]["thinking"] is True                  # la meta recuerda que este mensaje pensó
    assert cfg["local_thinking"] is False                   # el ajuste general no se toca


def test_think_false_apaga_con_el_ajuste_general_activo(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    log = tmp / "peticiones.jsonl"
    monkeypatch.setenv("FAKE_LLAMA_LOG", str(log))
    cfg.data["local_thinking"] = True
    load_model(client, h)
    evs = sse(client.post("/api/chat", headers=h, json={"provider": "local", "model": "local",
                                                        "message": "hola", "think": False}))
    cid = next(e["conversation_id"] for e in evs if e["type"] == "start")
    req = _wait_log(log, 1)[0]
    assert req["chat_template_kwargs"] == {"enable_thinking": False}   # apagado sólo para este turno
    msg = next(m for m in client.get(f"/api/conversations/{cid}", headers=h).json()["messages"]
               if m["role"] == "assistant")
    assert not msg["meta"].get("thinking")
    assert cfg["local_thinking"] is True


def test_con_y_sin_pensar_el_prompt_es_identico(env, monkeypatch):
    """Sólo cambia chat_template_kwargs: sistema, herramientas e historial son EXACTAMENTE los mismos."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    log = tmp / "peticiones.jsonl"
    monkeypatch.setenv("FAKE_LLAMA_LOG", str(log))
    load_model(client, h)
    base = {"provider": "local", "model": "local", "use_tools": True, "message": "resume el archivo"}
    sse(client.post("/api/chat", headers=h, json={**base, "think": True}))
    sse(client.post("/api/chat", headers=h, json={**base, "think": False}))
    con, sin = _wait_log(log, 2)
    assert con["messages"] == sin["messages"]
    assert con["tools"] == sin["tools"] and con["tools"]
    assert _pensando(con) and not _pensando(sin)


def test_deteccion_por_texto_en_el_chat(env, monkeypatch):
    """«tómate tu tiempo» activa sin `think` en el cuerpo; «no lo pienses mucho» no la activa."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    log = tmp / "peticiones.jsonl"
    monkeypatch.setenv("FAKE_LLAMA_LOG", str(log))
    load_model(client, h)
    sse(client.post("/api/chat", headers=h, json={"provider": "local", "model": "local",
                                                  "message": "tómate tu tiempo con esto"}))
    sse(client.post("/api/chat", headers=h, json={"provider": "local", "model": "local",
                                                  "message": "no lo pienses mucho: di hola"}))
    activa, normal = _wait_log(log, 2)
    assert _pensando(activa) and not _pensando(normal)


def test_prewarm_respecta_think(env, monkeypatch):
    """La pre-lectura del adjunto usa el mismo «Pensar» que el turno real: el prefijo en caché sigue valiendo."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    log = tmp / "peticiones.jsonl"
    monkeypatch.setenv("FAKE_LLAMA_LOG", str(log))
    load_model(client, h)
    body = {"provider": "local", "model": "local", "attachments": [str(home / "hola.txt")], "use_tools": True}
    assert client.post("/api/chat/prewarm", headers=h, json={**body, "think": True, "prewarm_key": "k1"}).json()["started"]
    pre = _wait_log(log, 1)[0]
    sse(client.post("/api/chat", headers=h, json={**body, "message": "resume", "think": True, "prewarm_key": "k1"}))
    real = _wait_log(log, 2)[1]
    assert pre["messages"][:-1] == real["messages"][:-1]    # mismo sistema e historial
    assert pre["tools"] == real["tools"]
    assert _pensando(pre) and _pensando(real)


# --- La interfaz pinta el pie y el botón -------------------------------------------------------

def test_la_interfaz_tiene_boton_y_pie_de_pensar():
    base = (open("g3g3ai/static/js/chat.js", encoding="utf-8").read()
            + open("g3g3ai/static/index.html", encoding="utf-8").read())
    assert "think-btn" in base and "Pensar antes de responder (más lento, mejor en problemas difíciles)" in base
    assert '"pensó"' in open("g3g3ai/static/js/chat.js", encoding="utf-8").read()
    assert "thinkBody" in open("g3g3ai/static/js/chat.js", encoding="utf-8").read()
