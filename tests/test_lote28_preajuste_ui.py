"""«Activar libertad amplia» en un navegador real: debe quedar aplicado, visible y sin que nada lo deshaga."""
import json

import pytest

from tests.test_ui import goto, launch, live, playwright_sync  # noqa: F401  (fixture «live» y ayudas)


def test_libertad_amplia_se_aplica_y_se_queda(live):
    base, cfg = live
    with playwright_sync.sync_playwright() as p:
        browser = launch(p)
        page = browser.new_context(viewport={"width": 1280, "height": 800}).new_page()
        puts = []
        page.on("request", lambda r: puts.append((r.method, r.url.split("?")[0], r.post_data or "")) if r.method in ("PUT", "POST") else None)
        page.goto(f"{base}/?token={cfg['token']}")
        page.wait_for_selector("#input")
        goto(page, "settings")
        page.click("#settings-tabs [data-stab=perms]")
        page.wait_for_selector(".perms-presets", state="visible", timeout=5000)
        # un campo editado a medias (como cuando el usuario tocó algo antes): el foco no debe pisar el preajuste
        page.focus("#settings-form [name=file_roots]")
        page.keyboard.type("x")
        puts.clear()
        page.click(".perms-presets button.primary")
        page.wait_for_timeout(2500)
        data = json.loads(page.evaluate("async () => JSON.stringify(await (await fetch('/api/settings')).json())"))
        assert data["ai_write"] == "ask" and data["ai_commands"] == "ask", data["ai_write"]
        assert data["file_roots"] == data["write_roots"] and len(data["file_roots"]) == 1
        assert page.input_value("#settings-form [name=ai_write]") == "ask"
        assert page.input_value("#settings-form [name=file_roots]").strip() == data["file_roots"][0]
        # ningún guardado automático posterior debe haber mandado valores antiguos
        sets = [x for x in puts if x[0] == "PUT" and x[1].endswith("/api/settings")]
        for _, _, body in sets:
            sent = json.loads(body)
            assert sent.get("file_roots", data["file_roots"]) == data["file_roots"], sent.get("file_roots")
        estado = page.inner_text(".perms-presets .preset-state")
        assert "ACTIVA" in estado, estado
        browser.close()


def test_lanzar_python_instalado_no_cuenta_como_tocar_appdata(tmp_path, monkeypatch):
    """«Libertad amplia» protege ~/AppData, pero ejecutar un programa instalado para el usuario (Python en
    AppData/Local/Programs) no debe marcarse como «toca rutas protegidas» (y así sí ofrece «Permitir siempre aquí»)."""
    from g3g3ai.config import Config
    from g3g3ai.files import Files
    home = tmp_path / "home"; home.mkdir()
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("HOME", str(home))
    cfg = Config(tmp_path / "cfg" / "config.json")
    cfg.data["blocked_paths"] = [str(home / "AppData")]
    f = Files(cfg)
    py = str(home / "AppData" / "Local" / "Programs" / "Python" / "Python312" / "python.exe")
    assert not f.protected_refs(f'"{py}" -m pytest tests/test_x.py -v')
    assert f.protected_refs(f'type {home / "AppData" / "Roaming" / "x" / "secreto.txt"}')       # el resto de AppData sigue protegido
    assert f.protected_refs(f'type {home / "AppData" / "Local" / "Programs" / "Python" / "datos.txt"}')   # y solo se exime el ejecutable
