"""Detección del hardware y recomendación de modelo y ajustes locales.

detect(): procesador, RAM y gráficas (con su memoria). Funciona en Windows, Linux x86 y Linux ARM.
recommend(hw): qué tamaño de modelo encaja, si va en la gráfica o en el procesador, qué motor
instalar y qué ajustes usar. Es una función pura (fácil de probar con equipos inventados).

Regla general: la velocidad al generar depende de la memoria por la que pasa el modelo.
- Si el modelo cabe entero en la memoria de una gráfica dedicada, va mucho más rápido.
- En procesador, cuanto más pequeño el modelo, más rápido; los modelos MoE («A3B»: ~30B en total
  pero sólo ~3B activos por palabra) van casi tan rápido como uno de 4B con calidad de uno mayor,
  si hay RAM para cargarlos.
"""
from __future__ import annotations

import ctypes
import json
import math
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

from . import model_catalog

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
GB = 1024 ** 3


def _run(cmd: list[str], timeout: int = 10) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout,
                           creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _ps_json(command: str):
    """Ejecuta PowerShell y devuelve su salida JSON (siempre como lista)."""
    out = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command", command + " | ConvertTo-Json -Compress"], 20)
    try:
        data = json.loads(out) if out.strip() else []
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else [data]


# --- Procesador y RAM ----------------------------------------------------------------------
def _cpu_linux() -> dict:
    info = {"name": "", "cores": os.cpu_count() or 1, "threads": os.cpu_count() or 1, "flags": []}
    try:
        text = Path("/proc/cpuinfo").read_text(errors="replace")
    except OSError:
        return info
    names = re.findall(r"^(?:model name|Model|Hardware)\s*:\s*(.+)$", text, re.M)
    info["name"] = names[0].strip() if names else ""
    flags = re.findall(r"^(?:flags|Features)\s*:\s*(.+)$", text, re.M)
    info["flags"] = sorted(set(flags[0].split())) if flags else []
    # Núcleos físicos (x86): pares (physical id, core id) únicos
    pairs = set(re.findall(r"physical id\s*:\s*(\d+)[\s\S]*?core id\s*:\s*(\d+)", text))
    if pairs:
        info["cores"] = len(pairs)
    return info


def _cpu_windows() -> dict:
    info = {"name": platform.processor(), "cores": os.cpu_count() or 1, "threads": os.cpu_count() or 1, "flags": []}
    rows = _ps_json("Get-CimInstance Win32_Processor | Select-Object Name,NumberOfCores,NumberOfLogicalProcessors")
    if rows:
        info["name"] = str(rows[0].get("Name") or info["name"]).strip()
        info["cores"] = sum(int(r.get("NumberOfCores") or 0) for r in rows) or info["cores"]
        info["threads"] = sum(int(r.get("NumberOfLogicalProcessors") or 0) for r in rows) or info["threads"]
    try:  # IsProcessorFeaturePresent: 40 = AVX2, 41 = AVX-512F (Windows 10+)
        k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        if k32.IsProcessorFeaturePresent(40):
            info["flags"].append("avx2")
        if k32.IsProcessorFeaturePresent(41):
            info["flags"].append("avx512f")
    except (AttributeError, OSError):
        pass
    return info


def _ram() -> int:
    if sys.platform == "win32":
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        st = MEMORYSTATUSEX()
        st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        try:
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))  # type: ignore[attr-defined]
            return int(st.ullTotalPhys)
        except (AttributeError, OSError):
            return 0
    if sys.platform == "darwin":
        out = _run(["sysctl", "-n", "hw.memsize"])
        return int(out.strip() or 0)
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                return int(line.split()[1]) * 1024
    except OSError:
        pass
    return 0


def ram_total() -> int:
    """RAM total del equipo (bytes); 0 si no se puede saber."""
    return _ram()


# --- Gráficas --------------------------------------------------------------------------------
def _gpu_kind(name: str, vendor: str = "") -> tuple[str, bool]:
    """(fabricante, dedicada). Las gráficas integradas (Intel Arc/Iris/UHD, AMD Radeon de APU) no son
    dedicadas: comparten la RAM del equipo, así que su «VRAM» no sirve para calcular el contexto."""
    n = (name + " " + vendor).lower()
    if "nvidia" in n or "geforce" in n or "quadro" in n or "rtx" in n:
        return "nvidia", True
    if "adreno" in n or "qualcomm" in n or "msm" in n:
        return "qualcomm", False
    if "intel" in n or "iris" in n or "uhd" in n or "arc" in n:
        # Arc dedicada: A770, B580, A750… (letra A/B + 3 cifras). Arc integrada: «Arc(TM) Graphics»
        # o los modelos con sufijo V de Lunar Lake (140V, 130V).
        clean = re.sub(r"[^a-z0-9]+", " ", n)
        if re.search(r"\barc (?:tm )?[ab]\d{3}\b", clean):
            return "intel", True
        return "intel", False
    if "amd" in n or "radeon" in n or " rx " in f" {n} " or "ati" in n:
        integrated = bool(re.search(r"radeon\(tm\) graphics|vega \d+ graphics|radeon graphics|radeon \d{3}m\b|"
                                    r"radeon [\d ]*graphics", n))
        return "amd", not integrated
    return "otra", False


def _gpus_windows() -> list[dict]:
    gpus = []
    rows = _ps_json("Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM")
    # AdapterRAM es de 32 bits (máx. 4 GB): el registro da la cifra real
    reg = _ps_json("Get-ItemProperty -Path 'HKLM:\\SYSTEM\\ControlSet001\\Control\\Class\\"
                   "{4d36e968-e325-11ce-bfc1-08002be10318}\\0*' -ErrorAction SilentlyContinue | "
                   "Select-Object DriverDesc,'HardwareInformation.qwMemorySize'")
    real = {str(r.get("DriverDesc", "")).strip(): int(r.get("HardwareInformation.qwMemorySize") or 0) for r in reg}
    for r in rows:
        name = str(r.get("Name") or "").strip()
        if not name or "basic display" in name.lower() or "remote" in name.lower():
            continue
        vendor, dedicated = _gpu_kind(name)
        vram = real.get(name) or int(r.get("AdapterRAM") or 0)
        gpus.append({"name": name, "vendor": vendor, "dedicated": dedicated, "shared": not dedicated,
                     "vram": vram if dedicated else 0})
    return gpus


