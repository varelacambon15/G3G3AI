"""Lote 29 (paso C): sincronización de las plantillas de tareas del usuario.

- Una plantilla nueva viaja de un equipo a otro (export → apply, sin red).
- Gana la versión más reciente (mtime del archivo).
- Una plantilla inválida se ignora sin tumbar el apply.
- Un borrado con lápida (índice JSON) no resucita.
- Las plantillas incluidas no se exportan.

Cada «equipo» es un Sync con cfg/db/memory propios (patrón de test_sync_settings.py) y su propio
USER_DIR / TOMBSTONES_FILE de task_templates (monkeypatch + tmp_path).

Nota: task_templates se importa DENTRO de cada prueba/helper a propósito: el fixture `env` de
test_app.py recarga los módulos g3g3ai, y así el monkeypatch siempre apunta al mismo módulo que
resuelve Sync en tiempo de llamada.
"""
from __future__ import annotations

import json
import os

from g3g3ai.config import Config
from g3g3ai.db import DB
from g3g3ai.memory import Memory
from g3g3ai.sync import Sync


def equipo(tmp_path, name: str) -> Sync:
    """Crea un equipo con cfg/db/memory de prueba (sin red)."""
    d = tmp_path / name
    cfg = Config(d / "config.json")
    cfg.save()
    db = DB(d / f"{name}.db")
    return Sync(cfg, db, Memory(db))


def usar(monkeypatch, tmp_path, name: str):
    """Apunta task_templates.USER_DIR y el índice de borrados al equipo indicado."""
    from g3g3ai import task_templates as tt
    d = tmp_path / name
    monkeypatch.setattr(tt, "USER_DIR", d / "task_templates")
    monkeypatch.setattr(tt, "TOMBSTONES_FILE", d / "task_templates_tombstones.json")


def plantilla(tid: str = "prueba", **extra) -> dict:
    tpl = {"id": tid, "name": "Prueba", "prompt": "Haz algo", "kind": "daily",
           "when": "10:00", "what": "read", "fields": []}
    tpl.update(extra)
    return tpl


def escribir(tpl: dict, mtime: float):
    """Escribe la plantilla en el USER_DIR activo y fija su mtime (marca de versión)."""
    from g3g3ai import task_templates as tt
    tt.USER_DIR.mkdir(parents=True, exist_ok=True)
    path = tt.USER_DIR / f"{tpl['id']}.json"
    path.write_text(json.dumps(tpl, ensure_ascii=False, indent=2), encoding="utf-8")
    os.utime(path, (mtime, mtime))
    return path


def test_plantilla_nueva_viaja(tmp_path, monkeypatch):
    """Una plantilla del PC llega al portátil, con su mtime, y no se reenvía en bucle."""
    from g3g3ai import task_templates as tt
    sync_pc, sync_lap = equipo(tmp_path, "pc"), equipo(tmp_path, "portatil")

    usar(monkeypatch, tmp_path, "pc")
    escribir(plantilla("informe_diario", prompt="Resume {{carpeta}}"), 1000.0)
    ch = sync_pc.export(0)
    assert [t["id"] for t in ch["task_templates"]["templates"]] == ["informe_diario"]
    assert ch["task_templates"]["templates"][0]["updated"] == 1000.0
    # since posterior al mtime: no vuelve a salir
    assert sync_pc.export(1000.0)["task_templates"]["templates"] == []

    usar(monkeypatch, tmp_path, "portatil")
    n = sync_lap.apply(ch)
    assert n == 1
    assert sync_lap.last_applied["task_templates"] == 1
    path = tt.USER_DIR / "informe_diario.json"
    assert path.exists()
    assert path.stat().st_mtime == 1000.0          # mtime fijado al updated recibido
    guardado = json.loads(path.read_text("utf-8"))
    assert guardado["prompt"] == "Resume {{carpeta}}"
    assert "updated" not in guardado               # la marca no se guarda en el archivo
    # el siguiente export del portátil (since = mtime recibido) no la reenvía al PC
    assert sync_lap.export(1000.0)["task_templates"]["templates"] == []


def test_gana_la_mas_reciente(tmp_path, monkeypatch):
    """Como en prompts: la versión con mtime mayor gana; una más vieja no pisa lo local."""
    from g3g3ai import task_templates as tt
    sync_pc, sync_lap = equipo(tmp_path, "pc"), equipo(tmp_path, "portatil")

    usar(monkeypatch, tmp_path, "pc")
    escribir(plantilla("x", prompt="version pc"), 2000.0)
    ch_pc = sync_pc.export(0)

    usar(monkeypatch, tmp_path, "portatil")
    escribir(plantilla("x", prompt="version portatil"), 1000.0)
    sync_lap.apply(ch_pc)
    path = tt.USER_DIR / "x.json"
    assert json.loads(path.read_text("utf-8"))["prompt"] == "version pc"
    assert path.stat().st_mtime == 2000.0

    # De vuelta al PC: el mtime es igual, no se reescribe ni se cuenta
    usar(monkeypatch, tmp_path, "pc")
    sync_pc.apply(ch_pc)   # mismo contenido: nada que aplicar
    assert sync_pc.last_applied["task_templates"] == 0

    # Una versión local MÁS nueva no se pisa con una vieja
    usar(monkeypatch, tmp_path, "portatil")
    escribir(plantilla("x", prompt="version nueva"), 3000.0)
    sync_lap.apply(ch_pc)
    assert json.loads(path.read_text("utf-8"))["prompt"] == "version nueva"
    assert sync_lap.last_applied["task_templates"] == 0


