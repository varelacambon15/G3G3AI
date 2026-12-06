"""Fiabilidad y comodidad de las tareas programadas (lote 4).

Historial persistente (task_runs), timeout total, reinicio a mitad de ejecución, ejecuciones perdidas con
ventana de recuperación, reintentos de errores transitorios de la API, denegaciones recogidas por el servidor,
retención de conversaciones, variables del encargo, intervalo mínimo y tareas creadas por la IA.

Reutiliza las fixtures y patrones de tests/test_app.py (env, auth, load_model).
"""
from __future__ import annotations

import asyncio
import json
import threading
import time
from pathlib import Path

import pytest

from test_app import auth, env, load_model, sse   # noqa: F401  (env es la fixture compartida)


def wait_run(client, h, tid, n=1, timeout=30):
    """Espera a que la tarea tenga al menos n ejecuciones y la más reciente no esté en curso."""
    for _ in range(int(timeout * 10)):
        tasks = client.get("/api/tasks", headers=h).json()["tasks"]
        t = next(x for x in tasks if x["id"] == tid)
        if len(t["runs"]) >= n and t["runs"][0]["status"] != "running":
            return t["runs"][0]
        time.sleep(0.1)
    raise AssertionError("la tarea no terminó a tiempo")


def test_catch_up_within_and_outside_window(env):
    """Una ejecución vencida se recupera dentro de su ventana (daily 12 h, interval un intervalo, once 24 h)
    y fuera de ella se registra «skipped»: «El equipo estaba apagado (tocaba a las HH:MM)». Nunca dos veces."""
    client, cfg, home, tmp = env
    from g3g3ai import tasks as TK
    store = TK.TaskStore(client.app.state.db)
    ran: list[str] = []

    async def runner(task):
        ran.append(task["id"])
        return {"status": "ok", "conv": None, "summary": "hecho"}

    sched = TK.Scheduler(store, runner)
    now = time.time()

    def make(name, schedule, age):
        t = store.create(name, "p", schedule, None, None, None, "plan")
        # se simula el reloj: la tarea venció hace «age» segundos (en las «once», también su fecha programada)
        if schedule["kind"] == "once":
            store.db._q("UPDATE tasks SET schedule=? WHERE id=?",
                        (json.dumps({"kind": "once", "at": now - age}), t["id"]))
        store.db._q("UPDATE tasks SET next_run=? WHERE id=?", (now - age, t["id"]))
        return store.get(t["id"])

    async def main():
        daily = make("daily-dentro", {"kind": "daily", "time": "03:00"}, 3 * 3600)        # dentro de 12 h
        daily_far = make("daily-fuera", {"kind": "daily", "time": "03:00"}, 13 * 3600)    # fuera
        iv = make("iv-dentro", {"kind": "interval", "minutes": 30}, 20 * 60)             # dentro de un intervalo
        iv_far = make("iv-fuera", {"kind": "interval", "minutes": 30}, 40 * 60)          # fuera
        once = make("once-dentro", {"kind": "once", "at": now + 3600}, 20 * 3600)          # dentro de 24 h
        once_far = make("once-fuera", {"kind": "once", "at": now + 3600}, 25 * 3600)       # fuera
        for t in (daily, daily_far, iv, iv_far, once, once_far):
            await sched.run_now(t, now=now)
        return daily, daily_far, iv, iv_far, once, once_far

    daily, daily_far, iv, iv_far, once, once_far = asyncio.run(main())
    assert len(ran) == 3                                     # sólo las tres dentro de ventana, una vez cada una
    for t in (daily, iv, once):
        assert store.runs(t["id"])[0]["status"] == "ok"
    # diarias y «una vez» perdidas: «skipped» informativo (seen=1, no es un fallo que cuente en el punto rojo)
    for t in (daily_far, once_far):
        r = store.runs(t["id"])[0]
        assert r["status"] == "skipped"
        assert "El equipo estaba apagado" in r["summary"] and "tocaba a las" in r["summary"]
        assert r["seen"] == 1
    # las perdidas de un intervalo no se registran ni como fallo ni como aviso: sólo se recalcula el hueco
    assert store.runs(iv_far["id"]) == []
    # sin repetirse: la siguiente ejecución es futura (o no queda ninguna, en las «once»)
    for t in (daily, daily_far, iv, iv_far, once, once_far):
        g = store.get(t["id"])
        assert g["next_run"] is None or g["next_run"] > now


def test_same_task_never_overlaps(env):
    """Si le toca mientras la anterior sigue corriendo, se registra «skipped» («Se seguía ejecutando la anterior»)."""
    client, cfg, home, tmp = env
    from g3g3ai import tasks as TK
    store = TK.TaskStore(client.app.state.db)
    t = store.create("solape", "p", {"kind": "interval", "minutes": 30}, None, None, None, "plan")
    started = asyncio.Event()

    async def runner(task):
        started.set()
        await asyncio.sleep(0.3)
        return {"status": "ok", "conv": None, "summary": "lenta"}

    async def main():
        sched = TK.Scheduler(store, runner)
        first = asyncio.create_task(sched.run_now(t))
        await started.wait()
        await sched.run_now(store.get(t["id"]))               # vuelve a tocarle con la anterior en marcha
        await first

    asyncio.run(main())
    runs = store.runs(t["id"])
    assert [r["status"] for r in runs] == ["skipped", "ok"]   # la más reciente, primero
    assert "anterior" in runs[0]["summary"]


