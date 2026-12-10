"""Delegación jerárquica del equipo: un miembro «subdirector» (can_delegate) encarga trabajo a SUS
subordinados con el modelo de cada uno (nunca el del chat), con tope de profundidad y sin ciclos.
Y herramientas git de solo lectura + notas AGENTS.md/HANDOFF.md del proyecto.
"""
import os
import shutil
import subprocess

from g3g3ai import projects, team

from test_app import auth, env, load_model, sse  # noqa: F401  (fixture y ayudantes compartidos)
from test_team import _put_team, _chat, _results  # noqa: F401


def test_clean_filters_delegates():
    """delegates se normaliza: sin uno mismo, sin nombres que no son miembros y sin duplicados."""
    t = team.clean({"enabled": True, "members": [
        {"name": "Sub", "model": "x::y", "can_delegate": True, "write_mode": "diff",
         "delegates": ["Obrero", "Sub", "Fantasma", "obrero"]},
        {"name": "Obrero", "model": "x::z", "can_delegate": True, "write_mode": "diff", "delegates": ["Fantasma"]}]})
    sub, obr = t["members"]
    assert sub["can_delegate"] is True and sub["delegates"] == ["Obrero"]
    assert obr["can_delegate"] is False and obr["delegates"] == []  # sin subordinados válidos no delega
    assert sub["write_mode"] == "none"   # quien delega coordina: no escribe ni en copia
    assert obr["write_mode"] == "diff"
    assert team.MAX_DEPTH == 2


def test_names_gating(env):
    """Sin team_runner el contexto NO ofrece team_delegate; con runner (subdirector) sí."""
    client, cfg, home, tmp = env
    from g3g3ai.files import Files
    from g3g3ai.tools import ToolContext
    tc = ToolContext(Files(cfg), cfg)
    assert "team_delegate" not in tc.names()
    tc.team = {"enabled": True, "members": [{"name": "A"}]}
    assert "team_delegate" not in tc.names()          # equipo sin runner: no delega

    async def runner(m, task):
        return "ok"

    tc.team_runner = runner
    assert "team_delegate" in tc.names()


def _stub_delegation(monkeypatch):
    """El subdirector fake delega de verdad en el Lector con team_delegate; el Lector devuelve su dato."""
    from g3g3ai import server as S
    from g3g3ai.tools import tool_events
    orig = S.chat_stream
    calls: list[str] = []

    def fake(provider, name, msgs, opts, ctx=None):
        calls.append(name)
        if name == "sub":
            async def gen():
                sink: list[str] = []
                async for _ in tool_events(ctx, "team_delegate", {"member": "Lector", "task": "busca el dato"}, sink):
                    pass
                yield {"type": "content",
                       "text": f"subinforme runner={ctx.team_runner is not None} -> {sink[-1] if sink else 'SIN RESULTADO'}"}
            return gen()
        if name == "obr":
            async def gen():
                saw = "con-runner" if (ctx is not None and ctx.team_runner) else "sin-runner"
                yield {"type": "content", "text": f"dato-obrero {saw}"}
            return gen()
        return orig(provider, name, msgs, opts, ctx)

    monkeypatch.setattr(S, "chat_stream", fake)
    return calls


