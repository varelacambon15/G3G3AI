"""Lote 15: correcciones de la auditoría de IA local (hallazgos 1–21) y mejoras M1/M5/M7."""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from test_app import _FakeHubClient, _write_gguf, auth, env, free_port, load_model  # noqa: F401


_ultimo_mtime = 0


def _bump_mtime(folder: Path) -> None:
    """Fuerza un mtime del directorio estrictamente creciente. La caché de local_models se invalida por
    el mtime de la carpeta y, con reloj grueso (tmpfs, contenedores, GH Actions), escribir dos archivos
    seguidos no cambia el mtime: la firma queda igual y el test fallaba al azar (además, la escritura
    posterior «resetea» el mtime que el bump había adelantado). El valor recordado garantiza que cada
    llamada deja un mtime mayor que todas las anteriores, venga el reloj de donde venga."""
    global _ultimo_mtime
    st = folder.stat()
    nuevo = max(st.st_mtime_ns, _ultimo_mtime) + 1_000_000
    os.utime(folder, ns=(st.st_atime_ns, nuevo))
    _ultimo_mtime = nuevo


def _wait_until(fn, timeout: float = 10.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.05)
    return False


class _FakeProc:
    """Proceso falso para probar el cierre del motor sin arrancar llama-server."""

    def __init__(self, pid: int = 999_999):
        self.pid = pid
        self.terminated = False
        self.killed = False

    def poll(self):
        return None

    def terminate(self):
        self.terminated = True

    def kill(self):
        self.killed = True

    def wait(self, timeout=None):
        return 0


# --- Hallazgo 1: elección del motor por variante -------------------------------------------
def test_find_llama_server_prefers_variant_and_bundled(env, tmp_path, monkeypatch):
    from g3g3ai import extras
    from g3g3ai import llama as L
    from g3g3ai.config import DATA_DIR

    engine = Path(DATA_DIR) / "engine"
    cpu = engine / "llama-b13019-bin-win-cpu-x64" / L.EXE
    vulkan = engine / "llama-b13019-bin-win-vulkan-x64" / L.EXE
    for p in (cpu, vulkan):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
        p.chmod(0o755)                      # en Linux/macOS solo cuenta si es ejecutable
    monkeypatch.setattr(extras, "llama_server", lambda prefer: None)
    L.clear_binary_cache()
    assert Path(L.find_llama_server("", prefer_gpu=True)).parent.name.endswith("vulkan-x64")
    L.clear_binary_cache()
    assert Path(L.find_llama_server("", prefer_gpu=False)).parent.name.endswith("cpu-x64")
    # La edición completa manda sobre las carpetas del instalador (pero el motor configurado manda sobre todo)
    bundled = tmp_path / "G3G3AI-extras" / "llama-vulkan" / L.EXE
    bundled.parent.mkdir(parents=True)
    bundled.write_bytes(b"x")
    bundled.chmod(0o755)
    monkeypatch.setattr(extras, "llama_server", lambda prefer: bundled if prefer else None)
    L.clear_binary_cache()
    assert L.find_llama_server("", prefer_gpu=True) == str(bundled)
    L.clear_binary_cache()
    assert Path(L.find_llama_server("", prefer_gpu=False)).parent.name.endswith("cpu-x64")


# --- Hallazgo 2: RAM en Windows/macOS ------------------------------------------------------
def test_meminfo_has_ram_outside_linux(env):
    from g3g3ai import server as S
    S._mem_cache.update(t=0.0, v={})
    memory = S.meminfo()
    if sys.platform in ("win32", "darwin"):
        assert memory.get("total", 0) > 0 and memory.get("available", 0) > 0
    else:
        assert memory.get("total", 0) >= 0


