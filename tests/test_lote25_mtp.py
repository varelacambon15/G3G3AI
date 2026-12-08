"""Lote 25: MTP para Qwen4 en llama.cpp — detección en los metadatos, comando, medición y exclusión con el borrador."""
from __future__ import annotations

import struct
import time
from pathlib import Path

from test_app import auth, env, load_model, sse  # noqa: F401

TINY = "tiny-Q4_K_M.gguf"
MTP = "mtp-Q4_K_M.gguf"   # GGUF con capa MTP dentro (nextn_predict_layers > 0)

# Ayuda del motor con --spec-type y el valor draft-mtp (build 13046), al estilo de HELP_OK de test_lote20c.
HELP_MTP = "--spec-type TYPE   type of speculative decoding (draft, draft-mtp, ...)\n--draft-max N   max draft tokens"


def _wait_until(fn, timeout: float = 20.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.05)
    return False


def _ready(client, h, timeout: float = 20.0) -> bool:
    return _wait_until(lambda: client.get("/api/llama/status", headers=h).json()["state"] == "ready", timeout)


def _write_gguf(path, kv: dict, version: int = 3):
    """GGUF mínimo con los metadatos indicados (mismo formato que el helper de test_app)."""
    def s(x):
        b = str(x).encode()
        return struct.pack("<Q", len(b)) + b

    body = b""
    for key, val in kv.items():
        body += s(key)
        if isinstance(val, str):
            body += struct.pack("<I", 8) + s(val)
        else:
            body += struct.pack("<I", 4) + struct.pack("<I", int(val))
    Path(path).write_bytes(b"GGUF" + struct.pack("<I", version) + struct.pack("<Q", 0)
                           + struct.pack("<Q", len(kv)) + body)


def _add_model(cfg, name: str, kv: dict | None = None) -> Path:
    folder = Path(cfg["models_dir"]) / "org__repo"
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / name
    _write_gguf(p, kv or {"general.architecture": "qwen4"})
    return p


def _add_mtp_model(cfg) -> Path:
    return _add_model(cfg, MTP, {"general.architecture": "qwen4", "qwen4.nextn_predict_layers": 1})


# --- 1. Detección y comando ------------------------------------------------------------------------
def test_mtp_flags_and_gguf_detection(tmp_path, monkeypatch):
    from g3g3ai import llama as L
    monkeypatch.setattr(L, "llama_help_text", lambda b: HELP_MTP)
    assert L.mtp_flags("x") == {"spec_type": "--spec-type", "max": "--draft-max"}
    # motor sin el valor draft-mtp, o sin --spec-type: sin MTP
    monkeypatch.setattr(L, "llama_help_text", lambda b: "--spec-type TYPE (draft)\n--draft-max N\n")
    assert L.mtp_flags("x") == {}
    monkeypatch.setattr(L, "llama_help_text", lambda b: "--model FNAME\n--draft-max N\n")
    assert L.mtp_flags("x") == {}
    # detección en los metadatos del GGUF (nextn_predict_layers > 0)
    si = tmp_path / "si.gguf"
    _write_gguf(si, {"general.architecture": "qwen4", "qwen4.nextn_predict_layers": 1})
    no = tmp_path / "no.gguf"
    _write_gguf(no, {"general.architecture": "qwen4", "qwen4.nextn_predict_layers": 0})
    sin = tmp_path / "sin.gguf"
    _write_gguf(sin, {"general.architecture": "llama", "llama.block_count": 8})
    roto = tmp_path / "roto.gguf"
    roto.write_bytes(b"GGUF" + b"\0" * 40)
    assert L.gguf_has_mtp(str(si)) is True
    assert L.gguf_has_mtp(str(no)) is False
    assert L.gguf_has_mtp(str(sin)) is False
    assert L.gguf_has_mtp(str(roto)) is False


