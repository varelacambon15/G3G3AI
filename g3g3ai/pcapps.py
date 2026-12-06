"""Programas del PC: detecta aplicaciones instaladas aunque no estén en el PATH, para que la IA
pueda usarlas en modo sin ventana con run_app (Blender, FFmpeg, LibreOffice, Inkscape…).

- find(): busca en el PATH, en el registro de Windows (App Paths y claves de desinstalación), en
  Program Files, en la carpeta de Steam (steamapps/common) y en las rutas típicas de Linux/macOS.
  Guarda la ruta y la versión de cada programa.
- Caché con caducidad (10 min): la detección lanza procesos y recorre carpetas, así que no se
  repite en cada mensaje; «Volver a buscar» la invalida.
- El usuario puede corregir o añadir rutas a mano (Ajustes → Multimedia → Programas del PC): se
  guardan en la configuración («pc_apps_paths») y mandan sobre lo detectado. Son rutas de ESTE
  equipo, así que no viajan con la sincronización de ajustes.
"""
from __future__ import annotations

import fnmatch
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
WIN = sys.platform == "win32"
TTL = 600  # segundos que vale una detección (después se refresca en segundo plano)

# Programas que G3 sabe usar en modo sin ventana. «exe» son patrones de nombre de archivo
# (fnmatch); «version» es el argumento que imprime la versión (si falla, se detecta igual).
PROGRAMS: dict[str, dict] = {
    "blender": {"name": "Blender", "exe": ["blender.exe"] if WIN else ["blender", "blender-*"],
                "version": ["--version"], "desc": "Modelado y render 3D"},
    "ffmpeg": {"name": "FFmpeg", "exe": ["ffmpeg.exe"] if WIN else ["ffmpeg"],
               "version": ["-version"], "desc": "Vídeo y audio por línea de comandos"},
    "imagemagick": {"name": "ImageMagick", "exe": ["magick.exe", "convert.exe"] if WIN else ["magick", "convert"],
                    "version": ["--version"], "desc": "Edición de imágenes por línea de comandos"},
    "inkscape": {"name": "Inkscape", "exe": ["inkscape.exe"] if WIN else ["inkscape"],
                 "version": ["--version"], "desc": "Gráficos vectoriales (SVG)"},
    "gimp": {"name": "GIMP", "exe": ["gimp-console-*.exe", "gimp-*.exe", "gimp.exe"] if WIN else ["gimp", "gimp-console-*"],
             "version": ["--version"], "desc": "Edición de imágenes"},
    "libreoffice": {"name": "LibreOffice", "exe": ["soffice.exe", "soffice.com"] if WIN else ["soffice"],
                    "version": ["--version"], "desc": "Documentos: conversión sin ventana (--headless --convert-to)"},
    "krita": {"name": "Krita", "exe": ["krita.exe"] if WIN else ["krita", "krita_*"],
              "version": ["--version"], "desc": "Dibujo digital"},
    "audacity": {"name": "Audacity", "exe": ["audacity.exe"] if WIN else ["audacity"],
                 "version": ["--version"], "desc": "Editor de audio (línea de comandos limitada)"},
    "godot": {"name": "Godot", "exe": ["Godot_*.exe", "godot*.exe"] if WIN else ["godot*", "Godot*"],
              "version": ["--version"], "desc": "Motor de videojuegos"},
}

# Caché del último escaneo (compartida; la escriben el endpoint, la herramienta y el refresco en segundo plano)
_CACHE = {"ts": 0.0, "apps": []}
_LOCK = threading.Lock()
_REFRESHING = threading.Event()

VERSION_RE = re.compile(r"\d+\.\d+(?:\.\d+)?(?:[ \t]+\w+)?")


def reset_cache() -> None:
    """Vacía la caché (para pruebas y para «Volver a buscar»)."""
    with _LOCK:
        _CACHE.update(ts=0.0, apps=[])


def invalidate() -> None:
    reset_cache()