def test_once_finishes_as_terminada_and_resume_with_past_date_fails(env):
    client, cfg, home, tmp = env
    h = auth(cfg)
    from g3g3ai import tasks as TK
    store = client.app.state.task_store
    tid = client.post("/api/tasks", headers=h, json={
        "name": "una vez", "prompt": "hazlo",
        "schedule": {"kind": "once", "at": time.time() + 3600}}).json()["id"]

    async def main():
        async def runner(task):
            return {"status": "ok", "conv": None, "summary": "listo"}
        sched = TK.Scheduler(store, runner)
        await sched.run_now(store.get(tid), now=time.time() + 7200)   # tarde, pero dentro de 24 h

    asyncio.run(main())
    t = store.get(tid)
    assert t["next_run"] is None and t["enabled"] is True      # «Terminada», no «pausada»
    assert t["last_status"].startswith("Terminada")
    # se simula que su fecha pasa: reanudar ya no vale, hay que editarla
    store.db._q("UPDATE tasks SET schedule=? WHERE id=?",
                (json.dumps({"kind": "once", "at": time.time() - 10}), tid))
    assert client.patch(f"/api/tasks/{tid}", headers=h, json={"enabled": False}).json()["enabled"] is False
    r = client.patch(f"/api/tasks/{tid}", headers=h, json={"enabled": True})
    assert r.status_code == 400 and "Esa fecha ya pasó: edítala" in r.json()["detail"]


def test_update_with_past_date_and_normalization(env):
    client, cfg, home, tmp = env
    h = auth(cfg)
    tid = client.post("/api/tasks", headers=h, json={
        "name": "x", "prompt": "y", "schedule": {"kind": "daily", "time": "08:00"}}).json()["id"]
    r = client.patch(f"/api/tasks/{tid}", headers=h, json={"schedule": {"kind": "once", "at": time.time() - 100}})
    assert r.status_code == 400 and "Esa fecha ya pasó" in r.json()["detail"]
    # update() normaliza mode y level (igual que create())
    t = client.patch(f"/api/tasks/{tid}", headers=h, json={"mode": "loquesea", "level": "loquesea"}).json()
    assert t["mode"] == "plan" and t["level"] is None
    t = client.patch(f"/api/tasks/{tid}", headers=h, json={"mode": "edits", "level": "auto"}).json()
    assert t["mode"] == "edits" and t["level"] == "auto"


def test_manual_run_does_not_touch_schedule(env):
    """«Ejecutar ahora» (manual) no toca next_run ni enabled, y queda marcada como manual en el historial."""
    client, cfg, home, tmp = env
    from g3g3ai import tasks as TK
    store = client.app.state.task_store
    t = store.create("manual", "p", {"kind": "interval", "minutes": 30}, None, None, None, "plan")
    nxt = t["next_run"]

    async def main():
        async def runner(task):
            return {"status": "ok", "conv": None, "summary": "a mano"}
        sched = TK.Scheduler(store, runner)
        await sched.run_now(t, manual=True, now=time.time() + 3600)

    asyncio.run(main())
    t2 = store.get(t["id"])
    assert t2["next_run"] == nxt and t2["enabled"] is True
    r = store.runs(t["id"])[0]
    assert r["manual"] is True and r["status"] == "ok"


def test_timeout_marks_timeout(env):
    """El tiempo máximo (timeout_min) se aplica con asyncio.wait_for sobre la ejecución completa."""
    client, cfg, home, tmp = env
    from g3g3ai import tasks as TK
    store = client.app.state.task_store
    t = store.create("lenta", "p", {"kind": "interval", "minutes": 30}, None, None, None, "plan",
                     timeout_min=0.02)     # 1,2 s

    async def main():
        async def runner(task):
            await asyncio.sleep(10)
            return {"status": "ok", "conv": None, "summary": "nunca"}
        sched = TK.Scheduler(store, runner)
        await sched.run_now(t, manual=True)

    asyncio.run(main())
    r = store.runs(t["id"])[0]
    assert r["status"] == "timeout" and "Tiempo agotado" in r["summary"]


def test_running_row_on_startup_becomes_interrupted(env):
    """Al arrancar, la fila «running» que dejó un cierre pasa a «interrupted» y no se repite sola."""
    client, cfg, home, tmp = env
    from g3g3ai import tasks as TK
    db = client.app.state.db
    store = TK.TaskStore(db)
    t = store.create("reinicio", "p", {"kind": "interval", "minutes": 30}, None, None, None, "plan")
    store.start_run(t)
    assert store.runs(t["id"])[0]["status"] == "running"
    store2 = TK.TaskStore(db)                                  # arranca la aplicación otra vez
    r = store2.runs(t["id"])[0]
    assert r["status"] == "interrupted" and "La aplicación se cerró" in r["summary"]
    assert store2.get(t["id"])["next_run"] > time.time()        # no se repite sola
    assert store2.unseen_failures() >= 1


def test_transient_errors_retry_and_variables(env, monkeypatch):
    """5xx/red: dos reintentos (2 y 10 min, con el retraso inyectado); si se agotan, «error». Las variables
    del encargo se sustituyen al ejecutar. (Los 429 se ven en test_429_exhausted_says_saturated.)"""
    client, cfg, home, tmp = env
    h = auth(cfg)
    from g3g3ai import tasks as TK
    calls: list[dict] = []

    async def fake_attempt(app, token, body, track=None, on_start=None):
        calls.append(dict(body))
        return {"code": 500, "conv": None, "text": "", "error": "HTTP 500 interno", "denied": [], "tools_ok": 0}

    monkeypatch.setattr(TK, "chat_attempt", fake_attempt)
    monkeypatch.setattr(TK, "RETRY_DELAYS", (0, 0))             # sin esperar de verdad
    tid = client.post("/api/tasks", headers=h, json={
        "name": "reintentos", "prompt": "Hoy es {fecha}", "schedule": {"kind": "daily", "time": "08:00"}}).json()["id"]
    assert client.post(f"/api/tasks/{tid}/run", headers=h).status_code == 200
    run = wait_run(client, h, tid)
    assert run["status"] == "error" and "Falló" in run["summary"]
    assert len(calls) == 3                                      # 1 intento + 2 reintentos
    assert calls[0]["message"] == f"Hoy es {time.strftime('%d/%m/%Y')}"   # {fecha} sustituida


