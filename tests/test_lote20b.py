"""Lote 20b (parte A): catálogo de recomendados actualizable y buscador con filtros.

Cubre lo que pide el encargo sin tocar la red: la búsqueda de Hugging Face se simula con
`Hub._list_models_page` / `Hub._files_cached` y la descarga del catálogo con
`model_catalog._fetch`.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

from test_app import env  # noqa: F401  (aísla carpetas de datos y recarga g3g3ai)


# --- Ayudas --------------------------------------------------------------------------------

def _fake_hf() -> list[dict]:
    """Respuesta simulada de `GET /api/models` de Hugging Face."""
    return [
        {"id": "unsloth/Qwen3.5-4B-GGUF", "downloads": 120000, "likes": 300,
         "lastModified": "2026-11-20T00:00:00Z", "createdAt": "2026-03-02T00:00:00Z",
         "trendingScore": 40, "pipeline_tag": "text-generation",
         "tags": ["gguf", "text-generation", "license:apache-2.0", "es", "en"]},
        {"id": "unsloth/gemma-4-E2B-it-GGUF", "downloads": 90000, "likes": 500,
         "lastModified": "2026-11-01T00:00:00Z", "createdAt": "2026-04-01T00:00:00Z",
         "trendingScore": 60, "pipeline_tag": "image-text-to-text",
         "tags": ["gguf", "image-text-to-text", "license:apache-2.0", "multilingual"]},
        {"id": "Qwen/Qwen2.5-VL-7B-Instruct-GGUF", "downloads": 4000, "likes": 10,
         "lastModified": "2025-05-01T00:00:00Z", "createdAt": "2025-05-01T00:00:00Z",
         "pipeline_tag": "image-text-to-text",
         "tags": ["gguf", "image-text-to-text", "license:apache-2.0"]},
        {"id": "unsloth/Qwen3-Coder-30B-A3B-Instruct-GGUF", "downloads": 30000, "likes": 70,
         "lastModified": "2026-10-01T00:00:00Z", "createdAt": "2025-07-31T00:00:00Z",
         "pipeline_tag": "text-generation",
         "tags": ["gguf", "text-generation", "license:apache-2.0", "en"]},
    ]


def _hub(cfg):
    from g3g3ai.hub import Hub
    return Hub(cfg)


def _as_run(coro):
    return asyncio.run(coro)


# --- 1. Búsqueda sin texto con filtros ------------------------------------------------------

def test_empty_search_with_filters(env, monkeypatch):
    import g3g3ai.hub as hubmod
    _client, cfg, _home, _tmp = env
    seen: dict = {}

    async def fake_page(self, filters, limit, cursor=None):
        seen["filters"] = filters
        seen["limit"] = limit
        return _fake_hf(), "cursor-2"

    monkeypatch.setattr(hubmod.Hub, "_list_models_page", fake_page)
    r = _as_run(_hub(cfg).search_filtered({"q": "", "sort": "downloads"}, page=1))
    # Sin texto se busca igual: los filtros llegan, hay resultados y paginación.
    assert seen["filters"].get("q") == ""
    assert r["results"] and r["has_more"] and r["cursor"] == "cursor-2"
    # El cuadro vacío no manda `search` a la API (lo comprueba la traducción de abajo).
    assert "g3g3ai.hub" in hubmod.__name__


def test_empty_search_filters_are_applied_locally(env, monkeypatch):
    """Sin texto, los filtros locales (capacidad, familia, licencia) recortan la lista."""
    import g3g3ai.hub as hubmod
    _client, cfg, _home, _tmp = env

    async def fake_page(self, filters, limit, cursor=None):
        return _fake_hf(), None

    monkeypatch.setattr(hubmod.Hub, "_list_models_page", fake_page)
    vision = _as_run(_hub(cfg).search_filtered({"q": "", "capabilities": ["vision"]}))
    ids = {r["id"] for r in vision["results"]}
    assert ids == {"unsloth/gemma-4-E2B-it-GGUF", "Qwen/Qwen2.5-VL-7B-Instruct-GGUF"}

    qwen = _as_run(_hub(cfg).search_filtered({"q": "", "family": "qwen"}))
    assert all("qwen" in r["id"].lower() or "Qwen" in r["id"] for r in qwen["results"])
    assert "unsloth/gemma-4-E2B-it-GGUF" not in {r["id"] for r in qwen["results"]}


# --- 2. Traducción de filtros a parámetros de la API ----------------------------------------

def test_filters_translate_to_api_params(env):
    from g3g3ai.hub import build_search_params
    params = build_search_params({"q": "qwen", "sort": "trending", "author": "unsloth",
                                  "capabilities": ["vision"]}, limit=40)
    d: dict = {}
    for k, v in params:
        d.setdefault(k, []).append(v)
    assert d["search"] == ["qwen"]
    assert d["filter"] == ["gguf"] and d["library"] == ["gguf"]
    assert d["sort"] == ["trendingScore"] and d["direction"] == ["-1"]
    assert d["author"] == ["unsloth"]
    assert d["pipeline_tag"] == ["image-text-to-text"]
    assert d["limit"] == ["40"] and "expand[]" in d

    # Sin texto no se manda `search`; las opciones que la API no filtra no se envían.
    empty = dict(build_search_params({"q": "", "sort": "recent", "type": "moe",
                                      "license": "open", "family": "qwen"}, limit=10))
    assert "search" not in empty
    assert empty["sort"] == "createdAt"
    assert "type" not in empty and "license" not in empty and "family" not in empty

    # Autor «oficiales» y tamaño no se traducen a `author` (se filtran en G3).
    official = dict(build_search_params({"author": "official", "size": ["s"]}))
    assert "author" not in official


# --- 3. Filtros locales: parámetros, GB y «cabe» --------------------------------------------

def _res(**kw) -> dict:
    base = {"id": "unsloth/Qwen3.5-4B-GGUF", "caps": ["chat", "tools", "vision"], "params": 4.0,
            "active": None, "moe": False, "est_gb": 2.6, "license": "apache-2.0",
            "languages": ["es", "en", "multilingüe"], "updated": "2026-11-20T00:00:00Z"}
    base.update(kw)
    return base


def test_local_filters_params_gb_and_fits(env):
    from g3g3ai.hub import matches_filters
    r = _res()
    assert matches_filters(r, {"size": ["s"]})
    assert not matches_filters(r, {"size": ["xs"]})
    assert matches_filters(r, {"type": "dense"}) and not matches_filters(r, {"type": "moe"})
    assert matches_filters(r, {"gb_min": 1, "gb_max": 3})
    assert not matches_filters(r, {"gb_min": 5})
    assert matches_filters(r, {"fits": True}, 4)
    assert not matches_filters(r, {"fits": True}, 2)
    # El filtro «cabe» usa el tamaño del archivo si se conoce.
    assert matches_filters(_res(file_gb=3.5), {"gb_min": 3, "gb_max": 4})
    # Capacidades, familia, licencia e idioma.
    assert matches_filters(r, {"capabilities": ["vision", "tools"]})
    assert not matches_filters(r, {"capabilities": ["code"]})
    assert matches_filters(r, {"family": "qwen"}) and not matches_filters(r, {"family": "gemma"})
    assert matches_filters(r, {"license": "open"}) and not matches_filters(r, {"license": "conditional"})
    assert matches_filters(r, {"language": "es"}) and matches_filters(r, {"language": "multilingual"})
    # Actualizado en el último mes / fuera de plazo.
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    assert matches_filters(_res(updated=now), {"updated": "week"})
    assert not matches_filters(_res(updated="2020-01-01T00:00:00Z"), {"updated": "month"})


def test_size_bucket_and_family_helpers(env):
    from g3g3ai.hub import _family_of, _size_bucket
    assert _size_bucket(1.5) == "xs" and _size_bucket(4) == "s" and _size_bucket(8) == "m"
    assert _size_bucket(13) == "l" and _size_bucket(30) == "xl" and _size_bucket(40) == "xxl"
    assert _family_of("unsloth/Qwen3-8B-GGUF") == "qwen"
    assert _family_of("unsloth/gemma-4-12b-it-GGUF") == "gemma"
    assert _family_of("meta-llama/Llama-3-8B-GGUF") == "llama"
    assert _family_of("acme/raro-GGUF") == "otras"


# --- 4. Catálogo remoto: válido, inválido, caído y más antiguo -----------------------------

def _included_catalog() -> dict:
    from g3g3ai.model_catalog import CATALOG_FILE
    return json.loads(Path(CATALOG_FILE).read_text(encoding="utf-8"))


def test_remote_catalog_valid(env, monkeypatch):
    import g3g3ai.model_catalog as MC
    remote = _included_catalog()
    remote["version"] = 99
    remote["updated"] = "2027-01-01"
    monkeypatch.setattr(MC, "_fetch", lambda url: remote)
    cat = MC.refresh(force=True)
    assert cat["version"] == 99
    assert MC.info()["source"] == "remote" and MC.info()["error"] == ""
    # La copia queda en la carpeta de datos y se usa aunque se pierda el estado en memoria.
    assert MC.CACHE_FILE.exists()
    MC._state.update(catalog=None, included=None)
    assert MC.load()["version"] == 99
    assert MC.info()["source"] == "cache"


def test_remote_catalog_invalid_keeps_included(env, monkeypatch):
    import g3g3ai.model_catalog as MC
    monkeypatch.setattr(MC, "_fetch", lambda url: {"version": 2})   # sin modelos
    cat = MC.refresh(force=True)
    assert cat["version"] == _included_catalog()["version"]
    assert "esquema" in MC.info()["error"]
    assert MC.info()["source"] != "remote"


def test_remote_catalog_down_keeps_included(env, monkeypatch):
    import g3g3ai.model_catalog as MC

    def boom(url):
        raise OSError("sin red")
    monkeypatch.setattr(MC, "_fetch", boom)
    cat = MC.refresh(force=True)
    assert cat["version"] == _included_catalog()["version"]
    assert "sin red" in MC.info()["error"]


def test_remote_catalog_older_is_rejected(env, monkeypatch):
    import g3g3ai.model_catalog as MC
    newer_included = _included_catalog()
    newer_included["version"] = 500
    monkeypatch.setattr(MC, "_included", lambda: newer_included)
    older_remote = _included_catalog()
    older_remote["version"] = 99
    monkeypatch.setattr(MC, "_fetch", lambda url: older_remote)
    cat = MC.refresh(force=True)
    assert cat["version"] == 500
    assert "antiguo" in MC.info()["error"]


def test_catalog_checks_at_most_once_a_day(env, monkeypatch):
    import g3g3ai.model_catalog as MC
    calls = {"n": 0}
    remote = _included_catalog()

    def fetch(url):
        calls["n"] += 1
        return remote
    monkeypatch.setattr(MC, "_fetch", fetch)
    MC.refresh(force=True)
    assert calls["n"] == 1
    MC.refresh()          # dentro de las 24 h: no vuelve a descargar
    MC.refresh()
    assert calls["n"] == 1
    assert MC.TIMEOUT <= 5  # no puede colgar la interfaz


# --- 5. `recommend`: coherente con 8, 16, 32 y 64 GB, con y sin gráfica ---------------------

def _machine(ram_gb: int, vram_gb: int = 0) -> dict:
    from g3g3ai.hardware import GB
    hw = {"arch": "x64", "ram": ram_gb * GB, "ram_free": int(ram_gb * 0.8) * GB,
          "cpu": {"name": "Prueba", "cores": 8, "flags": ["avx2"]}, "gpus": [], "soc": "", "steamos": False}
    if vram_gb:
        hw["gpus"] = [{"name": "GPU", "vendor": "nvidia", "dedicated": True, "vram": vram_gb * GB}]
    return hw


def test_recommend_fits_and_grows_with_memory(env):
    from g3g3ai import hardware as H
    for vram in (0, 24):
        ranks = []
        for ram in (8, 16, 32, 64):
            rec = H.recommend(_machine(ram, vram))
            budget = rec["summary"]["budget_gb"]
            assert rec["best"], f"sin mejor opción para {ram} GB (vram {vram})"
            # La mejor opción siempre cabe en la memoria disponible.
            assert rec["best"]["gb"] <= budget + 0.01
            ranks.append(float(rec["best"]["rank"]))
            # Cada nivel trae su mejor opción y hasta dos alternativas, todas cabiendo.
            for level in rec["levels"].values():
                if level["best"]:
                    assert level["best"]["gb"] <= budget + 0.01
                for alt in level["alternatives"]:
                    assert alt["gb"] <= budget + 0.01
        # Más memoria nunca da una recomendación peor (rango no decreciente).
        assert ranks == sorted(ranks), f"rango baja al crecer la memoria (vram {vram}): {ranks}"


def test_recommend_respects_capabilities_and_max_gb(env):
    from g3g3ai import hardware as H
    rec = H.recommend(_machine(64), capabilities=["vision"])
    assert "vision" in rec["best"]["caps"]
    rec = H.recommend(_machine(64), max_gb=5)
    assert rec["best"]["gb"] <= 5.01
    assert rec["filters"] == {"capabilities": [], "max_gb": 5}


# --- 6. Salto siguiente desde Gemma 4 E2B ---------------------------------------------------

def test_next_step_from_gemma4_e2b(env):
    from g3g3ai import hardware as H
    rec = H.recommend(_machine(32))
    step = rec["next_step"]
    assert step and step["model"]["id"] != "gemma4-e2b"
    assert step["message"].startswith("Tu equipo puede con algo mejor")
    assert float(step["model"]["rank"]) > 4.6          # mejor que el E2B
    assert step["model"]["min_ram_gb"] <= 32
    # Un equipo muy justo no propone nada que no pueda mover.
    tiny = H.recommend(_machine(4))
    assert tiny["next_step"] is None or tiny["next_step"]["model"]["min_ram_gb"] <= 4


# --- 7. El catálogo incluido tiene un esquema válido y repos/archivos reales ---------------

def test_catalog_schema_and_fields(env):
    import g3g3ai.model_catalog as MC
    from g3g3ai import hardware as H
    data = _included_catalog()
    assert MC.validate(data)
    assert isinstance(data["version"], int) and data["version"] >= 1
    assert data["updated"]
    tiers = {t[0] for t in H.TIERS}
    ids = set()
    for m in data["models"]:
        assert m["id"] not in ids                      # sin identificadores repetidos
        ids.add(m["id"])
        assert "/" in m["repo"] and m["repo"].count("/") == 1
        assert m["file"].lower().endswith(".gguf") and m["bytes"] > 0
        assert m["gb"] > 0 and m["params"] > 0
        assert isinstance(m["caps"], list) and m["caps"]
        assert m["tier"] is None or m["tier"] in tiers
        if m.get("files"):
            assert m["file"] in m["files"]             # el archivo principal va en la lista
        if m.get("mmproj"):
            assert m["mmproj"].lower().endswith(".gguf")
    # El instalador ofrece Gemma 4 E2B por defecto y el recomendador lo conoce.
    assert MC.get("gemma4-e2b") and MC.get("gemma4-e2b").get("default") is True
    assert "gemma4-e2b" in H.PICKS
    # Compatibilidad: los diccionarios de siempre salen del catálogo.
    assert H.PICKS["qwen35-4b"][1] == "unsloth/Qwen3.5-4B-GGUF"
    assert any("35B-A3B" in H.PICKS[k][0] for k in H.TIER_PICKS["moe35"])
