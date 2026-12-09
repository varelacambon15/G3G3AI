"""Publicar fuera del ordenador (git push, PR, paquetes) pide confirmación aunque esté en «Automático»,
salvo que el usuario desactive «Preguntar antes de publicar fuera de tu ordenador»."""
import asyncio

from tests.test_app import env  # noqa: F401  (fixture compartida)


def _run(cfg, cmd, answer="no"):
    from g3g3ai.files import Files
    from g3g3ai.tools import PENDING, ToolContext, resolve_approval, tool_events

    async def go():
        ctx = ToolContext(Files(cfg), cfg)
        evs, sink = [], []
        async for ev in tool_events(ctx, "run_command", {"command": cmd}, sink):
            evs.append(ev)
            if ev["type"] == "approval":
                resolve_approval(ev["id"], answer)
        return evs, sink[0]
    return asyncio.run(go())


def test_git_push_pregunta_en_automatico_salvo_que_se_desactive(env):  # noqa: F811
    client, cfg, home, tmp = env
    from g3g3ai.tools import publish_reason
    cfg.data.update(ai_commands="auto", agent_workdir=str(home))
    assert cfg["publish_confirm"] is True                    # por defecto, pregunta
    evs, res = _run(cfg, "git push origin main")
    ap = [e for e in evs if e["type"] == "approval"]
    assert ap and any("publica fuera" in w for w in ap[0].get("warnings", []))
    assert "deneg" in res.lower()
    # un comando normal sigue siendo automático
    evs, _ = _run(cfg, "git status")
    assert not any(e["type"] == "approval" for e in evs)
    # con la opción desactivada, git push va solo
    cfg.data.update(publish_confirm=False)
    evs, _ = _run(cfg, "git push origin main")
    assert not any(e["type"] == "approval" for e in evs)
    # detección
    assert publish_reason("run_command", {"command": "git -C repo push -f"})
    assert publish_reason("run_command", {"command": "npm publish"})
    assert not publish_reason("run_command", {"command": 'git commit -m "push x"'})
    assert publish_reason("github", {"action": "create_pr"}) and not publish_reason("github", {"action": "issues"})