def test_quota_message_fails_without_retry(env, monkeypatch):
    client, cfg, home, tmp = env
    h = auth(cfg)
    from g3g3ai import tasks as TK
    calls: list[int] = []

    async def fake_quota(app, token, body, track=None, on_start=None):
        calls.append(1)
        return {"code": 400, "conv": None, "text": "", "error": "Has agotado la cuota de este mes",
                "denied": [], "tools_ok": 0}

    monkeypatch.setattr(TK, "chat_attempt", fake_quota)
    monkeypatch.setattr(TK, "RETRY_DELAYS", (0, 0))
    tid = client.post("/api/tasks", headers=h, json={
        "name": "cuota", "prompt": "y", "schedule": {"kind": "daily", "time": "08:00"}}).json()["id"]
    assert client.post(f"/api/tasks/{tid}/run", headers=h).status_code == 200
    run = wait_run(client, h, tid)
    assert run["status"] == "error" and "Cuota agotada del proveedor" in run["summary"]
    assert len(calls) == 1                                      # la cuota no se reintenta


def test_error_with_partial_text_is_error(env, monkeypatch):
    """Un error con texto parcial es «error», nunca «Terminada»."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    from g3g3ai import tasks as TK

    async def fake_partial(app, token, body, track=None, on_start=None):
        return {"code": 200, "conv": None, "text": "iba por la mitad", "error": "se cortó la conexión",
                "denied": [], "tools_ok": 0}

    monkeypatch.setattr(TK, "chat_attempt", fake_partial)
    monkeypatch.setattr(TK, "RETRY_DELAYS", (0,))
    tid = client.post("/api/tasks", headers=h, json={
        "name": "parcial", "prompt": "y", "schedule": {"kind": "daily", "time": "08:00"}}).json()["id"]
    assert client.post(f"/api/tasks/{tid}/run", headers=h).status_code == 200
    run = wait_run(client, h, tid)
    assert run["status"] == "error"
    assert not client.get("/api/tasks", headers=h).json()["tasks"][0]["last_status"].startswith("Terminada")


def test_denials_are_collected_counted_and_reported(env):
    """El contexto sin supervisión cuenta y guarda las acciones denegadas; van al final del resultado y a
    task_runs.denied_*. Estado «denied» si no se completó nada por ello; «ok» con aviso si no."""
    client, cfg, home, tmp = env
    from g3g3ai import tasks as TK
    from g3g3ai.files import Files
    from g3g3ai.tools import ToolContext, tool_events
    ctx = ToolContext(Files(cfg), cfg, agent=True)
    ctx.unattended = True
    ctx.task_level = "manual"

    async def go():
        out = []
        async for ev in tool_events(ctx, "run_command", {"command": "git push"}, []):
            out.append(ev)
        return out

    evs = asyncio.run(go())
    res = [e for e in evs if e["type"] == "tool_result"]
    assert res and "Denegado" in res[0]["result"]
    assert ctx.denied == [{"tool": "run_command", "summary": "git push"}]
    note = TK.denied_note(ctx.denied)
    assert note.startswith("⚠ 1 acciones necesitaban permiso") and "run_command" in note
    assert TK.run_outcome("", None, 1, 0) == "denied"
    assert TK.run_outcome("Hecho.", None, 1, 2) == "ok"
    assert TK.run_outcome("texto parcial", "boom", 0, 0) == "error"
    # …y queda en task_runs
    store = client.app.state.task_store
    t = store.create("denegadas", "p", {"kind": "interval", "minutes": 30}, None, None, None, "plan")
    rid = store.start_run(t, manual=True)
    store.finish_run(rid, {"status": "ok", "summary": "hecho con avisos", "denied_count": 1,
                           "denied_detail": "run_command: git push"}, task=t)
    r = store.runs(t["id"])[0]
    assert r["denied_count"] == 1 and "git push" in r["denied_detail"]


def test_conversation_retention(env):
    """Las conversaciones 🕒 de una tarea se limitan a las últimas keep_runs (por defecto 20); las antiguas se
    borran con su tombstone, como al borrar una conversación."""
    client, cfg, home, tmp = env
    from g3g3ai import tasks as TK
    db = client.app.state.db
    store = TK.TaskStore(db)
    t = store.create("retención", "p", {"kind": "interval", "minutes": 30}, None, None, None, "plan", keep_runs=2)
    convs = []
    for i in range(4):
        conv = db.create_conversation()
        rid = store.start_run(t, manual=True)
        store.finish_run(rid, {"status": "ok", "conv": conv["id"], "summary": f"run {i}"},
                         task=store.get(t["id"]))
        convs.append(conv["id"])
    assert db.get_conversation(convs[0]) is None and db.get_conversation(convs[1]) is None
    assert db.get_conversation(convs[2]) is not None and db.get_conversation(convs[3]) is not None
    tombs = {r[0] for r in db._q("SELECT uid FROM tombstones WHERE kind='conversation'").fetchall()}
    assert {convs[0], convs[1]} <= tombs
    # el historial de ejecuciones se conserva (hasta 50 por tarea), aunque su conversación se haya borrado
    runs = store.runs(t["id"], 50)
    assert len(runs) == 4 and runs[-1]["conv_id"] is None


def test_prompt_variables(env):
    from g3g3ai import tasks as TK
    now = time.mktime((2026, 12, 7, 9, 30, 0, 0, 0, -1))   # lunes 7 de diciembre de 2026, 09:30
    out = TK.render_prompt("{fecha} {ayer} {hora} {dia_semana} {semana} {mes}", now)
    assert out == "07/12/2026 06/12/2026 09:30 lunes 50 diciembre"
    assert TK.render_prompt("sin variables", now) == "sin variables"


def test_interval_minimum_is_5_minutes(env):
    client, cfg, home, tmp = env
    h = auth(cfg)
    from g3g3ai import tasks as TK
    with pytest.raises(TK.TaskError):
        TK.validate_schedule({"kind": "interval", "minutes": 3})
    assert TK.validate_schedule({"kind": "interval", "minutes": 5}) == {"kind": "interval", "minutes": 5}
    r = client.post("/api/tasks", headers=h, json={
        "name": "x", "prompt": "y", "schedule": {"kind": "interval", "minutes": 3}})
    assert r.status_code == 400 and "5 minutos" in r.json()["detail"]


def test_interval_with_weekdays_and_window(env):
    """Los intervalos admiten «solo de lunes a viernes» y ventana horaria: los huecos fuera se saltan."""
    from g3g3ai import tasks as TK
    sch = TK.validate_schedule({"kind": "interval", "minutes": 30, "days": [0, 1, 2, 3, 4],
                                "window": {"from": "08:00", "to": "20:00"}})
    assert TK.describe(sch) == "cada 30 min, de lunes a viernes, de 08:00 a 20:00"
    # un sábado por la noche: el siguiente hueco es el lunes a las 08:00
    saturday = time.mktime((2026, 12, 5, 22, 0, 0, 0, 0, -1))
    nxt = TK.next_run(sch, saturday)
    lt = time.localtime(nxt)
    assert lt.tm_wday == 0 and (lt.tm_hour, lt.tm_min) == (8, 0)


def test_ai_created_tasks_need_approval_and_min_interval(env):
    """Las tareas creadas con la herramienta de la IA siempre piden aprobación (aviso fuerte) y nacen con
    intervalo ≥ 15 min, sobre todo con nivel auto o editando archivos."""
    client, cfg, home, tmp = env
    from g3g3ai.files import Files
    from g3g3ai.tools import ToolContext
    ctx = ToolContext(Files(cfg), cfg, agent=False)
    ctx.tasks = client.app.state.task_store
    args = {"action": "create", "name": "vigila", "prompt": "comprueba la web", "every_minutes": 5,
            "can_edit": True, "permissions": "auto"}
    err, strong, _ = ctx.precheck("scheduled_tasks", args)
    assert err is None and strong                 # aviso fuerte: siempre pide aprobación
    out = asyncio.run(ctx.run("scheduled_tasks", args))
    assert "Tarea creada" in out
    t = next(x for x in ctx.tasks.list() if x["name"] == "vigila")
    assert t["schedule"]["minutes"] >= 15
    assert t["level"] == "auto" and t["mode"] == "edits"


def test_unseen_failures_counter(env):
    """El contador de ejecuciones con error/saltadas/interrumpidas no vistas (junto a «Tareas») se limpia al
    abrir la sección."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    from g3g3ai import tasks as TK
    store = client.app.state.task_store
    t = store.create("avisos", "p", {"kind": "interval", "minutes": 30}, None, None, None, "plan")
    assert client.get("/api/tasks", headers=h).json()["unseen_failures"] == 0
    rid = store.start_run(t, manual=True)
    store.finish_run(rid, {"status": "error", "summary": "Falló: x"}, task=t)
    assert client.get("/api/tasks", headers=h).json()["unseen_failures"] == 1
    client.post("/api/tasks/seen", headers=h)
    assert client.get("/api/tasks", headers=h).json()["unseen_failures"] == 0
    # un «skipped» (p. ej. «El equipo estaba apagado») es informativo: no cuenta en el punto rojo
    rid = store.start_run(t, manual=True)
    store.finish_run(rid, {"status": "skipped", "summary": "El equipo estaba apagado"}, task=t)
    assert client.get("/api/tasks", headers=h).json()["unseen_failures"] == 0


