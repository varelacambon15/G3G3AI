"""Lote 21 (Parte A): música y vídeo (media.py) con proveedores falsos.

- Replicate y fal.ai: enviar → consultar → descargar, cancelar, tiempo agotado y errores claros sin claves.
- Música local con un comando del usuario (sin shell).
- Herramientas generate_music / generate_video sólo si hay proveedor; el vídeo pide confirmación salvo «Control total».
- Claves enmascaradas en Ajustes y fuera del diagnóstico; endpoints /api/media.
"""
from __future__ import annotations

import asyncio
import json
import socket
import sys
import threading
from pathlib import Path

import httpx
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
    from g3g3ai.config import Config
    from g3g3ai import media
    monkeypatch.setattr(media, "POLL", 0.01)
    cfg = Config(tmp_path / "cfg" / "config.json")
    cfg.data.update({"file_roots": [str(tmp_path)], "write_roots": [str(tmp_path)], "llama_port": free_port(),
                     "autoload_last_model": False, "image_dir": str(tmp_path / "img")})
    cfg.save()
    return cfg, tmp_path


SECRET = "r8_SECRETO_NO_SE_VE"


class FakeReplicate:
    """Simula la API HTTP de Replicate (predicción → processing → succeeded)."""

    def __init__(self, final="succeeded", polls=2, output=None):
        self.calls: list[tuple[str, str]] = []
        self.final, self.polls, self.n = final, polls, 0
        self.output = output if output is not None else ["https://replicate.delivery/x/out.mp3"]
        self.body = None
        self.canceled = False

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.calls.append((req.method, str(req.url)))
        if req.url.host == "replicate.delivery":
            assert req.headers["authorization"] == f"Bearer {SECRET}"   # la descarga también lleva la clave
            return httpx.Response(200, content=b"ID3-audio")
        assert req.headers["authorization"] == f"Bearer {SECRET}"
        base = "https://api.replicate.com/v1/predictions/p1"
        urls = {"get": base, "cancel": base + "/cancel"}
        if req.method == "POST" and req.url.path.endswith("/cancel"):
            self.canceled = True
            return httpx.Response(200, json={"id": "p1", "status": "canceled", "urls": urls})
        if req.method == "POST":
            self.body = json.loads(req.content)
            return httpx.Response(201, json={"id": "p1", "status": "starting", "urls": urls})
        self.n += 1
        if self.n < self.polls:
            return httpx.Response(200, json={"id": "p1", "status": "processing", "urls": urls})
        if self.final == "never":
            return httpx.Response(200, json={"id": "p1", "status": "processing", "urls": urls})
        return httpx.Response(200, json={"id": "p1", "status": self.final, "urls": urls, "output": self.output,
                                         "error": f"falló con la clave {SECRET}" if self.final == "failed" else None,
                                         "metrics": {"predict_time": 12.5}})


def _run(coro):
    return asyncio.run(coro)


def test_replicate_envia_consulta_y_descarga(env):
    cfg, tmp = env
    from g3g3ai import media
    cfg.data.update({"music_provider": "replicate", "music_model": "meta/musicgen", "replicate_api_key": SECRET,
                     "music_input": '{"model_version": "stereo-large"}'})
    assert media.available(cfg, "music")
    fake = FakeReplicate()
    lines: list[str] = []
    res = _run(media.generate(cfg, "music", "lo-fi piano", 8, progress=lines.append,
                              transport=httpx.MockTransport(fake)))
    p = Path(res["path"])
    assert p.read_bytes() == b"ID3-audio" and p.suffix == ".mp3"
    assert p.parent == tmp / "img" / "musica"                         # carpeta por defecto
    assert fake.calls[0] == ("POST", "https://api.replicate.com/v1/models/meta/musicgen/predictions")
    assert fake.body == {"input": {"prompt": "lo-fi piano", "duration": 8, "model_version": "stereo-large"}}
    assert res["seconds"] == 12.5 and any("Replicate" in l for l in lines)


