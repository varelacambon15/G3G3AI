"""Lote 20c: ajustes por modelo, velocidad medida, borrador especulativo y «solo local» con respaldo sin conexión."""
from __future__ import annotations

import time
from pathlib import Path

from test_app import auth, env, free_port, load_model, sse  # noqa: F401

TINY = "tiny-Q4_K_M.gguf"


def _wait_until(fn, timeout: float = 20.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.05)
    return False


def _add_model(cfg, name: str, size: int = 100) -> Path:
    folder = Path(cfg["models_dir"]) / "org__repo"
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / name
    p.write_bytes(b"GGUF" + b"\0" * size)
    return p


def _put(client, h, name, body):
    return client.put(f"/api/models/local/settings?name={name}", headers=h, json=body)


def _ready(client, h, timeout: float = 20.0) -> bool:
    return _wait_until(lambda: client.get("/api/llama/status", headers=h).json()["state"] == "ready", timeout)


# --- 1. Ajustes por modelo ------------------------------------------------------------------------
def test_model_settings_validated_and_saved(env):
    client, cfg, home, tmp = env
    h = auth(cfg)
    assert client.get("/api/models/local/settings?name=no-existe.gguf", headers=h).status_code == 404
    assert _put(client, h, "no-existe.gguf", {"temperature": 0.5}).status_code == 404
    assert _put(client, h, TINY, {"temperature": 5}).status_code == 400
    assert _put(client, h, TINY, {"temperature": "caliente"}).status_code == 400
    assert _put(client, h, TINY, {"ctx": 10}).status_code == 400
    assert _put(client, h, TINY, {"ctx": "muchos"}).status_code == 400
    assert _put(client, h, TINY, {"gpu_layers": -1}).status_code == 400
    r = _put(client, h, TINY, {"temperature": "0.55", "ctx": "4096", "gpu_layers": "0", "system_prompt": "  Responde corto.  "})
    assert r.status_code == 200, r.text
    assert r.json()["settings"] == {"temperature": 0.55, "ctx": 4096, "gpu_layers": 0, "system_prompt": "Responde corto."}
    assert client.get(f"/api/models/local/settings?name={TINY}", headers=h).json()["settings"]["ctx"] == 4096
    # «auto» o vacío quita la clave
    r = _put(client, h, TINY, {"ctx": "auto", "temperature": ""})
    assert "ctx" not in r.json()["settings"] and "temperature" not in r.json()["settings"]
    # el listado trae los ajustes de cada modelo
    item = next(m for m in client.get("/api/models/local", headers=h).json() if m["name"] == TINY)
    assert item["settings"]["system_prompt"] == "Responde corto."
    _put(client, h, TINY, {"gpu_layers": "", "system_prompt": ""})
    assert (cfg["local_model_settings"] or {}).get(TINY) is None   # sin ajustes no queda ni la clave


def test_model_settings_applied_on_load(env):
    client, cfg, home, tmp = env
    h = auth(cfg)
    _put(client, h, TINY, {"ctx": 3072, "gpu_layers": 0})
    load_model(client, h)
    slot = client.app.state.llama.slots[0]
    assert slot.params["ctx"] == 3072
    cmd = slot.logs[0]
    assert " -c 3072 " in cmd and " -ngl 0 " in cmd
    # el llamador manda sobre el ajuste del modelo
    r = client.post("/api/llama/load", headers=h, json={"path": slot.model_path, "ctx": 2048})
    assert r.status_code == 200
    assert _wait_until(lambda: client.app.state.llama.slots[0].params.get("ctx") == 2048 and client.app.state.llama.ready)