def test_build_cmd_mtp_flags_and_exclusion():
    from g3g3ai import llama as L
    opts = {"spec_type": "--spec-type", "max": "--draft-max"}
    cmd = L.build_cmd("bin", "Qwen4-35B-A3B.gguf", 1, 2048, 4, 0, "", None, mtp_opts=opts)
    assert cmd[cmd.index("--spec-type") + 1] == "draft-mtp" and cmd[cmd.index("--draft-max") + 1] == "3"
    # con un modelo borrador no hay MTP (son excluyentes)
    cmd = L.build_cmd("bin", "m.gguf", 1, 2048, 4, 0, "", None, draft_path="d.gguf",
                      draft_opts={"model": "-md"}, mtp_opts=opts)
    assert "--spec-type" not in cmd and "--draft-max" not in cmd
    # el usuario ya fija --spec-type o un borrador en sus argumentos extra: no se toca
    cmd = L.build_cmd("bin", "m.gguf", 1, 2048, 4, 0, "--spec-type draft", None, mtp_opts=opts)
    assert "draft-mtp" not in cmd and cmd.count("--spec-type") == 1
    cmd = L.build_cmd("bin", "m.gguf", 1, 2048, 4, 0, "-md d.gguf", None, mtp_opts=opts)
    assert "draft-mtp" not in cmd and "--spec-type" not in cmd
    # sin --spec-type en el motor no se añade nada
    cmd = L.build_cmd("bin", "m.gguf", 1, 2048, 4, 0, "", None, mtp_opts={"max": "--draft-max"})
    assert "draft-mtp" not in cmd


def test_mtp_setting_and_listing(env):
    client, cfg, home, tmp = env
    h = auth(cfg)
    mtp = _add_mtp_model(cfg)
    r = client.put(f"/api/models/local/settings?name={mtp.name}", headers=h, json={"mtp": "on"})
    assert r.status_code == 200, r.text
    assert r.json()["settings"]["mtp"] is True
    r = client.put(f"/api/models/local/settings?name={mtp.name}", headers=h, json={"mtp": "off"})
    assert r.json()["settings"]["mtp"] is False
    r = client.put(f"/api/models/local/settings?name={mtp.name}", headers=h, json={"mtp": "auto"})
    assert "mtp" not in r.json()["settings"]   # «automático»: sin clave
    # el listado marca qué modelos traen capa MTP
    items = {m["name"]: m for m in client.get("/api/models/local", headers=h).json()}
    assert items[mtp.name]["mtp"] is True and items[TINY]["mtp"] is False