# --- Correcciones del lote 4: cada punto con su test -------------------------------------------
def test_timeout_creates_the_conversation_before_and_keeps_it(env, monkeypatch):
    """Punto 1. La conversación 🕒 se crea ANTES de la petición y su id viaja en el cuerpo: al agotarse el
    tiempo la ejecución se puede parar de verdad y la fila «timeout» NO se queda con conv_id=NULL (con httpx
    0.28 el evento «start» llega tarde)."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    from g3g3ai import tasks as TK
    seen_bodies: list[dict] = []

    async def fake_hang(app, token, body, track=None, on_start=None):
        seen_bodies.append(dict(body))
        await asyncio.sleep(30)          # nunca termina: la tiene que parar el tiempo máximo
        return {}

    monkeypatch.setattr(TK, "chat_attempt", fake_hang)
    monkeypatch.setattr(TK, "task_timeout", lambda t: 0.5)       # 0,5 s en vez de los 6 mínimos, para no tardar
    tid = client.post("/api/tasks", headers=h, json={
        "name": "conversación", "prompt": "hazlo", "schedule": {"kind": "daily", "time": "08:00"},
        "timeout_min": 0.02}).json()["id"]
    assert client.post(f"/api/tasks/{tid}/run", headers=h).json() == {"ok": True}
    run = wait_run(client, h, tid)
    assert run["status"] == "timeout" and "Tiempo agotado" in run["summary"]
    assert run["conv_id"]                                        # antes: NULL
    conv = client.app.state.db.get_conversation(run["conv_id"])
    assert conv["title"].startswith("🕒 conversación")
    assert seen_bodies[0]["conversation_id"] == run["conv_id"]   # el id va en el cuerpo de la petición


def test_stop_hook_finishes_before_the_slot_is_released(env, monkeypatch):
    """Punto 1. Al agotarse el tiempo se para la ejecución (generación incluida) y se ESPERA su final real,
    con tope corto, antes de cerrar la fila y soltar el semáforo. Usa el gancho `stop_run` del planificador."""
    client, cfg, home, tmp = env
    from g3g3ai import tasks as TK
    from g3g3ai.db import DB
    store = TK.TaskStore(DB(tmp / "stop-hook.db"))
    t = store.create("lenta", "p", {"kind": "interval", "minutes": 30}, None, None, None, "plan")
    order: list[str] = []

    async def runner(task):
        await asyncio.sleep(30)          # hasta que el tiempo máximo la cancela
        return {"status": "ok", "summary": "nunca"}

    async def stop_run(task):
        await asyncio.sleep(0.3)         # la generación tarda en pararse
        order.append(f"parada:{task['id']}")

    async def main():
        sched = TK.Scheduler(store, runner, stop_run=stop_run)
        await sched.run_now(store.get(t["id"]))
        order.append("fin")

    monkeypatch.setattr(TK, "task_timeout", lambda task: 0.3)
    asyncio.run(main())
    assert [r["status"] for r in store.runs(t["id"])] == ["timeout"]
    assert order == [f"parada:{t['id']}", "fin"]   # la parada termina ANTES de que la ejecución cierre y suelte


def test_non_transient_errors_are_not_retried(env, monkeypatch):
    """Punto 2. Sólo se reintentan errores transitorios (429 sin mensaje de cuota, 5xx, timeouts/red):
    un error fatal no se reintenta nunca."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    from g3g3ai import tasks as TK
    calls: list[int] = []

    async def fake_fatal(app, token, body, track=None, on_start=None):
        calls.append(1)
        return {"code": 400, "conv": None, "text": "", "error": "petición no válida", "denied": [], "tools_ok": 0}

    monkeypatch.setattr(TK, "chat_attempt", fake_fatal)
    monkeypatch.setattr(TK, "RETRY_DELAYS", (0, 0))
    tid = client.post("/api/tasks", headers=h, json={
        "name": "fallo", "prompt": "y", "schedule": {"kind": "daily", "time": "08:00"}}).json()["id"]
    assert client.post(f"/api/tasks/{tid}/run", headers=h).json() == {"ok": True}
    run = wait_run(client, h, tid)
    assert run["status"] == "error" and "Falló" in run["summary"]
    assert len(calls) == 1                                       # antes se reintentaba cualquier error