def test_model_temperature_and_system_prompt_in_chat(env):
    client, cfg, home, tmp = env
    h = auth(cfg)
    _put(client, h, TINY, {"temperature": 0.55, "system_prompt": "INSTRUCCION-DEL-MODELO"})
    load_model(client, h)
    def temp_of(**extra):
        evs = sse(client.post("/api/chat", headers=h, json={"message": "ver ajustes locales", **extra}))
        return "".join(e.get("text", "") for e in evs if e["type"] == "content")

    # Sin perfil de uso, el chat limita la temperatura a la del agente (0.3): manda el mínimo de ambas.
    assert "temp=0.3" in temp_of()                        # la del modelo (0.55) es más alta: se queda en 0.3
    _put(client, h, TINY, {"temperature": 0.2})
    assert "temp=0.2" in temp_of()                        # la del modelo es más baja: manda esa
    _put(client, h, TINY, {"temperature": ""})
    assert "temp=0.3" in temp_of()                        # sin ajuste del modelo, como siempre
    # una temperatura explícita en la petición manda sobre la del modelo
    assert "temp=0.9" in temp_of(temperature=0.9)
    # el prompt de sistema del modelo se AÑADE al de la conversación
    evs = sse(client.post("/api/chat", headers=h, json={"message": "ver sistema local", "system": "BASE-CONV"}))
    txt = "".join(e.get("text", "") for e in evs if e["type"] == "content")
    assert "BASE-CONV" in txt and "INSTRUCCION-DEL-MODELO" in txt


