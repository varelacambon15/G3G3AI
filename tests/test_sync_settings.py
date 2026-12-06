"""Ajustes y claves API al sincronizar: se mezclan por clave y nunca se pierde una clave."""
from __future__ import annotations

import json

from g3g3ai.cloudsync import CloudSync
from g3g3ai.config import Config
from g3g3ai.db import DB
from g3g3ai.memory import Memory
from g3g3ai.sync import Sync


def provider(pid: str, key: str = "", **extra) -> dict:
    return {"id": pid, "name": pid, "type": "openai", "base_url": f"https://{pid}.example/v1",
            "api_key": key, "enabled": True, **extra}


def device(tmp_path, name: str, providers: list | None = None, synced: bool | None = None, **extra):
    """Crea un equipo. Por defecto el json queda como una instalación anterior a `settings_synced`, así que la
    migración de `config.py` decide si está configurado; con `synced` se fija a mano."""
    path = tmp_path / name / "config.json"
    cfg = Config(path)
    if providers is not None:
        cfg.data["providers"] = providers
    cfg.data.update(extra)
    if synced is not None:
        cfg.data["settings_synced"] = synced
    cfg.save()
    if synced is None:
        stored = json.loads(path.read_text("utf-8"))
        stored.pop("settings_synced", None)          # como un config.json escrito por una versión anterior
        path.write_text(json.dumps(stored), "utf-8")
        cfg = Config(path)                           # recarga → migración de settings_synced
    db = DB(tmp_path / name / f"{name}.db")
    return cfg, Sync(cfg, db, Memory(db))


def stamps_for(providers: list, when: float) -> dict:
    return {f"providers:{p['id']}": when for p in providers}


def test_laptop_new_gets_providers_and_pc_keeps_keys(tmp_path):
    """El PC tiene proveedores con clave; el portátil nuevo cambia un ajuste después. Nadie pierde nada."""
    pc_provs = [provider("opencode-go", "sk-go"), provider("zai", "sk-zai")]
    cfg_pc, sync_pc = device(tmp_path, "pc", pc_provs, settings_updated=1000.0,
                             settings_stamps=stamps_for(pc_provs, 1000.0))
    cfg_lap, sync_lap = device(tmp_path, "portatil")
    assert not cfg_lap["settings_synced"]

    # El portátil cambia un ajuste ANTES de conectar: su marca global queda más nueva que la del PC.
    cfg_lap.update_public({"model_favorites": ["local::local"]})
    assert cfg_lap["settings_updated"] > 1000

    sync_lap.apply(sync_pc.export(0))
    assert {p["id"]: p["api_key"] for p in cfg_lap["providers"]}["opencode-go"] == "sk-go"
    assert cfg_lap.provider("zai")["api_key"] == "sk-zai"
    assert cfg_lap.provider("opencode-go") is not None      # el PC sí lo tenía; no se borra
    assert cfg_lap["settings_synced"]

    # Y de vuelta al PC: conserva sus proveedores y claves.
    sync_pc.apply(sync_lap.export(0))
    assert cfg_pc.provider("opencode-go")["api_key"] == "sk-go"
    assert cfg_pc.provider("zai")["api_key"] == "sk-zai"


def test_old_remote_without_stamps_never_erases_keys(tmp_path):
    """Un archivo de una versión antigua (sin marcas por clave) no pisa lo que ya hay en el equipo bueno."""
    local = [provider("zai", "sk-local")]
    cfg, sync = device(tmp_path, "pc", local, settings_updated=1000.0,
                       settings_stamps=stamps_for(local, 1000.0), temperature=0.3)
    assert cfg["settings_synced"]                       # configurado con claves → no es «equipo nuevo»
    remote = {"updated": 2000.0, "values": {
        "providers": [provider("zai", "", base_url="https://otro.example/v1"), provider("nuevo", "sk-nuevo")],
        "temperature": 0.2,                             # no vacío aquí: no se toca
        "voice_language": "",                           # vacío: tampoco borra
        "model_hidden": ["x"],                          # aquí estaba vacío: se rellena
    }}
    sync.apply({"settings": remote})
    assert cfg["temperature"] == 0.3
    assert cfg["voice_language"] == "auto"
    assert cfg["model_hidden"] == ["x"]                 # sólo se rellenan huecos
    assert cfg.provider("zai")["api_key"] == "sk-local"
    assert cfg.provider("zai")["base_url"] == "https://zai.example/v1"   # no se pisa la URL del equipo bueno
    assert [p["id"] for p in cfg["providers"]] == ["zai", "nuevo"]       # el local primero, los nuevos al final