def test_subdirector_delega_en_su_obrero(env, monkeypatch):
    """Director → Subdirector (can_delegate) → Obrero: el dato del obrero llega al informe del director,
    el obrero (nivel 2) no tiene runner y el modelo usado es el de cada miembro, no el del chat."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    _put_team(client, h, [
        {"name": "Programador", "role": "Coordina y reparte", "model": "local::sub", "tools": "read",
         "can_delegate": True, "delegates": ["Lector"]},
        {"name": "Lector", "role": "Lee", "model": "local::obr", "tools": "none"}])
    load_model(client, h)
    calls = _stub_delegation(monkeypatch)
    evs = _chat(client, h, "pregunta al programador")
    res = _results(evs, "team_delegate")
    assert res, res
    assert "dato-obrero" in res[0] and "sin-runner" in res[0], res[0]   # el obrero trabajó y no delega a su vez
    assert "runner=True" in res[0], res[0]                               # el subdirector sí tenía runner
    assert calls.index("sub") < calls.index("obr"), calls


def test_notes_text(env):
    """AGENTS.md entero (acotado) y el principio de HANDOFF.md se inyectan desde la carpeta de trabajo."""
    client, cfg, home, tmp = env
    from g3g3ai.files import Files
    (home / "AGENTS.md").write_text("Convenciones del proyecto XYZ\n" + "a" * 7000, encoding="utf-8")
    (home / "HANDOFF.md").write_text("Entrada reciente del handoff\n" + "b" * 5000, encoding="utf-8")
    out = projects.notes_text(str(home), Files(cfg), 20000)
    assert "Convenciones del proyecto XYZ" in out and "Entrada reciente del handoff" in out
    assert "recortado" in out and len(out) < 12000          # topes: 6000 + 3000 (+ cabeceras)
    assert projects.notes_text(str(home / "no_existe"), Files(cfg), 20000) == ""


def _git(repo, *args):
    env2 = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env2)


def test_git_tools_solo_lectura(env, tmp_path):
    """git_status/diff/log/branch funcionan en un repo real, sin shell y sin modificar nada."""
    if not shutil.which("git"):
        import pytest
        pytest.skip("git no está instalado")
    client, cfg, home, tmp = env
    import asyncio
    from g3g3ai.files import Files
    from g3g3ai.tools import ToolContext
    repo = home / "repo"   # dentro de las carpetas del fixture (si no, workdir() se redirige a la raíz permitida)
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@t")   # identidad local del repo (sin esto, git_commit no puede commitear)
    _git(repo, "config", "user.name", "t")
    (repo / "a.txt").write_text("hola\n", encoding="utf-8")
    _git(repo, "add", "a.txt")
    _git(repo, "commit", "-qm", "inicial")
    (repo / "a.txt").write_text("hola2\n", encoding="utf-8")
    ctx = ToolContext(Files(cfg), cfg, workdir=str(repo))
    assert "git_status" in ctx.names() and "git_diff" in ctx.names()

    async def main():
        st = await ctx.run("git_status", {})
        df = await ctx.run("git_diff", {"path": str(repo / "a.txt")})
        lg = await ctx.run("git_log", {})
        br = await ctx.run("git_branch", {})
        fuera = await ctx.run("git_status", {"path": str(tmp_path)})
        staged = await ctx.run("git_stage", {"paths": [str(repo / "a.txt")]})
        st2 = await ctx.run("git_status", {})
        cm = await ctx.run("git_commit", {"message": "segundo cambio"})
        cm_vacio = await ctx.run("git_commit", {"message": "  "})
        lg2 = await ctx.run("git_log", {})
        st3 = await ctx.run("git_status", {})
        mal = await ctx.run("git_stage", {"paths": [str(tmp_path / "x.txt")]})
        return st, df, lg, br, fuera, staged, st2, cm, cm_vacio, lg2, st3, mal

    st, df, lg, br, fuera, staged, st2, cm, cm_vacio, lg2, st3, mal = asyncio.run(main())
    assert "a.txt" in st and "Error" not in st, st
    assert "hola2" in df and "+hola2" in df, df
    assert "inicial" in lg, lg
    assert br.strip(), br
    assert "no es un repositorio" in fuera or "Acceso denegado" in fuera, fuera  # fuera de roots: ni se intenta
    assert "a.txt" in staged and "a.txt" in st2, (staged, st2)      # preparado: el índice lo marca
    assert "segundo cambio" in cm and "segundo cambio" in lg2, (cm, lg2)
    assert cm_vacio.startswith("Error"), cm_vacio                    # sin mensaje no hay commit
    assert "a.txt" not in st3, st3                                   # árbol limpio tras commitear
    assert "fuera del repositorio" in mal, mal                       # nada de fuera del repo


def test_obrero_escribe_en_copia_y_queda_propuesta(env, monkeypatch):
    """Un obrero con write_mode=diff escribe en la copia aislada con SU modelo; el repo real no se toca
    hasta que el Director aplica la propuesta con apply_patch (que comprueba conflictos)."""
    import re
    client, cfg, home, tmp = env
    h = auth(cfg)
    _put_team(client, h, [
        {"name": "Programador", "role": "Coordina", "model": "local::sub", "tools": "read",
         "can_delegate": True, "delegates": ["Obrero"]},
        {"name": "Obrero", "role": "Programa", "model": "local::obr", "tools": "none", "write_mode": "diff"}])
    load_model(client, h)
    from g3g3ai import server as S
    from g3g3ai.tools import tool_events
    orig = S.chat_stream

    def fake(provider, name, msgs, opts, ctx=None):
        if name == "sub":
            async def gen():
                sink: list[str] = []
                async for _ in tool_events(ctx, "team_delegate", {"member": "Obrero", "task": "crea nuevo.txt"}, sink):
                    pass
                yield {"type": "content", "text": sink[-1] if sink else "SIN RESULTADO"}
            return gen()
        if name == "obr":
            async def gen():
                sink: list[str] = []
                path = str(ctx.workdir() / "nuevo.txt")
                async for _ in tool_events(ctx, "write_file", {"path": path, "content": "hola obrero"}, sink):
                    pass
                yield {"type": "content", "text": f"escribí en la copia: {sink[-1] if sink else 'SIN RESULTADO'}"}
            return gen()
        return orig(provider, name, msgs, opts, ctx)

    monkeypatch.setattr(S, "chat_stream", fake)
    evs = _chat(client, h, "pregunta al programador")
    res = _results(evs, "team_delegate")
    assert res, res
    m = re.search(r"Propuesta ([A-Za-z0-9_-]+)", res[0])
    assert m and "nuevo.txt" in res[0], res[0]                 # propuesta con diff, no cambio aplicado
    assert not (home / "nuevo.txt").exists()                   # el repo real sigue intacto
    pid = m.group(1)
    cid = next(e["conversation_id"] for e in evs if e["type"] == "start")   # la propuesta vive en la conversación
    client.app.state.db.add_conv_allow(cid, "apply_patch")   # «siempre aquí» para aplicar (si no, pide permiso y bloquea el SSE del test)
    client.app.state.session_allow.setdefault(cid, set()).add("apply_patch")   # y en memoria (el turno 1 ya cargó el conjunto vacío)
    sse(client.post("/api/chat", headers=h, json={
        "message": f"aplica la propuesta {pid}", "conversation_id": cid, "use_tools": True}))
    assert (home / "nuevo.txt").read_text(encoding="utf-8") == "hola obrero"
