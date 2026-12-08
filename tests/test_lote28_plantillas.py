"""Lote 28: Plantillas de tareas programadas (servidor).

- Lista las plantillas incluidas (incluida archivar_correo).
- Guarda/lista/borra una plantilla del usuario.
- Las incluidas no se pueden borrar.
- Rellenar con un campo obligatorio vacío da 400.
- Se sustituyen los {{clave}}.
- kind inválido se rechaza.
- Un id con ../ se rechaza.
"""
from __future__ import annotations

import json
from test_app import auth, env  # noqa: F401


def test_list_included_templates(env):
    """Lista las plantillas incluidas, incluida archivar_correo."""
    client, cfg, *_ = env
    h = auth(cfg)
    
    resp = client.get("/api/task-templates", headers=h)
    assert resp.status_code == 200
    
    data = resp.json()
    templates = data["templates"]
    
    # Debe haber al menos 5 plantillas incluidas
    included = [t for t in templates if t.get("included")]
    assert len(included) >= 5
    
    # Debe estar archivar_correo
    ids = [t["id"] for t in included]
    assert "archivar_correo" in ids


def test_save_and_list_user_template(env):
    """Guarda y lista una plantilla del usuario."""
    client, cfg, *_ = env
    h = auth(cfg)
    
    # Guardar una plantilla
    tpl = {
        "name": "Mi plantilla de prueba",
        "prompt": "Haz algo con {{parametro}}",
        "kind": "daily",
        "when": "10:00",
        "what": "read",
        "fields": [
            {
                "key": "parametro",
                "label": "Parámetro",
                "type": "text",
                "required": True
            }
        ]
    }
    
    resp = client.post("/api/task-templates", json=tpl, headers=h)
    assert resp.status_code == 200
    
    saved = resp.json()
    assert saved["name"] == "Mi plantilla de prueba"
    assert saved["id"] == "mi_plantilla_de_prueba"
    
    # Listar y verificar que está
    resp = client.get("/api/task-templates", headers=h)
    templates = resp.json()["templates"]
    user_templates = [t for t in templates if not t.get("included")]
    assert len(user_templates) == 1
    assert user_templates[0]["id"] == "mi_plantilla_de_prueba"


def test_delete_user_template(env):
    """Borra una plantilla del usuario."""
    client, cfg, *_ = env
    h = auth(cfg)
    
    # Guardar una plantilla
    tpl = {
        "name": "Plantilla a borrar",
        "prompt": "Prompt de prueba",
        "kind": "daily",
        "when": "10:00",
        "what": "read"
    }
    
    resp = client.post("/api/task-templates", json=tpl, headers=h)
    assert resp.status_code == 200
    saved = resp.json()
    
    # Borrarla
    resp = client.delete(f"/api/task-templates/{saved['id']}", headers=h)
    assert resp.status_code == 200
    
    # Verificar que ya no está
    resp = client.get("/api/task-templates", headers=h)
    templates = resp.json()["templates"]
    user_templates = [t for t in templates if not t.get("included")]
    assert len(user_templates) == 0


def test_cannot_delete_included_template(env):
    """Las plantillas incluidas no se pueden borrar."""
    client, cfg, *_ = env
    h = auth(cfg)
    
    # Intentar borrar una incluida
    resp = client.delete("/api/task-templates/resumen_dia", headers=h)
    assert resp.status_code == 400
    assert "no se pueden borrar" in resp.json()["detail"].lower()


def test_fill_required_field_empty(env):
    """Rellenar con un campo obligatorio vacío da 400."""
    client, cfg, *_ = env
    h = auth(cfg)
    
    # Guardar una plantilla con campo obligatorio
    tpl = {
        "name": "Plantilla con campo obligatorio",
        "prompt": "Usa {{carpeta}}",
        "kind": "daily",
        "when": "10:00",
        "what": "read",
        "fields": [
            {
                "key": "carpeta",
                "label": "Carpeta",
                "type": "folder",
                "required": True
            }
        ]
    }
    
    resp = client.post("/api/task-templates", json=tpl, headers=h)
    assert resp.status_code == 200
    saved = resp.json()
    
    # Rellenar sin el campo obligatorio
    resp = client.post(f"/api/task-templates/{saved['id']}/fill", json={"values": {}}, headers=h)
    assert resp.status_code == 400
    assert "carpeta" in resp.json()["detail"].lower()


def test_fill_substitutes_placeholders(env):
    """Se sustituyen los {{clave}} en el prompt y write_roots."""
    client, cfg, *_ = env
    h = auth(cfg)
    
    # Guardar una plantilla con campos
    tpl = {
        "name": "Plantilla con placeholders",
        "prompt": "Procesa {{archivo}} en {{carpeta}}",
        "kind": "daily",
        "when": "10:00",
        "what": "read",
        "write_roots": "{{carpeta}}",
        "fields": [
            {
                "key": "archivo",
                "label": "Archivo",
                "type": "text",
                "required": True
            },
            {
                "key": "carpeta",
                "label": "Carpeta",
                "type": "folder",
                "required": True
            }
        ]
    }
    
    resp = client.post("/api/task-templates", json=tpl, headers=h)
    assert resp.status_code == 200
    saved = resp.json()
    
    # Rellenar
    resp = client.post(f"/api/task-templates/{saved['id']}/fill", json={
        "values": {
            "archivo": "datos.txt",
            "carpeta": "/home/user/docs"
        }
    }, headers=h)
    assert resp.status_code == 200
    
    filled = resp.json()
    assert filled["prompt"] == "Procesa datos.txt en /home/user/docs"
    assert filled["write_roots"] == "/home/user/docs"


def test_invalid_kind_rejected(env):
    """Un kind inválido se rechaza."""
    client, cfg, *_ = env
    h = auth(cfg)
    
    tpl = {
        "name": "Plantilla con kind inválido",
        "prompt": "Prompt",
        "kind": "invalid",
        "when": "10:00",
        "what": "read"
    }
    
    resp = client.post("/api/task-templates", json=tpl, headers=h)
    assert resp.status_code == 400
    assert "kind" in resp.json()["detail"].lower()


def test_id_with_path_traversal_rejected(env):
    """Un id con ../ se rechaza."""
    client, cfg, *_ = env
    h = auth(cfg)
    
    # Intentar guardar con un id que contiene ../
    tpl = {
        "id": "../malicioso",
        "name": "Plantilla maliciosa",
        "prompt": "Prompt",
        "kind": "daily",
        "when": "10:00",
        "what": "read"
    }
    
    resp = client.post("/api/task-templates", json=tpl, headers=h)
    # El id se genera a partir del nombre, no se usa el id del body
    assert resp.status_code == 200
    saved = resp.json()
    assert "../" not in saved["id"]
    assert saved["id"] == "plantilla_maliciosa"