def test_newer_real_provider_change_propagates(tmp_path):
    """Un cambio de verdad en el proveedor (URL base) sí llega, sin perder la clave."""
    local = [provider("zai", "sk-local", base_url="https://viejo.example/v1")]
    cfg, sync = device(tmp_path, "pc", local, settings_updated=1000.0,
                       settings_stamps=stamps_for(local, 1000.0))
    remote = {"updated": 2000.0, "stamps": {"providers:zai": 2000.0}, "values": {
        "providers": [provider("zai", "", base_url="https://nuevo.example/v1")],
    }}
    sync.apply({"settings": remote})
    got = cfg.provider("zai")
    assert got["base_url"] == "https://nuevo.example/v1"
    assert got["api_key"] == "sk-local"


def test_new_device_remote_wins_until_synced(tmp_path):
    """En un equipo que nunca ha recibido ajustes, gana el remoto aunque sus marcas sean más viejas."""
    cfg, sync = device(tmp_path, "nuevo", settings_updated=5000.0, settings_stamps={"temperature": 5000.0})
    sync.apply({"settings": {"updated": 1000.0, "stamps": {"temperature": 1000.0},
                             "values": {"temperature": 0.2}}})
    assert cfg["temperature"] == 0.2
    assert cfg["settings_synced"]
    # Ya sincronizado: una marca más vieja no vuelve a pisar lo que hay.
    sync.apply({"settings": {"updated": 1500.0, "stamps": {"temperature": 1500.0},
                             "values": {"temperature": 0.3}}})
    assert cfg["temperature"] == 0.2


def test_configured_pc_is_not_fresh_and_keeps_everything(tmp_path):
    """El PC (con claves, un proveedor apagado a propósito y su router) no pierde nada ante el portátil nuevo."""
    pc_provs = [provider("opencode-go", "sk-go"), provider("zai", "sk-zai", enabled=False),
                provider("claude", "sk-claude")]
    cfg_pc, sync_pc = device(tmp_path, "pc", pc_provs, settings_updated=1000.0,
                             settings_stamps=stamps_for(pc_provs, 1000.0),
                             router_mode="smart", router_strong="opencode-go/mimo",
                             router_fast="zai/glm", temperature=0.4, context_budget=30000)
    assert cfg_pc["settings_synced"] is True            # migración: ya estaba configurado

    cfg_lap, sync_lap = device(tmp_path, "portatil")
    assert cfg_lap["settings_synced"] is False          # instalación nueva
    # El asistente del portátil cambió sólo dos ajustes; el resto son sus valores por defecto.
    cfg_lap.data.update(temperature=0.2, web_provider="brave", settings_updated=8000.0,
                        settings_stamps={"temperature": 8000.0, "web_provider": 8000.0})
    cfg_lap.save()

    sync_pc.apply(sync_lap.export(0))
    assert cfg_pc["temperature"] == 0.2                 # sí cambió en el portátil
    assert cfg_pc["web_provider"] == "brave"
    assert cfg_pc["router_mode"] == "smart"             # el portátil no las tocó: no ganan por su fecha global
    assert cfg_pc["router_strong"] == "opencode-go/mimo"
    assert cfg_pc["router_fast"] == "zai/glm"
    assert cfg_pc["context_budget"] == 30000
    assert cfg_pc.provider("zai")["enabled"] is False   # apagado a propósito: sigue apagado
    assert {p["id"]: p["api_key"] for p in cfg_pc["providers"]}["opencode-go"] == "sk-go"
    assert cfg_pc.provider("zai")["api_key"] == "sk-zai"
    assert cfg_pc.provider("claude")["api_key"] == "sk-claude"
    assert cfg_pc.provider("claude")["base_url"] == "https://claude.example/v1"


