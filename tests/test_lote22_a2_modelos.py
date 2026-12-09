"""Lote 22, tanda A2 (modelos y memoria): tamaño efectivo (tabla n-gram), MoE, modelos divididos incompletos,
velocidad con lectura de contexto, aviso de poca memoria, manage_models con datos reales y contexto automático."""
from __future__ import annotations

import asyncio
import struct
import time
from pathlib import Path

from test_app import auth, env, load_model  # noqa: F401
from test_lote20b_tarjetas import _ctx, _machine

GB = 1024 ** 3


def _gguf(path: Path, tensors: list[str], kv: dict | None = None, pad: int = 0) -> Path:
    """GGUF v3 falso mínimo: cabecera, metadatos (cadenas o uint32) y la lista de tensores (sin datos reales)."""
    def s(txt: str) -> bytes:
        b = txt.encode()
        return struct.pack("<Q", len(b)) + b
    kv = {"general.architecture": "qwen4", **(kv or {})}
    out = b"GGUF" + struct.pack("<I", 3) + struct.pack("<QQ", len(tensors), len(kv))
    for k, v in kv.items():
        out += s(k) + (struct.pack("<I", 8) + s(v) if isinstance(v, str) else struct.pack("<II", 4, v))
    for name in tensors:
        out += s(name) + struct.pack("<I", 1) + struct.pack("<Q", 8) + struct.pack("<I", 0) + struct.pack("<Q", 0)
    path.write_bytes(out + b"\0" * pad)
    return path


def _split_dir(cfg, repo: str = "ISTA-DASLab__Qwen4-35B-A3B-GSQ-RCO-GGUF") -> Path:
    d = Path(cfg["models_dir"]) / repo
    d.mkdir(parents=True, exist_ok=True)
    return d


P1 = "Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00001-of-00002.gguf"
P2 = "Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00002-of-00002.gguf"


# --- 1a. Parte de tabla de consulta: cuenta sólo una fracción -------------------------------------
def test_lookup_table_part_counts_a_small_fraction(env):
    _client, cfg, _home, _tmp = env
    from g3g3ai import hardware as H
    d = _split_dir(cfg)
    p1 = _gguf(d / P1, ["token_embd.weight", "blk.0.attn_q.weight"], pad=10_000)
    p2 = _gguf(d / P2, ["ngram.embd.weight", "ngram.row_scale"], pad=20_000)
    assert not H.is_lookup_table_part(p1) and H.is_lookup_table_part(p2)
    expected = p1.stat().st_size + p2.stat().st_size * H.LOOKUP_TABLE_RAM_FRACTION
    assert abs(H.effective_model_bytes(p1) - expected) < 2
    # un modelo no dividido cuenta su tamaño real
    solo = _gguf(d / "otro.gguf", ["blk.0.x"], pad=500)
    assert H.effective_model_bytes(solo) == solo.stat().st_size


def test_local_list_uses_effective_size_not_too_big(env, monkeypatch):
    client, cfg, _home, _tmp = env
    from g3g3ai import hardware as H
    d = _split_dir(cfg)
    _gguf(d / P1, ["blk.0.attn_q.weight"], pad=1000)
    _gguf(d / P2, ["ngram.embd.weight"], pad=3000)
    item = next(m for m in client.get("/api/models/local", headers=auth(cfg)).json() if m["name"] == P1)
    assert item["size_effective"] < item["size"] and not item["incomplete"]
    # Misma regla para todos: 15,5 GB de modelo + 21,8 GB de tabla (5 %) caben en 31 GB; los 37,3 GB enteros, no.
    eff = int(15.5 * GB + 21.8 * GB * H.LOOKUP_TABLE_RAM_FRACTION)
    assert H.model_fit(eff, 24 * GB, 31 * GB)["code"] in ("fits", "tight")
    assert H.model_fit(int(37.3 * GB), 24 * GB, 31 * GB)["code"] == "too_big"


# --- 1b. MoE que sólo cabe por sus activos --------------------------------------------------------
def test_moe_fit_label(env):
    from g3g3ai import hardware as H
    ratio = H.moe_active_ratio("Qwen4-35B-A3B-X")
    assert 0.08 < ratio < 0.09
    fit = H.model_fit(25 * GB, 12 * GB, 31 * GB, moe_ratio=ratio)
    assert fit["code"] == "slow_moe" and fit["label"] == "Funciona; lento con documentos largos" and fit["fits"]
    assert H.model_fit(25 * GB, 12 * GB, 31 * GB)["code"] == "too_big"          # denso: sigue sin caber
    # buscador y recomendador usan la misma regla en GB
    assert H.fits_budget_gb(25, 12, ratio)["code"] == "slow_moe"
    assert H.fits_budget_gb(25, 12)["code"] == "too_big" and H.fits_budget_gb(8, 12)["code"] == "fits"
    from g3g3ai.hub import matches_filters
    r = {"id": "x/Q-35B-A3B", "moe": True, "params": 35, "active": 3, "est_gb": 25}
    assert matches_filters(r, {"fits": True}, 12)            # funciona (lento): entra en «cabe en este equipo»
    assert not matches_filters({**r, "moe": False, "active": None}, {"fits": True}, 12)


