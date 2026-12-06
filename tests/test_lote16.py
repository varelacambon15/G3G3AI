"""Lote 16: datos, sincronización, copias, proyectos y ajustes (correcciones de la auditoría)."""
from __future__ import annotations

import base64
import json
import shutil
import socket
import sqlite3
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import pytest


def free_port() -> int:
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def provider(pid: str, key: str = "") -> dict:
    return {"id": pid, "name": pid, "type": "openai", "base_url": f"https://{pid}.example/v1",
            "api_key": key, "enabled": True}


def device(tmp_path: Path, name: str, **extra):
    from g3g3ai.config import Config
    from g3g3ai.db import DB
    from g3g3ai.memory import Memory
    from g3g3ai.sync import Sync
    cfg = Config(tmp_path / name / "config.json")
    cfg.data.update(extra)
    cfg.save()
    db = DB(tmp_path / name / f"{name}.db")
    return cfg, Sync(cfg, db, Memory(db))


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("G3G3AI_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("G3G3AI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("G3G3AI_NO_UPDATE_CHECK", "1")
    for m in [m for m in sys.modules if m.startswith("g3g3ai")]:
        del sys.modules[m]
    from fastapi.testclient import TestClient
    from g3g3ai.config import Config
    from g3g3ai.server import create_app
    home = tmp_path / "home"; home.mkdir()
    (home / "hola.txt").write_text("contenido de prueba", encoding="utf-8")
    cfg = Config(tmp_path / "cfg" / "config.json")
    cfg.data.update({"file_roots": [str(home)], "write_roots": [str(home)], "models_dir": str(tmp_path / "models"),
                     "llama_server_path": "", "llama_port": free_port(), "autoload_last_model": False,
                     "localhost_without_token": False})
    cfg.save()
    app = create_app(cfg)
    with TestClient(app) as c:
        c.home = home
        c.tmp = tmp_path
        c.cfg = cfg
        yield c


def auth(cfg) -> dict:
    return {"Authorization": f"Bearer {cfg['token']}"}


# --- #3 / #4 / #6: sincronización de campos de conversación, flags y ramas ---------------------------
def test_sync_workdir_tags_archived_and_branches_roundtrip(tmp_path):
    cfg_a, sync_a = device(tmp_path, "a")
    cfg_b, sync_b = device(tmp_path, "b")
    conv = sync_a.db.create_conversation("Code", provider="local", model="x", kind="code")
    cid = conv["id"]
    sync_a.db.update_conversation(cid, workdir=str(tmp_path / "proyecto"))
    sync_a.db.add_message(cid, "user", "hola")
    sync_a.db.add_message(cid, "assistant", "eco")
    sync_a.db.mark_conversation(cid, tags=["trabajo", "importante"], archived=True)
    sync_a.db._q("INSERT INTO branches (conv_id, position, born, data) VALUES (?,?,?,?)",
                 (cid, 2, 123456.0, json.dumps({"messages": [], "sub": []})))

    sync_b.apply(sync_a.export(0))
    got = sync_b.db.get_conversation(cid)
    assert got["workdir"] == str(tmp_path / "proyecto")          # #3
    assert got["kind"] == "code"
    assert got["tags"] == ["trabajo", "importante"]              # #4
    assert got["archived"] is not None
    assert sync_b.db._q("SELECT COUNT(*) FROM branches WHERE conv_id=?", (cid,)).fetchone()[0] == 1  # #6
    assert [m["content"] for m in got["messages"]] == ["hola", "eco"]

    # #4 por la vía de «flags»: al equipararse «updated», sólo viaja si cambia «marked».
    sync_a.db.mark_conversation(cid, tags=["nuevo"], archived=False)
    sync_b.apply(sync_a.export(0))
    again = sync_b.db.get_conversation(cid)
    assert again["tags"] == ["nuevo"] and again["archived"] is None
    # La conversación reemplazada no deja ramas fantasma de la versión anterior.
    assert sync_b.db._q("SELECT COUNT(*) FROM branches WHERE conv_id=?", (cid,)).fetchone()[0] == 1


# --- #2: restaurar una copia sustituye los ajustes y avisa de lo que trae ----------------------------
def test_backup_restore_applies_settings_and_preview(tmp_path):
    from g3g3ai import backup
    cfg_a, sync_a = device(tmp_path, "a", temperature=0.2)
    sync_a.db.create_conversation("Copia", provider="local", model="x")
    cfg_a.set("temperature", 0.2) if cfg_a["temperature"] != 0.2 else None
    data = backup.export_bytes(sync_a, cfg_a, "secreto", include_conversations=True)

    info = backup.inspect_bytes(data, "secreto")
    assert info["settings"] > 0 and info["conversations"] == 1
    with pytest.raises(backup.BackupError):
        backup.inspect_bytes(data, "otra-clave")

    cfg_b, sync_b = device(tmp_path, "b", temperature=0.9, settings_synced=True)
    res = backup.import_bytes(sync_b, data, "secreto")
    assert cfg_b["temperature"] == 0.2                     # los ajustes de la copia mandan
    assert res["settings_applied"] >= 1                    # recuento real para el toast
    assert len(sync_b.db.list_conversations()) == 1


# --- #5: config.json corrupto: se aparta y se recupera la última copia buena -------------------------
def test_config_corrupt_is_apartada_and_recovered_from_bak(tmp_path):
    from g3g3ai.config import Config
    path = tmp_path / "config.json"
    cfg = Config(path)
    cfg.set("token", "token-bueno")
    cfg.set("temperature", 0.42)          # el segundo guardado deja .bak con lo anterior
    assert (tmp_path / "config.json.bak").is_file()
    path.write_text("{ esto no es json", encoding="utf-8")

    recovered = Config(path)
    assert recovered["token"] == "token-bueno"
    assert recovered.warning
    assert list(tmp_path.glob("config.json.corrupt-*"))
    assert path.is_file() and json.loads(path.read_text("utf-8"))

    # Sin copia buena: también se aparta (no se borra) y se avisa.
    path2 = tmp_path / "otro" / "config.json"
    path2.parent.mkdir()
    path2.write_text("no-json", encoding="utf-8")
    cfg2 = Config(path2)
    assert cfg2.warning
    assert list(path2.parent.glob("config.json.corrupt-*"))


# --- #8: importar una copia no válida devuelve 400 en español ----------------------------------------
def test_backup_import_invalid_returns_400(client):
    r = client.post("/api/backup/import", headers=auth(client.cfg), json={"data": "abcde", "password": "x"})
    assert r.status_code == 400
    assert "copia válida" in r.json()["detail"]


# --- #9: la nube distingue contraseña incorrecta de archivo dañado -----------------------------------
def test_cloud_distinguishes_bad_password_from_damaged_file(tmp_path):
    from g3g3ai.cloudsync import CloudDamagedError, CloudError, CloudSync, _open
    folder = tmp_path / "OneDrive"; folder.mkdir()
    cfg, sync = device(tmp_path, "pc", temperature=0.3)
    cloud = CloudSync(cfg, sync)
    cloud.setup(str(folder), "secreto-largo", True)
    path = cloud.path
    good = path.read_bytes()

    with pytest.raises(CloudError) as wrong:
        _open(good, "otra-contraseña")
    assert not getattr(wrong.value, "damaged", False)

    broken = good[:-8] + b"00000000"           # rompe la huella del texto cifrado
    path.write_bytes(broken)
    with pytest.raises(CloudDamagedError):
        _open(broken, "secreto-largo")
    with pytest.raises(CloudDamagedError):
        cloud.run_once()                        # automático: no sube nada
    assert path.read_bytes() == broken
    assert cloud.state["damaged"]


# --- #10: «Comprobar todo» incluye Datos y permite restaurar una copia -------------------------------
def test_diagnostics_data_check_and_restore(client):
    data_dir = Path(client.tmp / "data")
    db_path = data_dir / "g3g3ai.db"
    bak = data_dir / "g3g3ai.db.bak-20260101-000000"
    src = sqlite3.connect(db_path)
    dst = sqlite3.connect(bak)
    try:
        src.backup(dst)
    finally:
        src.close(); dst.close()
    d = client.get("/api/diagnostics", headers=auth(client.cfg)).json()
    by = {c["id"]: c for c in d["checks"]}
    assert "data" in by and by["data"]["backups"]
    assert any(b["name"] == bak.name for b in by["data"]["backups"])
    r = client.post("/api/diagnostics/restore-db", headers=auth(client.cfg), json={"name": bak.name})
    assert r.status_code == 200 and r.json()["restart"] is True


# --- #11: descarga en línea de HTML/SVG con CSP de sandbox -------------------------------------------
def test_download_inline_html_has_sandbox_and_nosniff(client):
    f = client.home / "pagina.html"
    f.write_text("<script>alert(1)</script>", encoding="utf-8")
    r = client.get("/api/files/download", headers=auth(client.cfg), params={"path": str(f), "inline": True})
    assert r.status_code == 200
    assert "sandbox" in r.headers.get("content-security-policy", "")
    assert r.headers.get("x-content-type-options") == "nosniff"


# --- #18: renombrar y borrar a la papelera desde el panel Archivos -----------------------------------
def test_files_rename_and_delete_to_trash(client):
    f = client.home / "renombrar.txt"
    f.write_text("x", encoding="utf-8")
    r = client.post("/api/files/rename", headers=auth(client.cfg),
                    json={"path": str(f), "name": "nuevo nombre.txt"})
    assert r.status_code == 200
    new = Path(r.json()["path"])
    assert new.is_file() and not f.exists()

    r = client.post("/api/files/delete", headers=auth(client.cfg), json={"path": str(new)})
    assert r.status_code == 200
    trash = Path(r.json()["trash"])
    assert trash.is_file() and not new.exists()
    assert trash.parent.name == "G3G3AI-papelera"

    # Los proyectos avisan (400) si el documento no existe.
    ghost = client.home / "no-existe.md"
    r = client.post("/api/projects", headers=auth(client.cfg), json={"name": "X", "files": [str(ghost)]})
    assert r.status_code == 400 and "no existe" in r.json()["detail"]


# --- #14: mensaje de relojes y apertura real --------------------------------------------------------
def test_sync_remote_error_has_no_html_and_mentions_clock(tmp_path):
    from g3g3ai.sync import remote_error_text
    text = remote_error_text(502, "<html><body><h1>Bad Gateway</h1></body></html>")
    assert "<" not in text and "Bad Gateway" in text
    from g3g3ai.sync import Sync
    from g3g3ai.config import Config
    from g3g3ai.db import DB
    from g3g3ai.memory import Memory
    c = Config(tmp_path / "config.json")
    c.set("sync_key", "ABCD-EFGH-IJKL-MNOP")
    db = DB(tmp_path / "b.db")
    s = Sync(c, db, Memory(db))
    with pytest.raises(Exception) as bad:      # un token Fernet inválido también puede ser un reloj desviado
        s.open(b"no-es-un-token")
    err = str(bad.value)
    assert "hora" in err and "clave" in err


def test_sync_used_code_vs_expired():
    from g3g3ai.pairing import PairError, Pairing
    p = Pairing()
    code, _ = p.new_code()
    p.redeem(code)
    with pytest.raises(PairError) as used:
        p.redeem(code)
    assert "ya se usó" in str(used.value)
    code2, _ = p.new_code()
    p._expires = 0                       # simula que pasó el tiempo (mismo proceso)
    with pytest.raises(PairError) as expired:
        p.redeem(code2)
    assert "caducado" in str(expired.value)


# --- FTS5: mismos resultados que la búsqueda directa ------------------------------------------------
def test_search_fts_matches_fallback(client):
    db = client.app.state.db
    conv = db.create_conversation("Una charla", provider="local", model="x")
    db.add_message(conv["id"], "user", "Hola, esto es un programa especial de prueba")
    db.add_message(conv["id"], "assistant", "Claro, el programa funciona")
    fts = db.search("programa")
    assert [o["id"] for o in fts] == [conv["id"]]
    if db.fts_messages:
        db.fts_messages = False
        try:
            fallback = db.search("programa")
        finally:
            db.fts_messages = True
        assert [o["id"] for o in fallback] == [o["id"] for o in fts]
    # Palabras cortas (<3) siguen encontrándose por la búsqueda directa.
    assert db.search("el")


# --- #21: los endpoints de escritorio sólo se aceptan desde el propio equipo ------------------------
def test_desktop_routes_are_local_only():
    from g3g3ai.desktop_extras import is_local_request
    assert is_local_request(SimpleNamespace(client=SimpleNamespace(host="127.0.0.1")))
    assert is_local_request(SimpleNamespace(client=SimpleNamespace(host="::1")))
    assert not is_local_request(SimpleNamespace(client=SimpleNamespace(host="192.168.1.50")))


# --- #20: Android con XML válido, sin backup y sin texto plano global -------------------------------
def test_android_network_config_is_valid_and_locked_down():
    root = Path(__file__).resolve().parents[1]
    xml = root / "android" / "app" / "src" / "main" / "res" / "xml" / "network_security_config.xml"
    tree = ET.parse(xml)
    base = tree.getroot().find("base-config")
    assert base is not None and base.get("cleartextTrafficPermitted") == "false"
    domains = [d.text for d in tree.getroot().iter("domain")]
    assert {"localhost", "10.0.2.2"} <= set(domains) and "ts.net" in domains
    manifest = ET.parse(root / "android" / "app" / "src" / "main" / "AndroidManifest.xml")
    app = manifest.getroot().find("application")
    assert app.get("{http://schemas.android.com/apk/res/android}allowBackup") == "false"
    assert app.get("{http://schemas.android.com/apk/res/android}usesCleartextTraffic") is None
