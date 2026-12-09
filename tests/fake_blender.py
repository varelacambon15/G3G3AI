"""Blender falso para las pruebas: ejecuta el script que llega tras --python con un bpy mínimo.

Se lanza con el envoltorio fake_blender.bat / fake_blender que crea el fixture (como fake_llama_server.py).
Comportamiento:
- bpy.ops.wm.save_as_mainfile(filepath=...) escribe el archivo (bytes de mentira).
- bpy.ops.render.render(write_still=True) escribe un PNG válido de 64x48 en scene.render.filepath.
- Cualquier otro operador responde «FINISHED» sin hacer nada.
- Los errores del script los captura la propia plantilla de G3 (G3_ERROR_PYTHON); los errores no
  capturados salen por stderr con traceback, como hace Blender de verdad.
"""
import sys
import types
from pathlib import Path

PNG = (b"\x89PNG\r\n\x1a\n" + (14).to_bytes(4, "big") + b"IHDR"
       + (64).to_bytes(4, "big") + (48).to_bytes(4, "big") + b"\x08\x06\x00\x00\x00" + b"\x00" * 8)


class Coleccion(list):
    """bpy.data.<algo>: lista que acepta .remove(x, do_unlink=True) y .new(nombre, datos)."""

    def remove(self, x, do_unlink=False):
        try:
            super().remove(x)
        except ValueError:
            pass

    def new(self, nombre, datos=None):
        ob = types.SimpleNamespace(name=nombre, data=datos, type="CAMERA")
        self.append(ob)
        return ob


class _Ops:
    def __init__(self, ruta: str = ""):
        self._ruta = ruta

    def __getattr__(self, nombre):
        return _Ops(f"{self._ruta}.{nombre}".strip("."))

    def __call__(self, **kw):
        if self._ruta.endswith("save_as_mainfile"):
            Path(kw["filepath"]).write_bytes(b"BLENDER-FALSO")
        elif self._ruta.endswith("render.render") and kw.get("write_still"):
            Path(bpy.context.scene.render.filepath).write_bytes(PNG)
        return {"FINISHED"}


class _Unit:
    system = "NONE"
    scale_length = 0.0
    length_unit = ""


class _Render:
    engine = "CYCLES"
    resolution_x = 1920
    resolution_y = 1080
    fps = 30
    filepath = ""


class _Escena:
    unit_settings = _Unit()
    render = _Render()
    camera = None


bpy = types.ModuleType("bpy")
bpy.context = types.SimpleNamespace(scene=_Escena(),
                                    collection=types.SimpleNamespace(objects=Coleccion()))
bpy.data = types.SimpleNamespace(objects=Coleccion(), meshes=Coleccion(), materials=Coleccion(),
                                 lights=Coleccion(), cameras=Coleccion(), images=Coleccion())
bpy.ops = _Ops()
bpy.types = types.SimpleNamespace()   # sin bl_rna: la plantilla usa su fallback de motor rápido
sys.modules["bpy"] = bpy

ruta = None
args = sys.argv[1:]
for i, a in enumerate(args):
    if a == "--python" and i + 1 < len(args):
        ruta = args[i + 1]
if ruta:
    codigo = Path(ruta).read_text(encoding="utf-8")
    exec(compile(codigo, ruta, "exec"), {"__name__": "__main__", "__file__": ruta})