def test_replicate_con_version_usa_predictions(env):
    cfg, _ = env
    from g3g3ai import media
    v = "a" * 64
    cfg.data.update({"video_provider": "replicate", "video_model": f"minimax/video-01:{v}", "replicate_api_key": SECRET})
    fake = FakeReplicate(output="https://replicate.delivery/x/clip.mp4")
    res = _run(media.generate(cfg, "video", "barco", transport=httpx.MockTransport(fake)))
    assert fake.calls[0] == ("POST", "https://api.replicate.com/v1/predictions")
    assert fake.body["version"] == f"minimax/video-01:{v}"
    assert Path(res["path"]).suffix == ".mp4"


def test_replicate_error_claro_sin_clave(env):
    cfg, _ = env
    from g3g3ai import media
    cfg.data.update({"music_provider": "replicate", "music_model": "meta/musicgen", "replicate_api_key": SECRET})
    with pytest.raises(media.MediaError) as e:
        _run(media.generate(cfg, "music", "x", transport=httpx.MockTransport(FakeReplicate(final="failed"))))
    assert "failed" in str(e.value) and SECRET not in str(e.value)


def test_replicate_cancelar_y_tiempo_agotado(env):
    cfg, _ = env
    from g3g3ai import media
    cfg.data.update({"music_provider": "replicate", "music_model": "meta/musicgen", "replicate_api_key": SECRET})
    fake = FakeReplicate(final="never")
    ev = threading.Event()
    threading.Timer(0.3, ev.set).start()
    with pytest.raises(media.Cancelled):
        _run(media.generate(cfg, "music", "x", cancel=ev, transport=httpx.MockTransport(fake)))
    assert fake.canceled                                               # se canceló también en el proveedor
    fake2 = FakeReplicate(final="never")
    cfg.data["media_timeout_min"] = 0.001                              # → mínimo 5 s
    import g3g3ai.media as M
    orig = M.Job.__init__

    def corto(self, progress=None, cancel=None, timeout=900):
        orig(self, progress, cancel, timeout)
        self.deadline = __import__("time").monotonic() + 0.3
    M.Job.__init__ = corto
    try:
        with pytest.raises(media.MediaError) as e:
            _run(media.generate(cfg, "music", "x", transport=httpx.MockTransport(fake2)))
    finally:
        M.Job.__init__ = orig
    assert "tiempo máximo" in str(e.value) and fake2.canceled


class FakeFal:
    def __init__(self):
        self.calls: list[tuple[str, str]] = []
        self.n = 0

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.calls.append((req.method, str(req.url)))
        if req.url.host == "v3.fal.media":
            assert "authorization" not in req.headers
            return httpx.Response(200, content=b"MP4")
        assert req.headers["authorization"] == "Key FALKEY"
        q = "https://queue.fal.run/fal-ai/kling/requests/r1"
        if req.method == "POST":
            assert req.url.path == "/fal-ai/kling/v2/text-to-video"
            return httpx.Response(200, json={"request_id": "r1", "status_url": q + "/status", "response_url": q,
                                             "cancel_url": q + "/cancel", "queue_position": 3})
        if req.url.path.endswith("/status"):
            self.n += 1
            if self.n == 1:
                return httpx.Response(202, json={"status": "IN_QUEUE", "queue_position": 2})
            if self.n == 2:
                return httpx.Response(202, json={"status": "IN_PROGRESS"})
            return httpx.Response(200, json={"status": "COMPLETED", "metrics": {"inference_time": 40}})
        return httpx.Response(200, json={"video": {"url": "https://v3.fal.media/files/a/out.mp4",
                                                   "content_type": "video/mp4"}, "seed": 1})


def test_fal_cola_completa(env):
    cfg, _ = env
    from g3g3ai import media
    cfg.data.update({"video_provider": "fal", "video_model": "fal-ai/kling/v2/text-to-video", "fal_api_key": "FALKEY"})
    fake = FakeFal()
    lines: list[str] = []
    res = _run(media.generate(cfg, "video", "barco", 5, progress=lines.append, transport=httpx.MockTransport(fake)))
    assert Path(res["path"]).read_bytes() == b"MP4" and res["seconds"] == 40
    assert any("posición 2" in l for l in lines)


def test_find_url_variantes():
    from g3g3ai.media import find_url
    assert find_url({"audio": {"url": "https://a/x.wav"}}, "music") == "https://a/x.wav"
    assert find_url({"audio_url": "https://a/x.mp3"}, "music") == "https://a/x.mp3"
    assert find_url(["https://a/cover.png", "https://a/song.mp3"], "music") == "https://a/song.mp3"
    assert find_url({"video": {"url": "https://a/v.mp4"}, "thumb": "https://a/t.jpg"}, "video") == "https://a/v.mp4"
    assert find_url({"nada": 1}, "video") is None


