"""Revisión de las plantillas hechas por Qwen4: editar, valores por defecto, listas, el 0 y el id seguro."""
import json
import sys

import pytest


@pytest.fixture()
def T(tmp_path, monkeypatch):
    monkeypatch.setenv("G3G3AI_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("G3G3AI_DATA_DIR", str(tmp_path / "data"))
    for m in [m for m in sys.modules if m.startswith("g3g3ai")]:
        del sys.modules[m]
    from g3g3ai import task_templates
    return task_templates


BASE = {"name": "Mi plantilla", "prompt": "Hola {{quien}} en {{carpetas}}, nivel {{n}}", "kind": "daily", "what": "read",
        "when": "08:00", "write_roots": "{{carpetas}}",
        "fields": [{"key": "quien", "type": "text", "default": "mundo"},
                   {"key": "carpetas", "type": "list"},
                   {"key": "n", "type": "number", "required": True}]}


def test_guardar_con_su_id_actualiza_y_con_el_de_una_incluida_copia(T):
    a = T.save(dict(BASE))
    b = T.save({**BASE, "id": a["id"], "prompt": "EDITADA {{n}}"})
    assert b["id"] == a["id"] and len(T.list_user()) == 1 and T.get(a["id"])["prompt"].startswith("EDITADA")
    c = T.save({**BASE, "id": "archivar_correo"})                    # id de una incluida: copia nueva
    assert c["id"] != "archivar_correo" and len(T.list_user()) == 2
    assert T.get("archivar_correo")["included"] is True               # la incluida no cambió


def test_fill_usa_valores_por_defecto_listas_y_el_cero(T):
    a = T.save(dict(BASE))
    r = T.fill(a["id"], {"n": 0, "carpetas": ["A", "B"]})
    assert r["prompt"] == "Hola mundo en A, B, nivel 0"               # default aplicado, lista con comas, el 0 vale
    assert r["write_roots"] == "A\nB"                                 # y una por línea en las carpetas
    assert "{{" not in r["prompt"]
    with pytest.raises(T.TemplateError, match="n"):
        T.fill(a["id"], {})                                           # obligatorio sin valor


def test_delete_rechaza_ids_con_rutas(T):
    assert T.delete("../../x") is False and T.delete("a/b") is False and T.delete("..") is False


def test_archivar_correo_usa_las_herramientas_reales(T):
    t = T.get("archivar_correo")
    for palabra in ("mail_search", "mail_save_attachments", "unzip=true", "skip_if_in", "routes", "list_dir"):
        assert palabra in t["prompt"], palabra
    r = T.fill("archivar_correo", {"carpeta_raiz": "D:\Archivo", "remitentes": ["ana@x.com", "gestoria"],
                                   "reparto": ["oficiales = D:\Archivo\Oficiales"]})
    assert "ana@x.com, gestoria" in r["prompt"] and "15" in r["prompt"] and r["write_roots"] == "D:\Archivo"
    assert r["days"] == [1, 4] and r["what"] == "edit"
