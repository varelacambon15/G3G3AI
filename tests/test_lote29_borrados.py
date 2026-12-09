"""Encargo 37: borrar carpetas enteras pregunta SIEMPRE, también con «Control total» o en modo automático."""
import asyncio

from test_app import _ctx, env  # noqa: F401  (fixture)


def _aprobaciones(cfg, comando, **ajustes):
    from g3g3ai.tools import PENDING, resolve_approval, tool_events
    cfg.data.update(**ajustes)
    ctx = _ctx(cfg, agent=True)
    vistas = []

    async def correr():
        evs, sink = [], []

        async def responder():
            for _ in range(200):
                if PENDING:
                    vistas.append(True)
                    resolve_approval(next(iter(PENDING)), "no")
                    return
                await asyncio.sleep(0.01)

        t = asyncio.create_task(responder())
        async for ev in tool_events(ctx, "run_command", {"command": comando}, sink):
            evs.append(ev)
        t.cancel()
        return evs

    evs = asyncio.run(correr())
    return evs


def test_borrar_carpetas_pregunta_siempre_incluso_con_control_total(env):
    client, cfg, home, tmp = env
    for cmd in ('Remove-Item -Recurse -Force "C:\Proyectos\juego"', "rm -rf ./proyecto", "rd /s /q proyecto"):
        for ajustes in ({"full_control": True, "ai_commands": "auto"}, {"ai_commands": "auto"}):
            evs = _aprobaciones(cfg, cmd, **ajustes)
            aprob = [e for e in evs if e["type"] == "approval"]
            assert aprob, (cmd, ajustes)
            assert aprob[0]["can_always"] is False and aprob[0]["dangerous"] is True


def test_comandos_normales_no_pierden_su_comodidad_con_control_total(env):
    client, cfg, home, tmp = env
    evs = _aprobaciones(cfg, "git status", full_control=True, ai_commands="auto")
    assert not [e for e in evs if e["type"] == "approval"]
