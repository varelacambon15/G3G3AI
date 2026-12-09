"""Lote 23: encargos 0.48.x (editar con ruta dada por el usuario, abrir archivos, rutas internas y barra de lectura).

- 9: un archivo cuya ruta aparece en el mensaje del usuario se edita con confirmación aunque su carpeta no sea
  modificable; las demás rutas siguen rechazadas y las protegidas siempre.
- 10: open_file abre con el programa predeterminado, sólo en las carpetas visibles y nunca ejecutables; pregunta
  la primera vez en cada conversación.
- 11: app_settings no muestra las rutas protegidas (incluyen rutas internas de G3).
- 12: lo traído con fetch_url se nombra en la barra de lectura («Leyendo N páginas web (X k tokens)»).
"""
from __future__ import annotations

import asyncio

from test_app import _ctx, env  # noqa: F401  (fixture)


# --- 9. Editar un archivo cuya ruta da el usuario en el mensaje ------------------------------------------------

def _prepara(cfg, tmp):
    """Descargas visible pero NO modificable; el resto de las carpetas de trabajo, igual que en el env."""
    descargas = tmp / "descargas"
    descargas.mkdir(exist_ok=True)
    cfg.data.update(file_roots=[str(tmp / "home"), str(descargas)], write_roots=[str(tmp / "home")],
                    ai_write="auto", commands_trusted=False, full_control=False)
    return descargas


def test_editar_con_ruta_en_el_mensaje_pide_y_permite(env):
    client, cfg, home, tmp = env
    from g3g3ai.tools import PENDING, resolve_approval, tool_events
    descargas = _prepara(cfg, tmp)
    f = descargas / "notas.txt"
    f.write_text("precio: 10\n", encoding="utf-8")

    ctx = _ctx(cfg, agent=True)
    asyncio.run(ctx.run("read_file", {"path": str(f)}))   # hay que haberlo leído para poder editarlo
    ctx.focus = f"actualízame {f}"                        # la ruta aparece literalmente en el mensaje

    async def go():
        evs, sink = [], []

        async def ok():
            while not PENDING:
                await asyncio.sleep(0.01)
            resolve_approval(next(iter(PENDING)), "yes")

        t = asyncio.create_task(ok())
        async for ev in tool_events(ctx, "edit_file",
                                    {"path": str(f), "old_text": "precio: 10", "new_text": "precio: 12"}, sink):
            evs.append(ev)
        t.cancel()
        return evs

    evs = asyncio.run(go())
    ap = next(e for e in evs if e["type"] == "approval")
    assert any("Vas a permitir editar" in w and "fuera de tus carpetas de trabajo" in w for w in ap["warnings"])
    assert "-precio: 10" in (ap.get("diff") or "")
    assert "precio: 12" in f.read_text(encoding="utf-8")
    assert any(e["type"] == "tool_result" and e["name"] == "edit_file" for e in evs)


def test_ruta_no_mencionada_sigue_rechazada(env):
    client, cfg, home, tmp = env
    descargas = _prepara(cfg, tmp)
    f = descargas / "notas.txt"
    f.write_text("precio: 10\n", encoding="utf-8")

    ctx = _ctx(cfg, agent=True)
    asyncio.run(ctx.run("read_file", {"path": str(f)}))
    ctx.focus = "actualiza el archivo que te dije"   # la ruta NO aparece en el mensaje

    error, _, _ = ctx.precheck("edit_file", {"path": str(f), "old_text": "precio: 10", "new_text": "x"})
    assert error and "sólo puede modificar archivos" in error
    assert ctx.mode("edit_file", {"path": str(f)}) == "auto"   # sin la excepción, el modo no cambia


def test_ruta_protegida_se_rechaza_aunque_se_mencione(env):
    client, cfg, home, tmp = env
    descargas = _prepara(cfg, tmp)
    secreto = descargas / "claves.env"
    secreto.write_text("api_key=xxx\n", encoding="utf-8")
    cfg.data.update(blocked_paths=[str(secreto)])

    ctx = _ctx(cfg, agent=True)
    ctx.focus = f"edita {secreto} y añade una clave"   # mencionada expresamente

    error, _, _ = ctx.precheck("edit_file", {"path": str(secreto), "old_text": "api_key=xxx", "new_text": "y"})
    assert error   # protegida: rechazada siempre, se mencione o no en el mensaje