# --- 2. Modelo dividido incompleto ----------------------------------------------------------------
def test_incomplete_split_is_flagged_and_does_not_unload(env):
    client, cfg, _home, _tmp = env
    h = auth(cfg)
    load_model(client, h)
    loaded = client.get("/api/llama/status", headers=h).json()["model"]
    d = _split_dir(cfg)
    p1 = _gguf(d / P1, ["blk.0.attn_q.weight"], pad=1000)       # falta la parte 2
    item = next(m for m in client.get("/api/models/local", headers=h).json() if m["name"] == P1)
    assert item["incomplete"].startswith("incompleto: falta la parte 2 de 2")
    assert "ngram" in item["incomplete"] and P2 in item["incomplete"]   # qué archivo bajar y con qué nombre
    assert item["fit"] == "" and item["fit_code"] == "incomplete" and item["fits"] is False
    r = client.post("/api/llama/load", headers=h, json={"path": str(p1), "exclusive": True})
    assert r.status_code == 409 and "falta la parte 2 de 2" in r.json()["detail"]
    st = client.get("/api/llama/status", headers=h).json()          # el modelo cargado sigue como estaba
    assert st["state"] == "ready" and st["model"] == loaded
    assert client.post("/api/models/local/speed", headers=h, json={"name": P1}).status_code == 409
    # al bajar la parte que falta, ya es un modelo completo
    _gguf(d / P2, ["ngram.embd.weight"], pad=1000)
    item = next(m for m in client.get("/api/models/local", headers=h).json() if m["name"] == P1)
    assert not item["incomplete"]


def test_incomplete_split_error_raised_before_stopping_anything(env):
    _client, cfg, _home, _tmp = env
    from g3g3ai.llama import ModelIncompleteError, check_model_complete
    d = _split_dir(cfg, "otro__repo")
    p = _gguf(d / "M-00001-of-00003.gguf", ["a"])
    try:
        check_model_complete(str(p))
    except ModelIncompleteError as e:
        assert "partes 2, 3 de 3" in str(e)
    else:
        raise AssertionError("debía fallar")