def test_mtp_used_on_load_when_saved(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    mtp = _add_mtp_model(cfg)
    from g3g3ai import llama as L
    monkeypatch.setattr(L, "llama_help_text", lambda b: HELP_MTP)
    cfg.data["local_model_settings"] = {mtp.name: {"mtp": True}}
    cfg.save()
    load_model(client, h)
    slot = client.app.state.llama.slots[0]
    assert slot.params["mtp"] is True
    cmd = slot.logs[0]
    assert "--spec-type draft-mtp" in cmd and "--draft-max 3" in cmd
    # ajuste desactivado: se carga sin MTP
    cfg.data["local_model_settings"] = {mtp.name: {"mtp": False}}
    cfg.save()
    client.post("/api/llama/unload", headers=h)
    client.post("/api/llama/load", headers=h, json={"path": str(mtp)})
    assert _ready(client, h)
    slot = client.app.state.llama.slots[0]
    assert slot.params["mtp"] is False and "--spec-type" not in slot.logs[0]
    # ajuste en automático (sin decidir): también sin MTP hasta que se mida
    cfg.data["local_model_settings"] = {}
    cfg.save()
    client.post("/api/llama/unload", headers=h)
    client.post("/api/llama/load", headers=h, json={"path": str(mtp)})
    assert _ready(client, h)
    assert client.app.state.llama.slots[0].params["mtp"] is False
    # motor sin draft-mtp: aunque el ajuste diga activado, se carga normal
    cfg.data["local_model_settings"] = {mtp.name: {"mtp": True}}
    cfg.save()
    monkeypatch.setattr(L, "llama_help_text", lambda b: "--model FNAME\n--threads N\n")
    client.post("/api/llama/unload", headers=h)
    client.post("/api/llama/load", headers=h, json={"path": str(mtp)})
    assert _ready(client, h)
    assert "--spec-type" not in client.app.state.llama.slots[0].logs[0]


# --- 2. Medición -----------------------------------------------------------------------------------
def test_mtp_measured_and_enabled(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    mtp = _add_mtp_model(cfg)
    from g3g3ai import llama as L
    monkeypatch.setattr(L, "llama_help_text", lambda b: HELP_MTP)
    llama = client.app.state.llama

    async def bench(n=32, prefill_tokens=0):
        return {"tokens_per_second": 12.0 if llama.active.params.get("mtp") else 10.0, "engine": "cpu"}

    monkeypatch.setattr(llama, "quick_bench", bench)
    r = client.post("/api/models/local/mtp", headers=h, json={"name": mtp.name})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["enabled"] is True and j["base_tps"] == 10.0 and j["mtp_tps"] == 12.0
    assert "Activado: 12.0 tok/s con MTP frente a 10.0 sin él" in j["message"]
    assert cfg["local_model_settings"][mtp.name]["mtp"] is True
    # queda cargado con MTP y una recarga posterior lo vuelve a usar
    assert _ready(client, h) and llama.active.params["mtp"] is True
    assert "--spec-type draft-mtp" in llama.active.logs[0] and "--draft-max 3" in llama.active.logs[0]
    client.post("/api/llama/unload", headers=h)
    client.post("/api/llama/load", headers=h, json={"path": str(mtp)})
    assert _ready(client, h) and llama.active.params["mtp"] is True


def test_mtp_measured_not_enabled_is_saved_off(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    mtp = _add_mtp_model(cfg)
    from g3g3ai import llama as L
    monkeypatch.setattr(L, "llama_help_text", lambda b: HELP_MTP)
    llama = client.app.state.llama

    async def bench(n=32, prefill_tokens=0):
        return {"tokens_per_second": 10.5 if llama.active.params.get("mtp") else 10.0, "engine": "cpu"}  # +5 %: no llega

    monkeypatch.setattr(llama, "quick_bench", bench)
    r = client.post("/api/models/local/mtp", headers=h, json={"name": mtp.name})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["enabled"] is False and "no mejora" in j["message"].lower() and "no se activa" in j["message"]
    assert cfg["local_model_settings"][mtp.name]["mtp"] is False   # se guarda desactivado
    # tras la prueba el modelo queda cargado sin MTP
    assert _ready(client, h) and llama.active.params["mtp"] is False
    assert "--spec-type" not in llama.active.logs[0]


def test_mtp_refused_without_layer_or_engine(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    mtp = _add_mtp_model(cfg)
    from g3g3ai import llama as L
    # motor sin draft-mtp
    monkeypatch.setattr(L, "llama_help_text", lambda b: "--model-draft FNAME\n--draft-max N\n")
    assert client.post("/api/models/local/mtp", headers=h, json={"name": mtp.name}).status_code == 409
    # GGUF sin capa MTP y modelo inexistente
    monkeypatch.setattr(L, "llama_help_text", lambda b: HELP_MTP)
    assert client.post("/api/models/local/mtp", headers=h, json={"name": TINY}).status_code == 409
    assert client.post("/api/models/local/mtp", headers=h, json={"name": "no.gguf"}).status_code == 404


def test_speed_auto_measures_mtp_and_saves(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    mtp = _add_mtp_model(cfg)
    from g3g3ai import llama as L
    monkeypatch.setattr(L, "llama_help_text", lambda b: HELP_MTP)
    llama = client.app.state.llama

    async def bench(n=32, prefill_tokens=0):
        return {"tokens_per_second": 12.0 if llama.active.params.get("mtp") else 10.0,
                "prompt_per_second": 90.0, "engine": "cpu"}

    monkeypatch.setattr(llama, "quick_bench", bench)
    r = client.post("/api/models/local/speed", headers=h, json={"name": mtp.name})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["tps"] == 10.0 and j["mtp"]["enabled"] is True and "con MTP" in j["mtp"]["message"]
    assert cfg["local_model_settings"][mtp.name]["mtp"] is True
    assert cfg["local_speed_tests"][mtp.name]["tps"] == 10.0   # la medida guardada es la de referencia
    # ya está decidido: otra medida no repite la prueba de MTP
    r = client.post("/api/models/local/speed", headers=h, json={"name": mtp.name})
    assert "mtp" not in r.json()
    # sin mejora: se guarda desactivado
    cfg.data["local_model_settings"] = {}
    cfg.save()

    async def bench_casi(n=32, prefill_tokens=0):
        return {"tokens_per_second": 10.5 if llama.active.params.get("mtp") else 10.0, "engine": "cpu"}

    monkeypatch.setattr(llama, "quick_bench", bench_casi)
    r = client.post("/api/models/local/speed", headers=h, json={"name": mtp.name})
    j = r.json()
    assert j["mtp"]["enabled"] is False
    assert cfg["local_model_settings"][mtp.name]["mtp"] is False


def test_speed_auto_skips_mtp_without_layer_or_engine(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    from g3g3ai import llama as L
    llama = client.app.state.llama

    async def bench(n=32, prefill_tokens=0):
        return {"tokens_per_second": 10.0, "engine": "cpu"}

    monkeypatch.setattr(llama, "quick_bench", bench)
    # el motor no trae draft-mtp
    monkeypatch.setattr(L, "llama_help_text", lambda b: "--model-draft FNAME\n--draft-max N\n")
    r = client.post("/api/models/local/speed", headers=h, json={"name": TINY})
    assert r.status_code == 200 and "mtp" not in r.json()
    # el GGUF no trae capa MTP
    monkeypatch.setattr(L, "llama_help_text", lambda b: HELP_MTP)
    r = client.post("/api/models/local/speed", headers=h, json={"name": TINY})
    assert r.status_code == 200 and "mtp" not in r.json()


# --- 3. Exclusión con el borrador ------------------------------------------------------------------
def test_mtp_and_draft_are_exclusive(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    big = _add_mtp_model(cfg)
    small = _add_model(cfg, "mtp-0.6b-Q4_K_M.gguf")
    from g3g3ai import llama as L
    monkeypatch.setattr(L, "llama_help_text",
                        lambda b: HELP_MTP + "\n-md, --model-draft FNAME   draft model\n")
    llama = client.app.state.llama

    async def bench(n=32, prefill_tokens=0):
        return {"tokens_per_second": 14.0 if llama.active.params.get("draft")
                else (12.0 if llama.active.params.get("mtp") else 10.0), "engine": "cpu"}

    monkeypatch.setattr(llama, "quick_bench", bench)
    # con un borrador configurado no se mide MTP
    cfg.data["local_model_settings"] = {big.name: {"draft": small.name}}
    cfg.save()
    r = client.post("/api/models/local/mtp", headers=h, json={"name": big.name})
    assert r.status_code == 409 and "borrador" in r.json()["detail"].lower()
    # con MTP activado no se mide un borrador
    cfg.data["local_model_settings"] = {big.name: {"mtp": True}}
    cfg.save()
    r = client.post("/api/models/local/draft", headers=h, json={"name": big.name, "draft": small.name})
    assert r.status_code == 409 and "MTP" in r.json()["detail"]
    # en la carga manda el borrador: sin MTP
    cfg.data["local_model_settings"] = {big.name: {"draft": small.name, "mtp": True}}
    cfg.save()
    client.post("/api/llama/load", headers=h, json={"path": str(big)})
    assert _ready(client, h)
    cmd = llama.active.logs[0]
    assert "--model-draft" in cmd and "draft-mtp" not in cmd
    assert llama.active.params["mtp"] is False
