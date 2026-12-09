"""Lote 22 A1: caché KV en 8 bits y recorte de emergencia cuando el contexto local se llena."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import httpx

from g3g3ai import llama, providers as P


def _cmd(extra="", **kw):
    return llama.build_cmd("llama-server", "m.gguf", 8080, 8192, 8, 99, extra, None, **kw)


def test_kv_q8_flags_on_off_and_user_override():
    c = _cmd(kv_q8=True, flash_attn="on")
    assert c[c.index("--cache-type-k") + 1] == "q8_0" and c[c.index("--cache-type-v") + 1] == "q8_0"
    assert c[c.index("-fa") + 1] == "on"
    off = _cmd(kv_q8=False)
    assert "--cache-type-k" not in off and "--cache-type-v" not in off
    # El usuario ya fija el tipo en sus argumentos extra: no se duplica
    mine = _cmd("-ctk f16 -ctv f16", kv_q8=True)
    assert "--cache-type-k" not in mine and "--cache-type-v" not in mine and "q8_0" not in mine
    half = _cmd("--cache-type-k q4_0", kv_q8=True)
    assert half.count("--cache-type-k") == 1 and half.count("--cache-type-v") == 1


def test_kv_k_only_fallback_and_detection():
    c = _cmd(kv_q8=True, kv_k_only=True)
    assert "--cache-type-k" in c and "--cache-type-v" not in c and "-fa" not in c
    assert llama.kv_error("llama_init_from_model: V cache quantization requires flash_attn")
    assert not llama.kv_error("out of memory")


def test_kv_fallback_remembered_per_model():
    m = llama.LlamaManager.__new__(llama.LlamaManager)
    m.kv_k_only = set()
    m.model_path = "/x/modelo.gguf"
    m.logs = []
    # Simula la rutina de _wait_ready: el error de V cuantizada marca el modelo
    tail = "error: quantized V cache was requested, but this requires Flash Attention"
    assert llama.kv_error(tail)
    m.kv_k_only.add(m.model_path)
    assert "--cache-type-v" not in _cmd(kv_q8=True, kv_k_only="/x/modelo.gguf" in m.kv_k_only)


def test_config_default_and_selfconfig():
    from g3g3ai import config, selfconfig
    assert config.DEFAULTS["local_kv_q8"] is True
    assert "local_kv_q8" in selfconfig.SETTINGS


# --- Recorte de emergencia ---------------------------------------------------------

def _sse(chunks):
    return "".join("data: " + json.dumps(c) + "\n\n" for c in chunks) + "data: [DONE]\n\n"


def _run(monkeypatch, handler, n_ctx=100000):
    real = httpx.AsyncClient
    monkeypatch.setattr(P.httpx, "AsyncClient", lambda *a, **k: real(*a, **{**k, "transport": httpx.MockTransport(handler)}))
    calls = []

    async def fake_batch(ctx, items, sinks):
        for i, (n, a) in enumerate(items):
            sinks[i].append("X" * 20000)
            calls.append(n)
        if False:
            yield {}

    monkeypatch.setattr(P.T, "run_batch", fake_batch)
    ctx = SimpleNamespace(cfg={"agent_max_steps": 5}, openai_specs=lambda: [], names=lambda: ["leer"],
                          dirty=False, abort_loop=False, tool_image=None)
    p = {"base_url": "http://127.0.0.1:9/v1", "type": "openai"}
    msgs = [{"role": "user", "content": "hola"}]

    async def go():
        return [e async for e in P._openai_chat(p, "m", msgs, {"n_ctx": n_ctx, "max_tokens": 256}, ctx)]
    return go, msgs


TOOL_STEP = _sse([{"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "leer", "arguments": "{}"}}]},
                                "finish_reason": "tool_calls"}]}])
FINAL = _sse([{"choices": [{"delta": {"content": "listo"}, "finish_reason": "stop"}]}])
OVER = {"error": {"message": "request (4000 tokens) exceeds the available context size (2000 tokens), try increasing it"}}


def test_context_error_detected():
    assert P.is_context_error("the request exceeds the available context size")
    assert P.is_context_error("exceed_context_size_error")
    assert not P.is_context_error("HTTP 401: bad key")


def test_context_overflow_retries_once_with_trimmed_results(monkeypatch):
    seen = []

    def handler(req):
        body = json.loads(req.content)
        seen.append(body)
        n = len(seen)
        if n == 1:
            return httpx.Response(200, text=TOOL_STEP, headers={"content-type": "text/event-stream"})
        if n == 2:   # primer intento tras la herramienta: no cabe
            return httpx.Response(400, json=OVER)
        return httpx.Response(200, text=FINAL, headers={"content-type": "text/event-stream"})
    go, msgs = _run(monkeypatch, handler)
    evs = asyncio.run(go())
    assert len(seen) == 3
    assert "".join(e["text"] for e in evs if e["type"] == "content") == "listo"
    assert any(e["type"] == "status" and "Recortando" in e["text"] for e in evs)
    tool_msgs = [m for m in seen[2]["messages"] if m["role"] == "tool"]
    assert tool_msgs and all(len(m["content"]) < 20000 for m in tool_msgs)
    assert tool_msgs[-1]["content"].startswith(P.SQUEEZE_MARK)


def test_second_context_failure_propagates(monkeypatch):
    seen = []

    def handler(req):
        seen.append(1)
        if len(seen) == 1:
            return httpx.Response(200, text=TOOL_STEP, headers={"content-type": "text/event-stream"})
        return httpx.Response(400, json=OVER)
    go, _ = _run(monkeypatch, handler)
    try:
        asyncio.run(go())
        raise AssertionError("debía fallar")
    except P.ProviderError as e:
        assert "contexto" in str(e).lower() or "context" in str(e).lower()
    assert len(seen) == 3   # 1 paso + intento + UN reintento


def test_squeeze_old_results_stub():
    msgs = [{"role": "assistant", "content": None}, {"role": "tool", "content": "A" * 5000},
            {"role": "assistant", "content": None}, {"role": "tool", "content": "B" * 500}]
    assert P._squeeze_openai(msgs, 100000, None)
    assert msgs[1]["content"].startswith(P.SQUEEZE_MARK) and len(msgs[1]["content"]) < 500
    assert msgs[3]["content"] == "B" * 500


def test_kv_error_ignora_lineas_normales_de_arranque():
    # El arranque normal también menciona flash_attn y los tipos de caché: no debe confundirse con el fallo.
    assert not llama.kv_error("llama_context: flash_attn    = auto\nllama_kv_cache: type_k = 'q8_0', type_v = 'q8_0'")
    assert llama.kv_error("error: unsupported cache type: q8_0")


def test_dspark_draft_needs_spec_type(monkeypatch):
    """Un borrador DSpark (LiquidAI) sólo carga con --spec-type draft-dspark; sin esa opción en el motor, va sin borrador."""
    from g3g3ai import llama as L
    monkeypatch.setattr(L, "llama_help_text", lambda b: "--model-draft FNAME\n--draft-max N\n--spec-type TYPE\n")
    opts = L.draft_flags("x")
    assert opts["spec_type"] == "--spec-type"
    cmd = L.build_cmd("bin", "LFM2.5-8B-A1B.gguf", 1, 4096, 8, 0, "", None,
                      draft_path="C:/m/LFM2.5-8B-A1B-DSpark-Q8_0.gguf", draft_opts=opts)
    assert cmd[cmd.index("--model-draft") + 1].endswith("DSpark-Q8_0.gguf")
    assert cmd[cmd.index("--spec-type") + 1] == "draft-dspark"
    # borrador clásico: sin --spec-type
    cmd = L.build_cmd("bin", "m.gguf", 1, 4096, 8, 0, "", None, draft_path="C:/m/qwen-0.6b.gguf", draft_opts=opts)
    assert "--model-draft" in cmd and "--spec-type" not in cmd
    # motor viejo (sin --spec-type): el DSpark no se pasa
    old = {"model": "--model-draft", "max": "--draft-max", "ngl": ""}
    cmd = L.build_cmd("bin", "m.gguf", 1, 4096, 8, 0, "", None, draft_path="C:/m/x-DSpark-Q8_0.gguf", draft_opts=old)
    assert "--model-draft" not in cmd and "--spec-type" not in cmd
