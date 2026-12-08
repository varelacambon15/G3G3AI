"""Lote 20 (parte 1): selector con todos los modelos locales, modelo por conversación,
dos modelos a la vez con expulsión LRU y precarga."""
from __future__ import annotations

import sys
import time
from pathlib import Path

from test_app import auth, env, free_port, load_model, sse  # noqa: F401


def _wait_until(fn, timeout: float = 15.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.05)
    return False


def _add_model(cfg, name: str) -> Path:
    """Añade un GGUF de juguete a la carpeta de modelos del entorno."""
    folder = Path(cfg["models_dir"]) / "org__repo"
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / name
    p.write_bytes(b"GGUF" + b"\0" * 100)
    return p


def a_path(cfg) -> Path:
    return Path(cfg["models_dir"]) / "org__repo" / "tiny-Q4_K_M.gguf"


# --- Punto 1: el selector recibe todos los GGUF con insignias --------------------------------
def test_local_models_list_has_badges(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    b = _add_model(cfg, "bbb2-Q4_K_M.gguf")
    # Memoria holgada y determinista (el equipo real puede estar justo): un modelo de 100 bytes «Cabe».
    monkeypatch.setattr("g3g3ai.hardware.detect",
                        lambda: {"os": sys.platform, "arch": "x64", "cpu": {"cores": 4},
                                 "ram": 32 * 1024 ** 3, "ram_free": 24 * 1024 ** 3, "gpus": [], "soc": "", "steamos": False})
    models = client.get("/api/models/local", headers=h).json()
    chat = [m for m in models if not m["mmproj"] and not m.get("partial")]
    names = {m["name"] for m in chat}
    assert {"tiny-Q4_K_M.gguf", "bbb2-Q4_K_M.gguf"} <= names
    for m in chat:
        assert m["fit"] in ("Cabe", "Justo", "No cabe", "")   # insignia de memoria
        assert "label" in m and m["label"]                    # nombre legible
        assert "tps" in m and "loaded" in m
    tiny = next(m for m in chat if m["name"] == "tiny-Q4_K_M.gguf")
    assert tiny["fit"] == "Cabe"                              # 100 bytes: cabe de sobra
    assert tiny["label"].lower().startswith("tiny")
    # El cargado se marca como «Cargado» (load_model carga el primero por orden: bbb2)
    load_model(client, h)
    models = client.get("/api/models/local", headers=h).json()
    loaded = {m["name"]: m["loaded"] for m in models if not m["mmproj"]}
    assert loaded["bbb2-Q4_K_M.gguf"] is True
    assert loaded["tiny-Q4_K_M.gguf"] is False
    assert b.exists()


# --- Punto 2: el modelo de la conversación manda ----------------------------------------------
def test_conversation_model_is_loaded_and_kept(env):
    client, cfg, home, tmp = env
    h = auth(cfg)
    a = Path(cfg["models_dir"]) / "org__repo" / "tiny-Q4_K_M.gguf"
    load_model(client, h)   # carga el único modelo del entorno (tiny)
    st = client.get("/api/llama/status", headers=h).json()
    assert st["model"] == a.name
    b = _add_model(cfg, "bbb2-Q4_K_M.gguf")
    # Chat pidiendo el segundo modelo: se carga solo y la conversación lo recuerda
    evs = sse(client.post("/api/chat", headers=h, json={"message": "hola", "provider": "local", "model": str(b)}))
    assert evs[-1]["type"] == "done"
    cid = evs[0]["conversation_id"]
    assert _wait_until(lambda: client.get("/api/llama/status", headers=h).json()["model"] == b.name)
    conv = client.get(f"/api/conversations/{cid}", headers=h).json()
    assert conv["provider"] == "local" and conv["model"].endswith(b.name)
    # Sólo con el nombre del archivo también se encuentra
    evs = sse(client.post("/api/chat", headers=h, json={"message": "hola", "provider": "local", "model": a.name}))
    assert evs[-1]["type"] == "done"
    assert _wait_until(lambda: client.get("/api/llama/status", headers=h).json()["model"] == a.name)
    conv2 = client.get(f"/api/conversations/{evs[0]['conversation_id']}", headers=h).json()
    assert conv2["model"] == a.name
    # Volver a la primera conversación usa su modelo (y lo recarga, con una sola ranura)
    evs = sse(client.post("/api/chat", headers=h, json={"conversation_id": cid, "message": "otra vez"}))
    assert evs[-1]["type"] == "done"
    assert _wait_until(lambda: client.get("/api/llama/status", headers=h).json()["model"] == b.name)


def _load(client, h, path: Path, timeout: float = 15.0) -> dict:
    """Carga un modelo por la API y espera a que su ranura esté lista."""
    r = client.post("/api/llama/load", headers=h, json={"path": str(path)})
    assert r.status_code == 200, r.text
    assert _wait_until(lambda: any(s["state"] == "ready" and s["model"] == path.name
                                   for s in client.get("/api/llama/status", headers=h).json()["slots"]),
                       timeout=timeout)
    return client.get("/api/llama/status", headers=h).json()


# --- Punto 3: dos modelos a la vez --------------------------------------------------------------
def test_two_models_loaded_at_once(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    cfg.data.update(local_max_loaded=2)
    a = Path(cfg["models_dir"]) / "org__repo" / "tiny-Q4_K_M.gguf"
    b = _add_model(cfg, "bbb2-Q4_K_M.gguf")
    from g3g3ai import llama as L
    monkeypatch.setattr(L, "fits_together", lambda pa, pb: True)   # memoria suficiente simulada
    _load(client, h, a)
    st = _load(client, h, b)
    assert st["max_loaded"] == 2
    assert st["model"] == b.name                     # el activo es el último elegido
    assert st["slots"][0]["port"] != st["slots"][1]["port"]   # cada uno en su puerto
    assert {s["model"] for s in st["slots"]} == {"tiny-Q4_K_M.gguf", b.name}
    # El ayudante no se anuncia si el usuario no lo activó…
    assert st["helper"] is None
    # …y al liberar se paran TODOS
    client.post("/api/llama/unload", headers=h)
    st = client.get("/api/llama/status", headers=h).json()
    assert all(s["state"] == "stopped" for s in st["slots"])
    from g3g3ai import llama as L
    llama = client.app.state.llama
    assert all(s.proc is None for s in llama.slots)


def test_lru_eviction_warns(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    cfg.data.update(local_max_loaded=2)
    a = Path(cfg["models_dir"]) / "org__repo" / "tiny-Q4_K_M.gguf"
    b = _add_model(cfg, "bbb2-Q4_K_M.gguf")
    c = _add_model(cfg, "ccc3-Q4_K_M.gguf")
    # Sin memoria para los dos: se libera el cargado y se avisa con un texto claro
    from g3g3ai import llama as L
    monkeypatch.setattr(L, "fits_together", lambda pa, pb: False)
    st = _load(client, h, a)
    st = _load(client, h, b)
    assert st["model"] == b.name
    assert "liberado" in (st.get("notice") or "")
    assert st["slots"][0]["state"] == "ready" and st["slots"][1]["state"] == "stopped"
    # Con las dos ocupadas, se expulsa el usado hace más tiempo (LRU) y se avisa
    monkeypatch.setattr(L, "fits_together", lambda pa, pb: True)
    _load(client, h, c)
    time.sleep(0.3)
    st = _load(client, h, a)   # tercero en discordia: no caben tres
    assert st["model"] == a.name
    assert "liberado" in (st.get("notice") or "")
    loaded = sorted(s["model"] for s in st["slots"] if s["state"] == "ready")
    assert loaded == sorted([a.name, c.name])   # fuera el de uso más antiguo (bbb2)


# --- Punto 3: el ayudante sólo con permiso ------------------------------------------------------
def test_helper_only_when_enabled(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    cfg.data.update(local_max_loaded=2, local_helper_for_small=False)
    b = _add_model(cfg, "bbb2-Q4_K_M.gguf")
    from g3g3ai import llama as L
    monkeypatch.setattr(L, "fits_together", lambda pa, pb: True)
    a = Path(cfg["models_dir"]) / "org__repo" / "tiny-Q4_K_M.gguf"
    _load(client, h, a)
    from g3g3ai import titling
    assert titling.cheapest(cfg, client.app.state.llama, "local", "local") is None   # desactivado: nunca
    _load(client, h, b)
    assert titling.cheapest(cfg, client.app.state.llama, "local", "local") is None
    cfg.data.update(local_helper_for_small=True)
    pid, model = titling.cheapest(cfg, client.app.state.llama, "local", "local")
    assert pid == "local-helper" and model == a.name   # el ayudante es la otra ranura (el principal cargado antes)
    # El preferido de la nube sigue teniendo prioridad sobre el ayudante
    assert titling.cheapest(cfg, client.app.state.llama, "deepseek", "x") == ("deepseek", "x")


# --- Punto 8: precarga ---------------------------------------------------------------------------
def test_preload_starts_without_message(env):
    """Precarga: cargar el modelo de una conversación vacía sin enviar ningún mensaje (lo que hace
    el selector al elegir un modelo local). Es una simple /api/llama/load asíncrona + insignia «Cargado»."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    b = _add_model(cfg, "bbb2-Q4_K_M.gguf")
    assert client.post("/api/llama/load", headers=h, json={"path": str(b)}).status_code == 200
    assert _wait_until(lambda: client.get("/api/llama/status", headers=h).json()["state"] == "ready")
    models = {m["name"]: m for m in client.get("/api/models/local", headers=h).json()}
    assert models[b.name]["loaded"] is True and models["tiny-Q4_K_M.gguf"]["loaded"] is False


# --- Cierre: ningún llama-server huérfano --------------------------------------------------------
def test_all_slots_killed_on_exit(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    cfg.data.update(local_max_loaded=2)
    b = _add_model(cfg, "bbb2-Q4_K_M.gguf")
    from g3g3ai import llama as L
    monkeypatch.setattr(L, "fits_together", lambda pa, pb: True)
    a = Path(cfg["models_dir"]) / "org__repo" / "tiny-Q4_K_M.gguf"
    _load(client, h, a)
    _load(client, h, b)
    from g3g3ai import llama as L2
    llama = client.app.state.llama
    llama._kill_sync()
    assert all(s.proc is None or s.proc.poll() is not None for s in llama.slots)


# --- Ajuste por defecto según la RAM --------------------------------------------------------------
def test_max_loaded_default(env, monkeypatch):
    from g3g3ai import llama as L
    _, cfg, _, _ = env
    cfg.data.update(local_max_loaded=0)
    monkeypatch.setattr("g3g3ai.hardware.ram_total", lambda: 8 * 1024 ** 3)
    assert L.max_loaded(cfg) == 1
    monkeypatch.setattr("g3g3ai.hardware.ram_total", lambda: 32 * 1024 ** 3)
    assert L.max_loaded(cfg) == 1          # 0.48.2: automático = uno a la vez (decisión del usuario)
    cfg.data.update(local_max_loaded=2)
    assert L.max_loaded(cfg) == 2
    cfg.data.update(local_max_loaded=1)
    assert L.max_loaded(cfg) == 1