def _gpus_linux() -> list[dict]:
    gpus = []
    smi = _run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"]) if shutil.which("nvidia-smi") else ""
    for line in smi.strip().splitlines():
        name, _, mem = line.rpartition(",")
        gpus.append({"name": name.strip(), "vendor": "nvidia", "dedicated": True, "vram": int(float(mem) * 1024 * 1024)})
    lspci = _run(["lspci"]) if shutil.which("lspci") else ""
    names = [l.split(": ", 1)[-1] for l in lspci.splitlines() if re.search(r"VGA|3D|Display", l)]
    for card in sorted(Path("/sys/class/drm").glob("card[0-9]")):
        dev = card / "device"
        try:
            uevent = (dev / "uevent").read_text()
        except OSError:
            continue
        driver = re.search(r"DRIVER=(\S+)", uevent)
        driver = driver.group(1) if driver else ""
        if driver == "nvidia":
            continue  # ya contada con nvidia-smi
        vendor_id = (dev / "vendor").read_text().strip() if (dev / "vendor").exists() else ""
        vram = 0
        if (dev / "mem_info_vram_total").exists():
            try:
                vram = int((dev / "mem_info_vram_total").read_text().strip())
            except ValueError:
                vram = 0
        if driver == "msm" or "adreno" in uevent.lower():
            name = "Qualcomm Adreno"
        elif vendor_id == "0x1002" or driver == "amdgpu" or driver == "radeon":
            name = next((n for n in names if re.search(r"AMD|ATI|Radeon", n)), "AMD Radeon")
        elif vendor_id == "0x8086" or driver in ("i915", "xe"):
            name = next((n for n in names if "Intel" in n), "Intel Graphics")
        else:
            continue
        vendor, dedicated = _gpu_kind(name)
        if vendor == "amd":
            dedicated = vram >= 2 * GB  # las APU tienen poca VRAM reservada
        gpus.append({"name": name, "vendor": vendor, "dedicated": dedicated, "shared": not dedicated,
                     "vram": vram if dedicated else 0})
    return gpus


def _soc() -> str:
    for p in ("/proc/device-tree/model", "/sys/devices/soc0/machine"):
        try:
            v = Path(p).read_bytes().replace(b"\0", b"").decode(errors="replace").strip()
            if v:
                return v
        except OSError:
            continue
    return ""


def _ram_available() -> int:
    """RAM libre ahora mismo (bytes); 0 si no se puede saber."""
    if sys.platform == "win32":
        class MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        st = MS()
        st.dwLength = ctypes.sizeof(MS)
        try:
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))  # type: ignore[attr-defined]
            return int(st.ullAvailPhys)
        except (AttributeError, OSError):
            return 0
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) * 1024
    except OSError:
        pass
    return int(_ram() * 0.6)


# --- Metadatos GGUF y cálculo del contexto ----------------------------------------------------
# Lector mínimo de la cabecera GGUF v1–v3 (sin dependencias): sólo se guardan las claves que hacen
# falta para saber cuánta memoria ocupa cada token de la caché KV.
_GGUF_SCALAR = {0: ("<B", 1), 1: ("<b", 1), 2: ("<H", 2), 3: ("<h", 2), 4: ("<I", 4), 5: ("<i", 4),
                6: ("<f", 4), 7: ("<?", 1), 10: ("<Q", 8), 11: ("<q", 8), 12: ("<d", 8)}
_GGUF_STRING, _GGUF_ARRAY = 8, 9
_GGUF_WANTED = (".block_count", ".attention.head_count_kv", ".attention.key_length", ".attention.value_length",
                ".embedding_length", ".attention.head_count", ".context_length", ".full_attention_interval",
                ".parameter_count", ".expert_count", ".expert_used_count", ".nextn_predict_layers")

# Bytes por elemento de caché KV según su cuantización (q8_0 = 34 bytes por bloque de 32).
_CACHE_ELEM = {"f16": 2.0, "bf16": 2.0, "f32": 4.0, "q8_0": 34 / 32, "q5_1": 24 / 32, "q5_0": 22 / 32,
               "q4_1": 20 / 32, "q4_0": 18 / 32, "iq4_nl": 18 / 32}


def _gguf_str(f, wide: bool) -> str:
    n = struct.unpack("<Q" if wide else "<I", f.read(8 if wide else 4))[0]
    if n > 1 << 28:  # cabecera corrupta o archivo que no es GGUF
        raise ValueError("cadena GGUF demasiado larga")
    return f.read(int(n)).decode("utf-8", "replace")


def _gguf_skip(f, vtype: int, wide: bool, depth: int = 0) -> None:
    if vtype in _GGUF_SCALAR:
        f.read(_GGUF_SCALAR[vtype][1])
    elif vtype == _GGUF_STRING:
        n = struct.unpack("<Q" if wide else "<I", f.read(8 if wide else 4))[0]
        f.read(int(n))
    elif vtype == _GGUF_ARRAY and depth < 4:
        etype = struct.unpack("<I", f.read(4))[0]
        n = struct.unpack("<Q" if wide else "<I", f.read(8 if wide else 4))[0]
        if n > 1 << 30:
            raise ValueError("array GGUF demasiado largo")
        if etype in _GGUF_SCALAR:
            f.read(_GGUF_SCALAR[etype][1] * int(n))
        elif etype == _GGUF_STRING:
            for _ in range(int(n)):
                l = struct.unpack("<Q" if wide else "<I", f.read(8 if wide else 4))[0]
                f.read(int(l))
        else:
            for _ in range(int(n)):
                _gguf_skip(f, etype, wide, depth + 1)
    else:
        raise ValueError("tipo GGUF desconocido")


def _gguf_value(f, vtype: int, wide: bool):
    if vtype in _GGUF_SCALAR:
        return struct.unpack(_GGUF_SCALAR[vtype][0], f.read(_GGUF_SCALAR[vtype][1]))[0]
    if vtype == _GGUF_STRING:
        return _gguf_str(f, wide)
    if vtype == _GGUF_ARRAY:
        etype = struct.unpack("<I", f.read(4))[0]
        n = struct.unpack("<Q" if wide else "<I", f.read(8 if wide else 4))[0]
        if n > 1 << 20:
            raise ValueError("array GGUF demasiado largo")
        return [_gguf_value(f, etype, wide) for _ in range(int(n))]
    raise ValueError("tipo GGUF desconocido")