def test_no_retry_once_effects_have_run(env, monkeypatch):
    """Punto 2. Si la ejecución ya llegó a ejecutar herramientas con efectos (escritura, comandos…), un error
    transitorio NO se reintenta (repetiría cambios) y el resultado lo dice."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    from g3g3ai import tasks as TK
    calls: list[int] = []

    async def fake_effects(app, token, body, track=None, on_start=None):
        calls.append(1)
        return {"code": 500, "conv": None, "text": "iba escribiendo", "error": "HTTP 500 interno",
                "denied": [], "tools_ok": 1, "effect_ok": 1, "effect_total": 1, "effect_denied": 0}

    monkeypatch.setattr(TK, "chat_attempt", fake_effects)
    monkeypatch.setattr(TK, "RETRY_DELAYS", (0, 0))
    tid = client.post("/api/tasks", headers=h, json={
        "name": "con cambios", "prompt": "y", "schedule": {"kind": "daily", "time": "08:00"}}).json()["id"]
    assert client.post(f"/api/tasks/{tid}/run", headers=h).json() == {"ok": True}
    run = wait_run(client, h, tid)
    assert run["status"] == "error"
    assert "No se reintenta porque ya había hecho cambios" in run["summary"]
    assert len(calls) == 1


def test_429_exhausted_says_saturated_and_quota_words_stay_quota(env, monkeypatch):
    """Punto 2. Un 429 agotado tras los reintentos es «El proveedor está saturado», no «Cuota agotada», salvo
    que el mensaje hable de cuota (cuota/limit/quota/insufficient): ahí es cuota y no se reintenta."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    from g3g3ai import tasks as TK
    calls: list[int] = []

    async def fake429(app, token, body, track=None, on_start=None):
        calls.append(1)
        return {"code": 429, "conv": None, "text": "", "error": "429 Too Many Requests", "denied": [], "tools_ok": 0}

    monkeypatch.setattr(TK, "chat_attempt", fake429)
    monkeypatch.setattr(TK, "RETRY_DELAYS", (0, 0))
    tid = client.post("/api/tasks", headers=h, json={
        "name": "saturado", "prompt": "y", "schedule": {"kind": "daily", "time": "08:00"}}).json()["id"]
    assert client.post(f"/api/tasks/{tid}/run", headers=h).json() == {"ok": True}
    run = wait_run(client, h, tid)
    assert run["status"] == "error" and "está saturado" in run["summary"]
    assert "Cuota agotada" not in run["summary"]
    assert len(calls) == 3                                       # los 429 sí se reintentan

    # …pero si el mensaje habla de cuota, es «Cuota agotada» y no se reintenta
    calls.clear()

    async def fake429_quota(app, token, body, track=None, on_start=None):
        calls.append(1)
        return {"code": 429, "conv": None, "text": "", "error": "429: insufficient quota for this month",
                "denied": [], "tools_ok": 0}

    monkeypatch.setattr(TK, "chat_attempt", fake429_quota)
    assert client.post(f"/api/tasks/{tid}/run", headers=h).json() == {"ok": True}
    run = wait_run(client, h, tid, n=2)
    assert run["status"] == "error" and "Cuota agotada del proveedor" in run["summary"]
    assert "cambia el modelo" in run["summary"].lower()
    assert len(calls) == 1


