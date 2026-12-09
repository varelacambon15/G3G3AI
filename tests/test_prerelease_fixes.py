"""Arreglos de la auditoría previa al prerelease 0.47.0 (hallazgos 1, 3 y 10)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest


@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("G3G3AI_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("G3G3AI_DATA_DIR", str(tmp_path / "data"))
    for m in [m for m in sys.modules if m.startswith("g3g3ai")]:
        del sys.modules[m]
    from g3g3ai.config import Config
    c = Config(tmp_path / "cfg" / "config.json")
    c.data.update({"file_roots": [str(tmp_path)], "write_roots": [str(tmp_path)], "ai_commands": "auto"})
    return c


def test_run_app_aplica_la_lista_de_bloqueos(cfg, monkeypatch):
    from g3g3ai import pcapps
    from g3g3ai.files import Files
    from g3g3ai.tools import ToolContext
    monkeypatch.setattr(pcapps, "resolve_app", lambda c, app: (sys.executable, "manual"))
    ctx = ToolContext(Files(cfg), cfg)
    err, _, _ = ctx.precheck("run_app", {"app": "ffmpeg", "args": "-version & rd /s /q C:\\"})
    assert err and err.startswith("Bloqueado por seguridad")
    err, _, _ = ctx.precheck("run_app", {"app": "ffmpeg", "args": "-version; rm -rf ~"})
    assert err and err.startswith("Bloqueado por seguridad")
    err, _, _ = ctx.precheck("run_app", {"app": "ffmpeg", "args": "-i entrada.mp4 salida.webm"})
    assert err is None                                           # uso normal: sin bloqueo


def test_diagnostico_oculta_secretos_de_conectores():
    from g3g3ai import diag_export as d

    class C(dict):
        def get(self, k, default=None):
            return dict.get(self, k, default)
    c = C(mcp_servers=["notion = NOTION_TOKEN=ntn_abcdef1234567890 npx -y x",
                       "miapi = [HEADER_X_API_KEY=sklive-123, DATABASE_URL=postgres://u:p4ss@host/db] cmd"])
    out = d._redact("\n".join(c["mcp_servers"]), d._secret_values(c))
    for leak in ("ntn_abcdef1234567890", "sklive-123", "p4ss"):
        assert leak not in out
    assert "NOTION_TOKEN=" in out and "npx -y x" in out           # el resto de la línea sigue legible


def test_extras_sin_uso_no_vienen_marcados():
    root = Path(__file__).resolve().parents[1]
    d = json.loads((root / "packaging" / "extras.json").read_text(encoding="utf-8"))
    por_id = {e["id"]: e for e in d["extras"]}
    for i in ("piper", "embeddings", "tesseract", "pandoc", "kokoro", "gemma"):
        assert por_id[i]["por_defecto"] is False and por_id[i]["en_portable"] is False
    iss = (root / "packaging" / "g3-setup.iss").read_text(encoding="utf-8-sig")
    for comp in ("gemma", "extras/piper", "extras/embeddings", "extras/kokoro"):
        line = next(l for l in iss.splitlines() if l.startswith(f'Name: "{comp}"'))
        assert "Types: custom" not in line                       # sin tipo = sin marcar por defecto


def test_carpeta_portatil_sin_lo_opcional():
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "packaging"))
    import fetch_extras as F
    ids = {e["id"] for e in F.para_portable(F.cargar_extras("windows"))}
    assert "llama-cpu" in ids and "whisper" in ids
    assert not ids & {"gemma", "piper", "embeddings", "tesseract", "pandoc", "kokoro"}   # Gemma superaría los 2 GB del zip


def test_instalador_gemma_no_es_padre_de_los_extras():
    # Inno Setup cuelga cada «extras/…» del componente anterior de nivel superior: sin un «extras» propio,
    # Gemma era su padre y se marcaba (4 GB) en cuanto se marcaba cualquier extra.
    iss = (Path(__file__).resolve().parents[1] / "packaging" / "g3-setup.iss").read_text(encoding="utf-8-sig")
    comps = iss.split("[Components]", 1)[1].split("\n[", 1)[0]
    names = [l.split('"')[1] for l in comps.splitlines() if l.startswith('Name: "')]
    primero = next(i for i, c in enumerate(names) if c.startswith("extras/"))
    assert names[primero - 1] == "extras"
    assert "GetSHA256OfFile(" in iss and "GetSHA256(" not in iss
    assert "''' + Src + '''" in iss                     # la ruta del .zip se concatena de verdad
    assert "SuppressibleMsgBox('¿Quieres conservar" in iss   # desinstalación silenciosa: conserva los datos


def test_una_sola_g3_a_la_vez(tmp_path):
    # Dos G3 a la vez chocaban en la base de datos («database is locked») y la segunda se caía con un error técnico.
    import subprocess
    from g3g3ai import desktop
    code = ("import sys, pathlib; from g3g3ai import desktop; "
            "print(desktop._claim_instance(pathlib.Path(sys.argv[1])))")
    assert desktop._claim_instance(tmp_path) is True
    out = subprocess.run([sys.executable, "-c", code, str(tmp_path)], capture_output=True, text=True,
                         cwd=Path(__file__).resolve().parents[1]).stdout.strip()
    assert out == "False"                                   # la segunda se entera de que ya hay una
    if sys.platform == "win32":
        import ctypes
        ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(desktop._INSTANCE))
    else:
        desktop._INSTANCE.close()
    desktop._INSTANCE = None
    out = subprocess.run([sys.executable, "-c", code, str(tmp_path)], capture_output=True, text=True,
                         cwd=Path(__file__).resolve().parents[1]).stdout.strip()
    assert out == "True"                                    # cerrada la primera, la siguiente arranca


def test_base_de_datos_espera_si_esta_ocupada():
    src = (Path(__file__).resolve().parents[1] / "g3g3ai" / "db.py").read_text(encoding="utf-8")
    assert "check_same_thread=False, timeout=30" in src