def test_musica_local_sin_shell(env):
    cfg, tmp = env
    from g3g3ai import media
    script = tmp / "gen.py"
    script.write_text("import sys, pathlib\npathlib.Path(sys.argv[2]).write_bytes(sys.argv[1].encode())\n")
    cfg.data.update({"music_provider": "local",
                     "music_command": f'"{sys.executable}" "{script}" "{{prompt}}" "{{output}}"'})
    assert media.available(cfg, "music")
    malicioso = 'piano & echo HACK > "' + str(tmp / "hack.txt") + '"'
    res = _run(media.generate(cfg, "music", malicioso))
    assert Path(res["path"]).read_bytes().decode() == malicioso        # llegó como UN argumento
    assert not (tmp / "hack.txt").exists()
    cfg.data["music_command"] = f'"{sys.executable}" -c "import sys; sys.exit(3)"'
    with pytest.raises(media.MediaError):
        _run(media.generate(cfg, "music", "x"))                      # sin {output}: error claro


def test_herramientas_solo_con_proveedor_y_confirmacion_video(env):
    cfg, _ = env
    from g3g3ai.files import Files
    from g3g3ai.tools import ToolContext
    ctx = lambda **kw: ToolContext(Files(cfg), cfg, **kw)
    names = ctx().names()
    assert "generate_music" not in names and "generate_video" not in names
    cfg.data.update({"music_provider": "fal", "music_model": "fal-ai/stable-audio", "fal_api_key": "K",
                     "video_provider": "replicate", "video_model": "minimax/video-01", "replicate_api_key": SECRET})
    names = ctx().names()
    assert "generate_music" in names and "generate_video" in names
    assert "generate_video" not in ctx(perm_mode="plan").names()
    err, strong, _ = ctx().precheck("generate_video", {"prompt": "x"})
    assert err is None and strong and "cuesta" not in strong[0] and "dinero" in strong[0]
    err, strong, _ = ctx().precheck("generate_music", {"prompt": "x"})
    assert err is None and not strong                                  # la música no pregunta
    cfg.data["video_confirm"] = False
    assert ctx().precheck("generate_video", {"prompt": "x"})[1] == []
    cfg.data.update({"video_confirm": True, "full_control": True})
    c = ctx()
    if c.full_control:                                                 # «Control total» activo en este contexto
        assert c.precheck("generate_video", {"prompt": "x"})[1] == []


def test_claves_enmascaradas_y_fuera_del_diagnostico(env, tmp_path):
    cfg, _ = env
    from g3g3ai.config import MASK
    from g3g3ai import diag_export
    cfg.set("replicate_api_key", SECRET)
    cfg.set("fal_api_key", "FALKEY123")
    pub = cfg.public()
    assert pub["replicate_api_key"] == MASK and pub["fal_api_key"] == MASK
    cfg.update_public({"replicate_api_key": MASK, "music_model": "meta/musicgen"})
    assert cfg["replicate_api_key"] == SECRET                          # la máscara no borra la clave
    vals = diag_export._secret_values(cfg)
    assert SECRET in vals and "FALKEY123" in vals
    from g3g3ai.sync import SYNC_KEYS
    assert "music_provider" in SYNC_KEYS and "music_dir" not in SYNC_KEYS and "music_command" not in SYNC_KEYS


def test_endpoints_media(env):
    cfg, tmp = env
    from fastapi.testclient import TestClient
    from g3g3ai.server import create_app
    cfg.data["localhost_without_token"] = False
    with TestClient(create_app(cfg)) as client:
        h = {"Authorization": f"Bearer {cfg['token']}"}
        st = client.get("/api/media/status", headers=h).json()
        assert st["music"]["available"] is False and st["video"]["available"] is False
        r = client.post("/api/media/generate", headers=h, json={"kind": "music", "prompt": "x"})
        assert r.status_code == 400 and "Multimedia" in r.json()["detail"]
        assert client.post("/api/media/generate", headers=h, json={"kind": "foto"}).status_code == 400
