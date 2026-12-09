"""Indicador de uso y cuota para todos los proveedores de la nube."""
import time
from pathlib import Path

from test_app import auth, env  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent


def _iso(secs: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + secs))


def test_zai_nombra_los_medidores_genericos_por_su_reinicio():
    from g3g3ai import providers as P
    now_ms = int(time.time() * 1000)
    payload = {"data": {"limits": [
        {"type": "credit_limit", "percentage": 29, "nextResetTime": now_ms + 3 * 3600 * 1000},
        {"type": "credit_limit", "percentage": 49, "nextResetTime": now_ms + 3 * 86400 * 1000}]}}
    names = [m["name"] for m in P._zai_meters(payload, 200)["meters"]]
    assert names == ["5 horas", "Semana"]


def _nube(cfg, pid="openaix", base="https://api.example.invalid/v1"):
    cfg.data["providers"] = list(cfg.data.get("providers") or []) + [
        {"id": pid, "name": "OpenAI X", "type": "openai", "base_url": base, "api_key": "k", "enabled": True}]
    cfg.save()


def test_proveedor_sin_consulta_de_saldo_muestra_gasto_y_limite_propio(env):
    client, cfg, home, tmp = env
    h = auth(cfg)
    _nube(cfg)
    lim = client.get("/api/providers/openaix/limits", headers=h).json()
    assert lim["kind"] == "spend" and lim["spend"]["cost"] == 0 and lim["spend"]["remaining"] is None
    r = client.put("/api/providers/openaix/budget", headers=h, json={"usd": 20}).json()
    assert r["spend"]["budget"] == 20 and r["spend"]["remaining"] == 20
    assert client.put("/api/providers/openaix/budget", headers=h, json={"usd": "abc"}).status_code == 400
    assert client.put("/api/providers/nope/budget", headers=h, json={"usd": 5}).status_code == 404
    off = client.put("/api/providers/openaix/budget", headers=h, json={"usd": 0}).json()
    assert off["spend"]["remaining"] is None


def test_lista_de_todos_los_proveedores_excluye_el_local(env):
    client, cfg, home, tmp = env
    h = auth(cfg)
    _nube(cfg)
    _nube(cfg, "local-x", "http://127.0.0.1:9999/v1")
    ids = [p["id"] for p in client.get("/api/limits/all", headers=h).json()["providers"]]
    assert "openaix" in ids and "local-x" not in ids and "local" not in ids


def test_indicador_sale_para_todos_los_proveedores_de_la_nube():
    js = (ROOT / "g3g3ai/static/js/models-ui.js").read_text(encoding="utf-8")
    assert "function limitSummary" in js and 'd.kind === "spend"' in js and "/api/limits/all" in js