def gguf_metadata(path: str | Path) -> dict | None:
    """Metadatos útiles del GGUF (arquitectura, capas, cabezas KV, dimensión, contexto de entrenamiento).
    Devuelve None si no se puede leer (archivo ausente o incompleto, versión desconocida)."""
    try:
        with open(path, "rb") as f:
            if f.read(4) != b"GGUF":
                return None
            version = struct.unpack("<I", f.read(4))[0]
            if version not in (1, 2, 3):
                return None
            wide = version >= 2  # v1 usa longitudes de cadena de 32 bits; los contadores son uint64 siempre
            n_tensors = struct.unpack("<Q", f.read(8))[0]
            n_kv = struct.unpack("<Q", f.read(8))[0]
            if n_tensors > 100_000_000 or n_kv > 1_000_000:
                return None
            meta: dict = {}
            for _ in range(int(n_kv)):
                key = _gguf_str(f, wide)
                vtype = struct.unpack("<I", f.read(4))[0]
                if key == "general.architecture" or key.endswith(_GGUF_WANTED):
                    meta[key] = _gguf_value(f, vtype, wide)
                else:
                    _gguf_skip(f, vtype, wide)
    except (OSError, ValueError, struct.error):
        return None
    arch = str(meta.get("general.architecture") or "")

    def get(name: str):
        if arch and f"{arch}.{name}" in meta:
            return meta[f"{arch}.{name}"]
        return next((meta[k] for k in meta if k.endswith("." + name)), None)  # respaldo si la arquitectura no cuadra

    out = {"arch": arch, "n_layer": get("block_count"), "head_count_kv": get("attention.head_count_kv"),
           "head_count": get("attention.head_count"), "embedding_length": get("embedding_length"),
           "key_length": get("attention.key_length"), "value_length": get("attention.value_length"),
           "context_length": get("context_length"), "full_attention_interval": get("full_attention_interval"),
           "parameter_count": get("parameter_count"), "expert_count": get("expert_count"),
           "expert_used_count": get("expert_used_count"),
           # Capa MTP que el modelo trae dentro (predicción de varias palabras): > 0 si la tiene.
           "nextn_predict_layers": get("nextn_predict_layers")}
    return {k: v for k, v in out.items() if v not in (None, "", [])}


# --- Tamaño efectivo de un modelo, partes divididas y etiqueta «cabe» ---------------------------------
# UNA sola cuenta para la lista local, el buscador y el recomendador (no duplicar reglas en cada sitio).
SPLIT_RE = re.compile(r"^(.*)-(\d{5})-of-(\d{5})\.gguf$")
# Una parte que sólo trae tablas de consulta por filas (n-gram, embedding por capa/token) la deja llama.cpp
# mapeada en memoria y sólo lee una fila por token: en RAM real pesa muy poco. Se cuenta esta fracción de su
# tamaño (medido en el portátil: Qwen4 35B ISTA, parte de 21,8 GB, usa ~18-20 GB en total con el modelo de 15,5).
LOOKUP_TABLE_RAM_FRACTION = 0.05
_LOOKUP_TENSOR_RE = re.compile(r"ngram|n_gram|per_layer_token|token_embd|embed", re.I)
_tensor_cache: dict = {}


def gguf_tensor_names(path: str | Path, limit: int = 200_000) -> list[str] | None:
    """Nombres de los tensores de un GGUF (sólo la cabecera, sin leer los datos). None si no se puede leer."""
    try:
        with open(path, "rb") as f:
            if f.read(4) != b"GGUF":
                return None
            version = struct.unpack("<I", f.read(4))[0]
            if version not in (1, 2, 3):
                return None
            wide = version >= 2
            n_tensors, n_kv = struct.unpack("<QQ", f.read(16))
            if n_tensors > limit or n_kv > 1_000_000:
                return None
            for _ in range(int(n_kv)):
                _gguf_str(f, wide)
                vtype = struct.unpack("<I", f.read(4))[0]
                _gguf_skip(f, vtype, wide)
            names = []
            for _ in range(int(n_tensors)):
                names.append(_gguf_str(f, wide))
                n_dims = struct.unpack("<I", f.read(4))[0]
                if n_dims > 8:
                    return None
                f.read(8 * n_dims if version >= 2 else 4 * n_dims)   # dimensiones
                f.read(4 + 8)                                          # tipo + desplazamiento
            return names
    except (OSError, ValueError, struct.error):
        return None


def is_lookup_table_part(path: str | Path) -> bool:
    """¿Es esta parte una tabla de consulta (todos sus tensores son de embedding/n-gram/por capa y token)?"""
    p = Path(path)
    try:
        st = p.stat()
    except OSError:
        return False
    key = (str(p), st.st_size, st.st_mtime_ns)
    if key not in _tensor_cache:
        names = gguf_tensor_names(p)
        _tensor_cache[key] = bool(names) and all(_LOOKUP_TENSOR_RE.search(n) for n in names)
        if len(_tensor_cache) > 256:
            _tensor_cache.pop(next(iter(_tensor_cache)))
    return _tensor_cache[key]


def lookup_table_by_name(name: str) -> bool:
    """Para archivos que aún no están en disco (buscador): la tabla n-gram se reconoce por su carpeta o nombre."""
    return bool(re.search(r"ngram|n_gram|per[-_]layer", str(name).replace("\\", "/"), re.I))


def split_info(path: str | Path) -> dict | None:
    """Datos de un modelo dividido (`…-00001-of-00003.gguf`): partes esperadas, las que faltan y las que hay.
    None si el archivo no es una parte numerada."""
    p = Path(path)
    m = SPLIT_RE.match(p.name)
    if not m:
        return None
    base, total = m.group(1), int(m.group(3))
    parts = [p.with_name(f"{base}-{i:05d}-of-{m.group(3)}.gguf") for i in range(1, total + 1)]
    missing = [i for i, q in enumerate(parts, 1) if not q.is_file()]
    return {"base": base, "total": total, "parts": parts, "missing": missing,
            "present": [q for q in parts if q.is_file()]}


def missing_parts_message(path: str | Path) -> str | None:
    """«incompleto: falta la parte 2 de 2» si al modelo dividido le falta alguna parte; None si está completo."""
    info = split_info(path)
    if not info or not info["missing"]:
        return None
    falta = ", ".join(str(i) for i in info["missing"])
    plural = len(info["missing"]) > 1
    return f"incompleto: falta{'n las partes' if plural else ' la parte'} {falta} de {info['total']}"


def ista_ngram_hint(repo: str, path: str | Path) -> str:
    """Qué archivo bajar cuando falta la parte 2 de un Qwen4 de ISTA-DASLab (es la tabla `ngram/` del repo)."""
    info = split_info(path)
    if not info or "ista-daslab" not in str(repo).lower() or 2 not in info["missing"]:
        return ""
    return (f" En el repositorio {repo} esa parte es la tabla de la carpeta «ngram/» (el archivo «…Q8_0.gguf»): "
            f"descárgala y guárdala junto al modelo con el nombre «{info['parts'][1].name}».")


def effective_model_bytes(path: str | Path, size_hint: int = 0) -> int:
    """Memoria realista del modelo: suma de sus partes, contando sólo `LOOKUP_TABLE_RAM_FRACTION` de las que son
    tablas de consulta. Sin partes numeradas es el tamaño del archivo (o `size_hint`)."""
    info = split_info(path)
    if not info:
        try:
            return Path(path).stat().st_size
        except OSError:
            return int(size_hint or 0)
    total = 0.0
    for q in info["present"]:
        sz = q.stat().st_size
        total += sz * LOOKUP_TABLE_RAM_FRACTION if is_lookup_table_part(q) else sz
    return int(total)


