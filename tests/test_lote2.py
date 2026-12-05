"""Correcciones del lote 2 (prueba de uso del 2026-12-05)."""
from test_app import auth, env, load_model, sse  # noqa: F401  (fixture y ayudantes compartidos)


def _diagnostics(client, cfg, monkeypatch):
    """Diagnóstico completo sin salir a Internet (la búsqueda web se simula)."""
    from g3g3ai import web

    async def fake_search(*_a, **_k):
        return [{"title": "Wikipedia", "url": "https://es.wikipedia.org", "snippet": "x"}]

    monkeypatch.setattr(web, "search", fake_search)
    return {c["id"]: c for c in client.get("/api/diagnostics", headers=auth(cfg)).json()["checks"]}


def test_system_prompt_says_which_model_is_in_use(env):
    client, cfg, home, tmp = env
    h = auth(cfg)
    load_model(client, h)
    evs = sse(client.post("/api/chat", headers=h, json={"message": "eco del sistema"}))
    text = "".join(e["text"] for e in evs if e["type"] == "content")
    assert "SISTEMA<<" in text
    assert "Modelo en uso: tiny-Q4_K_M.gguf (Local (llama.cpp))." in text


def test_diagnostics_warns_when_auto_route_is_unavailable(env, monkeypatch):
    client, cfg, home, tmp = env
    cfg.set("router_mode", "smart")
    cfg.set("router_strong", "deepseek::deepseek-chat")   # DeepSeek viene desactivado de fábrica
    by = _diagnostics(client, cfg, monkeypatch)
    router = by["router"]
    assert router["title"] == "Modo Auto" and router["status"] == "warn"
    assert "potente" in router["detail"] and "desactivado" in router["detail"]
    assert "Ajustes" in router["fix"]


def test_claude_command_asks_for_password_when_required(env, monkeypatch):
    client, cfg, home, tmp = env
    cfg.set("localhost_without_token", False)
    by = _diagnostics(client, cfg, monkeypatch)
    claude = by["claude"]
    assert '--header "Authorization: Bearer TU_CONTRASEÑA"' in claude["fix"]
    assert "Ajustes → Acceso" in claude["fix"]
    assert cfg["token"] not in claude["fix"]           # nunca la contraseña real


def test_api_errors_are_in_spanish(env):
    client, cfg, *_ = env
    h = auth(cfg)
    r = client.get("/api/noexiste", headers=h)
    assert r.status_code == 404 and r.json()["detail"] == "No encontrado"
    r = client.request("DELETE", "/api/status", headers=h)
    assert r.status_code == 405 and r.json()["detail"] == "Método no permitido"
    # fuera de /api/ todo sigue igual (interfaz web y estáticos)
    assert client.get("/noexiste").json()["detail"] == "Not Found"
