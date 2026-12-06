"""Equipo de modelos: fiabilidad, acceso coherente, visibilidad y claridad (lote 7).

Cubre los fallos que se veían al delegar en un miembro: errores silenciosos, modelos que ya no existen,
esperas sin límite, carpetas que el director ve y el miembro no, correo privado, coste y propuestas.
"""
import asyncio
import json

from test_app import auth, env, load_model, sse  # noqa: F401  (fixture y ayudantes compartidos)


def _put_team(client, h, members):
    team = {"enabled": True, "members": members}
    r = client.put("/api/team", headers=h, json=team)
    assert r.status_code == 200, r.text
    return r.json()


def _chat(client, h, message):
    return sse(client.post("/api/chat", headers=h, json={"message": message, "use_tools": True}))


def _results(evs, name):
    return [e["result"] for e in evs if e["type"] == "tool_result" and e.get("name") == name]


def _stream_stub(monkeypatch, model, *, hang=False):
    """Sustituye chat_stream sólo para `model`: o falla al instante o se queda colgado (para probar el límite)."""
    from g3g3ai import server as S
    orig = S.chat_stream

    def fake(provider, name, msgs, opts, ctx=None):
        if name != model:
            return orig(provider, name, msgs, opts, ctx)
        if hang:
            async def slow():
                await asyncio.sleep(30)
                yield {"type": "content", "text": "demasiado tarde"}
            return slow()

        async def boom():
            raise RuntimeError("proveedor caído")
            yield  # pragma: no cover
        return boom()
    monkeypatch.setattr(S, "chat_stream", fake)


def test_member_failure_does_not_abort_parallel_peer(env, monkeypatch):
    """Un miembro que revienta devuelve un error legible y su compañero en paralelo termina igual."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    _put_team(client, h, [
        {"name": "Falla", "role": "Busca datos", "model": "local::modelo-malo", "tools": "none"},
        {"name": "Bien", "role": "Busca datos", "model": "local::local", "tools": "none"}])
    load_model(client, h)
    _stream_stub(monkeypatch, "modelo-malo")
    evs = _chat(client, h, "pregunta a los dos por el dato")
    results = _results(evs, "team_delegate")
    assert len(results) == 2, results
    assert any("Falla falló" in r and "proveedor caído" in r for r in results), results
    assert any("Informe de Bien" in r and "dato-42" in r for r in results), results
    assert any(e["type"] == "done" for e in evs)          # el turno termina


def test_member_with_unavailable_model_uses_director_and_says_so(env):
    """Si el modelo del miembro ya no está disponible, se usa el del director y se avisa en el informe."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    _put_team(client, h, [
        {"name": "Programador", "role": "Escribe código", "model": "deepseek::deepseek-chat", "tools": "none"}])
    load_model(client, h)
    evs = _chat(client, h, "pregunta al programador por el dato")
    res = _results(evs, "team_delegate")
    assert res and "dato-42" in res[0]
    assert "usó" in res[0] and "deepseek-chat" in res[0] and "no está activo" in res[0], res[0]


def test_member_timeout_is_reported(env, monkeypatch):
    """Un miembro que no responde a tiempo se cancela y se dice; el turno sigue."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    _put_team(client, h, [
        {"name": "Lento", "role": "Piensa mucho", "model": "local::lento", "tools": "none", "timeout_min": 1}])
    load_model(client, h)
    _stream_stub(monkeypatch, "lento", hang=True)
    orig_wait = asyncio.wait_for

    async def fast(aw, timeout):
        # sólo acorta el límite del miembro (1 min); el resto de esperas del servidor no cambian
        return await orig_wait(aw, 0.3 if timeout == 60 else timeout)
    monkeypatch.setattr(asyncio, "wait_for", fast)
    evs = _chat(client, h, "pregunta al lento por el dato")
    res = _results(evs, "team_delegate")
    assert res and "sin respuesta en 1 min" in res[0], res
    assert any(e["type"] == "done" for e in evs)


def test_member_reads_folder_granted_in_session(env):
    """Un miembro «read» hereda en sólo lectura las carpetas que ve el director en esa conversación."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    extra = tmp / "concedida"; extra.mkdir()
    f = extra / "dato.txt"; f.write_text("contenido-extra")
    cfg.set("file_roots", list(cfg["file_roots"]) + [str(extra)])   # lo que hace request_folder_access
    _put_team(client, h, [{"name": "Lector", "role": "Lee archivos", "model": "local::local", "tools": "read"}])
    load_model(client, h)
    evs = _chat(client, h, f"pregunta al lector {f}")
    res = _results(evs, "team_delegate")
    assert res and "contenido-extra" in res[0], res