def moe_active_ratio(name: str, meta: dict | None = None) -> float | None:
    """Fracción de los pesos que usa cada token en un MoE (activos/totales); None si no es un MoE conocido.
    Se lee del nombre («35B-A3B») y, si no, del número de expertos del GGUF (con un mínimo para lo compartido)."""
    m = re.search(r"(\d+(?:\.\d+)?)b[-_]a(\d+(?:\.\d+)?)b", str(name), re.I)
    if m and float(m.group(1)) > 0:
        r = float(m.group(2)) / float(m.group(1))
        return min(1.0, max(0.05, r)) if r < 1 else None
    if meta and meta.get("expert_count") and meta.get("expert_used_count"):
        r = float(meta["expert_used_count"]) / float(meta["expert_count"])
        return min(1.0, max(0.08, r * 1.5)) if r < 1 else None
    return None


_moe_cache: dict = {}


def local_moe_ratio(path: str | Path) -> float | None:
    """`moe_active_ratio` de un modelo en disco (nombre primero; si no, expertos del GGUF), con caché por archivo."""
    p = Path(path)
    try:
        key = (str(p), p.stat().st_mtime_ns)
    except OSError:
        return moe_active_ratio(p.name)
    if key not in _moe_cache:
        r = moe_active_ratio(p.name)
        if r is None and "expert" not in p.name.lower():
            r = moe_active_ratio(p.name, gguf_metadata(p))
        _moe_cache[key] = r
    return _moe_cache[key]


FIT_SLOW_MOE_LABEL = "Funciona; lento con documentos largos"
_FIT_LABELS = {"fits": "Cabe", "tight": "Justo", "slow_moe": FIT_SLOW_MOE_LABEL, "too_big": "No cabe"}


def _fit_code(headroom_gb: float, active_headroom_gb: float | None) -> str:
    """Clasifica por holgura (GB libres tras el modelo): sobra, justo, MoE que sólo cabe por sus activos, no cabe."""
    if headroom_gb > 0.3:
        return "fits"
    if headroom_gb > 0:
        return "tight"
    if active_headroom_gb is not None and active_headroom_gb > 0:
        return "slow_moe"
    return "too_big"


def model_fit(size_bytes: int, ram_free_bytes: int | None = None, ram_total_bytes: int | None = None,
              moe_ratio: float | None = None, extra_args: str = "") -> dict:
    """¿Cabe un modelo (de ese tamaño efectivo) en la memoria libre? Es la regla única de la lista local.

    Devuelve `code` (fits|tight|slow_moe|too_big), `label` (Cabe/Justo/«Funciona; lento con documentos largos»/
    No cabe), `fits` (¿se puede usar?), `free_gb` y `detail`. Un MoE que no cabe entero pero cuyos pesos activos sí
    funciona (el sistema paginará los expertos al leer documentos largos): de ahí la etiqueta."""
    info = auto_ctx_info(int(size_bytes), 0, 0, ram_free_bytes=ram_free_bytes, ram_total_bytes=ram_total_bytes,
                         extra_args=extra_args)
    free = float(info.get("free_gb") or 0)
    active_free = None
    if free <= 0 and moe_ratio and moe_ratio < 1:
        active = auto_ctx_info(int(size_bytes * moe_ratio), 0, 0, ram_free_bytes=ram_free_bytes,
                               ram_total_bytes=ram_total_bytes, extra_args=extra_args)
        active_free = float(active.get("free_gb") or 0)
    code = _fit_code(free, active_free)
    detail = info.get("reason") or ""
    if code == "slow_moe":
        detail = ("No cabe entero en la memoria libre, pero en cada palabra sólo se usa una parte (MoE): funciona, "
                  "aunque leer documentos largos será lento.")
    return {"code": code, "label": _FIT_LABELS[code], "fits": code != "too_big", "free_gb": round(free, 1),
            "detail": detail, "ctx": info.get("tokens")}


LOW_RAM_WARN_GB = 4.0   # por debajo de esta RAM disponible con un modelo cargado, el sistema empieza a paginar


def low_memory_warning(ram_free_bytes: int, params: dict | None = None, model_gb: float = 0.0) -> dict | None:
    """Aviso (sin bloquear nada) si, con el modelo ya cargado, quedan menos de `LOW_RAM_WARN_GB` de RAM disponible.

    Devuelve `{free_gb, message, suggestions}` con sugerencias concretas según lo que ya está activado, o None."""
    params = params or {}
    small_ctx = bool(params.get("ctx_auto")) and 0 < int(params.get("ctx") or 0) < 16384
    if not ram_free_bytes and not small_ctx:   # 0 = no se pudo medir: sin dato no se avisa
        return None
    free = ram_free_bytes / GB
    if free >= LOW_RAM_WARN_GB and not small_ctx:
        return None
    extra = str(params.get("extra_args") or "")
    ctx = int(params.get("ctx") or 0)
    tips = []
    if ctx > 8192:
        tips.append(f"Baja el contexto (ahora {ctx:,} tokens) en «Ajustes de este modelo»: cada token ocupa memoria.".replace(",", "."))
    if not re.search(r"(?:--cache-type-k|-ctk)\s+q8_0", extra):
        tips.append("Activa la memoria comprimida de 8 bits (caché KV q8_0) en Ajustes → llama.cpp: ahorra memoria con "
                    "casi ninguna pérdida.")
    tips.append("Cierra el navegador y otros programas pesados para liberar RAM.")
    tips.append("Si sigue yendo lento, usa un modelo más ligero (por ejemplo uno de 8B o un MoE más pequeño).")
    msg = (f"Quedan {f'{free:.1f}'.replace('.', ',')} GB de memoria libre con este modelo cargado: "
           "Windows empezará a usar el disco y todo irá más lento, sobre todo al leer documentos largos.")
    if small_ctx:
        msg = (f"El contexto automático se ha quedado en {int(params['ctx']):,} tokens porque no hay memoria para más con "
               "este modelo; con tareas largas y herramientas se llenará enseguida. ".replace(",", ".") + msg)
        if free >= LOW_RAM_WARN_GB:
            msg = msg.split(" Quedan ")[0]
    return {"free_gb": round(free, 1), "message": msg, "suggestions": tips}


def fits_budget_gb(gb: float, budget_gb: float, moe_ratio: float | None = None) -> dict:
    """La misma regla pero en GB sobre un presupuesto de memoria (buscador y recomendador, donde sólo se conoce el
    tamaño del archivo). Las partes de tabla de consulta se cuentan ya reducidas con `effective_remote_gb`."""
    head = float(budget_gb) - float(gb)
    if head > -0.01:     # el presupuesto ya trae su margen: cabe o no cabe
        code = "fits"
    elif moe_ratio and moe_ratio < 1 and float(budget_gb) - float(gb) * moe_ratio > 0:
        code = "slow_moe"
    else:
        code = "too_big"
    return {"code": code, "label": _FIT_LABELS[code], "fits": code != "too_big"}