def test_old_remote_from_laptop_does_not_overwrite_configured_pc(tmp_path):
    """Un archivo antiguo de la nube (sin stamps, updated más nuevo, proveedores por defecto) no pisa el PC."""
    local = [provider("zai", "sk-local"), provider("opencode-go", "sk-go", enabled=False)]
    cfg, sync = device(tmp_path, "pc", local, settings_updated=1000.0,
                       settings_stamps=stamps_for(local, 1000.0),
                       temperature=0.4, router_strong="opencode-go/mimo", model_hidden=["x"])
    assert cfg["settings_synced"] is True
    remote = {"updated": 5000.0, "values": {
        "providers": [provider("zai", ""), provider("opencode-go", ""), provider("nuevo", "sk-nuevo")],
        "temperature": 0.1,
        "router_strong": "local::local",
        "model_hidden": [],
        "hf_token": "hf-nuevo",                        # aquí estaba vacío: se rellena
    }}
    sync.apply({"settings": remote})
    assert cfg["temperature"] == 0.4
    assert cfg["router_strong"] == "opencode-go/mimo"
    assert cfg["model_hidden"] == ["x"]
    assert cfg["hf_token"] == "hf-nuevo"
    assert [p["id"] for p in cfg["providers"]] == ["zai", "opencode-go", "nuevo"]
    assert cfg.provider("zai")["api_key"] == "sk-local"
    assert cfg.provider("zai")["base_url"] == "https://zai.example/v1"
    assert cfg.provider("opencode-go")["enabled"] is False
    assert cfg.provider("opencode-go")["api_key"] == "sk-go"
    assert cfg.provider("opencode-go")["base_url"] == "https://opencode-go.example/v1"
    assert cfg.provider("nuevo")["api_key"] == "sk-nuevo"


def test_laptop_new_mirrors_configured_pc(tmp_path):
    """Un portátil nuevo (sin ajustes propios) queda igual que el PC: proveedores, claves y router."""
    pc_provs = [provider("opencode-go", "sk-go"), provider("zai", "sk-zai"),
                provider("claude", "sk-claude", enabled=False)]
    cfg_pc, sync_pc = device(tmp_path, "pc", pc_provs, settings_updated=1000.0,
                             settings_stamps=stamps_for(pc_provs, 1000.0),
                             router_mode="local_first", router_strong="opencode-go/step",
                             router_fast="zai/glm", model_favorites=["a::b"], context_budget=12000)
    cfg_lap, sync_lap = device(tmp_path, "portatil")
    assert cfg_lap["settings_synced"] is False

    sync_lap.apply(sync_pc.export(0))
    assert [[p["id"], p["api_key"], p["enabled"]] for p in cfg_lap["providers"][:3]] == [
        ["opencode-go", "sk-go", True], ["zai", "sk-zai", True], ["claude", "sk-claude", False]]
    for k in ("router_mode", "router_strong", "router_fast", "model_favorites", "context_budget",
              "temperature", "default_system_prompt"):
        assert cfg_lap[k] == cfg_pc[k]
    assert cfg_lap["settings_synced"]