def test_mail_member_can_read_but_never_send(env):
    """El miembro «mail» lee el correo sin pedir permiso (no hay nadie para aprobar) y no tiene forma de enviar."""
    from g3g3ai import tools as T
    client, cfg, home, tmp = env
    cfg.set("mail_enabled", True)
    ctx = T.ToolContext(T.Files(cfg), cfg, None, agent=True, web=True, state={}, perm_mode="plan")
    ctx.mail = object()
    ctx.unattended = True
    ctx.mail_read_ok = True
    ctx.compact_specs = True
    ctx.profile = "standard"
    names = ctx.names()
    assert "mail_search" in names and "mail_read" in names       # leer, sí
    assert ctx.mode("mail_search") == "auto" and ctx.mode("mail_read") == "auto"
    assert "mail_save_attachments" not in names                  # escribir/guardar, no
    assert not any("send" in n or "enviar" in n for n in names)  # no existe forma de enviar


def test_resolve_model_prefers_available_and_favorites():
    from g3g3ai import team as TM
    choices = ["go::glm-5.3-flash", "otro::glm-5.3-flash", "go::barato"]
    assert TM.resolve_model("glm-5.3-flash", choices) == "go::glm-5.3-flash"
    assert TM.resolve_model("glm-5.3-flash", choices, ["otro::glm-5.3-flash"]) == "otro::glm-5.3-flash"
    assert TM.resolve_model("OpenCode Go / barato", choices) == "go::barato"
    assert TM.resolve_model("local", choices) == "local::local"
    assert TM.resolve_model("", choices) is None
    assert TM.resolve_model("modelo-que-no-existe", choices) is None


def test_find_member_is_exact_before_prefix():
    from g3g3ai import team as TM
    t = {"members": [{"id": "a1", "name": "Ana"}, {"id": "a2", "name": "Anabel"}]}
    assert TM.find(t, "ana")["name"] == "Ana"            # exacto, no el primero que empieza por «ana»
    assert TM.find(t, "el ana")["name"] == "Ana"
    assert TM.find(t, "a") is None                       # una letra no casa con nadie
    assert TM.find(t, "a1")["name"] == "Ana"             # por id
    assert TM.find(t, "nadie") is None


def test_proposal_drops_unknown_models(env):
    from g3g3ai import team as TM
    prop, err = TM.proposal({"name": "Mixto", "members": [
        {"name": "Malo", "model": "no-existe", "role": "x"},
        {"name": "Bueno", "model": "local", "role": "y", "tools": "mail"}]}, ["local::local"])
    assert err is None and prop is not None
    assert [m["name"] for m in prop["members"]] == ["Bueno"]
    assert prop["members"][0]["tools"] == "mail"
    assert prop["dropped"] and "Malo" in prop["dropped"][0]


def test_from_proposal_with_unknown_project_saves_nothing(env):
    client, cfg, home, tmp = env
    h = auth(cfg)
    before = client.get("/api/teams", headers=h).json()["saved"]
    r = client.post("/api/teams/from-proposal", headers=h, json={
        "team": {"name": "Propuesto", "members": [{"name": "Uno", "model": "local::local", "tools": "none"}]},
        "project_id": "no-existe"})
    assert r.status_code == 404
    after = client.get("/api/teams", headers=h).json()["saved"]
    assert after == before and not any(t["name"] == "Propuesto" for t in after)


def test_member_usage_is_summed_into_the_turn(env):
    """Lo que gasta un miembro cuenta en el turno y queda en la fila del mensaje."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    _put_team(client, h, [{"name": "Investigador", "role": "Busca datos", "model": "local::local", "tools": "none"}])
    load_model(client, h)
    evs = _chat(client, h, "pregunta al equipo por el dato")
    mem = [e for e in evs if e["type"] == "member_usage"]
    assert mem and mem[0]["in"] > 0 and mem[0]["out"] > 0, mem
    used_in = sum(e.get("input") or 0 for e in evs if e["type"] == "usage")
    used_out = sum(e.get("output") or 0 for e in evs if e["type"] == "usage")
    done = next(e for e in evs if e["type"] == "done")
    cid = next(e for e in evs if e["type"] == "start")["conversation_id"]
    conv = client.get(f"/api/conversations/{cid}", headers=h).json()
    msg = next(m for m in conv["messages"] if m["id"] == done["message_id"])
    usage = msg["meta"]["usage"]
    assert usage["in"] == used_in + sum(e["in"] for e in mem)
    assert usage["out"] == used_out + sum(e["out"] for e in mem)


def test_delegate_edit_exception_does_not_abort_turn(env, monkeypatch):
    """Si un ayudante con copia falla, el otro sigue y la propuesta se puede aplicar."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    from g3g3ai import server as S
    orig = S.chat_stream

    def fake(provider, model, msgs, opts, ctx=None):
        task = str(msgs[-1].get("content") or "") if msgs else ""
        if task.startswith("edita_sub:uno"):
            async def boom():
                raise RuntimeError("sin cuota")
                yield  # pragma: no cover
            return boom()
        return orig(provider, model, msgs, opts, ctx)
    monkeypatch.setattr(S, "chat_stream", fake)
    load_model(client, h)
    evs = _chat(client, h, "reparte el trabajo entre ayudantes")
    results = _results(evs, "delegate_edit")
    assert len(results) == 2, results
    assert any(r.startswith("Error: el ayudante no pudo terminar") and "sin cuota" in r for r in results), results
    assert any("Propuesta" in r and "dos.txt" in r for r in results), results
    assert any(e["type"] == "done" for e in evs)
