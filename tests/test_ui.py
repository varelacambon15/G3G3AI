"""Prueba de la interfaz en un navegador real (Playwright): recorre las vistas, envía un mensaje y usa Code.

Se omite si Playwright o el navegador no están instalados (pip install playwright && playwright install chromium).
"""
from __future__ import annotations

import os
import socket
import sys
import threading
import time
from pathlib import Path

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture()
def live(tmp_path, monkeypatch):
    monkeypatch.setenv("G3G3AI_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("G3G3AI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("G3G3AI_NO_UPDATE_CHECK", "1")
    for m in [m for m in sys.modules if m.startswith("g3g3ai")]:
        del sys.modules[m]
    import uvicorn
    from g3g3ai.config import Config
    from g3g3ai.server import create_app

    home = tmp_path / "home"; home.mkdir()
    models = tmp_path / "models" / "org__repo"; models.mkdir(parents=True)
    (models / "tiny-Q4_K_M.gguf").write_bytes(b"GGUF" + b"\0" * 100)
    script = Path(__file__).parent / "fake_llama_server.py"
    if sys.platform == "win32":
        fake = tmp_path / "llama-server.bat"
        fake.write_text(f'@"{sys.executable}" "{script}" %*\r\n')
    else:
        fake = tmp_path / "llama-server"
        fake.write_text(f"#!/bin/sh\nexec {sys.executable} {script} \"$@\"\n")
        fake.chmod(0o755)
    cfg = Config(tmp_path / "cfg" / "config.json")
    cfg.data.update({"file_roots": [str(home)], "write_roots": [str(home)], "models_dir": str(tmp_path / "models"),
                     "llama_server_path": str(fake), "llama_port": free_port(), "autoload_last_model": False,
                     "onboarded": True})
    cfg.save()
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(create_app(cfg), host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.1)
    yield f"http://127.0.0.1:{port}", cfg
    server.should_exit = True
    t.join(timeout=10)


# La navegación agrupa las vistas (lote 17): Biblioteca, Automatizar y Configuración son secciones
# con pestañas; para pulsar una pestaña hay que abrir antes su grupo (si no, está oculta).
GROUP_VIEWS = {"files": "library", "prompts": "library", "profiles": "library",
               "tasks": "automate", "team": "automate",
               "models": "config", "connectors": "config", "settings": "config"}


def goto(page, view):
    if view in GROUP_VIEWS:
        page.click(f"[data-view={GROUP_VIEWS[view]}]")
    page.click(f"[data-view={view}]")


def launch(p, **kw):
    try:
        return p.chromium.launch(**kw)
    except Exception:  # noqa: BLE001  (sin el navegador de esta versión de Playwright)
        exe = os.environ.get("G3G3AI_CHROMIUM") or "/opt/pw-browsers/chromium"
        if os.path.exists(exe):
            return p.chromium.launch(executable_path=exe, **kw)
        pytest.skip("No hay navegador de Playwright instalado")


def test_ui_end_to_end(live):
    base, cfg = live
    errors: list[str] = []
    with playwright_sync.sync_playwright() as p:
        browser = launch(p)
        page = browser.new_context(viewport={"width": 1280, "height": 800}).new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{base}/?token={cfg['token']}")
        page.wait_for_selector("#input")

        # C1: los enlaces que escribe la IA llevan su URL de verdad (antes salía href="$2")
        link = page.evaluate("() => md('[ejemplo](https://x.y/z)')")
        assert 'href="https://x.y/z"' in link, link

        # 1) Todas las vistas se abren; el panel de Code sólo se ve en Code
        for view, marker in (("chat", "#messages"), ("code", "#code-panel"), ("models", "#view-models"),
                             ("tasks", "#task-form"), ("files", "#view-files"), ("settings", "#settings-form")):
            goto(page, view)
            page.wait_for_selector(marker, state="visible", timeout=5000)
            assert page.is_visible("#code-panel") == (view == "code"), view
        # Ajustes por pestañas (5): cada sección muestra sólo lo suyo
        page.click("#settings-tabs [data-stab=data]")
        page.wait_for_selector("#mail-box >> text=La IA puede buscar en mi correo", timeout=5000)   # Correo
        assert page.is_visible("#bk-export")                                      # Copia de seguridad
        assert not page.is_visible("#usage-box")                                  # Uso y coste vive en General
        page.click("#settings-tabs [data-stab=general]")
        page.wait_for_selector("#usage-box >> text=Este mes", timeout=5000)        # Uso y coste
        assert not page.is_visible("#mail-box")
        # En General no se ven opciones de otras pestañas: la temperatura vive en «Modelos y proveedores»
        # y el puerto en «Datos y dispositivos»
        assert not page.is_visible("#settings-form [name=temperature]") and not page.is_visible("#settings-form [name=port]")
        page.click("#settings-tabs [data-stab=models]")
        page.wait_for_selector("#settings-form [name=temperature]", timeout=5000)
        assert not page.is_visible("#settings-form [name=port]")
        # Buscador de ajustes: encuentra opciones de cualquier pestaña (también avanzadas), sin acentos
        page.fill("#settings-search", "puerto")
        assert page.is_visible("#settings-form [name=port]") and not page.is_visible("#settings-form [name=temperature]")
        page.fill("#settings-search", "temperatura")
        assert page.is_visible("#settings-form [name=temperature]") and page.is_visible("#settings-form [name=agent_temperature]")
        page.fill("#settings-search", "correo")
        assert page.is_visible("#mail-box") and not page.is_visible("#usage-box")
        page.fill("#settings-search", "copia de seguridad")
        assert page.is_visible("#bk-export")
        page.fill("#settings-search", "zzqqxx")
        assert page.is_visible("#settings-noresults")
        page.press("#settings-search", "Escape")
        assert page.input_value("#settings-search") == "" and page.is_visible("#settings-form [name=temperature]")
        # Los ajustes se guardan solos al cambiarlos
        page.fill("#settings-form [name=temperature]", "0.42")
        page.dispatch_event("#settings-form [name=temperature]", "change")
        page.wait_for_selector("#save-state[data-state=saved]", timeout=5000)
        assert page.evaluate("async () => (await (await fetch('/api/settings')).json()).temperature") == 0.42

        # 2) Cargar el modelo falso y mantener una conversación (con corte por longitud y continuación automática)
        page.evaluate("""async () => {
            const ms = await (await fetch('/api/models/local')).json();
            await fetch('/api/llama/load', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                            body: JSON.stringify({path: ms.find(m => !m.mmproj).path})});
        }""")
        for _ in range(60):
            if page.evaluate("async () => (await (await fetch('/api/llama/status')).json()).state") == "ready":
                break
            time.sleep(0.25)
        page.reload()
        page.wait_for_selector("#model-select option", state="attached")
        page.click("[data-view=chat]")
        page.fill("#input", "escribe un texto largo")
        page.click("#send-btn")
        page.wait_for_function("document.querySelector('#send-btn').dataset.state === 'idle'", timeout=15000)
        page.wait_for_selector(".msg.assistant .bubble >> text=primera parte, segunda parte.", timeout=5000)
        page.wait_for_selector("#ctx-meter:not(.hidden)", timeout=5000)           # medidor de contexto

        # 2a) Exportar la conversación (está en el menú «⋯» de la cabecera)
        page.click("#top-menu-btn")
        page.click("#top-export")
        with page.expect_download() as dl:
            page.click(".export-opt[data-fmt=md]")
        assert dl.value.suggested_filename.endswith(".md")
        assert "## Tú" in Path(dl.value.path()).read_text(encoding="utf-8")

        # 2c) Buscar dentro de las conversaciones: encuentra texto de la respuesta y abre el mensaje resaltado
        page.click("#new-chat")
        page.fill("#conv-search", "segunda parte")
        page.wait_for_selector("#conv-list .search-hit mark")
        page.click("#conv-list .search-hit")
        page.wait_for_selector("#messages .msg.assistant mark")
        page.fill("#conv-search", "")
        page.dispatch_event("#conv-search", "input")

        # 2d) Proyectos: crear, poner instrucciones y conversar dentro (la IA las recibe)
        page.click("[data-view=projects]")
        page.wait_for_selector("text=Crear el primero")
        page.click("text=Crear el primero")
        page.wait_for_selector(".ui-dialog[open] input")            # diálogo propio, no el del navegador
        page.fill(".ui-dialog[open] input", "Nóminas")
        page.press(".ui-dialog[open] input", "Enter")
        page.wait_for_selector(".ui-dialog", state="detached")
        page.wait_for_selector(".proj-name")
        page.fill(".proj-cols textarea", "Instrucción secreta PROJ-77")
        page.dispatch_event(".proj-cols textarea", "change")
        page.wait_for_selector("#toast >> text=Guardado")
        page.click(".proj-head .primary")
        page.wait_for_selector("#project-chip >> text=Nóminas")
        page.fill("#input", "eco del sistema")
        page.click("#send-btn")
        page.wait_for_selector(".msg.assistant .bubble >> text=PROJ-77", timeout=10000)
        page.click("#project-chip")
        page.wait_for_selector(".proj-conv >> text=eco del sistema")
        page.click("[data-view=chat]")

        # 2e) Piezas: la página y el diagrama salen como tarjetas y el último se abre al lado
        page.click("#new-chat")
        page.fill("#input", "haz una pagina")
        page.click("#send-btn")
        page.wait_for_selector(".art-card >> text=Calculadora de horas", timeout=10000)
        page.wait_for_selector("#artifact:not(.hidden) #artifact-title >> text=Diagrama de flujo", timeout=10000)
        assert page.inner_text("#artifact-vn") == "2 / 2"
        page.wait_for_function("document.querySelector('#artifact-frame').srcdoc.includes('<svg')", timeout=10000)
        page.click("#artifact-prev")
        page.wait_for_selector("#artifact-title >> text=Calculadora de horas")
        assert "Fila 17" in page.eval_on_selector("#artifact-frame", "f => f.srcdoc")
        page.click("#artifact-close")

        # 2f) Un error queda en la conversación con su causa (no sólo en un aviso que desaparece)
        page.click("#new-chat")
        page.fill("#input", "error a mitad")
        page.click("#send-btn")
        page.wait_for_selector("#chat-error >> text=upstream exploded", timeout=10000)
        assert page.is_visible("#chat-error >> text=Reintentar")

        # 2g) Paleta de comandos Ctrl+K: buscar y saltar
        page.keyboard.press("Control+k")
        page.wait_for_selector("#palette input")
        page.keyboard.type("ir a modelos")
        page.keyboard.press("Enter")
        page.wait_for_selector("#view-models.active")
        page.keyboard.press("Control+k")
        page.keyboard.type("segunda parte")
        page.wait_for_selector("#palette >> text=En los mensajes")
        page.keyboard.press("Escape")
        page.click("[data-view=chat]")

        # 2h) «Compartir con G3» desde Android: texto y archivos al cuadro, sin enviar
        page.evaluate("""() => window.g3Share({text: 'Mira esto', files: [{name: 'nota.txt', mime: 'text/plain', data: btoa('hola')}]})""")
        page.wait_for_selector("#attachments >> text=nota.txt", timeout=5000)
        assert page.input_value("#input") == "Mira esto"
        page.evaluate("() => { S.attachments = []; renderAttachments(); }")
        page.fill("#input", "")

        # 2i) Permisos desde el chat (menú «+», sección «Cómo trabaja»): Manual / Semi-auto / Auto
        page.click("#plus-btn")
        page.wait_for_selector("#perm-slot .perm-chip")
        page.click("#perm-slot .perm-chip")
        page.click('#perm-menu b >> text="Auto"')
        st = page.evaluate("async () => (await (await fetch('/api/settings')).json())")
        assert st["ai_commands"] == "auto" and st["ai_write"] == "auto"
        page.click("#plus-btn")                       # elegir en el menú de permisos cierra el «+»: se reabre
        page.wait_for_selector("#perm-slot .perm-chip.perm-auto")
        page.click("#plus-btn")                       # se cierra pulsando el mismo botón
        page.click("#plus-btn")
        page.click("#perm-slot .perm-chip")
        page.click('#perm-menu b >> text="Manual"')
        page.click("#plus-btn")
        page.wait_for_selector("#perm-slot .perm-chip.perm-manual")
        page.click("#plus-btn")                       # dejar el menú cerrado

        # 2j) Irse a otra conversación mientras responde y volver: la respuesta sigue a la vista
        page.click("#new-chat")
        page.fill("#input", "respuesta lenta")
        page.click("#send-btn")
        page.wait_for_selector(".msg.assistant >> text=respuesta", timeout=10000)
        slow_id = page.evaluate("S.convId")
        page.click("#conv-list .conv-item:not(.active)")                     # otra conversación
        page.wait_for_function(f"S.convId && S.convId !== '{slow_id}'")
        page.click(f"#conv-list .conv-item >> text=respuesta lenta")          # volver
        page.wait_for_function(f"S.convId === '{slow_id}'")
        page.wait_for_selector(".msg.assistant >> text=respuesta", timeout=3000)   # sigue ahí mientras escribe
        page.wait_for_function("document.querySelector('#send-btn').dataset.state === 'idle'", timeout=15000)
        page.wait_for_selector(".msg.assistant >> text=termina bien.", timeout=5000)

        # 2b) Selector de modelos con buscador
        page.click("#model-btn")
        page.wait_for_selector("#model-picker .mp-row")
        page.fill("#model-picker input", "zzzz-no-existe")
        page.wait_for_selector("#model-picker >> text=Ningún modelo coincide")
        page.fill("#model-picker input", "local")
        page.wait_for_selector("#model-picker .mp-row.hi")
        page.keyboard.press("Enter")
        assert not page.is_visible("#model-picker")
        assert page.input_value("#model-select").startswith("local::")   # algún modelo de «En este equipo»
        page.keyboard.press("Control+Shift+M")
        page.wait_for_selector("#model-picker")
        page.keyboard.press("Escape")
        assert not page.is_visible("#model-picker")

        # 3) Code: proyecto, comandos con / y atajos
        page.click("[data-view=code]")
        page.fill("#code-dir", str(Path(cfg["write_roots"][0]) / "proyecto"))
        page.click("#code-dir-set")
        page.click("#code-dir-pick")                                   # elegir carpeta navegando
        page.wait_for_selector("#picker-use-dir:visible")
        page.click("#picker-use-dir")
        assert page.input_value("#code-dir") != ""
        page.fill("#input", "/help")
        page.click("#send-btn")
        page.wait_for_selector("#toast >> text=/compact", timeout=3000)
        page.click("#input")
        page.keyboard.press("Shift+Tab")
        assert page.eval_on_selector("#mode-select", "e => e.value") == "edits"
        for tab, text in (("term", "Los comandos"), ("plan", "plan"), ("changes", "cambios")):
            page.click(f"[data-ctab={tab}]")
            assert text in page.inner_text(f"#ctab-{tab}")

        # 4) Tareas programadas: crear una desde el formulario y verla en la lista
        goto(page, "tasks")
        page.fill("#task-form [name=name]", "Prueba UI")
        page.fill("#task-form [name=prompt]", "Resume el estado del proyecto")
        page.select_option("#task-form [name=kind]", "interval")
        page.fill("#task-form [name=when]", "30")
        page.click("#task-form button.primary")
        page.wait_for_selector("#task-list >> text=Prueba UI", timeout=5000)
        page.wait_for_selector("#task-list >> text=cada 30 min", timeout=5000)
        page.fill("#task-form [name=name]", "Laborables")
        page.fill("#task-form [name=prompt]", "Revisa el correo")
        page.select_option("#task-form [name=kind]", "daily")
        page.click(".day-chip[title=sábado]"); page.click(".day-chip[title=domingo]")
        page.click("#task-form button.primary")
        page.wait_for_selector("#task-list >> text=de lunes a viernes", timeout=5000)

        # 5) La app sigue viva
        page.click("[data-view=chat]")
        assert page.is_visible("#input")
        browser.close()
    assert errors == [], errors


def test_new_project_uses_custom_dialog_on_mobile(live):
    """«Nuevo proyecto» usa el diálogo propio (no prompt del navegador) y funciona a 375 px."""
    base, cfg = live
    native: list[str] = []
    errors: list[str] = []
    with playwright_sync.sync_playwright() as p:
        browser = launch(p)
        page = browser.new_context(viewport={"width": 375, "height": 812}, is_mobile=True, has_touch=True).new_page()
        page.on("dialog", lambda d: (native.append(d.type), d.dismiss()))
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{base}/?token={cfg['token']}")
        page.wait_for_selector("#input")
        page.click("#menu-btn")                                           # en móvil la barra lateral está oculta
        page.click("[data-view=projects]")
        page.click("text=Crear el primero")
        page.wait_for_selector(".ui-dialog[open]")
        assert page.get_attribute(".ui-dialog[open]", "role") == "dialog"
        assert page.get_attribute(".ui-dialog[open]", "aria-modal") == "true"
        page.keyboard.press("Escape")                                     # Esc cancela
        page.wait_for_selector(".ui-dialog", state="detached")
        assert page.locator(".proj-card").count() == 0
        page.click("text=Crear el primero")
        page.wait_for_selector(".ui-dialog[open] input")
        page.fill(".ui-dialog[open] input", "Desde el móvil")
        page.press(".ui-dialog[open] input", "Enter")                      # Enter acepta
        page.wait_for_selector(".proj-name")
        assert page.input_value(".proj-name") == "Desde el móvil"
        assert native == []
        browser.close()
    assert errors == [], errors


def test_task_form_new_fields(live):
    base, cfg = live
    errors: list[str] = []
    with playwright_sync.sync_playwright() as p:
        browser = launch(p)
        page = browser.new_context(viewport={"width": 1280, "height": 800}).new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{base}/?token={cfg['token']}")
        goto(page, "tasks")
        page.wait_for_selector("#task-form")
        assert page.locator("#task-form select[name=model]").count() == 1
        assert page.locator("#task-form textarea[name=write_roots]").count() == 1
        assert page.locator("#task-form select[name=what]").count() == 1      # «Qué puede hacer»
        assert page.locator("#task-form input[name=timeout_min]").count() == 1
        page.select_option("#task-form [name=what]", "create")                # «Crear archivos nuevos»
        page.fill("#task-form [name=name]", "Tarea solo crear")
        page.fill("#task-form [name=prompt]", "Crea un archivo nuevo")
        page.select_option("#task-form [name=kind]", "interval")
        page.fill("#task-form [name=when]", "30")
        folder = str(Path(cfg["write_roots"][0]) / "sub")
        page.fill("#task-form [name=write_roots]", folder)
        page.click("#task-form button.primary")
        page.wait_for_selector("#task-list >> text=Tarea solo crear", timeout=5000)
        tasks = page.evaluate("async () => (await (await fetch('/api/tasks')).json()).tasks")
        t = next(x for x in tasks if x["name"] == "Tarea solo crear")
        assert isinstance(t["write_roots"], list) and t["write_roots"] == [folder] or t["write_roots"] == [str(Path(folder).resolve())]
        assert t["create_only"] is True
        assert "solo crea archivos nuevos" in page.inner_text("#task-list")
        assert "Escribe solo en:" in page.inner_text("#task-list")
        browser.close()
    assert errors == [], errors


def test_first_run_wizard_and_check_everything(live):
    base, cfg = live
    cfg.set("onboarded", False)
    errors: list[str] = []
    with playwright_sync.sync_playwright() as p:
        browser = launch(p)
        page = browser.new_context(viewport={"width": 1100, "height": 800}).new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{base}/?token={cfg['token']}")
        # Sin nada configurado, el asistente se abre solo
        page.wait_for_selector("#wizard[open] >> text=¿Con qué IA quieres trabajar?", timeout=8000)
        assert page.is_visible("#wizard >> text=En la nube") and page.is_visible("#wizard >> text=En este ordenador")
        page.click("#wizard .wiz-nav .primary")                                   # → carpetas
        page.wait_for_selector("#wizard >> text=¿Dónde puede trabajar?")
        folder = str(Path(cfg["write_roots"][0]) / "Trabajo IA")
        page.fill("#wizard .wiz-body input", folder)
        page.click("#wizard button:has-text('Usar esta carpeta')")
        page.wait_for_selector("#wizard .wiz-body .ok >> text=Listo")
        assert Path(folder).is_dir() and folder in cfg["write_roots"]
        page.click("#wizard .wiz-nav .primary")                                   # → correo
        page.wait_for_selector("#wizard >> text=¿Quieres que busque en tu correo?")
        page.click("#wizard .wiz-nav .primary")                                   # → comprobación
        page.wait_for_selector("#wizard .diag-summary", timeout=60000)
        assert page.locator("#wizard .diag").count() >= 6
        page.click("#wizard .wiz-nav .primary")                                   # Empezar
        page.wait_for_selector("#wizard", state="hidden")
        assert cfg["onboarded"] is True
        # «Comprobar todo» desde Ajustes, con botón que lleva a donde se arregla
        goto(page, "settings")
        page.click("#open-diag")
        page.wait_for_selector("#diag-dialog .diag-summary", timeout=60000)
        page.click("#diag-dialog .diag button:has-text('Abrir proveedores')")
        page.wait_for_selector("#settings-tabs [data-stab=models].active")
        browser.close()
    assert errors == [], errors


def test_settings_save_without_desktop_fields(live):
    """#1: en Linux/macOS no se pintan los campos de bandeja/escritorio; el autoguardado no debe romperse."""
    base, cfg = live
    errors: list[str] = []
    with playwright_sync.sync_playwright() as p:
        browser = launch(p)
        page = browser.new_context(viewport={"width": 1280, "height": 800}).new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{base}/?token={cfg['token']}")
        goto(page, "settings")
        page.wait_for_selector("#settings-form [name=archive_after_days]")
        # Simula una plataforma en la que esos campos no existen (en Windows sí están).
        page.evaluate("""() => {
          for (const el of [...document.querySelectorAll('#settings-form [name]')]) {
            if (el.name.startsWith('desktop_') || el.name === 'close_to_tray' || el.name === 'quick_actions') el.remove();
          }
        }""")
        with page.expect_response(lambda r: r.url.endswith("/api/settings") and r.request.method == "PUT") as resp:
            page.fill("#settings-form [name=archive_after_days]", "5")
            page.dispatch_event("#settings-form [name=archive_after_days]", "change")
        assert resp.value.status == 200
        page.wait_for_selector("#save-state[data-state=saved]", timeout=5000)
        for _ in range(50):   # el PUT ya respondió; dar un margen a que el cfg del fixture refleje el valor
            if cfg["archive_after_days"] == 5:
                break
            time.sleep(0.1)
        assert cfg["archive_after_days"] == 5
        browser.close()
    assert errors == [], errors


    base, cfg = live
    errors: list[str] = []
    with playwright_sync.sync_playwright() as p:
        browser = launch(p)
        page = browser.new_context(viewport={"width": 1280, "height": 820}).new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{base}/?token={cfg['token']}")
        goto(page, "team")
        page.wait_for_selector(".tnode.dir >> text=G3")
        assert page.is_visible(".tnode.ext >> text=Claude Code")                   # el director externo, arriba
        page.click("#team-templates button:has-text('Investigador')")
        page.click("#team-templates button:has-text('Revisor')")
        assert page.locator(".tnode.mem").count() == 2 and page.is_checked("#team-enabled")
        assert page.locator(".tlines path").count() == 3                            # Claude→G3 y G3→cada miembro
        page.fill("#team-editor input", "Revisora")                                 # editar el seleccionado (Revisor)
        page.wait_for_selector(".tnode.mem >> text=Revisora")
        assert page.evaluate("document.activeElement.tagName") == "INPUT"           # se puede seguir escribiendo
        page.click("#team-save")
        page.wait_for_selector("#toast >> text=Equipo guardado")
        assert [m["name"] for m in cfg["team"]["members"]] == ["Investigador", "Revisora"] and cfg["team"]["enabled"]
        page.click(".tnode.ext")
        page.wait_for_selector("#team-editor >> text=claude mcp add")
        page.click(".tnode.mem >> text=Investigador")
        page.click("#team-editor button:has-text('Quitar del equipo')")
        assert page.locator(".tnode.mem").count() == 1
        browser.close()
    assert errors == [], errors


@pytest.mark.skipif(sys.platform == "win32", reason="el whisper-cli falso es un script de shell")
def test_voice_dictation_with_fake_microphone(live, tmp_path):
    url, cfg = live
    from g3g3ai import voice
    fake = tmp_path / "whisper-cli"
    fake.write_text(f"#!/bin/sh\nexec {sys.executable} {Path(__file__).parent / 'fake_whisper.py'} \"$@\"\n")
    fake.chmod(0o755)
    cfg.set("voice_binary", str(fake))
    m = voice.model_dir(cfg) / voice.DEFAULT_MODEL
    m.parent.mkdir(parents=True, exist_ok=True); m.write_bytes(b"\0" * 1_100_000)
    with playwright_sync.sync_playwright() as p:
        browser = launch(p, args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"])
        page = browser.new_context(viewport={"width": 1280, "height": 800}).new_page()
        page.goto(url)
        page.wait_for_selector("#model-select option", state="attached")
        page.fill("#input", "Texto previo")
        page.click("#mic-btn")
        page.wait_for_selector("#mic-btn[data-state=rec]")
        time.sleep(1.2)
        page.click("#mic-btn")                                   # detener → WAV 16 kHz → whisper (falso)
        page.wait_for_function("document.querySelector('#input').value.includes('hola desde whisper')", timeout=10000)
        assert page.input_value("#input").startswith("Texto previo hola desde whisper (auto, ")
        assert page.get_attribute("#mic-btn", "data-state") == ""
        page.click("#mic-btn", button="right")                   # clic derecho: configuración
        page.wait_for_selector("dialog >> text=Dictado por voz")
        assert page.is_visible("text=Listo: se transcribe en este ordenador")
        browser.close()


def _load_fake_model(page):
    page.evaluate("""async () => {
        const ms = await (await fetch('/api/models/local')).json();
        await fetch('/api/llama/load', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                        body: JSON.stringify({path: ms.find(m => !m.mmproj).path})});
    }""")
    for _ in range(60):
        if page.evaluate("async () => (await (await fetch('/api/llama/status')).json()).state") == "ready":
            break
        time.sleep(0.25)
    page.reload()
    page.wait_for_selector("#model-select option", state="attached")


def test_streaming_pins_favorites_and_project_teams(live):
    base, cfg = live
    errors: list[str] = []
    with playwright_sync.sync_playwright() as p:
        browser = launch(p)
        page = browser.new_context(viewport={"width": 1280, "height": 820}).new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{base}/?token={cfg['token']}")
        _load_fake_model(page)

        # 1) Respuesta en vivo: lo ya escrito no se vuelve a crear (se puede seleccionar) y la lista sigue numerada
        page.fill("#input", "varios parrafos")
        page.click("#send-btn")
        page.wait_for_selector(".msg.assistant .bubble >> text=Segundo párrafo.", timeout=8000)
        page.evaluate("window.__first = document.querySelector('.msg.assistant .bubble.cursor p')")
        page.wait_for_selector(".msg.assistant .bubble >> text=tres tras un hueco", timeout=8000)
        assert page.evaluate("window.__first && window.__first.isConnected"), "el primer párrafo se volvió a crear"
        page.wait_for_function("document.querySelector('#send-btn').dataset.state === 'idle'", timeout=15000)
        page.wait_for_selector(".msg.assistant .bubble >> text=del texto.")
        page.wait_for_function("document.querySelectorAll('.msg.assistant .bubble.cursor').length === 0", timeout=10000)   # el cursor se retira al pintar el cierre: no asertar en carrera
        assert page.locator(".msg.assistant .bubble.cursor").count() == 0
        assert page.locator('.msg.assistant ol[start="3"]').count() == 1      # «3.» tras un hueco sigue siendo el 3
        assert page.locator(".msg.user").count() == 1 and page.locator('.msg[data-id="0"]').count() == 0

        # 1b) Cola de mensajes: se ven, se envían solos al terminar y «Enviar ahora» corta lo que está escribiendo
        page.click("#new-chat")
        page.fill("#input", "respuesta lenta")
        page.click("#send-btn")
        page.wait_for_selector(".msg.assistant >> text=Esta", timeout=8000)
        page.fill("#input", "primero en cola")
        page.press("#input", "Enter")
        page.fill("#input", "segundo en cola")
        page.click("#send-btn")                                                   # con texto escrito, el botón encola
        page.wait_for_selector("#queue .queue-item >> nth=1")
        assert page.locator("#queue .queue-item").count() == 2 and page.input_value("#input") == ""
        page.locator("#queue .queue-item", has_text="segundo en cola").locator(".q-now").click()
        page.wait_for_selector(".msg.user >> text=segundo en cola", timeout=8000)
        page.wait_for_selector(".msg.user >> text=primero en cola", timeout=20000)  # el resto sale solo después
        page.wait_for_function("document.querySelector('#send-btn').dataset.state === 'idle' && !document.querySelector('#queue .queue-item')", timeout=20000)
        users = page.locator(".msg.user").all_inner_texts()
        assert [u for u in users if "cola" in u] == ["segundo en cola", "primero en cola"], users

        # 2) Dos conversaciones más; fijar una y marcar otra como favorita
        for txt in ("hola uno", "hola dos"):
            page.click("#new-chat")
            page.fill("#input", txt)
            page.click("#send-btn")
            page.wait_for_function("document.querySelector('#send-btn').dataset.state === 'idle'", timeout=15000)
        items = page.locator("#conv-list .conv-item")
        assert items.count() == 4
        first_title = page.locator("#conv-list .conv-item").nth(3).inner_text()   # la más antigua
        page.locator("#conv-list .conv-item").nth(3).hover()
        page.locator("#conv-list .conv-item").nth(3).locator("button[aria-label='Fijar arriba']").click()
        page.wait_for_selector("#conv-list .conv-group:first-child >> text=Fijadas")
        assert page.locator("#conv-list .conv-item").first.inner_text() == first_title
        page.locator("#conv-list .conv-item").nth(1).hover()
        page.locator("#conv-list .conv-item").nth(1).locator("button[aria-label='Marcar como favorita']").click()
        page.click("#conv-favs")
        page.wait_for_function("document.querySelectorAll('#conv-list .conv-item').length === 1")
        page.reload()                                                             # se guarda en el servidor
        page.wait_for_selector("#conv-list .conv-item .conv-star")
        assert page.locator("#conv-list .conv-item").count() == 1
        page.click("#conv-favs")
        page.wait_for_function("document.querySelectorAll('#conv-list .conv-item').length === 4")
        conv = page.evaluate("async () => (await (await fetch('/api/conversations')).json())")
        assert sum(1 for c in conv if c["pinned"]) == 1 and sum(1 for c in conv if c["favorite"]) == 1

        # 2b) Code es un apartado distinto: su propia lista y su última sesión
        page.click("[data-view=code]")
        page.wait_for_selector("#conv-list >> text=Aún no hay sesiones de Code")
        assert page.inner_text("#new-chat").strip() == "Nueva sesión de Code"
        page.fill("#input", "hola code")
        page.click("#send-btn")
        page.wait_for_function("document.querySelector('#send-btn').dataset.state === 'idle'", timeout=15000)
        assert page.locator("#conv-list .conv-item").count() == 1
        code_id = page.evaluate("S.convId")
        page.click("[data-view=chat]")
        page.wait_for_function(f"S.convId !== '{code_id}'")
        assert page.locator("#conv-list .conv-item").count() == 4                  # los chats, sin la sesión de Code
        page.click("[data-view=code]")
        page.wait_for_function(f"S.convId === '{code_id}'")                        # vuelve a su última sesión
        conv = page.evaluate("async () => (await (await fetch('/api/conversations')).json())")
        assert [c["kind"] for c in conv if c["id"] == code_id] == ["code"]
        page.click("[data-view=chat]")

        # 3) Equipos guardados y asignados a un proyecto
        goto(page, "team")
        page.wait_for_selector("#team-pick")
        page.click("#team-bar button:has-text('Nuevo equipo')")
        page.fill(".team-name", "Juego 3D")
        page.click("#team-templates button:has-text('Programador')")
        page.click("#team-save")
        page.wait_for_selector("#toast >> text=Equipo guardado")
        assert [t["name"] for t in cfg["teams"]] == ["Juego 3D"] and not cfg["team"]["members"]
        assert page.eval_on_selector("#team-pick", "s => s.options[s.selectedIndex].text") == "Juego 3D"
        tid = cfg["teams"][0]["id"]
        page.click("[data-view=projects]")
        page.click("text=Crear el primero")
        page.wait_for_selector(".ui-dialog[open] input")
        page.fill(".ui-dialog[open] input", "Juego")
        page.press(".ui-dialog[open] input", "Enter")
        page.wait_for_selector(".ui-dialog", state="detached")
        page.wait_for_selector(f".proj-cols select option[value='{tid}']", state="attached")
        page.select_option(".proj-cols select", tid)
        page.wait_for_selector("#toast >> text=Guardado")
        projs = page.evaluate("async () => (await (await fetch('/api/projects')).json())")
        assert projs[0]["team_id"] == tid
        teams = page.evaluate("async () => (await (await fetch('/api/teams')).json())")
        assert teams["saved"][0]["projects"][0]["name"] == "Juego"
        browser.close()
    assert errors == [], errors


def test_connectors_and_plugins_view(live, tmp_path):
    base, cfg = live
    src = tmp_path / "plug"
    (src / "commands").mkdir(parents=True)
    (src / "commands" / "saluda.md").write_text("---\ndescription: Saluda\n---\nSaluda a $ARGUMENTS")
    (src / "skills" / "tono").mkdir(parents=True)
    (src / "skills" / "tono" / "SKILL.md").write_text("---\nname: tono\ndescription: Escribe con tono cercano\n---\nSé cercano.")
    errors: list[str] = []
    with playwright_sync.sync_playwright() as p:
        browser = launch(p)
        page = browser.new_context(viewport={"width": 1280, "height": 860}).new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{base}/?token={cfg['token']}")
        goto(page, "connectors")
        page.wait_for_selector("#conn-github .conn-state", timeout=20000)
        page.wait_for_selector("#conn-catalog .conn-card >> text=Navegador web")
        # Un conector remoto desde el catálogo
        page.locator(".conn-card", has_text="Conector remoto").locator("button").click()
        inputs = page.locator("dialog[open] input")
        inputs.nth(0).fill("crm")
        inputs.nth(1).fill("http://127.0.0.1:9/mcp")
        page.click("dialog[open] .primary")
        page.wait_for_selector("#conn-mine .conn-row >> text=crm", timeout=15000)
        assert cfg["mcp_servers"] == ["crm = http://127.0.0.1:9/mcp"]
        # Plugin desde una carpeta
        page.fill("#plugin-source", str(src))
        page.click("#plugin-install button")
        page.wait_for_selector("#plugin-list .plugin-row >> text=1 habilidad · 1 comando")
        # Su comando funciona en el chat
        page.evaluate("loadPluginCommands()")
        page.wait_for_function("S.pluginCommands.length === 1")
        assert page.evaluate("runSlash('/saluda a Marta')") == "Saluda a a Marta"
        browser.close()
    assert errors == [], errors


def test_ai_suggests_a_team_card_and_saves_it(live):
    base, cfg = live
    errors: list[str] = []
    with playwright_sync.sync_playwright() as p:
        browser = launch(p)
        page = browser.new_context(viewport={"width": 1280, "height": 860}).new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{base}/?token={cfg['token']}")
        _load_fake_model(page)
        page.fill("#input", "sugiere un equipo para mi juego 3D")
        page.click("#send-btn")
        page.wait_for_function("document.querySelector('#send-btn').dataset.state === 'idle'", timeout=20000)
        card = page.locator(".team-prop")
        card.wait_for()
        assert card.locator(".tp-mem").count() == 2 and "Juego 3D" in card.inner_text()
        assert page.locator(".msg.assistant >> text=Te propongo este equipo").count() == 1
        if os.environ.get("G3_SHOT"):
            card.screenshot(path=os.environ["G3_SHOT"])
        card.locator("button:has-text('Guardar equipo')").click()
        page.wait_for_selector(".team-prop .tp-saved")
        assert [t["name"] for t in cfg["teams"]] == ["Juego 3D"] and len(cfg["teams"][0]["members"]) == 2
        page.reload()                                                               # la tarjeta recuerda que se guardó
        page.wait_for_selector(".team-prop .tp-saved")
        page.click(".team-prop button:has-text('Ver en Equipo')")
        page.wait_for_function("document.querySelector('#team-pick') && document.querySelector('#team-pick').selectedOptions[0].text === 'Juego 3D'")
        browser.close()
    assert errors == [], errors


def test_ui_mobile_sheet_gallery_and_queue(live):
    """A 375 px: hoja inferior de Code con las mismas pestañas, cámara separada y cola persistente."""
    base, cfg = live
    with playwright_sync.sync_playwright() as p:
        browser = launch(p)
        ctx = browser.new_context(viewport={"width": 375, "height": 812}, is_mobile=True, has_touch=True)
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{base}/?token={cfg['token']}")
        page.wait_for_selector("#input")

        # Galería/archivos (sin capture, múltiple) y cámara (capture) son dos entradas distintas
        assert page.get_attribute("#gallery-input", "capture") is None
        assert page.get_attribute("#gallery-input", "multiple") is not None
        assert page.get_attribute("#camera-input", "capture") == "environment"
        page.click("#plus-btn")
        assert page.is_visible("#gallery-btn") and page.is_visible("#camera-btn")
        page.keyboard.press("Escape")

        panel_parent = page.evaluate("() => document.querySelector('#code-panel').parentElement.id")
        assert panel_parent == "view-chat"

        page.evaluate("setView('code')")                 # en móvil el menú está plegado
        # El panel de Code está en el menú «⋯» de la cabecera (lote 17)
        page.click("#top-menu-btn")
        page.wait_for_selector("#code-sheet-btn:not(.hidden)", timeout=5000)
        assert not page.is_visible("#code-panel")        # oculto a <900 px
        page.click("#code-sheet-btn")
        page.wait_for_selector("#code-sheet:not(.hidden) #ctab-changes", timeout=5000)
        assert page.is_visible("#code-sheet [data-ctab=changes]")
        assert page.is_visible("#code-sheet [data-ctab=term]")
        assert page.is_visible("#code-sheet [data-ctab=plan]")
        assert page.evaluate("() => document.querySelector('#code-panel').parentElement.id") == "code-sheet-host"
        page.eval_on_selector("#code-sheet [data-ctab=term]", "e => e.click()")
        assert page.is_visible("#code-sheet #ctab-term")
        # Nada se sale de la pantalla a 375 px (con las áreas táctiles de 44 px)
        assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
        page.eval_on_selector("#code-sheet-close", "e => e.click()")
        assert not page.is_visible("#code-sheet")
        assert page.evaluate("() => document.querySelector('#code-panel').parentElement.id") == "view-chat"

        # Cola persistente tras recargar la página
        page.evaluate("""async () => {
            const ms = await (await fetch('/api/models/local')).json();
            await fetch('/api/llama/load', {method:'POST', headers:{'Content-Type':'application/json'},
                                            body: JSON.stringify({path: ms.find(m => !m.mmproj).path})});
        }""")
        for _ in range(60):
            if page.evaluate("async () => (await (await fetch('/api/llama/status')).json()).state") == "ready":
                break
            time.sleep(0.25)
        page.evaluate("setView('chat')")
        page.fill("#input", "respuesta lenta")
        page.click("#send-btn")
        page.fill("#input", "mensaje en cola")
        page.click("#send-btn")                         # mientras responde, pasa a la cola
        page.wait_for_function("S.queue.some(q => q.text === 'mensaje en cola')", timeout=5000)
        page.reload()
        page.wait_for_selector("#input")
        page.wait_for_function("S.queue.some(q => q.text === 'mensaje en cola')", timeout=5000)
        assert page.is_visible("#queue .q-text")
        assert "mensaje en cola" in page.inner_text("#queue")
        assert not errors, errors
        browser.close()


def test_ui_prompt_template_and_temporary_chat(live):
    """El menú «/» rellena una plantilla con variables y el chat temporal se anuncia con su franja."""
    base, cfg = live
    with playwright_sync.sync_playwright() as p:
        browser = launch(p)
        page = browser.new_context(viewport={"width": 1280, "height": 800}).new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{base}/?token={cfg['token']}")
        page.wait_for_selector("#input")

        # Escribir «/» muestra comandos y plantillas; «/correo» filtra a la plantilla de ejemplo
        page.click("#input")
        page.fill("#input", "/")
        page.wait_for_selector("#prompt-menu .mp-row", timeout=5000)
        assert "Responder correo formal" in page.inner_text("#prompt-menu")
        page.fill("#input", "/correo")
        page.wait_for_function("() => [...document.querySelectorAll('#prompt-menu .mp-row b')].some(b => b.textContent.includes('Responder correo formal'))")
        page.click("#prompt-menu .mp-row")

        # Formulario de variables (tono y texto) y texto final listo en el cuadro
        page.wait_for_selector("dialog.ui-dialog[open] .ui-form", timeout=5000)
        page.fill("dialog.ui-dialog[open] input", "formal")
        page.fill("dialog.ui-dialog[open] textarea", "Estimado cliente, le confirmo la reunión.")
        page.click("dialog.ui-dialog[open] button.primary")
        page.wait_for_function("() => document.querySelector('#input').value.includes('Estimado cliente')")
        value = page.input_value("#input")
        assert "formal" in value and "Estimado cliente" in value

        # Gestión de la biblioteca
        page.evaluate("openPromptsDialog()")
        page.wait_for_selector(".prompts-dialog[open]")
        assert "Responder correo formal" in page.inner_text(".prompts-dialog")
        page.click(".prompts-dialog button.primary")     # Nueva plantilla
        page.wait_for_selector("dialog.ui-dialog[open] .ui-form")
        page.fill("dialog.ui-dialog[open] input", "Prueba UI")
        page.fill("dialog.ui-dialog[open] textarea", "Hola {nombre}")
        page.click("dialog.ui-dialog[open] button.primary")
        page.wait_for_selector(".prompts-dialog[open]")
        assert "Prueba UI" in page.inner_text(".prompts-dialog")
        page.evaluate("document.querySelector('.prompts-dialog').close()")

        # Chat temporal: franja visible y estado marcado
        page.evaluate("startTempChat()")
        page.wait_for_selector("#temp-banner")
        assert "temporal" in page.inner_text("#temp-banner").lower()
        assert page.evaluate("!!S.temp") is True
        page.evaluate("newChat()")
        page.wait_for_function("() => !document.querySelector('#temp-banner')")
        assert not errors, errors
        browser.close()


def test_ui_profile_selector_and_citation_chip(live):
    """Lote 11: el selector de perfil existe junto al modelo y las citas [n] se convierten en chips."""
    base, cfg = live
    with playwright_sync.sync_playwright() as p:
        browser = launch(p)
        page = browser.new_context(viewport={"width": 1280, "height": 800}).new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{base}/?token={cfg['token']}")
        page.wait_for_selector("#profile-select option", state="attached")
        options = page.eval_on_selector_all("#profile-select option", "os => os.map(o => o.textContent)")
        assert any("Programador" in o for o in options) and any("Privado" in o for o in options)

        html = page.evaluate("""() => md('Como dice [1] y [2].', [
            {n: 1, title: 'Noticia', url: 'https://ejemplo.es/a', snippet: 'Algo'},
            {n: 2, title: 'Informe', path: 'C:/docs/informe.pdf', lines: '3-8'}])""")
        assert 'class="cite"' in html and ">1</a>" in html and ">2</a>" in html
        assert not errors
        browser.close()