# --- 2. Velocidad medida --------------------------------------------------------------------------
def test_speed_measured_and_saved(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    llama = client.app.state.llama
    calls = []

    async def fake_bench(n=32, prefill_tokens=0):
        calls.append(n)
        return {"tokens_per_second": 21.5, "prompt_per_second": 80.0, "engine": "cpu", "tokens": n}

    monkeypatch.setattr(llama, "quick_bench", fake_bench)
    assert client.post("/api/models/local/speed", headers=h, json={"name": "no.gguf"}).status_code == 404
    r = client.post("/api/models/local/speed", headers=h, json={"name": TINY})   # no está cargado: lo carga
    assert r.status_code == 200, r.text
    assert r.json()["tps"] == 21.5 and calls == [64]
    rec = cfg["local_speed_tests"][TINY]
    assert rec["tps"] == 21.5 and rec["prompt_tps"] == 80.0 and rec["date"] and rec["engine"] == "cpu"
    item = next(m for m in client.get("/api/models/local", headers=h).json() if m["name"] == TINY)
    assert item["tps"] == 21.5 and item["speed"]["date"] == rec["date"]


# --- 3. Borrador especulativo ---------------------------------------------------------------------
HELP_OK = "-md,    --model-draft FNAME   draft model\n--draft-max N   max draft\n-ngld, --gpu-layers-draft N   layers"


def _drafts(cfg):
    big = _add_model(cfg, "gemma-4-E4B-it-Q4_K_M.gguf", 5000)
    small = _add_model(cfg, "gemma-4-E2B-it-Q4_K_M.gguf", 500)
    other = _add_model(cfg, "qwen3.5-0.8b-Q4_K_M.gguf", 300)
    return big, small, other


def test_draft_flags_only_when_present_in_help(monkeypatch):
    from g3g3ai import llama as L
    monkeypatch.setattr(L, "llama_help_text", lambda b: HELP_OK)
    assert L.draft_flags("x") == {"model": "--model-draft", "max": "--draft-max", "ngl": "--gpu-layers-draft"}
    monkeypatch.setattr(L, "llama_help_text", lambda b: "-md, --other\n--draft N\n")
    assert L.draft_flags("x") == {"model": "-md", "max": "--draft", "ngl": ""}
    monkeypatch.setattr(L, "llama_help_text", lambda b: "--model FNAME\n--threads N\n")
    assert L.draft_flags("x") == {}
    cmd = L.build_cmd("bin", "m.gguf", 1, 2048, 4, 0, "", None, draft_path="d.gguf", draft_opts={"model": "-md"})
    assert cmd[-2:] == ["-md", "d.gguf"] and "--draft-max" not in cmd
    assert "-md" not in L.build_cmd("bin", "m.gguf", 1, 2048, 4, 0, "", None, draft_path="d.gguf", draft_opts={})


def test_draft_flags_ignores_removed_args(monkeypatch):
    """llama.cpp nuevo: --draft-max solo aparece en la línea «has been removed»; manda --spec-draft-n-max."""
    from g3g3ai import llama as L
    help_new = ("--model-draft FNAME\n"
                "--spec-draft-n-max N  tokens to draft\n"
                "--draft, --draft-n, --draft-max N  the argument has been removed. use --spec-draft-n-max or\n"
                "--spec-draft-ngl, -ngld, --gpu-layers-draft, --n-gpu-layers-draft N\n"
                "--spec-type TYPE\n")
    monkeypatch.setattr(L, "llama_help_text", lambda b: help_new)
    out = L.draft_flags("x")
    assert out["max"] == "--spec-draft-n-max" and out["ngl"] == "--gpu-layers-draft", out
    cmd = L.build_cmd("bin", "m.gguf", 1, 2048, 4, 0, "", None, draft_path="d.gguf", draft_opts=out)
    assert "--draft-max" not in cmd and "--spec-draft-n-max" in cmd
    monkeypatch.setattr(L, "llama_help_text", lambda b: help_new + "\ndraft-mtp stuff\n")
    assert L.mtp_flags("x")["max"] == "--spec-draft-n-max"


def test_draft_not_enabled_without_improvement(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    big, small, other = _drafts(cfg)
    from g3g3ai import llama as L
    monkeypatch.setattr(L, "llama_help_text", lambda b: HELP_OK)
    llama = client.app.state.llama
    state = {}

    async def bench(n=32):
        d = llama.active.params.get("draft")
        state.setdefault("seen", []).append(d)
        return {"tokens_per_second": 10.5 if d else 10.0, "engine": "cpu"}   # +5 %: no llega al 10 %

    monkeypatch.setattr(llama, "quick_bench", bench)
    opts = client.get(f"/api/models/local/draft?name={big.name}", headers=h).json()
    assert opts["candidates"] == [small.name] and opts["supported"] is True   # misma familia y más pequeño
    assert client.post("/api/models/local/draft", headers=h, json={"name": big.name, "draft": other.name}).status_code == 400
    r = client.post("/api/models/local/draft", headers=h, json={"name": big.name, "draft": small.name})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["enabled"] is False and "no mejora" in j["message"].lower() and "no se activa" in j["message"]
    assert state["seen"] == [None, small.name]                      # midió sin y con borrador
    assert "draft" not in ((cfg["local_model_settings"] or {}).get(big.name) or {})
    # y tras la prueba el modelo queda cargado sin borrador
    assert _ready(client, h) and llama.active.params.get("draft") is None


def test_draft_enabled_when_faster_and_used_on_load(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    big, small, other = _drafts(cfg)
    from g3g3ai import llama as L
    monkeypatch.setattr(L, "llama_help_text", lambda b: HELP_OK)
    llama = client.app.state.llama

    async def bench(n=32):
        return {"tokens_per_second": 16.0 if llama.active.params.get("draft") else 10.0, "engine": "cpu"}

    monkeypatch.setattr(llama, "quick_bench", bench)
    r = client.post("/api/models/local/draft", headers=h, json={"name": big.name, "draft": small.name})
    j = r.json()
    assert r.status_code == 200 and j["enabled"] is True, j
    assert cfg["local_model_settings"][big.name]["draft"] == small.name
    cmd = llama.active.logs[0]
    assert "--model-draft" in cmd and str(small) in cmd and "--draft-max 16" in cmd and "--gpu-layers-draft" in cmd
    # una recarga posterior vuelve a usar el borrador guardado
    client.post("/api/llama/unload", headers=h)
    client.post("/api/llama/load", headers=h, json={"path": str(big)})
    assert _ready(client, h) and llama.active.params["draft"] == small.name
    # quitarlo
    assert client.delete(f"/api/models/local/draft?name={big.name}", headers=h).status_code == 200
    assert "draft" not in (cfg["local_model_settings"].get(big.name) or {})


def test_draft_refused_if_engine_lacks_it(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    big, small, other = _drafts(cfg)
    from g3g3ai import llama as L
    monkeypatch.setattr(L, "llama_help_text", lambda b: "--model FNAME\n")
    assert client.get(f"/api/models/local/draft?name={big.name}", headers=h).json()["supported"] is False
    r = client.post("/api/models/local/draft", headers=h, json={"name": big.name, "draft": small.name})
    assert r.status_code == 409
    # aunque hubiera un borrador guardado, sin opción en el motor no se añade al comando
    cfg.data["local_model_settings"] = {big.name: {"draft": small.name}}
    client.post("/api/llama/load", headers=h, json={"path": str(big)})
    assert _ready(client, h)
    assert "-md" not in client.app.state.llama.active.logs[0].split() and "--model-draft" not in client.app.state.llama.active.logs[0]


# --- 4. Solo local y respaldo sin conexión ---------------------------------------------------------
def _dead_provider(cfg):
    port = free_port()   # nada escucha ahí: ConnectError
    cfg.data["providers"] = list(cfg.data.get("providers") or []) + [
        {"id": "muerto", "name": "Muerto", "type": "openai", "base_url": f"http://127.0.0.1:{port}/v1",
         "api_key": "k", "enabled": True}]
    cfg.save()


def test_local_only_blocks_cloud(env):
    client, cfg, home, tmp = env
    h = auth(cfg)
    _dead_provider(cfg)
    s = client.get("/api/settings", headers=h).json()
    assert s["local_only"] is False
    assert client.put("/api/settings", headers=h, json={"local_only": True}).status_code == 200
    assert cfg["local_only"] is True
    r = client.post("/api/chat", headers=h, json={"message": "hola", "provider": "muerto", "model": "m"})
    assert r.status_code == 409 and "Modo solo local activo" in r.json()["detail"]
    # comparar también
    load_model(client, h)
    cid = sse(client.post("/api/chat", headers=h, json={"message": "hola"}))[0]["conversation_id"]
    r = client.post("/api/chat/compare", headers=h, json={"conversation_id": cid, "models": ["muerto::m", "local::local"]})
    assert r.status_code == 409 and "solo local" in r.json()["detail"].lower()
    # una tarea programada con la nube no se ejecuta
    t = client.post("/api/tasks", headers=h, json={
        "name": "Nube", "prompt": "hola", "schedule": {"kind": "daily", "time": "03:00"},
        "provider": "muerto", "model": "m", "mode": "edits", "level": "manual"}).json()
    assert client.post(f"/api/tasks/{t['id']}/run", headers=h).status_code == 200
    got = None
    for _ in range(100):
        got = next(x for x in client.get("/api/tasks", headers=h).json()["tasks"] if x["id"] == t["id"])
        if got["last_run"] and not got["running"]:
            break
        time.sleep(0.2)
    assert "solo local" in (got["last_status"] or "").lower(), got
    # el chat local sigue funcionando
    evs = sse(client.post("/api/chat", headers=h, json={"message": "hola"}))
    assert evs[-1]["type"] == "done"
    # y con el ajuste apagado la nube se vuelve a permitir (falla por conexión, no por el modo)
    client.put("/api/settings", headers=h, json={"local_only": False})
    evs = sse(client.post("/api/chat", headers=h, json={"message": "hola", "provider": "muerto", "model": "m"}))
    assert any(e["type"] == "error" for e in evs)


def test_connection_error_offers_offline_fallback(env):
    client, cfg, home, tmp = env
    h = auth(cfg)
    _dead_provider(cfg)
    evs = sse(client.post("/api/chat", headers=h, json={"message": "hola", "provider": "muerto", "model": "m"}))
    err = next(e for e in evs if e["type"] == "error")
    assert err["offline_fallback"]["model"] == TINY            # hay un modelo local descargado
    assert "conexión" in err["message"].lower()
    # con el modelo ya cargado se ofrece ese
    load_model(client, h)
    evs = sse(client.post("/api/chat", headers=h, json={"message": "hola", "provider": "muerto", "model": "m"}))
    assert next(e for e in evs if e["type"] == "error")["offline_fallback"]["model"] == TINY


def test_dspark_draft_counts_as_same_family(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    big = _add_model(cfg, "Inkling-2-Mini-GSQ-RCO-IQ3_S.gguf", 5000)
    dsp = _add_model(cfg, "dspark-Inkling-2-Mini-Q8_0.gguf", 400)
    _add_model(cfg, "dspark-Otro-Modelo-Q8_0.gguf", 300)
    from g3g3ai import llama as L
    monkeypatch.setattr(L, "llama_help_text", lambda b: HELP_OK)
    opts = client.get(f"/api/models/local/draft?name={big.name}", headers=h).json()
    assert opts["candidates"] == [dsp.name]
