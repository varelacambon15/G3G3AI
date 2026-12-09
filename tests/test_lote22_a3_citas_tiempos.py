"""Lote 22 · A3: citas pegadas, fuentes mostradas sólo si se citan y tiempo de lectura del contexto."""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from g3g3ai import citations
from tests.test_app import auth, env, load_model, sse  # noqa: F401  (fixtures y ayudas compartidas)

ROOT = Path(__file__).resolve().parent.parent


def _fuentes(n: int) -> list[dict]:
    return [{"url": f"https://ej.es/{i}", "title": f"F{i}"} for i in range(1, n + 1)]


def test_split_glued_separa_citas_consecutivas():
    valid = set(range(1, 12))
    assert citations.split_glued("Dato [7891011].", valid) == "Dato [7][8][9][10][11]."


def test_split_glued_no_rompe_cita_legitima():
    assert citations.split_glued("Dato [12].", set(range(1, 13))) == "Dato [12]."


def test_split_glued_sin_fuentes_consecutivas_queda_igual():
    assert citations.split_glued("Dato [1234].", {1, 2, 9}) == "Dato [1234]."
    assert citations.split_glued("Dato [1234].", set()) == "Dato [1234]."


def test_resolve_entiende_citas_pegadas():
    got = citations.resolve("Mira [7891011]", _fuentes(11))
    assert [s["n"] for s in got] == [7, 8, 9, 10, 11]


def test_fuentes_mostradas_solo_citadas():
    srcs = _fuentes(11)
    assert [s["n"] for s in citations.shown("Según [2] y [7891011].", srcs)] == [2, 7, 8, 9, 10, 11]
    assert [s["n"] for s in citations.shown("Sólo [3].", srcs)] == [3]
    # sin citas se mantienen las consultadas
    assert len(citations.shown("Sin citas.", srcs)) == 11


def test_stats_con_prompt_ms_se_guarda_en_la_meta(env):  # noqa: F811
    client, cfg, *_ = env
    h = auth(cfg)
    load_model(client, h)
    evs = sse(client.post("/api/chat", headers=h, json={"message": "hola"}))
    cid = evs[0]["conversation_id"]
    msgs = client.get(f"/api/conversations/{cid}", headers=h).json()["messages"]
    st = next(m for m in msgs if m["role"] == "assistant")["meta"]["stats"]
    assert st["prompt_ms"] == 1500.0 and st["predicted_ms"] == 560.0


def test_resumen_de_lectura_de_la_conversacion():
    from g3g3ai.tools import reading_summary
    msgs = [{"role": "user"},
            {"role": "assistant", "meta": {"stats": {"prompt_tokens": 100, "prompt_ms": 1500, "tokens": 10}}},
            {"role": "assistant", "meta": {"stats": {"prompt_tokens": 50, "prompt_ms": 500, "tokens": 5}}}]
    t = reading_summary(msgs)
    assert "150 tokens" in t and "2.0 s" in t and "15 tokens" in t


@pytest.mark.skipif(not shutil.which("node"), reason="hace falta node")
def test_js_split_glued_y_fuentes_mostradas(tmp_path):
    """Las funciones JS (core.js) se comportan igual que las de Python."""
    src = (ROOT / "g3g3ai/static/js/core.js").read_text(encoding="utf-8")
    a = src.index("function splitGlued")
    b = src.index("let MD_CITES")
    js = src[a:b] + r"""
const valid = new Set([1,2,3,4,5,6,7,8,9,10,11]);
const srcs = [...valid].map((n) => ({ n }));
const out = [splitGlued("x [7891011]", valid), splitGlued("x [12]", new Set([12])), splitGlued("x [1234]", new Set([1,2])),
  shownSourcesFor("a [2] b [7891011]", srcs).map((s) => s.n).join(","), shownSourcesFor("sin", srcs).length];
console.log(JSON.stringify(out));
"""
    f = tmp_path / "t.js"
    f.write_text(js, encoding="utf-8")
    r = subprocess.run(["node", str(f)], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == '["x [7][8][9][10][11]","x [12]","x [1234]","2,7,8,9,10,11",11]'


def test_chat_js_no_pinta_razonamiento_vacio():
    """Comprobación estática: el desplegable sólo se crea con razonamiento no vacío (sin playwright)."""
    js = (ROOT / "g3g3ai/static/js/chat.js").read_text(encoding="utf-8")
    assert re.search(r"const r = \[reasoning, think\]\.filter\(\(x\) => x && !piensaVacio\(x\)\)", js)