def test_denied_tool_names_unified_through_the_server(env):
    """Punto 3. El servidor emite las denegaciones con la MISMA clave que leen denied_note/denied_detail
    («tool»). Pasa por el servidor de verdad (evento done del chat), no llamando a denied_note a mano."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    from g3g3ai import tasks as TK
    load_model(client, h)
    evs = sse(client.post("/api/chat", headers=h, json={
        "message": "ejecuta un comando", "use_tools": True, "unattended": True,
        "task_level": "manual", "mode": "edits"}))
    done = [e for e in evs if e["type"] == "done"][-1]
    assert done.get("denied"), "no se recogió ninguna denegación"
    d = done["denied"][0]
    assert d.get("tool") == "run_command" and "name" not in d   # antes: {\"name\": …} y denied_note leía «tool»
    note = TK.denied_note(done["denied"])
    assert "run_command" in note and "?" not in note


def test_three_due_tasks_at_once_have_no_false_skips(env, monkeypatch):
    """Punto 4. Con 3+ tareas vencidas a la vez, la que espera turno no se registra «Saltada: Se seguía
    ejecutando la anterior»: se marca «en cola» avanzando next_run en cuanto se programa, antes del semáforo."""
    client, cfg, home, tmp = env
    from g3g3ai import tasks as TK
    from g3g3ai.db import DB
    monkeypatch.setattr(TK, "CHECK_EVERY", 0.2)
    store = TK.TaskStore(DB(tmp / "cola.db"))
    ids = []
    for i in range(3):
        t = store.create(f"t{i}", "p", {"kind": "daily", "time": "09:00"}, None, None, None, "plan")
        store.db._q("UPDATE tasks SET next_run=? WHERE id=?", (time.time() - 1, t["id"]))
        ids.append(t["id"])

    async def runner(task):
        await asyncio.sleep(0.6)         # más que el sondeo: sin la cola marcada, se registraría un «skipped» falso
        return {"status": "ok", "conv": None, "summary": "hecho"}

    async def main():
        sched = TK.Scheduler(store, runner)
        sched.start()
        deadline = time.time() + 10
        while time.time() < deadline and not all(any(r["status"] == "ok" for r in store.runs(tid)) for tid in ids):
            await asyncio.sleep(0.1)
        sched.stop()
        await asyncio.gather(*list(sched._spawned), return_exceptions=True)

    asyncio.run(main())
    for tid in ids:
        assert [r["status"] for r in store.runs(tid)] == ["ok"]   # una sola ejecución, sin «skipped» falsos


def test_paused_or_deleted_while_queued_never_run(env, monkeypatch):
    """Punto 5. Pausar o borrar una tarea mientras espera turno la cancela: antes de ejecutar se vuelve a leer
    de la base de datos y, si ya no toca, no se ejecuta y NO se crean filas de una tarea borrada."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    from g3g3ai import tasks as TK
    calls: list[str] = []

    async def fake(app, token, body, track=None, on_start=None):
        name = body["message"]
        calls.append(name)
        if name in ("a", "b"):
            await asyncio.sleep(1.2)     # ocupan el semáforo mientras las otras dos esperan turno
        return {"code": 200, "conv": None, "text": "hecho", "error": None, "denied": [], "tools_ok": 0}

    monkeypatch.setattr(TK, "chat_attempt", fake)
    made = {n: client.post("/api/tasks", headers=h, json={
        "name": n, "prompt": n, "schedule": {"kind": "daily", "time": "08:00"}}).json()["id"]
            for n in ("a", "b", "c", "d")}
    for n in ("a", "b"):
        assert client.post(f"/api/tasks/{made[n]}/run", headers=h).json() == {"ok": True}
    for _ in range(100):                 # a y b están dentro, ocupando el semáforo
        if calls.count("a") and calls.count("b"):
            break
        time.sleep(0.05)
    assert client.post(f"/api/tasks/{made['c']}/run", headers=h).json() == {"ok": True}   # c queda en cola
    assert client.post(f"/api/tasks/{made['d']}/run", headers=h).json() == {"ok": True}   # d también
    assert client.delete(f"/api/tasks/{made['c']}", headers=h).status_code == 200         # …y c se borra
    assert client.patch(f"/api/tasks/{made['d']}", headers=h,
                        json={"enabled": False}).status_code == 200                       # …y d se pausa
    wait_run(client, h, made["a"])
    wait_run(client, h, made["b"])
    time.sleep(0.5)                      # margen para que c y d hubieran podido empezar (no deben hacerlo)
    assert calls == ["a", "b"]
    assert client.app.state.task_store.runs(made["d"]) == []   # ni fila de la pausada ni de la borrada