def _version_of(path: Path, cmd: list[str]) -> str | None:
    """Ejecuta el programa con su argumento de versión; si falla o tarda, se queda sin versión."""
    try:
        r = subprocess.run([str(path)] + cmd, capture_output=True, text=True, errors="replace",
                           timeout=10, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    out = f"{r.stdout}\n{r.stderr}"
    m = VERSION_RE.search(out)
    if m:
        return m.group(0).strip()
    linea = out.strip().splitlines()[0][:40] if out.strip() else None
    return linea or "sí"


def _registry_candidates() -> list[Path]:
    """Windows: ejecutables apuntados por «App Paths» y carpetas de instalación de las claves de
    desinstalación (HKLM/HKCU, 64 y 32 bits). En otros sistemas, o si falla el registro, nada."""
    if not WIN:
        return []
    out: list[Path] = []
    try:
        import winreg
    except OSError:
        return out
    CLAVES = [(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion"),
              (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion"),
              (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion")]
    for raiz, base in CLAVES:
        for sub in ("App Paths", r"Uninstall"):
            try:
                with winreg.OpenKey(raiz, f"{base}\\{sub}") as k:
                    i = 0
                    while True:
                        try:
                            nombre = winreg.EnumKey(k, i)
                        except OSError:
                            break
                        i += 1
                        try:
                            with winreg.OpenKey(k, nombre) as v:
                                for campo in ("", "InstallLocation", "DisplayIcon"):
                                    try:
                                        dato, _tipo = winreg.QueryValueEx(v, campo)
                                    except OSError:
                                        continue
                                    dato = str(dato).strip().strip('"').split(",")[0].strip()
                                    if not dato:
                                        continue
                                    # Ejecutables y carpetas de instalación: _match_in_dirs sabrá qué hacer con cada uno
                                    p = Path(os.path.expandvars(dato))
                                    if p.suffix.lower() not in (".ico", ".png", ".txt", ".url"):
                                        out.append(p)
                        except OSError:
                            continue
            except OSError:
                continue
    return out


def _program_dirs() -> list[Path]:
    """Carpetas de instalación típicas."""
    out = []
    if WIN:
        for var in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            base = os.environ.get(var)
            if base:
                p = Path(base) / "Programs" if var == "LOCALAPPDATA" else Path(base)
                if p.is_dir():
                    out.append(p)
    elif sys.platform == "darwin":
        out += [Path("/Applications"), Path.home() / "Applications"]
    else:
        out += [Path("/usr/bin"), Path("/usr/local/bin"), Path("/opt"), Path.home() / ".local" / "bin"]
    return out


def _steam_dirs(cfg) -> list[Path]:
    """Carpetas steamapps/common de las bibliotecas de Steam detectadas."""
    out = []
    try:
        from . import steam
        for root in steam.steam_roots(cfg):
            comunes = [root / "steamapps" / "common"]
            try:
                comunes += [lib / "steamapps" / "common" for lib in steam.libraries(root)]
            except Exception:  # noqa: BLE001  (una biblioteca rota no detiene la búsqueda)
                pass
            out += [c for c in comunes if c.is_dir()]
    except Exception:  # noqa: BLE001  (sin Steam o sin configurar: nada que buscar)
        pass
    return out


def _path_dirs() -> list[Path]:
    out = []
    for trozo in (os.environ.get("PATH") or "").split(os.pathsep):
        p = Path(trozo)
        if p.is_dir():
            out.append(p)
    return out


def _match_in_dirs(dirs: list[Path], patrones: list[str], profundo: bool = False) -> Path | None:
    """Busca un ejecutable cuyo nombre case con los patrones. Una carpeta a fondo (rápido) y,
    en carpetas de instalación, dos niveles (p. ej. Program Files\\Blender Foundation\\Blender 4.1)."""
    vistos: set[Path] = set()
    for d in dirs:
        if not d.is_dir():
            continue
        niveles = [d] + ([x for x in d.iterdir() if x.is_dir()] if profundo else [])
        for carpeta in niveles:
            try:
                for f in carpeta.iterdir():
                    if f in vistos:
                        continue
                    vistos.add(f)
                    if f.is_file() and any(fnmatch.fnmatch(f.name.lower(), p.lower()) for p in patrones):
                        return f
                    if profundo and f.is_dir():
                        try:
                            for g in f.iterdir():
                                if g.is_file() and any(fnmatch.fnmatch(g.name.lower(), p.lower()) for p in patrones):
                                    return g
                        except OSError:
                            continue
            except OSError:
                continue
    return None


def _overrides(cfg) -> dict[str, Path]:
    """Rutas que el usuario fijó a mano y existen: {id: ruta}."""
    out = {}
    for k, v in ((cfg.get("pc_apps_paths") or {}) if hasattr(cfg, "get") else {}).items():
        try:
            p = Path(os.path.expandvars(os.path.expanduser(str(v or "")))).resolve()
        except (OSError, RuntimeError):
            continue
        if str(k) in PROGRAMS and p.is_file():
            out[str(k)] = p
    return out


def _scan(cfg, extra_dirs: list[Path] | None = None) -> list[dict]:
    """Busca todos los programas. Orden de prioridad por programa: ruta manual → PATH → registro
    → carpetas de instalación → Steam. Cada resultado: id, nombre, ruta, versión, origen y descripción."""
    overrides = _overrides(cfg)
    dirs_path = _path_dirs()
    dirs_prog = _program_dirs()
    dirs_steam = _steam_dirs(cfg)
    extra = [d for d in (extra_dirs or []) if d.is_dir()]
    registro = _registry_candidates()
    apps = []
    for pid, defn in PROGRAMS.items():
        found: Path | None = None
        fuente = ""
        if pid in overrides:
            found, fuente = overrides[pid], "manual"
        if not found:
            found = _match_in_dirs(dirs_path, defn["exe"])
            fuente = "PATH"
        if not found:
            for candidato in registro:      # el registro puede traer ejecutables sueltos o carpetas
                try:
                    if candidato.is_file():
                        if any(fnmatch.fnmatch(candidato.name.lower(), p.lower()) for p in defn["exe"]):
                            found, fuente = candidato, "registro"
                            break
                    elif candidato.is_dir():
                        d = _match_in_dirs([candidato], defn["exe"])
                        if d:
                            found, fuente = d, "registro"
                            break
                except OSError:
                    continue
        if not found:
            found = _match_in_dirs(dirs_prog, defn["exe"], profundo=True)
            fuente = "carpetas de instalación"
        if not found:
            found = _match_in_dirs(dirs_steam, defn["exe"], profundo=True)
            fuente = "Steam"
        if not found and extra:
            found = _match_in_dirs(extra, defn["exe"], profundo=True)
            fuente = "carpeta indicada"
        app = {"id": pid, "name": defn["name"], "desc": defn["desc"], "path": "", "version": None, "source": ""}
        if found:
            try:
                found = found.resolve()
            except (OSError, RuntimeError):
                pass
            app.update(path=str(found), version=_version_of(found, defn["version"]), source=fuente)
        apps.append(app)
    return apps


def find(cfg, refresh: bool = False, extra_dirs: list[Path] | None = None) -> list[dict]:
    """Programas detectados, con caché de TTL segundos (refresh=True fuerza el escaneo)."""
    now = time.time()
    if not refresh and _CACHE["apps"] and now - _CACHE["ts"] < TTL:
        return _CACHE["apps"]
    apps = _scan(cfg, extra_dirs)
    with _LOCK:
        _CACHE.update(ts=now, apps=apps)
    return apps


def cached(cfg) -> list[dict]:
    """Lo último que se sabe SIN escanear ahora (para decidir si se ofrece run_app). Si la caché
    está vacía o vieja, lanza el refresco en segundo plano y devuelve lo que haya."""
    now = time.time()
    fresco = bool(_CACHE["apps"]) and now - _CACHE["ts"] < TTL
    if not fresco and not _REFRESHING.is_set():
        _REFRESHING.set()

        def _refrescar():
            try:
                find(cfg, refresh=True)
            finally:
                _REFRESHING.clear()

        threading.Thread(target=_refrescar, daemon=True).start()
    return _CACHE["apps"]


def detected(cfg) -> bool:
    """¿Hay algún programa usable ya detectado (o fijado a mano)? Sin escanear ahora."""
    return any(a.get("path") for a in cached(cfg))


def resolve_app(cfg, app_id: str) -> tuple[Path | None, str]:
    """Ruta lista para ejecutar de un programa detectado (o fijado a mano). Devuelve (ruta, origen)."""
    app_id = (app_id or "").strip().lower()
    overrides = _overrides(cfg)
    if app_id in overrides:
        return overrides[app_id], "manual"
    for a in cached(cfg):
        if a["id"] == app_id and a["path"]:
            return Path(a["path"]), a.get("source", "")
    return None, ""


# --- Plantilla base para Blender ------------------------------------------------------

def blender_script(tarea: str, conservar: bool = False, vista: bool = True, trabajo: str = "") -> str:
    """Script completo para «blender --background --python»: plantilla base + el código de la tarea.

    La plantilla limpia la escena (salvo que se conserve), fija unidades métricas, guarda el .blend
    en la carpeta de trabajo y hace una vista previa PNG rápida (Eevee/Workbench, baja resolución)
    al terminar — la tarea puede hacer sus propios renders y llamar a vista_previa() cuando quiera.
    Los errores de Python se imprimen con un marcador claro (G3_ERROR_PYTHON) para devolverlos.
    """
    tarea = (tarea or "").strip("\n")
    return f'''# -*- coding: utf-8 -*-
# Tarea para Blender generada por G3. La parte «PLANTILLA G3» la añade la herramienta.
# === PLANTILLA G3 ===
import bpy, os, traceback

TRABAJO = r"{trabajo}"
CONSERVAR_ESCENA = {conservar}
VISTA_PREVIA = {vista}
TAM_VISTA = 512


def escena():
    return bpy.context.scene


def limpiar_escena():
    try:
        bpy.ops.object.select_all(action='SELECT')
        bpy.ops.object.delete(use_global=False)
    except Exception:
        for ob in list(bpy.data.objects):
            bpy.data.objects.remove(ob, do_unlink=True)
    for coleccion in (bpy.data.meshes, bpy.data.materials, bpy.data.lights, bpy.data.cameras):
        for dato in list(coleccion):
            if dato.users == 0:
                try:
                    coleccion.remove(dato)
                except Exception:
                    pass


def fijar_unidades():
    u = escena().unit_settings
    u.system = 'METRIC'
    u.scale_length = 1.0
    try:
        u.length_unit = 'METERS'
    except TypeError:
        pass
    escena().render.fps = 24
    escena().render.filepath = os.path.join(TRABAJO, 'render', 'fotograma####')


def _motor_rapido():
    # Motor rápido para vistas previas: Eevee si existe en esta versión, o Workbench.
    try:
        motores = {{i.identifier for i in bpy.types.RenderSettings.bl_rna.properties['engine'].enum_items}}
    except Exception:
        motores = set()
    for nombre in ('BLENDER_EEVEE_NEXT', 'BLENDER_EEVEE', 'BLENDER_WORKBENCH'):
        if nombre in motores or not motores:
            try:
                escena().render.engine = nombre
                return True
            except Exception:
                continue
    return False


def _camara_de_encuadre():
    # Si la escena no tiene cámara, crea una temporal que encuadre todo lo visible.
    import mathutils
    minv = [1e9] * 3
    maxv = [-1e9] * 3
    hay = False
    for ob in bpy.data.objects:
        if ob.type in {{'MESH', 'CURVE', 'SURFACE', 'META', 'FONT', 'VOLUME'}}:
            hay = True
            for c in ob.bound_box:
                w = ob.matrix_world @ mathutils.Vector(c)
                for i in range(3):
                    minv[i] = min(minv[i], w[i])
                    maxv[i] = max(maxv[i], w[i])
    if not hay:
        minv, maxv = [-1, -1, -1], [1, 1, 1]
    centro = mathutils.Vector([(minv[i] + maxv[i]) / 2 for i in range(3)])
    radio = max(1.0, max(maxv[i] - minv[i] for i in range(3)))
    datos = bpy.data.cameras.new('G3Temporal')
    cam = bpy.data.objects.new('G3Temporal', datos)
    bpy.context.collection.objects.link(cam)
    cam.location = centro + mathutils.Vector((radio * 2.0, -radio * 2.0, radio * 1.5))
    direccion = centro - cam.location
    cam.rotation_euler = direccion.to_track_quat('-Z', 'Y').to_euler()   # las cámaras miran por -Z
    escena().camera = cam
    return cam


def vista_previa(nombre='vista_previa.png', tam=TAM_VISTA):
    """Render rápido a baja resolución (Eevee/Workbench); deja luego el motor y el tamaño como estaban."""
    r = escena().render
    motor_anterior, ancho, alto, ruta_anterior = r.engine, r.resolution_x, r.resolution_y, r.filepath
    temporal = None
    if not any(ob.type == 'CAMERA' for ob in bpy.data.objects):
        try:
            temporal = _camara_de_encuadre()
        except Exception as e:
            print(f"G3_AVISO: no pude crear la cámara temporal: {{e}}")
            temporal = None
    luz = None
    if not any(ob.type == 'LIGHT' for ob in bpy.data.objects):
        try:   # sin luz la vista previa sale oscura: sol temporal orientado como la cámara
            datos = bpy.data.lights.new('G3LuzTemporal', type='SUN')
            datos.energy = 3.0
            luz = bpy.data.objects.new('G3LuzTemporal', datos)
            bpy.context.collection.objects.link(luz)
            if escena().camera:
                luz.rotation_euler = escena().camera.rotation_euler
        except Exception as e:
            print(f"G3_AVISO: no pude crear la luz temporal: {{e}}")
            luz = None
    _motor_rapido()
    escala = min(1.0, tam / max(1, max(ancho, alto)))
    r.resolution_x = max(16, int(ancho * escala))
    r.resolution_y = max(16, int(alto * escala))
    r.filepath = os.path.join(TRABAJO, nombre)
    try:
        bpy.ops.render.render(write_still=True)
    finally:
        r.engine, r.resolution_x, r.resolution_y, r.filepath = motor_anterior, ancho, alto, ruta_anterior
        for temporal_obj in (temporal, luz):
            if temporal_obj:
                try:
                    bpy.data.objects.remove(temporal_obj, do_unlink=True)
                except Exception:
                    pass
        if temporal:
            try:
                bpy.data.cameras.remove(temporal.data)
            except Exception:
                pass
        if luz:
            try:
                bpy.data.lights.remove(luz.data)
            except Exception:
                pass
    return r.filepath


def guardar_blend(nombre='escena.blend'):
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(TRABAJO, nombre))
    return os.path.join(TRABAJO, nombre)


# === TAREA ===
def g3_tarea():
{_indent(tarea)}


# === PLANTILLA G3 (final) ===
try:
    if not CONSERVAR_ESCENA:
        limpiar_escena()
    fijar_unidades()
    g3_tarea()
    guardar_blend()
    if VISTA_PREVIA:
        vista_previa()
    print('G3_OK')
except Exception:
    print('G3_ERROR_PYTHON')
    traceback.print_exc()
'''


def _indent(codigo: str) -> str:
    out = []
    for linea in codigo.splitlines():
        out.append(("    " + linea) if linea.strip() else "")
    return "\n".join(out)