def effective_remote_gb(files: list[tuple[str, int]] | list[dict]) -> float:
    """GB efectivos de un modelo aún no descargado: `[(ruta, bytes)]` con la tabla n-gram contada reducida."""
    total = 0.0
    for f in files:
        path, size = (f["path"], f["size"]) if isinstance(f, dict) else f
        total += size * (LOOKUP_TABLE_RAM_FRACTION if lookup_table_by_name(path) else 1.0)
    return total / GB


def _cache_elem_size(extra_args: str, which: str) -> float:
    """Bytes por elemento de la caché K o V según «Argumentos extra» (por defecto f16)."""
    kind = "f16"
    parts = (extra_args or "").split()
    for i, p in enumerate(parts[:-1]):
        if p in (f"--cache-type-{which}", f"-ct{which[0]}"):
            kind = parts[i + 1].strip().lower()
    return _CACHE_ELEM.get(kind, 2.0)


def kv_cache_bytes_per_token(meta: dict | None, extra_args: str = "") -> int | None:
    """Memoria que ocupa cada token en la caché KV (K+V). En modelos híbridos sólo cuentan las capas de
    atención completa. None si los metadatos no bastan."""
    if not meta:
        return None
    n_layer = int(meta.get("n_layer") or 0)
    kv = meta.get("head_count_kv")
    if not n_layer or kv is None:
        return None
    interval = max(1, int(meta.get("full_attention_interval") or 1))
    if isinstance(kv, list):
        vals = [int(v) for v in kv if isinstance(v, (int, float))]
        if not vals:
            return None
        # Lista por capa (con 0 en las capas SSM de los híbridos); si viene más corta, se escala.
        n_kv = sum(vals) if len(vals) == n_layer else sum(vals) / len(vals) * math.ceil(n_layer / interval)
    else:
        n_kv = int(kv) * math.ceil(n_layer / interval)
    k_len, v_len = meta.get("key_length"), meta.get("value_length")
    if not k_len or not v_len:
        head_count, emb = meta.get("head_count"), meta.get("embedding_length")
        if not head_count or not emb:
            return None
        k_len = v_len = int(round(int(emb) / int(head_count)))
    return int(n_kv * (int(k_len) * _cache_elem_size(extra_args, "k") +
                       int(v_len) * _cache_elem_size(extra_args, "v")))


def _nfmt(n: int) -> str:
    return f"{int(n):,}".replace(",", ".")