# --- Hallazgo 3: caché de local_models, hash del .part y ruta del binario -------------------
def test_local_models_cache_and_partials(env):
    from g3g3ai import hub as H
    _, cfg, _, tmp = env
    hub = H.Hub(cfg)
    folder = hub.models_dir / "org__repo"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "a-Q4_K_M.gguf").write_bytes(b"GGUF" + b"\0" * 10)
    first = hub.local_models()
    assert any(m["name"] == "a-Q4_K_M.gguf" for m in first)
    (folder / "b-Q4_K_M.gguf").write_bytes(b"GGUF" + b"\0" * 10)  # cambia la firma del directorio
    _bump_mtime(folder)
    second = hub.local_models()
    assert any(m["name"] == "b-Q4_K_M.gguf" for m in second)
    (folder / "c-Q4_K_M.gguf.part").write_bytes(b"GGUF" + b"\0" * 4)
    _bump_mtime(folder)
    part = next(m for m in hub.local_models() if m["name"] == "c-Q4_K_M.gguf")
    assert part["partial"] is True and part["path"].endswith("c-Q4_K_M.gguf")


def test_part_is_not_hashed_without_published_hash(env, tmp_path, monkeypatch):
    from g3g3ai import hub as H
    _, cfg, _, tmp = env
    hub = H.Hub(cfg)
    body = b"GGUF" + b"0123456789" * 100
    target = tmp_path / "modelo.gguf"
    target.with_name(target.name + ".part").write_bytes(body[:40])
    monkeypatch.setattr(H, "_hash_file", lambda *a: (_ for _ in ()).throw(AssertionError("no debe hashear")))
    d = {"repo": "org/repo", "files": ["modelo.gguf"], "done": 0, "total": len(body), "speed": 0.0}
    asyncio.run(hub._download_one(_FakeHubClient(body[40:], status=206), d, "modelo.gguf", target, None))
    assert target.read_bytes() == body


def test_find_llama_server_is_cached_until_engine_changes(env, monkeypatch):
    from g3g3ai import extras
    from g3g3ai import llama as L
    from g3g3ai.config import DATA_DIR
    monkeypatch.setattr(extras, "llama_server", lambda prefer: None)
    L.clear_binary_cache()
    first = L.find_llama_server("", False)
    assert L.find_llama_server("", False) == first
    engine = Path(DATA_DIR) / "engine"
    (engine / "otra-vulkan-x64").mkdir(parents=True, exist_ok=True)
    (engine / "otra-vulkan-x64" / L.EXE).write_bytes(b"x")
    (engine / "otra-vulkan-x64" / L.EXE).chmod(0o755)
    L.clear_binary_cache()
    assert L.find_llama_server("", False) != first


# --- Hallazgo 4: descargas duplicadas y archivos ya presentes ------------------------------
def test_hub_start_reuses_live_download_and_api_returns_409(env):
    from g3g3ai import hub as H
    client, cfg, *_ = env
    hub = client.app.state.hub

    async def main():
        async def slow(d, dest):
            await asyncio.sleep(30)
        hub._run = slow
        a = hub.start("org/repo", ["x.gguf"])
        b = hub.start("org/repo", ["x.gguf"])
        assert a["id"] == b["id"] and b.get("reused")
    asyncio.run(main())
    h = auth(cfg)
    r = client.post("/api/hub/download", headers=h, json={"repo": "org/repo", "files": ["x.gguf"]})
    assert r.status_code == 409 and "en curso" in r.json()["detail"]


def test_existing_file_is_validated_and_resumed(env, tmp_path):
    from g3g3ai import hub as H
    _, cfg, _, _ = env
    hub = H.Hub(cfg)
    body = b"GGUF" + b"0123" * 100

    # Truncado pero con mágico correcto: se trata como .part y se reanuda
    target = tmp_path / "truncado.gguf"
    target.write_bytes(body[:20])
    d = {"repo": "org/repo", "files": ["x"], "done": 0, "total": len(body), "speed": 0.0}
    asyncio.run(hub._download_one(_FakeHubClient(body), d, "x", target, None, len(body)))
    assert target.read_bytes() == body

    # Basura que no es GGUF: se descarta y se vuelve a bajar
    bad = tmp_path / "basura.gguf"
    bad.write_bytes(b"XXXX" + b"\0" * 20)
    d = {"repo": "org/repo", "files": ["x"], "done": 0, "total": len(body), "speed": 0.0}
    asyncio.run(hub._download_one(_FakeHubClient(body), d, "x", bad, None, len(body)))
    assert bad.read_bytes() == body