def test_invalida_se_ignora(tmp_path, monkeypatch):
    """Una plantilla inválida (o con id peligroso) se ignora; la válida sí se aplica."""
    from g3g3ai import task_templates as tt
    sync_lap = equipo(tmp_path, "portatil")
    usar(monkeypatch, tmp_path, "portatil")
    ch = {"task_templates": {"templates": [
        {**plantilla("mala_kind", kind="invalid"), "updated": 1000.0},
        {**plantilla("sin_prompt", prompt=""), "updated": 1000.0},
        {**plantilla("../escape"), "updated": 1000.0},
        {**plantilla("buena"), "updated": 1000.0},
    ], "tombstones": {}}}
    n = sync_lap.apply(ch)
    assert n == 1
    assert sync_lap.last_applied["task_templates"] == 1
    assert [p.name for p in tt.USER_DIR.glob("*.json")] == ["buena.json"]
    assert not (tmp_path / "portatil" / "escape.json").exists()


def test_borrado_con_tombstone_no_resucita(tmp_path, monkeypatch):
    """delete() registra la lápida; el otro equipo borra su copia y un export viejo no la resucita."""
    from g3g3ai import task_templates as tt
    sync_pc, sync_lap = equipo(tmp_path, "pc"), equipo(tmp_path, "portatil")

    # Ambos equipos tienen la plantilla (mtime 1000)
    usar(monkeypatch, tmp_path, "pc")
    escribir(plantilla("x"), 1000.0)
    usar(monkeypatch, tmp_path, "portatil")
    escribir(plantilla("x"), 1000.0)

    # El PC la borra: delete() anota la lápida en el índice JSON
    usar(monkeypatch, tmp_path, "pc")
    assert tt.delete("x") is True
    assert "x" in tt._tombstones()
    ch_pc = sync_pc.export(0)
    assert ch_pc["task_templates"]["templates"] == []
    assert ch_pc["task_templates"]["tombstones"]["x"] > 1000.0

    # El portátil aplica: su copia (más vieja que el borrado) desaparece
    usar(monkeypatch, tmp_path, "portatil")
    sync_lap.apply(ch_pc)
    assert not (tt.USER_DIR / "x.json").exists()
    assert "x" in tt._tombstones()

    # Un export viejo del PC (con la plantilla) no la resucita en el portátil
    viejo = {"task_templates": {"templates": [{**plantilla("x"), "updated": 1000.0}], "tombstones": {}}}
    sync_lap.apply(viejo)
    assert not (tt.USER_DIR / "x.json").exists()

    # Y la lápida del portátil tampoco resucita nada en el PC (ida y vuelta sin bucle)
    ch_lap = sync_lap.export(0)
    usar(monkeypatch, tmp_path, "pc")
    sync_pc.apply(ch_lap)
    assert not (tt.USER_DIR / "x.json").exists()


def test_edicion_mas_nueva_que_el_borrado_sobrevive(tmp_path, monkeypatch):
    """Si la copia local se editó DESPUÉS del borrado remoto, gana la edición (versión más reciente)."""
    from g3g3ai import task_templates as tt
    sync_lap = equipo(tmp_path, "portatil")
    usar(monkeypatch, tmp_path, "portatil")
    escribir(plantilla("x", prompt="editada"), 2000.0)
    sync_lap.apply({"task_templates": {"templates": [], "tombstones": {"x": 1500.0}}})
    path = tt.USER_DIR / "x.json"
    assert path.exists()
    assert json.loads(path.read_text("utf-8"))["prompt"] == "editada"


def test_included_no_se_exporta(tmp_path, monkeypatch):
    """Las plantillas incluidas (INCLUDED_DIR, solo lectura) no viajan por sync."""
    sync_pc = equipo(tmp_path, "pc")
    usar(monkeypatch, tmp_path, "pc")
    from g3g3ai import task_templates as tt
    included = tmp_path / "incluidas"
    included.mkdir()
    (included / "resumen_dia.json").write_text(json.dumps(plantilla("resumen_dia")), encoding="utf-8")
    monkeypatch.setattr(tt, "INCLUDED_DIR", included)
    ch = sync_pc.export(0)
    assert ch["task_templates"]["templates"] == []
    assert ch["task_templates"]["tombstones"] == {}