def test_retry_stops_if_the_task_is_paused_or_deleted(env, monkeypatch):
    """Punto 5. Antes de cada reintento se vuelve a leer la tarea: si la pausaron (o borraron) mientras se
    esperaba, se cancelan los reintentos pendientes."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    from g3g3ai import tasks as TK
    calls: list[int] = []

    async def fake(app, token, body, track=None, on_start=None):
        calls.append(1)
        return {"code": 500, "conv": None, "text": "", "error": "HTTP 500 interno", "denied": [], "tools_ok": 0}

    monkeypatch.setattr(TK, "chat_attempt", fake)
    monkeypatch.setattr(TK, "RETRY_DELAYS", (2.0,))
    tid = client.post("/api/tasks", headers=h, json={
        "name": "pausa", "prompt": "y", "schedule": {"kind": "daily", "time": "08:00"}}).json()["id"]
    assert client.post(f"/api/tasks/{tid}/run", headers=h).json() == {"ok": True}
    for _ in range(100):                 # primer intento hecho: ahora está en la espera del reintento
        if calls:
            break
        time.sleep(0.05)
    assert client.patch(f"/api/tasks/{tid}", headers=h, json={"enabled": False}).status_code == 200
    run = wait_run(client, h, tid)
    assert run["status"] == "skipped" and "se pausó" in run["summary"]
    assert len(calls) == 1               # el reintento pendiente se canceló


def test_semaphore_is_not_held_during_the_retry_wait(env, monkeypatch):
    """Punto 7. La espera de un reintento no retiene el semáforo: otra tarea se ejecuta mientras tanto (y el
    reintento lo vuelve a pedir al reanudar)."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    from g3g3ai import tasks as TK
    calls: list[str] = []

    async def fake(app, token, body, track=None, on_start=None):
        name = body["message"]
        calls.append(name)
        if name in ("a", "b"):
            return {"code": 500, "conv": None, "text": "", "error": "HTTP 500 interno", "denied": [], "tools_ok": 0}
        return {"code": 200, "conv": None, "text": "listo", "error": None, "denied": [], "tools_ok": 0}

    monkeypatch.setattr(TK, "chat_attempt", fake)
    monkeypatch.setattr(TK, "RETRY_DELAYS", (1.0,))
    made = {n: client.post("/api/tasks", headers=h, json={
        "name": n, "prompt": n, "schedule": {"kind": "daily", "time": "08:00"}}).json()["id"]
            for n in ("a", "b", "c")}
    for n in ("a", "b"):
        assert client.post(f"/api/tasks/{made[n]}/run", headers=h).json() == {"ok": True}
    for _ in range(100):                 # a y b están en la espera de su reintento (1 s)
        if calls.count("a") and calls.count("b"):
            break
        time.sleep(0.05)
    assert client.post(f"/api/tasks/{made['c']}/run", headers=h).json() == {"ok": True}
    wait_run(client, h, made["c"])
    wait_run(client, h, made["a"])
    wait_run(client, h, made["b"])
    rows = {n: client.app.state.task_store.runs(made[n])[0] for n in ("a", "b", "c")}
    assert rows["c"]["finished"] < rows["a"]["finished"]
    assert rows["c"]["finished"] < rows["b"]["finished"]   # c terminó antes: no esperó el semáforo retenido