# --- 3. Velocidad: escritura + lectura de contexto ------------------------------------------------
def test_speed_measures_prefill_with_the_fake_server(env):
    client, cfg, _home, _tmp = env
    h = auth(cfg)
    r = client.post("/api/models/local/speed", headers=h, json={"name": "tiny-Q4_K_M.gguf"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["tps"] == 12.5 and body["prefill_tps"] == 250.0      # el prompt de lectura es largo (~2000 tokens)
    rec = cfg["local_speed_tests"]["tiny-Q4_K_M.gguf"]
    assert rec["prefill_tps"] == 250.0 and rec["date"]
    item = next(m for m in client.get("/api/models/local", headers=h).json() if m["name"] == "tiny-Q4_K_M.gguf")
    assert item["speed"]["prefill_tps"] == 250.0


# --- 4. Aviso de poca memoria ---------------------------------------------------------------------
def test_low_memory_warning(env, monkeypatch):
    client, cfg, _home, _tmp = env
    from g3g3ai import hardware as H
    h = auth(cfg)
    path = next(m["path"] for m in client.get("/api/models/local", headers=h).json() if not m["mmproj"])
    client.post("/api/llama/load", headers=h, json={"path": path, "ctx": 32768})   # contexto fijo: sin aviso de contexto pequeño
    for _ in range(60):
        if client.get("/api/llama/status", headers=h).json()["state"] == "ready":
            break
        time.sleep(0.2)
    monkeypatch.setattr(H, "_ram_available", lambda: 10 * GB)
    assert "memory_warning" not in client.get("/api/llama/status", headers=h).json()
    monkeypatch.setattr(H, "_ram_available", lambda: int(2.5 * GB))
    w = client.get("/api/llama/status", headers=h).json()["memory_warning"]
    assert "2,5 GB" in w["message"]
    tips = " ".join(w["suggestions"])
    assert "8 bits" in tips and "navegador" in tips and "más ligero" in tips
    assert "memory_warning" in client.get("/api/status", headers=h).json()["llama"]
    # con la caché de 8 bits ya activa no se sugiere activarla
    w2 = H.low_memory_warning(2 * GB, {"extra_args": "--cache-type-k q8_0", "ctx": 32768})
    assert "8 bits" not in " ".join(w2["suggestions"]) and "contexto" in " ".join(w2["suggestions"]).lower()
    assert H.low_memory_warning(0) is None
    # contexto automático diminuto: lo explica aunque haya memoria
    w3 = H.low_memory_warning(8 * GB, {"ctx": 4096, "ctx_auto": True})
    assert w3 and "4.096" in w3["message"]


# --- 5. manage_models con datos reales ------------------------------------------------------------
def test_manage_models_list_gives_real_data(env):
    _client, cfg, _home, _tmp = env
    d = _split_dir(cfg)
    _gguf(d / P1, ["blk.0.attn_q.weight"], pad=1000)            # incompleto
    cfg.set("local_speed_tests", {"tiny-Q4_K_M.gguf": {"tps": 12.5, "prefill_tps": 250.0, "date": "2026-12-07 10:00"}})
    cfg.set("local_model_settings", {"tiny-Q4_K_M.gguf": {"ctx": 16384}})
    ctx = _ctx(cfg)

    async def probe():
        return _machine(32)
    ctx.hw_probe = probe
    out = asyncio.run(ctx.run("manage_models", {"action": "list"}))
    tiny = next(l for l in out.splitlines() if "tiny-Q4_K_M.gguf" in l)
    assert "responde a 12.5 tok/s" in tiny and "lee a 250.0 tok/s" in tiny and "2026-12-07" in tiny
    assert "visión: no" in tiny and "16.384 tokens" in tiny and "en este equipo: cabe" in tiny
    assert "no deduzcas" in out
    inc = next(l for l in out.splitlines() if P1 in l)
    assert "incompleto" in inc and "parte 2 de 2" in inc


def test_manage_models_description_says_not_to_guess():
    from g3g3ai import tools
    spec = tools.SPECS["manage_models"][0] if hasattr(tools, "SPECS") else ""
    from g3g3ai import agent_prompt
    assert "no deduzcas" in agent_prompt.__dict__.get("AGENT_PROMPT", "") or "no deduzcas" in open(agent_prompt.__file__, encoding="utf-8").read()


# --- 6. Contexto automático (petición del usuario: no dejarlo siempre en 4000) --------------------
def test_auto_ctx_for_split_qwen4_with_31gb(env):
    _client, cfg, _home, _tmp = env
    from g3g3ai import hardware as H
    d = _split_dir(cfg)
    p1 = _gguf(d / P1, ["blk.0.attn_q.weight"], pad=10,
               kv={"qwen4.block_count": 40, "qwen4.attention.head_count_kv": 4, "qwen4.attention.key_length": 128,
                   "qwen4.attention.value_length": 128, "qwen4.context_length": 262144})
    eff = int(15.5 * GB + 21.8 * GB * H.LOOKUP_TABLE_RAM_FRACTION)
    q8 = "--cache-type-k q8_0 --cache-type-v q8_0"
    ok = H.auto_ctx_info(eff, 0, 0, extra_args=q8, model_path=p1, ram_total_bytes=31 * GB,
                         ram_free_bytes=24 * GB, shared_gpu=True, min_tokens=16384)
    assert ok["tokens"] >= 32768
    old = H.auto_ctx_info(int(37.3 * GB), 0, 0, extra_args=q8, model_path=p1, ram_total_bytes=31 * GB,
                          ram_free_bytes=24 * GB, shared_gpu=True)
    assert old["tokens"] == 4096                                  # el fallo de antes: sumaba toda la tabla
    # justo de memoria: el mínimo de 16384 se alcanza usando el margen, y si ni así cabe se explica
    tight = H.auto_ctx_info(int(20.5 * GB), 0, 0, extra_args=q8, model_path=p1, ram_total_bytes=31 * GB,
                            ram_free_bytes=int(22.4 * GB), min_tokens=16384)
    assert tight["tokens"] >= 4096
    none = H.auto_ctx_info(int(24 * GB), 0, 0, extra_args=q8, model_path=p1, ram_total_bytes=31 * GB,
                           ram_free_bytes=int(24.5 * GB), min_tokens=16384)
    assert none["below_min"] and "poca memoria" in none["reason"]


def test_model_switch_counts_the_ram_that_gets_freed(env, monkeypatch):
    client, cfg, _home, _tmp = env
    from g3g3ai import hardware as H
    h = auth(cfg)
    load_model(client, h)                                          # tiny cargado
    d = Path(cfg["models_dir"]) / "org__repo"
    other = _gguf(d / "otro-Q4_K_M.gguf", ["blk.0.x"], pad=100)
    real_eff = H.effective_model_bytes
    # El modelo cargado ocupa 10 GB; al cambiar, Windows aún no ha devuelto su RAM (sólo 3 GB libres medidos).
    monkeypatch.setattr(H, "effective_model_bytes",
                        lambda p, size_hint=0: 10 * GB if str(p).endswith("tiny-Q4_K_M.gguf") else (1 * GB if str(p).endswith("otro-Q4_K_M.gguf") else real_eff(p, size_hint)))
    monkeypatch.setattr(H, "_ram_available", lambda: 3 * GB)
    monkeypatch.setattr(H, "detect", lambda: {"ram": 31 * GB, "ram_free": 3 * GB, "gpus": [], "cpu": {"cores": 4, "flags": []}})
    r = client.post("/api/llama/load", headers=h, json={"path": str(other), "exclusive": True})
    assert r.status_code == 200, r.text
    end = time.time() + 20
    while time.time() < end and not any(x.model_path == str(other) and x.params for x in client.app.state.llama.slots):
        time.sleep(0.1)
    slot = next(s for s in client.app.state.llama.slots if s.model_path == str(other))
    # sin la corrección: 3 − 1 − 2 = 0 GB libres → 4096; con ella se cuentan los 10 GB liberados → 32768
    assert int(slot.params["ctx"]) > 4096


# --- 7. Etiqueta «Original (enorme)» sólo para archivos que de verdad pesan (BF16 de 715 MB no) -----
def test_quant_labels_depend_on_size():
    from g3g3ai.hub import ENORME_MIN_BYTES, quant_info
    assert ENORME_MIN_BYTES == 4 * GB
    assert quant_info("BF16")[0] == "Original (enorme)"                       # sin tamaño conocido: como siempre
    assert quant_info("BF16", 715 * 1024 * 1024) == ("Original (BF16)", 6)    # 715 MB no es enorme
    assert quant_info("F16", int(5.2 * GB))[0] == "Original (enorme)"         # pesa más de 4 GB: sí lo es
    assert quant_info("F32", 3 * GB)[0] == "Original sin comprimir"
    assert quant_info("Q4_K_M", 100)[0] == "Equilibrio recomendado"           # las demás etiquetas no cambian


# --- 8. Los borradores DSpark no son modelos de chat ------------------------------------------------
def test_dspark_files_are_not_chat_models(env):
    client, cfg, _home, _tmp = env
    h = auth(cfg)
    d = _split_dir(cfg)
    (d / "dspark-tiny-Q8_0.gguf").write_bytes(b"GGUF" + b"\0" * 50)   # más pequeño que tiny-Q4_K_M.gguf
    items = client.get("/api/models/local", headers=h).json()
    ds = next(m for m in items if m["name"] == "dspark-tiny-Q8_0.gguf")
    assert ds["dspark"] is True                                       # la interfaz lo aparta de los modelos de chat
    assert not next(m for m in items if m["name"] == "tiny-Q4_K_M.gguf")["dspark"]
    # sigue apareciendo como candidato de borrador para su familia
    r = client.get("/api/models/local/draft", params={"name": "tiny-Q4_K_M.gguf"}, headers=h)
    assert r.status_code == 200 and "dspark-tiny-Q8_0.gguf" in r.json()["candidates"]


# --- 9. Valores automáticos más sensatos ------------------------------------------------------------
def test_max_loaded_auto_means_one():
    from g3g3ai.llama import max_loaded
    assert max_loaded({"local_max_loaded": 0}) == 1        # «0 = auto» significa 1: un modelo cada vez
    assert max_loaded({"local_max_loaded": ""}) == 1
    assert max_loaded({}) == 1
    assert max_loaded({"local_max_loaded": 1}) == 1
    assert max_loaded({"local_max_loaded": 2}) == 2        # el usuario puede pedir los dos


def test_gpu_layers_auto_depends_on_engine(env):
    client, cfg, _home, _tmp = env
    from g3g3ai import llama as L
    h = auth(cfg)
    # «Capas en GPU = auto»: 99 con motor de gráfica (Vulkan, CUDA o ROCm) y 0 con el de procesador
    assert L.gpu_layers_auto("/motores/llama-vulkan-x64/llama-server.exe") == 99
    assert L.gpu_layers_auto("/motores/llama-cuda-blas/llama-server") == 99
    assert L.gpu_layers_auto("/motores/llama-cpu-x64/llama-server.exe") == 0
    assert L.gpu_layers_auto(None) == 0
    # extremo a extremo: el motor falso de las pruebas es de CPU → «auto» carga sin capas en GPU
    cfg.set("llama_gpu_layers", "auto")
    load_model(client, h)
    st = client.get("/api/llama/status", headers=h).json()
    assert st["state"] == "ready" and st["params"]["gpu_layers"] == 0