# --- Hallazgo 5: descargas persistentes y reanudadas al arrancar ---------------------------
def test_downloads_are_persisted_and_resumed(env):
    from g3g3ai import hub as H
    _, cfg, _, _ = env
    hub = H.Hub(cfg)
    H.DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    (H.DOWNLOAD_DIR / "abc.json").write_text(json.dumps(
        {"id": "abc", "repo": "org/repo", "files": ["grande.gguf"], "kind": "modelo"}), encoding="utf-8")

    async def main():
        async def noop(d, dest):
            await asyncio.sleep(30)
        hub._run = noop
        assert hub.resume() == 1
        assert any(d["repo"] == "org/repo" for d in hub.downloads.values())
    asyncio.run(main())


# --- Hallazgo 6: plazo adaptativo y cierre del motor al agotarse ---------------------------
def test_load_timeout_is_adaptive_and_closes_the_engine(env, tmp_path, monkeypatch):
    from g3g3ai import llama as L
    client, cfg, *_ = env
    assert L.load_timeout_seconds(3) == 300
    assert L.load_timeout_seconds(20) == 1800

    monkeypatch.setattr(L, "load_timeout_seconds", lambda gb: 0)
    monkeypatch.setattr(L.LlamaManager, "_kill_tree", staticmethod(lambda proc: None))
    manager = L.LlamaManager(cfg)
    proc = _FakeProc()
    manager.model_path = str(tmp_path / "modelo.gguf")
    manager.proc = proc
    manager.state = "loading"
    asyncio.run(manager._wait_ready(proc))
    assert manager.state == "error" and "se cerró el motor" in manager.error
    assert proc.terminated and manager.proc is None