def test_run_now_reports_already_running(env, monkeypatch):
    """Punto 8. «Ejecutar ahora» mientras la tarea ya corre responde {ok: false, error: «Ya se está
    ejecutando»} y la interfaz lo muestra, en vez de lanzar otra ejecución."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    from g3g3ai import tasks as TK
    release = threading.Event()
    calls: list[int] = []

    async def fake(app, token, body, track=None, on_start=None):
        calls.append(1)
        while not release.is_set():
            await asyncio.sleep(0.05)
        return {"code": 200, "conv": None, "text": "hecho", "error": None, "denied": [], "tools_ok": 0}

    monkeypatch.setattr(TK, "chat_attempt", fake)
    tid = client.post("/api/tasks", headers=h, json={
        "name": "ya", "prompt": "y", "schedule": {"kind": "daily", "time": "08:00"}}).json()["id"]
    assert client.post(f"/api/tasks/{tid}/run", headers=h).json() == {"ok": True}
    for _ in range(100):
        if calls:
            break
        time.sleep(0.05)
    r = client.post(f"/api/tasks/{tid}/run", headers=h)
    assert r.json() == {"ok": False, "error": "Ya se está ejecutando"}
    release.set()
    run = wait_run(client, h, tid)
    assert run["status"] == "ok" and len(calls) == 1
    # la interfaz muestra ese error en «Ejecutar ahora»
    js = (Path(__file__).parent.parent / "g3g3ai" / "static" / "js" / "panels.js").read_text(encoding="utf-8")
    assert "r.ok === false" in js and "r.error" in js


def test_manual_run_is_tracked_and_cancelled_by_stop(env):
    """Punto 8. «Ejecutar ahora» queda guardada en _spawned, para que stop() la cancele al cerrar la aplicación
    (antes era una tarea suelta que seguía corriendo)."""
    client, cfg, home, tmp = env
    from g3g3ai import tasks as TK
    from g3g3ai.db import DB
    store = TK.TaskStore(DB(tmp / "manual.db"))
    t = store.create("manual", "p", {"kind": "interval", "minutes": 30}, None, None, None, "plan")
    started, cancelled = asyncio.Event(), asyncio.Event()

    async def runner(task):
        started.set()
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return {"status": "ok", "summary": "nunca"}

    async def main():
        sched = TK.Scheduler(store, runner)
        sched.spawn_manual(t)
        await started.wait()
        assert sched._spawned                       # guardada: stop() la cancelará
        sched.stop()
        await asyncio.sleep(0.2)
        assert cancelled.is_set()

    asyncio.run(main())
    r = store.runs(t["id"])[0]
    assert r["status"] == "interrupted" and "Se canceló" in r["summary"]


def test_record_skip_prunes_conversations(env):
    """Punto 9. record_skip también poda las conversaciones 🕒 (prune_convs), como el resto de cierres."""
    client, cfg, home, tmp = env
    from g3g3ai import tasks as TK
    db = client.app.state.db
    store = TK.TaskStore(db)
    t = store.create("poda", "p", {"kind": "interval", "minutes": 30}, None, None, None, "plan", keep_runs=2)
    convs = []
    for _ in range(3):
        conv = db.create_conversation()
        rid = store.start_run(t, manual=True)
        db._q("UPDATE task_runs SET status='ok', finished=?, conv_id=? WHERE id=?", (time.time(), conv["id"], rid))
        convs.append(conv["id"])
    store.record_skip(store.get(t["id"]), "prueba de poda")
    assert db.get_conversation(convs[0]) is None     # la conversación más antigua se podó con el «skipped»
    assert db.get_conversation(convs[1]) is not None and db.get_conversation(convs[2]) is not None


def test_mark_interrupted_updates_the_task_status(env):
    """Punto 10. Al arrancar, la tarea de una ejecución interrumpida queda marcada con ese último estado
    (no sólo la fila del historial)."""
    client, cfg, home, tmp = env
    from g3g3ai import tasks as TK
    db = client.app.state.db
    store = TK.TaskStore(db)
    t = store.create("corte", "p", {"kind": "interval", "minutes": 30}, None, None, None, "plan")
    store.start_run(t)
    assert store.get(t["id"])["last_status"] is None
    store2 = TK.TaskStore(db)                        # arranca la aplicación otra vez
    last = store2.get(t["id"])["last_status"]
    assert last and "La aplicación se cerró" in last


def test_all_effect_denied_is_denied_even_with_text(env, monkeypatch):
    """Punto 11. Si TODAS las acciones con efecto que intentó fueron denegadas, el estado es «denied» aunque
    el modelo haya escrito texto (no pudo hacer nada de lo que tocaba)."""
    client, cfg, home, tmp = env
    h = auth(cfg)
    from g3g3ai import tasks as TK
    assert TK.run_outcome("Intento escribir el informe.", None, 1, 0, all_effect_denied=True) == "denied"
    assert TK.run_outcome("Hecho.", None, 1, 2, all_effect_denied=False) == "ok"

    async def fake(app, token, body, track=None, on_start=None):
        return {"code": 200, "conv": None, "text": "No he podido escribir el informe, lo siento.", "error": None,
                "denied": [{"tool": "write_file", "summary": "informe.md"}], "tools_ok": 0,
                "effect_ok": 0, "effect_total": 1, "effect_denied": 1}

    monkeypatch.setattr(TK, "chat_attempt", fake)
    tid = client.post("/api/tasks", headers=h, json={
        "name": "denegada", "prompt": "y", "schedule": {"kind": "daily", "time": "08:00"}}).json()["id"]
    assert client.post(f"/api/tasks/{tid}/run", headers=h).json() == {"ok": True}
    run = wait_run(client, h, tid)
    assert run["status"] == "denied" and run["denied_count"] == 1
    assert "write_file" in (run["denied_detail"] or "")


class FlakyDB:
    """Envuelve una base de datos y hace fallar las actualizaciones largas de task_runs las primeras N veces."""

    def __init__(self, real, failures: int):
        self._real, self.failures = real, failures

    def _q(self, sql, args=()):
        if self.failures and "UPDATE task_runs SET finished" in sql:
            self.failures -= 1
            raise RuntimeError("la base de datos se cayó")
        return self._real._q(sql, args)

    def __getattr__(self, name):
        return getattr(self._real, name)


def test_finish_run_is_robust_when_the_db_fails(env):
    """Punto 12. finish_run reintenta una vez si falla la base de datos, registra el error y nunca deja la
    fila en «running» (si el fallo persiste, la cierra de forma mínima)."""
    client, cfg, home, tmp = env
    from g3g3ai import tasks as TK
    store = TK.TaskStore(client.app.state.db)
    t = store.create("bd", "p", {"kind": "interval", "minutes": 30}, None, None, None, "plan")
    # un fallo puntual: el reintento cierra la ejecución bien
    rid = store.start_run(t, manual=True)
    store.db = FlakyDB(store.db, 1)
    store.finish_run(rid, {"status": "ok", "summary": "hecho"}, task=t)
    assert store.runs(t["id"])[0]["status"] == "ok"
    # fallo persistente: cierre mínimo, nunca «running»
    rid = store.start_run(t, manual=True)
    store.db = FlakyDB(store.db, 2)
    store.finish_run(rid, {"status": "ok", "summary": "hecho"}, task=t)
    r = store.runs(t["id"])[0]
    assert r["status"] != "running" and "No se pudo guardar" in (r["summary"] or "")


def test_task_form_js_guards(env):
    """Punto 13. La interfaz no deja guardar una diaria sin días marcados («Elige al menos un día») y al editar
    un intervalo con días distintos de L-V muestra los días reales en vez de marcar «Solo de lunes a viernes».
    Comprobación estática del script: la interfaz no usa build ni librerías, y no tiene pruebas de unidad."""
    js = (Path(__file__).parent.parent / "g3g3ai" / "static" / "js" / "panels.js").read_text(encoding="utf-8")
    assert 'toast("Elige al menos un día")' in js
    assert "Marca al menos un día" not in js
    # «Solo de lunes a viernes» sólo se marca si los días son exactamente L-V…
    assert "f.elements.weekdays.checked = !!(t.schedule.days && t.schedule.days.length)" not in js
    assert "weekdays.checked = isLV" in js
    # …y los días distintos se muestran tal cual (y se conservan al guardar)
    assert "Días: " in js and 'querySelector("#interval-days input")' in js