# --- 10. Abrir un archivo o programa ---------------------------------------------------------------------------

def test_open_file_pregunta_la_primera_vez_y_no_abre_ejecutables(env, monkeypatch):
    client, cfg, home, tmp = env
    from g3g3ai.tools import PENDING, resolve_approval, tool_events
    cfg.data.update(ai_write="off")   # open_file no depende de ai_write
    abiertos: list[str] = []
    monkeypatch.setattr("g3g3ai.tools.ToolContext._open_default", lambda self, p: abiertos.append(str(p)))
    ctx = _ctx(cfg, agent=True)
    plano = home / "notas.txt"
    plano.write_text("hola\n", encoding="utf-8")

    async def abrir(path):
        evs, sink = [], []

        async def ok():
            while not PENDING:
                await asyncio.sleep(0.01)
            resolve_approval(next(iter(PENDING)), "yes")

        t = asyncio.create_task(ok())
        async for ev in tool_events(ctx, "open_file", {"path": str(path)}, sink):
            evs.append(ev)
        t.cancel()
        return evs

    # La primera vez pide confirmación y, aprobada, abre
    evs = asyncio.run(abrir(plano))
    assert any(e["type"] == "approval" and e["name"] == "open_file" for e in evs)
    assert abiertos == [str(plano)]
    # La segunda vez ya no pregunta (mismo ctx = misma conversación, ya se aprobó)
    evs = asyncio.run(abrir(plano))
    assert not any(e["type"] == "approval" for e in evs) and len(abiertos) == 2
    # Programas e instaladores: con el permiso de comandos y SIEMPRE con confirmación (aunque ya se aprobara abrir)
    exe = home / "programa.exe"
    exe.write_bytes(b"MZ")
    evs = asyncio.run(abrir(exe))
    assert any(e["type"] == "approval" and e["name"] == "open_file" for e in evs)
    assert abiertos == [str(plano), str(plano), str(exe)]
    # con los comandos desactivados, no se abren
    ctx.cfg.data["ai_commands"] = "off"
    evs = asyncio.run(abrir(exe))
    res = next(e for e in evs if e["type"] == "tool_result")
    assert res["result"].startswith("Error") and "comandos" in res["result"]
    assert len(abiertos) == 3
    ctx.cfg.data["ai_commands"] = "ask"
    # Sólo carpetas visibles
    fuera = tmp / "fuera.txt"
    fuera.write_text("x", encoding="utf-8")
    evs = asyncio.run(abrir(fuera))
    res = next(e for e in evs if e["type"] == "tool_result")
    assert res["result"].startswith("Error")


def test_open_file_va_en_las_herramientas_fijas_del_agente(env):
    """open_file se ofrece siempre en modo agente, sin depender del mensaje (caché de prefijo local estable)."""
    client, cfg, home, tmp = env
    ctx = _ctx(cfg, agent=True)
    primera = ctx.names()
    assert "open_file" in primera
    assert ctx.names() == primera   # la lista no cambia entre llamadas


# --- 11. La IA no ve rutas internas de G3 ----------------------------------------------------------------------

def test_app_settings_no_muestra_rutas_internas(env):
    client, cfg, home, tmp = env
    ctx = _ctx(cfg, agent=True)
    out = asyncio.run(ctx.run("app_settings", {"action": "get"}))
    assert "blocked_paths" in out        # la clave se sigue listando (con cuántas rutas hay)
    assert "g3g3ai.db" not in out        # ni la base de datos de G3…
    assert str(tmp / "cfg") not in out   # …ni la carpeta de configuración


# --- 12. La barra de lectura nombra lo traído con fetch_url ----------------------------------------------------

def test_la_barra_de_lectura_nombra_las_paginas(env):
    client, cfg, home, tmp = env
    from g3g3ai.providers import _read_what
    ctx = _ctx(cfg, agent=True)
    assert _read_what(ctx) == "" and _read_what(None) == ""   # sin páginas: «Leyendo el contexto» de siempre
    ctx.read_pages, ctx.read_chars = 4, 20_000
    assert _read_what(ctx) == "4 páginas web (5 k tokens)"
    ctx.read_pages, ctx.read_chars = 1, 3_500
    assert _read_what(ctx) == "1 página web (1 k tokens)"