def test_cloud_folder_merges_and_has_rescue(tmp_path):
    """Copia en la nube (carpeta temporal): llegan claves y el botón de rescate fuerza los ajustes remotos."""
    onedrive = tmp_path / "OneDrive"
    onedrive.mkdir()
    pc_provs = [provider("opencode-go", "sk-go"), provider("zai", "sk-zai")]
    cfg_pc, sync_pc = device(tmp_path, "pc", pc_provs, settings_updated=1000.0,
                             settings_stamps=stamps_for(pc_provs, 1000.0), temperature=0.1)
    cloud_pc = CloudSync(cfg_pc, sync_pc)
    r = cloud_pc.setup(str(onedrive), "secreto-largo", True)
    assert r["pushed"]

    cfg_lap, sync_lap = device(tmp_path, "portatil")
    cloud_lap = CloudSync(cfg_lap, sync_lap)
    cloud_lap.setup(str(onedrive), "secreto-largo", True)
    assert cfg_lap.provider("zai")["api_key"] == "sk-zai"
    assert cfg_lap.provider("opencode-go")["api_key"] == "sk-go"
    assert cfg_lap["temperature"] == 0.1
    assert cfg_lap["settings_synced"]

    # El PC cambia la temperatura y publica; el portátil la cambia después (marca más nueva).
    cfg_pc.update_public({"temperature": 0.2})
    cfg_pc.data["settings_stamps"]["temperature"] = 9e9        # más nueva que la del portátil
    cfg_pc.data["settings_updated"] = 9e9
    cfg_pc.save()
    cloud_pc.push(force=True)
    cfg_lap.data["temperature"] = 0.9
    cfg_lap.data["settings_stamps"]["temperature"] = 1e10
    cfg_lap.data["settings_updated"] = 1e10
    cfg_lap.save()
    cloud_lap.pull(force=True)
    assert cfg_lap["temperature"] == 0.9                       # lo local es más nuevo: no se pisa solo

    res = cloud_lap.pull_settings()                            # rescate: gana la nube una vez
    assert cfg_lap["temperature"] == 0.2
    assert res["summary"]["settings"] == 1
    assert cfg_lap.provider("zai")["api_key"] == "sk-zai"      # las claves no se borran


def test_cloud_pull_settings_endpoint(tmp_path):
    """El botón de rescate funciona de punta a punta (endpoint POST /api/cloud/pull-settings)."""
    import socket

    from fastapi.testclient import TestClient

    from g3g3ai.server import create_app

    def free_port():
        s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p

    def device(name):
        d = tmp_path / name
        cfg = Config(d / "config.json")
        cfg.data.update(localhost_without_token=False, autoload_last_model=False, file_roots=[str(d)],
                        write_roots=[str(d)], models_dir=str(d / "models"), llama_port=free_port())
        cfg.save()
        return cfg, create_app(cfg, data_dir=d)

    onedrive = tmp_path / "OneDrive"
    onedrive.mkdir()
    cfg_pc, app_pc = device("pc")
    cfg_lap, app_lap = device("portatil")
    with TestClient(app_pc) as pc, TestClient(app_lap) as lap:
        hp, hl = {"Authorization": f"Bearer {cfg_pc['token']}"}, {"Authorization": f"Bearer {cfg_lap['token']}"}
        s = pc.get("/api/settings", headers=hp).json()
        s["providers"].append(provider("zai", "sk-zai"))
        pc.put("/api/settings", headers=hp, json=s)
        pc.post("/api/cloud/setup", headers=hp, json={"dir": str(onedrive), "password": "secreto-largo"})
        lap.post("/api/cloud/setup", headers=hl, json={"dir": str(onedrive), "password": "secreto-largo"})
        assert cfg_lap.provider("zai")["api_key"] == "sk-zai"
        pc.post("/api/cloud/now", headers=hp)       # el PC recibe una vez los ajustes (deja de ser «equipo nuevo»)

        # El portátil cambia un ajuste después (marca más nueva) y el PC publica otro valor en la nube.
        cfg_lap.update_public({"temperature": 0.9})
        cfg_pc.update_public({"temperature": 0.2})
        pc.post("/api/cloud/now", headers=hp)
        r = lap.post("/api/cloud/pull-settings", headers=hl)
        assert r.status_code == 200
        assert cfg_lap["temperature"] == 0.2
        assert cfg_lap.provider("zai")["api_key"] == "sk-zai"

