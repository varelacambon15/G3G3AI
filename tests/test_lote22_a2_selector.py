"""Lote 22 · A2 (selector del chat): elegir un modelo local = cargarlo, uno a la vez, el cargado sale primero."""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from test_app import auth, env, sse  # noqa: F401  (fixtures y ayudas compartidas)
from test_lote20 import _add_model, _wait_until, a_path
from test_lote20b_tarjetas import _launch, live  # noqa: F401


def _estado(client, h) -> dict:
    return client.get("/api/llama/status", headers=h).json()


def _cargados(client, h) -> set[str]:
    return {s["model"] for s in _estado(client, h)["slots"] if s["state"] in ("ready", "loading")}


def _listo(client, h, nombre: str) -> bool:
    return any(s["model"] == nombre and s["state"] == "ready" for s in _estado(client, h)["slots"])


def test_carga_exclusiva_libera_el_otro_aunque_quepan_dos(env, monkeypatch):
    client, cfg, *_ = env
    h = auth(cfg)
    cfg.data.update(local_max_loaded=2)
    from g3g3ai import llama as L
    monkeypatch.setattr(L, "fits_together", lambda pa, pb: True)   # caben los dos
    a, b = a_path(cfg), _add_model(cfg, "bbb2-Q4_K_M.gguf")
    assert client.post("/api/llama/load", headers=h, json={"path": str(a)}).status_code == 200
    assert _wait_until(lambda: _listo(client, h, a.name))
    # Sin «exclusive» (tareas, Automatizar, envíos) siguen mandando los dos modelos a la vez.
    assert client.post("/api/llama/load", headers=h, json={"path": str(b)}).status_code == 200
    assert _wait_until(lambda: _listo(client, h, b.name))
    assert _cargados(client, h) == {a.name, b.name}
    # Con «exclusive» (selector del chat y Modelos) se libera el otro: uno solo.
    c = _add_model(cfg, "ccc3-Q4_K_M.gguf")
    st = client.post("/api/llama/load", headers=h, json={"path": str(c), "exclusive": True}).json()
    assert "liberado" in (st.get("notice") or "")
    assert _wait_until(lambda: _listo(client, h, c.name))
    assert _cargados(client, h) == {c.name}


def test_carga_exclusiva_del_ya_cargado_no_recarga(env, monkeypatch):
    client, cfg, *_ = env
    h = auth(cfg)
    cfg.data.update(local_max_loaded=2)
    from g3g3ai import llama as L
    monkeypatch.setattr(L, "fits_together", lambda pa, pb: True)
    a, b = a_path(cfg), _add_model(cfg, "bbb2-Q4_K_M.gguf")
    for p in (a, b):
        client.post("/api/llama/load", headers=h, json={"path": str(p)})
        assert _wait_until(lambda p=p: _listo(client, h, p.name))
    started = [s["started_at"] for s in _estado(client, h)["slots"] if s["model"] == a.name][0]
    client.post("/api/llama/load", headers=h, json={"path": str(a), "exclusive": True})
    assert _cargados(client, h) == {a.name}
    st = _estado(client, h)
    assert [s["started_at"] for s in st["slots"] if s["model"] == a.name][0] == started   # no se reinició


def test_envio_durante_la_carga_espera_sin_error(env, monkeypatch):
    client, cfg, *_ = env
    h = auth(cfg)
    monkeypatch.setenv("FAKE_LLAMA_START_DELAY", "2")   # carga lenta simulada
    a = a_path(cfg)
    st = client.post("/api/llama/load", headers=h, json={"path": str(a), "exclusive": True}).json()
    assert st["state"] == "loading"
    # Se escribe mientras carga: no hay error, ni se reinicia la carga; llegan avisos de espera y la respuesta.
    pid_antes = _estado(client, h)["slots"][0]["started_at"]
    evs = sse(client.post("/api/chat", headers=h, json={"message": "hola", "provider": "local", "model": str(a)}))
    assert not [e for e in evs if e["type"] == "error"], evs
    assert any(e["type"] == "status" and "Cargando" in e.get("text", "") for e in evs)
    assert any(e["type"] == "done" for e in evs)
    assert _estado(client, h)["slots"][0]["started_at"] == pid_antes


def test_carga_fallida_da_error_claro(env):
    client, cfg, *_ = env
    h = auth(cfg)
    r = client.post("/api/llama/load", headers=h, json={"path": str(Path(cfg["models_dir"]) / "no-existe.gguf"),
                                                        "exclusive": True})
    assert r.status_code == 400 and "No existe" in r.json()["detail"]


def test_lista_local_marca_el_cargado(env):
    client, cfg, *_ = env
    h = auth(cfg)
    b = _add_model(cfg, "bbb2-Q4_K_M.gguf")
    client.post("/api/llama/load", headers=h, json={"path": str(b), "exclusive": True})
    assert _wait_until(lambda: _listo(client, h, b.name))
    models = {m["name"]: m for m in client.get("/api/models/local", headers=h).json()}
    assert models[b.name]["loaded"] is True and models[a_path(cfg).name]["loaded"] is False


# --- Interfaz: el cargado sale primero y elegir otro local dispara la carga -------------------------
playwright_sync = pytest.importorskip("playwright.sync_api")


def test_ui_selector_ordena_y_carga(live, monkeypatch):  # noqa: F811
    base, cfg, tmp_path = live
    models = tmp_path / "models" / "org__repo"
    a, b = models / "tiny-Q4_K_M.gguf", models / "bbb2-Q4_K_M.gguf"
    b.write_bytes(b"GGUF" + b"\0" * 100)
    import urllib.request

    def post(path, body):
        req = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": f"Bearer {cfg['token']}", "Content-Type": "application/json"})
        return json.load(urllib.request.urlopen(req))

    def status():
        req = urllib.request.Request(base + "/api/llama/status", headers={"Authorization": f"Bearer {cfg['token']}"})
        return json.load(urllib.request.urlopen(req))

    def cargados():
        return {s["model"] for s in status()["slots"] if s["state"] == "ready"}

    post("/api/llama/load", {"path": str(a), "exclusive": True})
    end = time.time() + 20
    while time.time() < end and cargados() != {a.name}:
        time.sleep(0.1)
    assert cargados() == {a.name}
    with playwright_sync.sync_playwright() as p:
        browser = _launch(p)
        page = browser.new_context(viewport={"width": 1280, "height": 800}).new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{base}/?token={cfg['token']}")
        page.wait_for_selector("#input")
        page.wait_for_function("document.querySelectorAll('#model-select option').length > 1")
        # El local cargado es la primera opción del selector y lleva «· cargado».
        primero = page.evaluate("document.querySelector('#model-select option').textContent")
        assert primero.endswith("· cargado") and "tiny" in primero.lower()
        # Elegir el otro local (no cargado) dispara la carga exclusiva: se libera el primero.
        monkeypatch.setenv("FAKE_LLAMA_START_DELAY", "0.5")
        page.evaluate(f"pickModel({json.dumps('local::' + str(b))})")
        end = time.time() + 20
        while time.time() < end and cargados() != {b.name}:
            time.sleep(0.1)
        assert cargados() == {b.name}
        # Sin recargar la página, el nuevo cargado pasa a ser el primero.
        page.wait_for_function("document.querySelector('#model-select option').textContent.includes('cargado')"
                               " && /bbb2/i.test(document.querySelector('#model-select option').textContent)", timeout=15000)
        assert not errors, errors
        browser.close()
