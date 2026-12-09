"""Multi-chat simultáneo y pestaña «Equipo» del panel de Code (lote 31).

Máximo 4 generaciones a la vez, como en Claude: 3 con modelos en la nube + 1 con el modelo local
(en esta máquina sólo puede trabajarse con un modelo local a la vez). La conversación que se
reenvía no cuenta: su run anterior se cancela al crear el nuevo.

La interfaz guarda un stream por conversación (`S.streams`/`S.lives` en chat.js) y pinta en la
pestaña «Equipo» quién está delegado ahora mismo (eventos member_progress/member_usage) y el
consumo por proveedor (`/api/usage` + `/api/providers/{pid}/limits`, con Command Code ya dado
de alta en el paso E).
"""
from pathlib import Path

from g3g3ai.server import MAX_RUNS_CLOUD, concurrency_block


def _run(cid, provider, done=False):
    return {"cid": cid, "provider": provider, "done": done}


def test_concurrency_cloud_cap():
    """Con 3 respuestas en la nube en curso, la cuarta en la nube se bloquea; una local no."""
    runs = {f"c{i}": _run(f"c{i}", "commandcode-f14e") for i in range(MAX_RUNS_CLOUD)}
    assert concurrency_block(runs, "commandcode-f14e", "nueva")
    assert concurrency_block(runs, "local", "nueva") is None      # bolsa separada
    assert concurrency_block(runs, "commandcode-f14e", "c0") is None  # reenviar en la misma no cuenta


def test_concurrency_local_only_one():
    """Un modelo local a la vez; los runs terminados no ocupan hueco."""
    runs = {"a": _run("a", "local")}
    assert concurrency_block(runs, "local", "b")
    assert concurrency_block(runs, "local", "a") is None
    assert concurrency_block(runs, "zai", "b") is None
    runs["a"]["done"] = True
    assert concurrency_block(runs, "local", "b") is None


def test_panel_equipo_y_streams_en_la_interfaz():
    root = Path(__file__).resolve().parent.parent / "g3g3ai" / "static"
    html = (root / "index.html").read_text(encoding="utf-8")
    chat = (root / "js" / "chat.js").read_text(encoding="utf-8")
    assert 'data-ctab="team"' in html and 'id="ctab-team"' in html
    assert "renderTeamPanel" in chat and "member_progress" in chat and "member_usage" in chat
    assert "S.streams" in chat and "streamFor(" in chat   # un stream por conversación (multi-chat)