# --- Hallazgo 7: el puerto 200 de otro modelo no da un falso «Listo» ------------------------
def test_health_of_another_model_is_rejected(env, tmp_path, monkeypatch):
    from g3g3ai import llama as L
    client, cfg, *_ = env
    port = free_port()
    script = Path(__file__).parent / "fake_llama_server.py"
    proc = subprocess.Popen([sys.executable, str(script), "-m", "otro.gguf", "--port", str(port)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def healthy():
        try:
            return httpx.get(f"http://127.0.0.1:{port}/health", trust_env=False, timeout=1).status_code == 200
        except httpx.HTTPError:
            return False

    try:
        assert _wait_until(healthy)
        cfg.data["llama_port"] = port
        monkeypatch.setattr(L.LlamaManager, "_kill_tree", staticmethod(lambda p: p.terminate()))
        manager = L.LlamaManager(cfg)
        manager.proc = proc
        manager.model_path = str(tmp_path / "deseado.gguf")
        manager.state = "loading"
        asyncio.run(manager._wait_ready(proc))
        assert manager.state == "error" and "otro programa" in manager.error
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=10)


# --- Hallazgo 8: no recargar si ya está listo con el mismo modelo ---------------------------
def test_second_load_of_the_same_model_does_not_restart(env):
    client, cfg, *_ = env
    h = auth(cfg)
    load_model(client, h)
    before = client.get("/api/llama/status", headers=h).json()
    path = before["model_path"]
    same = client.post("/api/llama/load", headers=h, json={"path": path}).json()
    assert same["state"] == "ready" and same["started_at"] == before["started_at"]


# --- Hallazgo 9: unload limpia el error -----------------------------------------------------
def test_unload_clears_previous_error(env):
    client, cfg, *_ = env
    h = auth(cfg)
    llama = client.app.state.llama
    llama.error = "El modelo no cabe en la memoria"
    st = client.post("/api/llama/unload", headers=h).json()
    assert st["state"] == "stopped" and st["error"] is None


# --- Hallazgos 10 y 21: validación de entradas en español ----------------------------------
def test_local_endpoints_validate_their_input(env, tmp_path):
    client, cfg, home, tmp = env
    h = auth(cfg)
    model = [m for m in client.get("/api/models/local", headers=h).json() if not m["mmproj"]][0]["path"]

    assert client.post("/api/llama/load", headers=h, json={}).status_code == 400
    assert client.post("/api/llama/load", headers=h, json={"ctx": 1000}).status_code == 400
    assert client.post("/api/llama/load", headers=h, json={"path": model, "ctx": "no-es-numero"}).status_code == 400

    outside = tmp / "fuera.gguf"  # ni en models_dir ni en file_roots
    outside.write_bytes(b"GGUF" + b"\0" * 8)
    r = client.post("/api/llama/load", headers=h, json={"path": str(outside)})
    assert r.status_code == 400 and "carpeta de modelos" in r.json()["detail"]

    assert client.post("/api/hub/download", headers=h, json={}).status_code == 400
    assert client.post("/api/hub/download", headers=h, json={"repo": "org/repo", "files": []}).status_code == 400
    assert client.post("/api/hub/download", headers=h,
                       json={"repo": "org/repo", "files": ["../evil.gguf"]}).status_code == 400
    assert client.post("/api/models/quick", headers=h, json={}).status_code == 400
    assert client.post("/api/engine/install", headers=h, json={}).status_code == 400

    # «auto» se acepta en el contexto y el modelo cargado queda listo
    ok = client.post("/api/llama/load", headers=h, json={"path": model, "ctx": "auto"})
    assert ok.status_code == 200 and ok.json()["state"] in ("loading", "ready")


# --- Hallazgo 11: errores de descarga en español y reintentos ------------------------------
def test_download_errors_are_translated_and_retried(env, tmp_path, monkeypatch):
    from g3g3ai import hub as H
    _, cfg, _, _ = env
    hub = H.Hub(cfg)
    req = httpx.Request("GET", "http://x")
    assert "token" in H.Hub._translate_error(httpx.HTTPStatusError("x", request=req, response=httpx.Response(401)))
    assert "ya no está" in H.Hub._translate_error(httpx.HTTPStatusError("x", request=req, response=httpx.Response(404)))
    assert "Se cortó la conexión" in H.Hub._translate_error(httpx.ConnectError("boom"))
    assert "disco" in H.Hub._translate_error(OSError(28, "no space"))

    monkeypatch.setattr(H, "RETRY_DELAYS", (0, 0, 0))
    tries = {"n": 0}

    async def flaky(d, dest):
        tries["n"] += 1
        if tries["n"] < 3:
            raise httpx.ConnectError("boom")
    hub._download_all = flaky
    d = {"id": "r1", "repo": "org/repo", "files": ["x"], "done": 0, "total": 0, "speed": 0.0,
         "status": "pending", "error": None, "started": time.time()}
    asyncio.run(hub._run(d, tmp_path))
    assert d["status"] == "done" and tries["n"] == 3


# --- Medición real: --kv-unified y -fa no aportan con -np 1 + --cache-ram --------------------
def test_build_cmd_uses_cache_ram_and_not_kv_unified():
    from g3g3ai.llama import build_cmd
    cmd = build_cmd("llama-server", "m.gguf", 8801, 8192, 8, 0, "", None, cache_ram_mib=2048)
    assert "--kv-unified" not in cmd  # medido: la caché de prefijo ya funciona sin él
    assert "-fa" not in cmd           # medido: «-fa on» no mejora en la iGPU de este equipo
    assert cmd[cmd.index("--cache-ram") + 1] == "2048"


# --- Hallazgo 12: recomendaciones al día y «ya lo tienes» por GGUF --------------------------
def test_recommendations_are_current_and_match_by_gguf(env, tmp_path):
    from g3g3ai import hardware as H
    from g3g3ai import server as S
    assert H.TIERS[-2][0] == "moe35" or any(t[0] == "moe35" for t in H.TIERS)
    assert H.PICKS["qwen35-4b"][1] == "unsloth/Qwen3.5-4B-GGUF"
    assert any("35B-A3B" in H.PICKS[k][0] for k in H.TIER_PICKS["moe35"])
    local = tmp_path / "unsloth__Qwen3.5-4B-GGUF" / "Qwen3.5-4B-Q4_K_M.gguf"
    local.parent.mkdir(parents=True)
    _write_gguf(local, {"general.architecture": "qwen3", "general.parameter_count": 4_000_000_000})
    pick = {"id": "qwen35-4b", "name": "Qwen3.5 4B", "repo": "unsloth/Qwen3.5-4B-GGUF"}
    assert S._same_pick(pick, {"name": local.name, "path": str(local)}, {}) is True


# --- Hallazgo 13 y 16: el contexto descuenta la RAM ocupada y el motivo es correcto ---------
def test_auto_ctx_discounts_cache_and_explains_the_cap(env, tmp_path):
    from g3g3ai import hardware as H
    G = H.GB
    big = tmp_path / "modelo.gguf"
    _write_gguf(big, {"general.architecture": "qwen3next", "qwen3next.block_count": 48,
                      "qwen3next.attention.head_count_kv": 4, "qwen3next.attention.head_count": 16,
                      "qwen3next.embedding_length": 2048, "qwen3next.full_attention_interval": 4,
                      "qwen3next.context_length": 262144})
    info = H.auto_ctx_info(12 * G, 0, model_path=big, ram_total_bytes=32 * G, ram_free_bytes=20 * G)
    assert info["tokens"] > 4096 and info["cache_ram_mib"] >= 0
    # Contexto antes que caché: un modelo grande en 32 GB no se queda en 4.096 por reservar la caché
    info2 = H.auto_ctx_info(20 * G, 0, model_path=big, ram_total_bytes=32 * G, ram_free_bytes=24 * G)
    assert info2["tokens"] >= 65536
    # Gráfica integrada con capas en GPU (0.48.2): presupuesto = mitad de la RAM menos el modelo
    info3 = H.auto_ctx_info(12 * G, 99, model_path=big, ram_total_bytes=32 * G, ram_free_bytes=24 * G, shared_gpu=True)
    assert 16384 <= info3["tokens"] <= 131072
    # El tope lo pone G3 (131.072), no el modelo (262.144): el texto debe decirlo
    info = H.auto_ctx_info(G, 0, model_path=big, ram_total_bytes=64 * G, ram_free_bytes=48 * G)
    assert info["tokens"] == 131072 and "máximo que aplica G3" in info["reason"]


# --- Hallazgo 14: iGPU con RAM de sobra recomienda Vulkan -----------------------------------
def test_integrated_gpu_recommends_vulkan_when_installed(env, monkeypatch):
    from g3g3ai import hardware as H
    hw = {"arch": "x64", "ram": 32 * H.GB, "cpu": {"name": "Core Ultra 5", "cores": 12, "flags": ["avx2"]},
          "gpus": [{"name": "Intel(R) Arc(TM) Graphics", "vendor": "intel", "dedicated": False, "vram": 0}]}
    monkeypatch.setattr(H, "vulkan_installed", lambda: False)
    rec = H.recommend(hw)
    assert rec["engine"] == "cpu" and rec["settings"]["llama_gpu_layers"] == 0
    monkeypatch.setattr(H, "vulkan_installed", lambda: True)
    rec = H.recommend(hw)
    assert rec["engine"] == "vulkan" and rec["settings"]["llama_gpu_layers"] == 99
    assert any("Vulkan" in n for n in rec["notes"])


# --- Hallazgo 17: el mmproj se elige por modelo ---------------------------------------------
def test_mmproj_matches_the_model(tmp_path):
    from g3g3ai.llama import LlamaManager
    a = tmp_path / "modelo-a-Q4_K_M.gguf"
    a.write_bytes(b"GGUF")
    (tmp_path / "mmproj-modelo-a-f16.gguf").write_bytes(b"GGUF")
    (tmp_path / "mmproj-modelo-b-f16.gguf").write_bytes(b"GGUF")
    assert LlamaManager.find_mmproj(str(a)).endswith("mmproj-modelo-a-f16.gguf")
    b = tmp_path / "modelo-c-Q4_K_M.gguf"
    b.write_bytes(b"GGUF")
    assert LlamaManager.find_mmproj(str(b)) is None  # ninguno es de este modelo


# --- Hallazgo 18 y M5: /props se guarda y el progreso de carga se lee del log ----------------
def test_props_are_saved_and_load_progress_is_parsed(env):
    client, cfg, *_ = env
    h = auth(cfg)
    load_model(client, h)
    params = client.get("/api/llama/status", headers=h).json()["params"]
    assert params.get("engine_props", {}).get("n_ctx") == params["ctx"]
    assert params["engine_props"].get("total_slots") == 1

    from g3g3ai import llama as L
    manager = L.LlamaManager(cfg)
    manager.state = "loading"
    manager.load_progress = {"pct": 3, "text": "Arrancando llama-server…"}
    manager._track_load("llm_load_tensors: offloaded 12/32 layers to GPU")
    assert manager.load_progress["pct"] > 3
    manager._track_load("load_tensors: model buffer size = 1024.0 MiB")
    assert manager.load_progress["pct"] >= 60


# --- Hallazgo 19: tamaño por cuantización ---------------------------------------------------
def test_quantization_changes_estimated_size():
    from g3g3ai import hub as H
    q2 = H.analyze("org/Modelo-7B-Q2_K")
    q8 = H.analyze("org/Modelo-7B-Q8_0")
    q4 = H.analyze("org/Modelo-7B-Q4_K_M")
    assert q2["params"] == q8["params"] == q4["params"] == 7
    assert q2["est_gb"] < q4["est_gb"] < q8["est_gb"]
    assert H.quant_of("Modelo-7B-Q2_K.gguf") == "Q2_K"


# --- Hallazgo 20: textos de ajustes por plataforma (JS) -------------------------------------
def test_settings_help_is_accurate():
    text = (Path(__file__).parent.parent / "g3g3ai" / "static" / "js" / "settings.js").read_text(encoding="utf-8")
    assert "Vulkan (Intel, AMD o NVIDIA)" in text and "Adreno" not in text
    assert "carpeta de datos de G3" in text


# --- Hallazgo 22: aviso de descarga según el tipo -------------------------------------------
def test_download_notification_uses_the_kind(env, monkeypatch):
    from g3g3ai import desktop_extras as D
    seen = []
    obj = object.__new__(D.DesktopExtras)
    monkeypatch.setattr(obj, "notify", lambda title, body="", **kw: seen.append(title) or True)
    obj.notify_download({"status": "done", "repo": "org/repo", "kind": "voz"})
    obj.notify_download({"status": "done", "repo": "org/repo", "kind": "modelo"})
    assert seen == ["Modelo de voz descargado", "Modelo descargado"]


# --- Hallazgo 23 y 15: cancelar Ollama ------------------------------------------------------
def test_ollama_cancel():
    from g3g3ai.ollama import OllamaManager

    async def main():
        manager = OllamaManager({})
        async def slow():
            await asyncio.sleep(30)
        manager._start("descargar x", slow())
        await asyncio.sleep(0.01)
        manager.cancel()
        await asyncio.sleep(0.05)
        assert manager.job["status"] == "cancelled"
    asyncio.run(main())


# --- M1 y M7: diagnóstico y liberación por inactividad --------------------------------------
def test_diagnose_endpoint_and_idle_unload(env, tmp_path, monkeypatch):
    client, cfg, *_ = env
    h = auth(cfg)
    load_model(client, h)
    d = client.get("/api/llama/diagnose", headers=h).json()
    assert d["state"] == "ready" and d["device"] in ("Vulkan (gráfica)", "CPU (procesador)")
    assert d["ram_total"] > 0 and isinstance(d["actions"], list)
    # La velocidad y los ajustes de un clic van dentro de «Comprobar todo» (no en un panel aparte)
    diag = client.get("/api/diagnostics?local_in_use=true", headers=h).json()
    local = next(c for c in diag["checks"] if c["id"] == "local")
    assert "contexto" in local["detail"] and isinstance(local.get("tuning"), list)   # botones sólo si va lento

    from g3g3ai import llama as L
    monkeypatch.setattr(L.LlamaManager, "_kill_tree", staticmethod(lambda proc: None))
    manager = L.LlamaManager(cfg)
    manager.state = "ready"
    manager.model_path = str(tmp_path / "m.gguf")
    manager.proc = _FakeProc()
    manager.last_used = time.time() - 120
    assert asyncio.run(manager.idle_unload(1)) is True
    assert "liberado" in (manager.notice or "").lower()
