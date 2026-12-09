"""Failover automático por cuota con cadena de respaldo en el equipo (lote 30).

Cuando el modelo de un miembro falla por cuota (429) o «modelo inexistente», se prueba la cadena
`fallback` del miembro en orden, sin saltar al director (caro) salvo que no haya respaldo y el fallo
sea de «modelo inexistente» (comportamiento previo).
"""
from g3g3ai import team

from test_app import auth, env, load_model, sse  # noqa: F401  (fixture y ayudantes compartidos)
from test_team import _put_team, _chat, _results  # noqa: F401


def _stub_streams(monkeypatch, responses):
    """chat_stream falso para modelos concretos: responses[modelo] = ("err", msg) o ("ok", texto).
    Devuelve la lista de modelos llamados, para poder verificar que el respaldo se usó de verdad."""
    from g3g3ai import server as S
    from g3g3ai.providers import ProviderError  # tras la recarga del fixture env (test_app borra sys.modules)
    orig = S.chat_stream
    calls: list[str] = []

    def fake(provider, name, msgs, opts, ctx=None):
        calls.append(name)
        r = responses.get(name)
        if r:
            kind, val = r
            if kind == "err":
                async def boom():
                    raise ProviderError(val)
                    yield  # pragma: no cover
                return boom()
            async def good():
                yield {"type": "content", "text": val}
            return good()
        return orig(provider, name, msgs, opts, ctx)
    monkeypatch.setattr(S, "chat_stream", fake)
    return calls


def test_fallback_normalized():
    """El campo fallback se normaliza: string → lista; se filtran entradas vacías y sin «::»."""
    assert team._fallback("a::b, c::d") == ["a::b", "c::d"]
    assert team._fallback(["a::b", "  c::d ", "sin-dos-puntos", ""]) == ["a::b", "c::d"]
    assert team._fallback(None) == []
    t = team.clean({"enabled": True, "members": [{"name": "A", "model": "x::y", "fallback": "p::q"}]})
    assert t["members"][0]["fallback"] == ["p::q"]


def test_member_quota_fails_over_to_fallback(env, monkeypatch):
    """El modelo principal falla por cuota → se usa el primer fallback y se anota en el informe."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    _put_team(client, h, [
        {"name": "Lector", "role": "Lee", "model": "local::principal", "tools": "none",
         "fallback": ["local::respaldo"]}])
    load_model(client, h)
    calls = _stub_streams(monkeypatch, {"principal": ("err", "429: quota exceeded"),
                                        "respaldo": ("ok", "dato-respaldo")})
    evs = _chat(client, h, "pregunta al lector por el dato")
    res = _results(evs, "team_delegate")
    assert res and "dato-respaldo" in res[0], res
    assert "usó otro modelo" in res[0] and "principal" in res[0], res[0]
    assert "principal" in calls and "respaldo" in calls, calls   # el respaldo se llamó de verdad


def test_member_quota_chain_exhausted_no_director(env, monkeypatch):
    """Toda la cadena agotada por cuota → «falló», sin saltar al director (caro)."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    _put_team(client, h, [
        {"name": "Lector", "role": "Lee", "model": "local::principal", "tools": "none",
         "fallback": ["local::respaldo"]}])
    load_model(client, h)
    calls = _stub_streams(monkeypatch, {"principal": ("err", "429: quota exceeded"),
                                        "respaldo": ("err", "429: quota exceeded")})
    evs = _chat(client, h, "pregunta al lector por el dato")
    res = _results(evs, "team_delegate")
    assert res and "Lector falló" in res[0] and "quota" in res[0], res
    assert "dato-42" not in res[0]   # el director (local) NO se usó
    assert "respaldo" in calls, calls   # se intentó el respaldo antes de rendirse


def test_member_missing_model_without_fallback_uses_director(env, monkeypatch):
    """«Modelo inexistente» sin fallback configurado → sigue usando el director (comportamiento previo)."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    _put_team(client, h, [
        {"name": "Programador", "role": "Código", "model": "local::viejo", "tools": "none"}])
    load_model(client, h)
    calls = _stub_streams(monkeypatch, {"viejo": ("err", "404 model not found")})
    evs = _chat(client, h, "pregunta al programador por el dato")
    res = _results(evs, "team_delegate")
    assert res and "dato-42" in res[0], res   # el director (local) responde
    assert "usó" in res[0] and "viejo" in res[0], res[0]
    assert "viejo" in calls, calls   # el modelo inexistente se intentó primero
