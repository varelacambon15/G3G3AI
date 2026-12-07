"""Lote 22 · A3 (búsqueda): consulta de la búsqueda previa, dudas de actualidad y calidad de las fuentes."""
from __future__ import annotations

import pytest

from g3g3ai import web
from tests.test_app import auth, env, load_model, sse  # noqa: F401  (fixtures y ayudas compartidas)

CASO = ["¿Cuál es el último modelo de qwen? Dame info actual",
        "¿Estás seguro de que ha sido qwen 3.8?",
        "¿Como? Y por qué no buscas en internet?"]


def test_consulta_con_tema_propio_va_limpia():
    q = web.presearch_query(CASO[0], [])
    assert "último modelo de qwen" in q and "info" not in q and "?" not in q
    q = web.presearch_query("Búscame en internet el precio del bitcoin, por favor", [])
    assert q == "el precio del bitcoin"
    assert len(web.presearch_query("x " * 400 + "qwen", [])) <= 200


def test_consulta_meta_usa_el_tema_anterior():
    assert "último modelo de qwen" in web.presearch_query(CASO[2], CASO[:2])
    assert "último modelo de qwen" in web.presearch_query(CASO[1], CASO[:1])      # duda
    for meta in ("búscalo", "¿por qué no buscas?", "compruébalo en internet", "mira en internet", "verifícalo"):
        assert "qwen" in web.presearch_query(meta, CASO[:1]), meta
    # sin mensaje anterior no se pierde la frase
    assert web.presearch_query("búscalo", []) == "búscalo"


@pytest.mark.parametrize("t", ["¿Estás seguro?", "¿seguro?", "verifícalo", "compruébalo", "no me lo creo", "eso es falso",
                               "¿Estás seguro de que ha sido qwen 3.8?"])
def test_is_doubt_si(t):
    assert web.is_doubt(t)


@pytest.mark.parametrize("t", ["hola", "busca el tiempo en Madrid", "resume el informe", "", "x" * 300 + " estás seguro"])
def test_is_doubt_no(t):
    assert not web.is_doubt(t)


def test_rank_results_baja_imitaciones_y_las_marca():
    res = [{"title": "Try Qwen", "url": "https://try-qwen-ai.com/"},
           {"title": "Qwen CO", "url": "https://qwen.co.com/"},
           {"title": "Blog", "url": "https://noticias.example.com/ia"},
           {"title": "HF", "url": "https://huggingface.co/Qwen"},
           {"title": "Oficial", "url": "https://qwen.ai/blog"},
           {"title": "Copia", "url": "https://www.qwen-ai.net/"}]
    out = web.rank_results("último modelo de qwen", res)
    assert len(out) == len(res)                                          # no se elimina nada
    urls = [r["url"] for r in out]
    assert urls[:2] == ["https://huggingface.co/Qwen", "https://qwen.ai/blog"]
    assert urls[2] == "https://noticias.example.com/ia"
    assert {u for u in urls[3:]} == {"https://try-qwen-ai.com/", "https://qwen.co.com/", "https://www.qwen-ai.net/"}
    assert all(r["title"].endswith("(web no oficial)") for r in out[3:])
    assert not any("(web no oficial)" in r["title"] for r in out[:3])
    assert "(web no oficial)" not in res[0]["title"]                      # no muta la entrada


def test_rank_results_sin_marca_no_toca_nada():
    res = [{"title": "A", "url": "https://a.es"}, {"title": "B", "url": "https://b.es"}]
    assert web.rank_results("tiempo en madrid", res) == res
    assert web.rank_results("x", []) == []


def test_wants_latest():
    assert web.wants_latest("el último modelo de qwen") and web.wants_latest("latest qwen")
    assert not web.wants_latest("receta de tortilla")


def test_busqueda_previa_usa_la_consulta_del_tema(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    consultas = []
    from g3g3ai import web     # el fixture recarga los módulos: hay que parchear el que usa la app
    async def fake_search(cfg_, q, n):
        consultas.append(q)
        return [{"title": "Falsa", "url": "https://try-qwen-ai.com/", "snippet": "Qwen 3.5"},
                {"title": "HF", "url": "https://huggingface.co/Qwen", "snippet": "Qwen4 oficial"}]
    monkeypatch.setattr(web, "search", fake_search)
    load_model(client, h)
    evs = sse(client.post("/api/chat", headers=h, json={"message": "Busca en internet el último modelo de qwen. Dame info actual"}))
    cid = next(e["conversation_id"] for e in evs if e["type"] == "start")
    assert consultas and "último modelo de qwen" in consultas[-1] and "info actual" not in consultas[-1]
    resultado = next(e for e in evs if e["type"] == "tool_result")
    assert resultado["result"].index("huggingface.co") < resultado["result"].index("try-qwen-ai.com")
    assert "(web no oficial)" in resultado["result"]
    n = len(consultas)
    sse(client.post("/api/chat", headers=h, json={"message": "¿Estás seguro de que ha sido qwen 3.8?", "conversation_id": cid}))
    assert len(consultas) == n + 1 and "último modelo de qwen" in consultas[-1]          # duda: vuelve a buscar
    sse(client.post("/api/chat", headers=h, json={"message": "¿Como? Y por qué no buscas en internet?", "conversation_id": cid}))
    assert len(consultas) == n + 2 and "último modelo de qwen" in consultas[-1] and "por qué" not in consultas[-1]