def auto_ctx_info(model_bytes: int, gpu_layers: int, vram_bytes: int = 0, ram_free_bytes: int | None = None,
                  extra_args: str = "", model_path: str | Path | None = None,
                  ram_total_bytes: int | None = None, shared_gpu: bool = False, min_tokens: int = 4096) -> dict:
    """Contexto automático y su explicación (tokens, memoria libre, si lo limita el modelo).

    Con metadatos GGUF se calcula la caché KV real por token. Con gráfica dedicada se usa su VRAM; con
    gráfica integrada (memoria compartida) o sin gráfica se usa la RAM libre real (o el 75 % del total si no se
    conoce) y se descuentan el modelo, el sistema y la caché de prompts en RAM (`--cache-ram`).

    `model_bytes` debe ser el tamaño EFECTIVO (`effective_model_bytes`: la tabla n-gram de un modelo dividido pesa
    ~5 %). `min_tokens` es el contexto mínimo que se intenta dar (16384 para modelos locales con herramientas, con
    la caché KV en 8 bits): si faltan menos de 1,5 GB para llegar, se consume ese margen en vez de caer a 4096."""
    gb = 1024 ** 3
    model = model_bytes / gb
    meta = gguf_metadata(model_path) if model_path else None
    per_token = kv_cache_bytes_per_token(meta, extra_args)
    total = ram_total_bytes if ram_total_bytes is not None else _ram()
    cache_gib = cache_ram_mib_for(total) / 1024 if total else 0.0
    avail = (_ram_available() if ram_free_bytes is None else ram_free_bytes) / gb
    if per_token:
        if gpu_layers and vram_bytes and not shared_gpu:
            free = vram_bytes / gb - model - 0.8
            where = "VRAM"
        else:
            if gpu_layers and shared_gpu and total:
                # Gráfica integrada con capas en GPU: el contexto vive en su memoria compartida y Windows sólo
                # le cede una parte de la RAM. Presupuesto: la mitad de la RAM total, menos el modelo.
                free = total * 0.5 / gb - model
            elif ram_free_bytes is not None:
                free = avail - model - 2.0
            elif total:
                free = total * 0.75 / gb - model - 2.0
            else:
                free = avail - model - 1.5
            where = "RAM compartida" if (shared_gpu or gpu_layers) else "RAM"
        cap = 131072
        ctx_model = meta.get("context_length") if meta else None
        if ctx_model:
            cap = min(cap, int(ctx_model))
        raw = int(max(free, 0) * gb / per_token)
        relieved = False
        if min_tokens > 4096 and raw < min_tokens and int(max(free + 1.5, 0) * gb / per_token) >= min_tokens:
            raw, relieved = min_tokens, True    # cabe tocando el margen del sistema: mejor eso que 4096
        tokens = max(4096, min(cap, raw) // 1024 * 1024)
        if free > 0:
            free_txt = f"{free:.1f}".replace(".", ",")
            reason = f"{_nfmt(tokens)} tokens · cabe en {free_txt} GB libres"
            if where != "RAM":
                reason += f" de {where}"
        else:
            reason = f"{_nfmt(tokens)} tokens · memoria justa para el modelo"
        # La caché de prompts en RAM (`--cache-ram`) se queda con lo que sobre tras el contexto (nunca al revés):
        # con un modelo grande el contexto es lo que importa; con uno pequeño sobra para las dos cosas.
        spare = max(free, 0) - tokens * per_token / gb
        cache_mib = int(max(0.0, min(cache_gib, spare)) * 1024)
        cache_mib = cache_mib if cache_mib >= 256 else 0
        if cache_mib:
            reason += f" · {f'{cache_mib / 1024:.1f}'.replace('.', ',')} GB para recordar conversaciones anteriores"
        capped = bool(raw >= cap)
        if capped and ctx_model and cap == int(ctx_model):
            reason += f" · límite del modelo ({_nfmt(int(ctx_model))})"
        elif capped:
            reason += f" · máximo que aplica G3 ({_nfmt(cap)})"
        below = tokens < min_tokens and min_tokens > 4096
        if below:
            reason += f" · poca memoria: no llega a los {_nfmt(min_tokens)} tokens recomendados"
        return {"tokens": tokens, "reason": reason, "free_gb": round(free, 1), "per_token": per_token,
                "capped": capped, "source": "gguf", "cache_ram_mib": cache_mib, "below_min": below,
                "margin_used": relieved}
    # Sin metadatos: estimación por tamaño (≈0,03 MB de caché por GB de modelo en f16; la mitad con q8).
    if gpu_layers and vram_bytes:
        free = vram_bytes / gb - model - 0.8
    elif gpu_layers and shared_gpu and total:
        free = total * 0.5 / gb - model   # gráfica integrada con capas en GPU: mitad de la RAM compartida
    elif ram_free_bytes is not None:
        free = avail - model - 2.0
    elif total:
        free = min(total * 0.75 / gb, avail) - model - 2.0
    else:
        free = avail - model - 1.5
    per_token_mb = max(0.03 * model, 0.02) * (0.5 if "q8_0" in extra_args else 1.0)
    tokens = max(4096, min(32768, int(max(free, 0) * 1024 / per_token_mb) // 1024 * 1024))
    spare = max(free, 0) - tokens * per_token_mb / 1024
    cache_mib = int(max(0.0, min(cache_gib, spare)) * 1024)
    cache_mib = cache_mib if cache_mib >= 256 else 0
    return {"cache_ram_mib": cache_mib, "tokens": tokens, "reason": f"{_nfmt(tokens)} tokens · estimación por tamaño del modelo",
            "free_gb": round(free, 1), "per_token": int(per_token_mb * 1024 * 1024), "capped": False,
            "source": "estimate"}


def cache_ram_mib_for(ram_bytes: int) -> int:
    """Misma cuenta que `llama.cache_ram_mib` (15 % de la RAM, tope 2048 MiB y mínimo 512). Reservar más se
    comía la memoria que necesita el contexto (en portátiles con gráfica integrada, sobre todo)."""
    return max(512, min(2048, int((ram_bytes or 0) * 0.15 / 1024 / 1024))) if ram_bytes else 0


def auto_ctx(model_bytes: int, gpu_layers: int, vram_bytes: int = 0, ram_free_bytes: int | None = None,
             extra_args: str = "", **kwargs) -> int:
    """Contexto (tokens) que cabe sin quedarse sin memoria. Ver `auto_ctx_info` para el detalle."""
    return int(auto_ctx_info(model_bytes, gpu_layers, vram_bytes, ram_free_bytes, extra_args, **kwargs)["tokens"])


def detect() -> dict:
    arch = platform.machine().lower()
    cpu = _cpu_windows() if sys.platform == "win32" else _cpu_linux()
    gpus = _gpus_windows() if sys.platform == "win32" else (_gpus_linux() if sys.platform.startswith("linux") else [])
    return {
        "os": sys.platform, "arch": "arm64" if arch in ("aarch64", "arm64") else ("x64" if arch in ("x86_64", "amd64") else arch),
        "cpu": cpu, "ram": _ram(), "ram_free": _ram_available(), "gpus": gpus,
        "soc": _soc() if sys.platform.startswith("linux") else "",
        "steamos": Path("/usr/bin/steamos-readonly").exists() or "steamos" in _os_release().lower(),
    }


def _os_release() -> str:
    try:
        return Path("/etc/os-release").read_text()
    except OSError:
        return ""


# --- Recomendación -------------------------------------------------------------------------
# Tamaños orientativos en Q4_K_M (modelo + algo de margen para el contexto)
TIERS = [
    # (clave, nombre, memoria necesaria en GB, búsquedas sugeridas)
    ("4b", "3–4B", 3.5, ["qwen 4b gguf", "gemma 4b gguf"]),
    ("8b", "7–8B", 6.0, ["qwen 8b gguf", "llama 8b instruct gguf"]),
    ("14b", "12–14B", 10.0, ["qwen 14b gguf", "gemma 12b gguf"]),
    ("moe", "MoE ~30B-A3B", 19.0, ["30b a3b gguf", "35b a3b gguf"]),
    ("moe35", "MoE ~35B-A3B", 21.0, ["35b a3b gguf", "30b a3b gguf"]),
    ("32b", "27–32B", 21.0, ["qwen 32b gguf", "gemma 27b gguf"]),
]


# Modelos concretos que se ofrecen con un clic: salen del catálogo actualizable
# (`g3g3ai/model_catalog.json`). PICKS y TIER_PICKS se mantienen como diccionarios con el
# formato de siempre para no romper a quien ya los consume.
TIER_ORDER = [t[0] for t in TIERS]


def _catalog_models() -> list[dict]:
    return [m for m in model_catalog.load().get("models", []) if m.get("tier") in TIER_ORDER]


def _tier_rank(model: dict) -> tuple:
    """Ordena por nivel (mayor primero), luego el modelo por defecto y luego su calidad."""
    return (TIER_ORDER.index(model["tier"]), bool(model.get("default")), float(model.get("rank") or 0))


def _build_picks() -> tuple[dict, dict]:
    """(PICKS, TIER_PICKS) a partir del catálogo, con el formato de siempre."""
    models = _catalog_models()
    picks = {m["id"]: (m["name"], m["repo"], m["gb"], "vision" in (m.get("caps") or []), m.get("why", ""))
             for m in models}
    tier_picks: dict[str, list[str]] = {}
    for key in TIER_ORDER:
        mem = next((t[2] for t in TIERS if t[0] == key), 0)
        limit = TIER_ORDER.index(key)
        # Un modelo mucho más grande que el nivel no se ofrece en él (aunque sea mejor).
        cands = [m for m in models if TIER_ORDER.index(m["tier"]) <= limit
                 and float(m.get("min_ram_gb") or 0) <= mem + 8]
        cands.sort(key=_tier_rank, reverse=True)
        # Los modelos propios del nivel van delante; el resto completa hasta tres.
        own = [m for m in cands if m["tier"] == key]
        rest = [m for m in cands if m["tier"] != key]
        tier_picks[key] = [m["id"] for m in (own + rest)[:3]] or ([models[0]["id"]] if models else [])
    return picks, tier_picks


PICKS, TIER_PICKS = _build_picks()


_vulkan_cache: dict = {"t": 0.0, "v": False}


def vulkan_installed() -> bool:
    """¿Hay ya un motor Vulkan (edición completa o carpeta engine) para poder probarlo sin descargar?"""
    now = time.time()
    if now - _vulkan_cache["t"] < 30:
        return bool(_vulkan_cache["v"])
    found = False
    try:
        from . import extras
        found = bool(extras.summary().get("llama_vulkan"))
    except Exception:  # noqa: BLE001
        pass
    if not found:
        try:
            from .config import DATA_DIR
            found = any("vulkan" in p.parent.name.lower() for p in (DATA_DIR / "engine").rglob("llama-server*"))
        except OSError:
            found = False
    _vulkan_cache.update(t=now, v=found)
    return found


def _pick_public(m: dict) -> dict:
    """Modelo del catálogo con los campos que consume la interfaz (mismo formato que `picks_for`)."""
    return {"id": m["id"], "name": m["name"], "repo": m["repo"], "gb": m["gb"],
            "vision": "vision" in (m.get("caps") or []), "why": m.get("why", ""),
            "params": m.get("params"), "active": m.get("active"), "moe": bool(m.get("moe")),
            "caps": list(m.get("caps") or []), "license": m.get("license", ""),
            "min_ram_gb": m.get("min_ram_gb"), "tier": m.get("tier"), "rank": m.get("rank", 0)}


def picks_for(tier_key: str) -> list[dict]:
    """Mejor opción y dos alternativas para un nivel de memoria, leídas del catálogo actual."""
    models = _catalog_models()
    by_id = {m["id"]: m for m in models}
    tier_picks = _build_picks()[1]
    ids = tier_picks.get(tier_key) or tier_picks.get("4b") or []
    return [_pick_public(by_id[i]) for i in ids if i in by_id]


def _gb(n: int) -> float:
    return round(n / GB, 1)


def _catalog_fits(m: dict, budget_gb: float, ram_total: float, capabilities, max_gb) -> bool:
    """¿Cabe este modelo en el presupuesto y cumple las capacidades y el tope pedidos?"""
    params, active = float(m.get("params") or 0), float(m.get("active") or 0)
    ratio = active / params if m.get("moe") and params and 0 < active < params else None
    # Regla única de «cabe» (la misma del buscador y la lista local); para recomendar se exige que quepa de verdad:
    # un MoE que sólo funciona gracias a sus pesos activos (lento con documentos largos) no se recomienda.
    if fits_budget_gb(float(m.get("gb") or 0), budget_gb, ratio)["code"] != "fits":
        return False
    if ram_total and float(m.get("min_ram_gb") or 0) > ram_total + 0.01:
        return False
    if max_gb and float(m.get("gb") or 0) > float(max_gb) + 0.01:
        return False
    if capabilities:
        have = set(m.get("caps") or [])
        if not set(capabilities) <= have:
            return False
    return True


def _levels(main_index: int, budget_gb: float, ram_total: float, capabilities, max_gb) -> dict:
    """Para cada nivel que cabe: mejor opción, dos alternativas y el motivo."""
    models = _catalog_models()
    limit = main_index
    cands = [m for m in models if TIER_ORDER.index(m["tier"]) <= limit]
    out: dict[str, dict] = {}
    for key, label, mem, _searches in TIERS[:limit + 1]:
        own = [m for m in cands if m["tier"] == key]
        rest = [m for m in cands if m["tier"] != key]
        own.sort(key=lambda m: (bool(m.get("default")), float(m.get("rank") or 0)), reverse=True)
        rest.sort(key=lambda m: float(m.get("rank") or 0), reverse=True)
        fitting = [m for m in own + rest if _catalog_fits(m, budget_gb, ram_total, capabilities, max_gb)]
        best = fitting[0] if fitting else None
        if best:
            reason = (f"{best['name']}: ~{best['gb']} GB y pide {best.get('min_ram_gb')} GB de RAM. "
                      f"{best.get('why') or ''}").strip()
        else:
            reason = "Ningún modelo del catálogo cumple estos filtros en este nivel."
        out[key] = {"tier": label, "memory_gb": mem, "best": _pick_public(best) if best else None,
                    "alternatives": [_pick_public(m) for m in fitting[1:3]], "reason": reason}
    return out


def recommend(hw: dict, capabilities: list[str] | None = None, max_gb: float | None = None) -> dict:
    """Recomendación para un equipo: nivel, dónde va, ajustes y modelos concretos del catálogo.

    `capabilities` limita a modelos con todas esas capacidades (`chat`, `tools`, `vision`, `code`,
    `reasoning`, `embeddings`). `max_gb` pone un tope al tamaño del archivo descargado.
    Devuelve, además de lo de siempre, `levels` (mejor opción y dos alternativas por nivel) y
    `next_step` (el salto siguiente desde Gemma 4 E2B, si el equipo puede con algo mejor).
    """
    ram = _gb(hw.get("ram", 0))
    cpu = hw.get("cpu", {})
    flags = set(cpu.get("flags", []))
    arm = hw.get("arch") == "arm64"
    dedicated = sorted([g for g in hw.get("gpus", []) if g.get("dedicated") and g.get("vram")],
                       key=lambda g: g["vram"], reverse=True)
    gpu = dedicated[0] if dedicated else None
    vram = _gb(gpu["vram"]) if gpu else 0.0
    integrated = next((g for g in hw.get("gpus", []) if not g.get("dedicated")), None)
    notes: list[str] = []

    # Memoria disponible para el modelo en el procesador: lo que deja el sistema (y SteamOS si es una consola)
    reserve = 3.0 if hw.get("steamos") else 4.0
    ram_free = max(ram - reserve, 0)
    cpu_tier = None
    for t in TIERS:
        if t[0] == "32b":
            continue  # un 32B denso en procesador es demasiado lento
        # un MoE de ~30B ocupa casi toda la memoria libre: se exige margen (contexto, sistema) o el equipo acaba usando el disco
        if t[2] + (3.0 if t[0] == "moe" else 0) <= ram_free:
            cpu_tier = t
    gpu_tier = None
    for t in TIERS:
        if t[0] not in ("moe", "moe35") and t[2] <= vram:
            gpu_tier = t

    engine = "cpu"
    if gpu_tier and (not cpu_tier or TIERS.index(gpu_tier) >= TIERS.index(cpu_tier) or gpu_tier[0] in ("8b", "14b", "32b")):
        main, where, gpu_layers = gpu_tier, "gpu", 99
        engine = "vulkan"  # funciona con NVIDIA, AMD e Intel; es la variante que ofrece el instalador del motor
    elif gpu and cpu_tier and cpu_tier[0] in ("8b", "14b") and vram >= 3.5:
        main, where = cpu_tier, "mixto"
        gpu_layers = max(1, int(32 * min(1.0, (vram - 1.0) / cpu_tier[2])))
        engine = "vulkan"
    else:
        main, where, gpu_layers = cpu_tier or TIERS[0], "cpu", 0
        if not cpu_tier:
            notes.append("Hay poca RAM libre: usa modelos de 1–3B o una API.")
    # Gráfica integrada con memoria de sobra (el caso del Core Ultra / Arc): Vulkan mueve el prefill a la GPU.
    if integrated and ram >= 24 and where == "cpu" and not arm and vulkan_installed():
        engine, gpu_layers = "vulkan", 99
        notes.append("Tienes gráfica integrada y RAM de sobra: usa el motor Vulkan con todas las capas "
                     "(«Probar Vulkan» mide si de verdad acelera antes de dejarlo).")

    fast = None  # segundo modelo rápido en gráfica cuando el principal va en procesador
    if where != "gpu" and gpu_tier:
        fast = gpu_tier

    ctx = 8192
    extra = ""
    if where == "gpu" and gpu_tier and vram - gpu_tier[2] < 1.0:
        extra = "--cache-type-k q8_0 --cache-type-v q8_0"
        ctx = 4096 if vram < 5 else 8192
    if not gpu:  # sin gráfica dedicada, el contexto automático aprovecha la RAM compartida con los metadatos GGUF
        ctx = 0
    if main[0] in ("4b", "8b"):
        notes.append("Para el modo agente (herramientas) los modelos de menos de ~7–8B se equivocan bastante; en Modelos, "
                     "«Probar con el agente» te dice si el que cargues sirve.")
    if main[0] in ("moe", "moe35"):
        notes.append("Los modelos MoE caben justos: cierra el navegador y otros programas pesados al usarlos.")

    threads = max(1, int(cpu.get("cores") or 1))
    if not arm and "avx2" not in flags and flags:
        notes.append("El procesador no tiene AVX2 (Xeon/Core antiguo): lo que vaya por CPU será lento; "
                     "mejor que el modelo quepa entero en la gráfica o usar una API.")
    if "avx512f" in flags:
        notes.append("El procesador tiene AVX-512, que llama.cpp aprovecha.")
    if arm and {"asimddp", "i8mm"} & flags:
        notes.append("CPU ARM con dotprod/i8mm: compila llama.cpp en el propio equipo (./install.sh) para aprovecharlas.")
    # MoE de ~30–35B con ~3B activos: la opción con mejor calidad/velocidad cuando hay memoria de sobra.
    # Con gráfica integrada el modelo usa memoria compartida (RAM × 0,75); con dedicada, su VRAM.
    moe_ready = (ram >= 24 and integrated is not None) or vram >= 16
    searches = list(main[3])
    if moe_ready:
        notes.append("Con esta memoria, los modelos MoE de ~30–35B con ~3B activos (busca «35b a3b gguf» o "
                     "«30b a3b gguf») son la mejor elección: en cada palabra sólo se activa una parte de sus "
                     "parámetros, así que van casi tan rápido como uno de 4B con la calidad de uno mucho mayor.")
        for q in ("35b a3b gguf", "30b a3b gguf"):
            if q not in searches:
                searches.append(q)
        if main[0] not in ("moe", "moe35") and integrated is not None and ram < 28:
            notes.append("Con 24 GB justos un MoE de 30B en Q4 va al límite: elige Q3_K_M, cierra programas "
                         "pesados o quédate con un 14B; con 32 GB cabe con margen.")
    if integrated and integrated["vendor"] == "intel" and where == "cpu" and engine != "vulkan" and not arm:
        notes.append("Tiene gráfica Intel integrada: instala el motor Vulkan y pulsa «Probar Vulkan»; puede acelerar la lectura del texto.")
    if integrated and integrated["vendor"] == "qualcomm":
        notes.append("Gráfica Adreno: el motor Vulkan (./install.sh --vulkan) es experimental; mide antes de cambiar.")
    if gpu and gpu["vendor"] == "amd":
        notes.append("Gráfica AMD: usa el motor Vulkan (las Radeon antiguas como la RX 580 no tienen ROCm).")

    images = None
    if gpu and vram >= 4:
        images = "Esta gráfica puede generar imágenes en local con SD Turbo / SD 1.5 a 512 px (motor de imágenes Vulkan/CUDA)."
    elif arm or ram < 12:
        images = "Generar imágenes en local será muy lento aquí: mejor por API o desde un equipo con gráfica."

    vision = ("gemma 4b gguf" if main[0] == "4b" else "qwen vl gguf")
    # Con gráfica integrada la memoria útil es la compartida (RAM × 0,75, sin pasarse de la libre), no la «VRAM».
    ram_budget = min(ram * 0.75, ram_free) if integrated else ram_free
    budget = round(max(vram - 0.5, ram_budget), 1)
    main_index = TIER_ORDER.index(main[0])
    levels = _levels(main_index, budget, ram, capabilities, max_gb)
    # El «mejor» de todos los que caben hasta el nivel recomendado (más memoria nunca baja la elección).
    fitting = [m for m in _catalog_models() if TIER_ORDER.index(m["tier"]) <= main_index
               and _catalog_fits(m, budget, ram, capabilities, max_gb)]
    best = max(fitting, key=lambda m: float(m.get("rank") or 0)) if fitting else None
    e2b = next((m for m in _catalog_models() if m["id"] == "gemma4-e2b"), None)
    next_step = None
    if e2b and best and float(best.get("rank") or 0) > float(e2b.get("rank") or 0):
        jump = best
    else:
        # Aunque no quepa con el margen conservador, el siguiente escalón desde el E2B es el E4B.
        better = [m for m in _catalog_models()
                  if e2b and float(m.get("rank") or 0) > float(e2b.get("rank") or 0)
                  and float(m.get("min_ram_gb") or 0) <= ram
                  and (not max_gb or float(m.get("gb") or 0) <= float(max_gb))
                  and (not capabilities or set(capabilities) <= set(m.get("caps") or []))]
        jump = min(better, key=lambda m: float(m.get("rank") or 0)) if better else None
    if jump:
        next_step = {"from": "Gemma 4 E2B", "model": _pick_public(jump),
                     "message": f"Tu equipo puede con algo mejor: {jump['name']} (~{jump['gb']} GB). "
                                f"{jump.get('why') or ''}".strip()}
    return {
        "summary": {
            "cpu": cpu.get("name") or hw.get("soc") or "Procesador", "cores": cpu.get("cores"), "threads": cpu.get("threads"),
            "ram_gb": ram, "gpu": gpu["name"] if gpu else (integrated["name"] if integrated else "ninguna"),
            "vram_gb": vram, "arch": hw.get("arch"), "soc": hw.get("soc"),
            # memoria que puede ocupar un modelo: la de la gráfica dedicada o la compartida/de la RAM
            "budget_gb": budget,
        },
        "main": {"tier": main[1], "where": where, "searches": searches},
        "fast": {"tier": fast[1], "searches": fast[3]} if fast else None,
        "engine": engine,
        "settings": {"llama_ctx": ctx, "llama_threads": threads, "llama_gpu_layers": gpu_layers, "llama_extra_args": extra},
        "quant": "Q4_K_M",
        "vision_search": vision,
        "picks": picks_for(main[0]),
        "levels": levels,
        "best": _pick_public(best) if best else None,
        "next_step": next_step,
        "filters": {"capabilities": list(capabilities or []), "max_gb": max_gb},
        "images": images,
        "notes": notes,
    }
