"""Lote 19: panel de gasto, bloqueo con PIN y exportación de diagnóstico sin secretos."""
from __future__ import annotations

import io
import json
import os
import socket
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("G3G3AI_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("G3G3AI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("G3G3AI_NO_UPDATE_CHECK", "1")
    for m in [m for m in sys.modules if m.startswith("g3g3ai")]:
        del sys.modules[m]
    from fastapi.testclient import TestClient
    from g3g3ai.config import Config
    from g3g3ai.server import create_app

    cfg = Config(tmp_path / "cfg" / "config.json")
    cfg.data.update({"file_roots": [str(tmp_path)], "write_roots": [str(tmp_path)],
                     "localhost_without_token": False, "agent_profile": "standard"})
    cfg.save()
    app = create_app(cfg)
    with TestClient(app) as client:
        yield client, cfg, app, tmp_path


def auth(cfg):
    return {"Authorization": f"Bearer {cfg['token']}"}


def add_usage(db, provider: str, model: str, tin: int, tout: int, cost: float, when: float | None = None) -> int:
    conv = db.create_conversation(provider=provider, model=model)
    mid = db.add_message(conv["id"], "assistant", "hola", meta={
        "provider": provider, "model": model,
        "usage": {"in": tin, "out": tout, "cost": cost}})
    if when is not None:
        db._q("UPDATE messages SET created=? WHERE id=?", (when, mid))
    return mid


def test_usage_por_dia_y_proveedor(env):
    client, cfg, *_ = env
    db = client.app.state.db
    now = time.time()
    month = time.strftime("%Y-%m", time.localtime(now))
    add_usage(db, "openai", "gpt-4o", 100, 50, 0.5, when=now - 86400)
    add_usage(db, "openai", "gpt-4o", 100, 50, 0.25, when=now)
    add_usage(db, "local", "local", 1000, 500, 0.0, when=now)
    u = client.get(f"/api/usage?month={month}", headers=auth(cfg)).json()
    assert u["month"] == month
    assert round(u["total"]["cost"], 4) == 0.75
    assert round(u["providers"]["openai"]["cost"], 4) == 0.75
    assert u["providers"]["local"]["cost"] == 0
    assert len(u["days"]) >= 28
    used = [d for d in u["days"] if d["calls"]]
    assert len(used) >= 1 and sum(d["cost"] for d in used) == pytest.approx(0.75)
    assert "previous" in u and "delta_pct" in u


def test_avisos_una_vez_por_umbral(env):
    client, cfg, *_ = env
    from g3g3ai import costs
    db = client.app.state.db
    cfg.set("budget_monthly", 10)
    add_usage(db, "openai", "gpt-4o", 0, 0, 8.5, when=time.time())
    assert costs.check_thresholds(cfg, db) == [80]
    assert costs.check_thresholds(cfg, db) == []          # ni repetido ni al 100 todavía
    add_usage(db, "openai", "gpt-4o", 0, 0, 1.6, when=time.time())
    assert costs.check_thresholds(cfg, db) == [100]
    assert costs.check_thresholds(cfg, db) == []


def test_hard_stop_pago_parado_local_sigue_y_override(env):
    client, cfg, *_ = env
    db = client.app.state.db
    cfg.data.update({"budget_monthly": 1, "budget_hard_stop": True})
    cfg.save()
    add_usage(db, "openai", "gpt-4o", 0, 0, 2.0, when=time.time())
    h = auth(cfg)
    r = client.post("/api/chat", headers=h, json={"provider": "openai", "model": "gpt-4o", "message": "hola"})
    assert r.status_code == 402
    body = r.json()
    assert body["budget_stop"] is True and "tope mensual" in body["detail"].lower()
    # Los locales no se paran por el tope (la comprobación central lo confirma sin red).
    from g3g3ai import costs
    assert costs.budget_block(cfg, db, "local", "local")["blocked"] is False
    r_local = client.post("/api/chat", headers=h, json={"provider": "local", "model": "local", "message": "hola"})
    assert r_local.status_code != 402
    # «Seguir este mes de todos modos» deja de bloquear hasta el mes siguiente.
    assert client.post("/api/usage/override", headers=h).json()["ok"] is True
    assert costs.budget_block(cfg, db, "openai", "gpt-4o")["blocked"] is False
    r2 = client.post("/api/chat", headers=h, json={"provider": "openai", "model": "gpt-4o", "message": "hola"})
    assert r2.status_code != 402


def test_bloqueo_pin_cookie_bearer_y_reset(env):
    client, cfg, app, tmp = env
    h = auth(cfg)
    r = client.post("/api/lock/setup", headers=h, json={"pin": "1234", "after_minutes": 5})
    assert r.status_code == 200 and r.json()["enabled"] is True
    assert cfg["lock_pin_hash"] and cfg["lock_pin_hash"] != "1234"
    assert cfg["lock_pin_salt"] and len(cfg["lock_pin_salt"]) >= 16
    # La config pública no enseña el hash (y mucho menos el PIN).
    public = client.get("/api/settings", headers=h).json()
    assert public["lock_pin_hash"] not in ("1234", cfg["lock_pin_hash"])
    # Cookie (interfaz) bloqueada; Bearer (extensión/Android) sigue.
    client.post("/api/lock/lock", headers=h)
    client.post("/api/login", json={"token": cfg["token"]})     # sesión de interfaz por cookie
    assert client.get("/api/conversations").status_code == 423
    assert client.get("/api/conversations", headers=h).status_code == 200
    st = client.get("/api/status").json()
    assert st["locked"] is True and st["token"] is None
    # PIN incorrecto y luego correcto.
    assert client.post("/api/lock/unlock", json={"pin": "0000"}).status_code == 401
    assert client.post("/api/lock/unlock", json={"pin": "1234"}).status_code == 200
    assert client.get("/api/conversations").status_code == 200
    # Cinco fallos: espera creciente (429).
    client.post("/api/lock/lock", headers=h)
    for _ in range(4):
        assert client.post("/api/lock/unlock", json={"pin": "9999"}).status_code == 401
    assert client.post("/api/lock/unlock", json={"pin": "9999"}).status_code == 429
    # --reset-lock desde el propio equipo.
    res = subprocess.run([sys.executable, "-m", "g3g3ai", "--reset-lock"], cwd=str(Path(__file__).parents[1]),
                         env=os.environ.copy(), capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    from g3g3ai.config import Config
    fresh = Config(tmp / "cfg" / "config.json")
    assert fresh["lock_enabled"] is False and fresh["lock_pin_hash"] == ""


def test_zip_diagnostico_sin_secretos(env):
    client, cfg, app, tmp = env
    cfg.data.update({"token": "token-secreto-123", "github_token": "ghp_SECRETO",
                     "web_api_key": "brave-SECRETO", "hf_token": "hf_SECRETO",
                     "sync_key": "sincro-SECRETO", "cloud_password": "nube-SECRETO",
                     "lock_pin_hash": "hash-secreto-abcdef", "lock_pin_salt": "sal-secreta-123456"})
    cfg.set("providers", [{"id": "openai", "name": "OpenAI", "type": "openai",
                           "base_url": "https://api.openai.com/v1", "api_key": "sk-SECRETO", "enabled": True}])
    cfg.save()
    r = client.get("/api/diagnostics/export?full=false", headers=auth(cfg))
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/zip")
    zf = zipfile.ZipFile(io.BytesIO(r.content))
    names = zf.namelist()
    assert "informe.txt" in names and "ajustes.json" in names and "logs/g3g3ai.log" in names
    blob = b"".join(zf.read(n) for n in names if not n.endswith(".zip"))
    for secret in (b"token-secreto-123", b"ghp_SECRETO", b"brave-SECRETO", b"hf_SECRETO", b"sincro-SECRETO",
                   b"nube-SECRETO", b"sk-SECRETO", b"hash-secreto-abcdef", b"sal-secreta-123456"):
        assert secret not in blob, secret
    ajustes = json.loads(zf.read("ajustes.json"))
    assert ajustes["token"] == "••••••••"
    provs = json.loads(zf.read("proveedores.json"))
    assert provs[0]["api_key_set"] is True and "api_key" not in provs[0]


def test_ajustes_generales_no_tocan_el_bloqueo(env):
    """Quitar o cambiar el PIN sólo se puede desde /api/lock (que pide el PIN), no guardando Ajustes."""
    _client, cfg, app, _tmp = env
    app.state.lock.set_pin("4321")
    before = (cfg["lock_pin_hash"], cfg["lock_pin_salt"])
    cfg.update_public({"lock_enabled": False, "lock_pin_hash": "", "lock_pin_salt": "", "lock_webauthn": "x"})
    assert cfg["lock_enabled"] is True
    assert (cfg["lock_pin_hash"], cfg["lock_pin_salt"]) == before
    assert cfg["lock_webauthn"] == ""
