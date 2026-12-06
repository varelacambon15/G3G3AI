"""Descarga los extras definidos en packaging/extras.json (lo usan la integración continua y el zip portátil).

    python packaging/fetch_extras.py windows dist/G3/portable
    python packaging/fetch_extras.py linux   dist/G3/portable

Crea la estructura del programa: la app compilada va aparte; aquí se rellenan «G3G3AI-extras\»
(motores y programas) y «licencias\» junto a ella. Cada extra descarga desde la fuente oficial
con la versión fijada en extras.json y verifica su SHA-256 cuando la suma no está vacía;
si una descarga falla se sigue con el resto y se avisa (la app puede descargarlo más tarde).
GITHUB_TOKEN, si existe, evita el límite de la API.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import sys
import tarfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

EXTRAS_JSON = Path(__file__).resolve().parent / "extras.json"
# Extensiones que se sueltan como archivo (modelos y datos) en vez de descomprimirse
ARCHIVOS_SUELTOS = (".bin", ".gguf", ".onnx", ".json", ".traineddata")


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "G3-build", "Accept": "application/vnd.github+json"})
    tok = os.environ.get("GITHUB_TOKEN")
    if tok and "api.github.com" in url:
        req.add_header("Authorization", f"Bearer {tok}")
    for attempt in range(4):                     # GitHub devuelve a veces 502/503/504 pasajeros
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                return r.read()
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            code = getattr(e, "code", None)
            if attempt == 3 or (code is not None and code < 500 and code != 429):
                raise
            print(f"  reintento {attempt + 1} tras: {e}", flush=True)
            time.sleep(5 * (attempt + 1))


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def pick(assets: list[dict], pattern: str) -> dict | None:
    rx = re.compile(pattern, re.I)
    found = [a for a in assets if rx.search(a["name"])]
    return sorted(found, key=lambda a: a["name"])[-1] if found else None


def find_asset(repo: str, pattern: str) -> dict | None:
    """El archivo más reciente que encaje, buscando en las últimas publicaciones: la «latest» de un proyecto
    no siempre trae binarios (llama.cpp los publica en cada compilación; whisper.cpp a veces sólo el código)."""
    releases = json.loads(_get(f"https://api.github.com/repos/{repo}/releases?per_page=30"))
    for rel in releases:
        if rel.get("draft"):
            continue
        a = pick(rel.get("assets", []), pattern)
        if a:
            return a
    names = sorted({a["name"] for r in releases[:3] for a in r.get("assets", [])})
    raise RuntimeError(f"ningún archivo encaja con {pattern}; en las últimas hay: {', '.join(names[:40]) or 'nada'}")


def extract(data: bytes, name: str, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    if name.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            z.extractall(dest)
    else:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as t:
            t.extractall(dest, filter="data")
    # si todo quedó dentro de una sola carpeta, se sube un nivel (dest/python/python.exe en vez de dest/python/python/…)
    kids = list(dest.iterdir())
    if len(kids) == 1 and kids[0].is_dir():
        inner = kids[0]
        for p in inner.iterdir():
            shutil.move(str(p), dest / p.name)
        inner.rmdir()


def licencia_txt(extra: dict) -> str:
    url = (f"https://github.com/{extra['repositorio']}" if extra.get("repositorio")
           else extra["descargas"][0]["url"].split("?")[0].rsplit("/", 1)[0] if extra.get("descargas") else "")
    return (f"{extra['nombre']}\nLicencia: {extra.get('licencia', 'ver la fuente')}\n"
            f"Fuente: {url or 'ver extras.json'}\n"
            "La licencia completa acompaña al programa original o puede consultarse en la fuente.\n")


def cargar_extras(plataforma: str) -> list[dict]:
    """Los extras de extras.json que tocan a esta plataforma."""
    extras = json.loads(EXTRAS_JSON.read_text(encoding="utf-8"))["extras"]
    return [e for e in extras if plataforma in e.get("plataformas", ["windows"])]


def para_portable(extras: list[dict]) -> list[dict]:
    """Sólo lo marcado `en_portable` (por defecto sí): lo opcional (Gemma, voces…) se descarga desde la app.
    Además el zip no admite archivos de más de 2 GB por entrada ni GitHub assets de más de 2 GB."""
    return [e for e in extras if e.get("en_portable", True)]


def main(platform_name: str, out: str) -> int:
    extras = para_portable(cargar_extras(platform_name))
    dest = Path(out)                              # p. ej. <raíz del programa>\G3G3AI-extras
    dest.mkdir(parents=True, exist_ok=True)
    raiz = dest.parent                            # raíz del programa (aquí van «modelos» y «licencias»)
    licencias = raiz / "licencias"
    licencias.mkdir(parents=True, exist_ok=True)
    failed, sin_suma = [], []
    for extra in extras:
        eid = extra["id"]
        subdir = raiz / extra["destino"]
        try:
            if extra.get("repositorio"):                       # versión «latest» del repositorio
                a = find_asset(extra["repositorio"], extra["patron"])
                print(f"· {eid}: {a['name']} ({a['size'] // 1_000_000} MB)", flush=True)
                extract(_get(a["browser_download_url"]), a["name"], subdir)
            for d in extra.get("descargas", []):               # archivos con versión y suma fijadas
                url, name = d["url"], d["nombre"]
                data = _get(url)
                esperada = (d.get("sha256") or "").strip().lower()
                if esperada and _sha256(data) != esperada:
                    raise RuntimeError(f"la huella SHA-256 de {name} no coincide con extras.json")
                if not esperada:
                    sin_suma.append(f"{eid}/{name}")
                subdir.mkdir(parents=True, exist_ok=True)
                if name.lower().endswith((".zip", ".tar.gz")):
                    extract(data, name, subdir)
                else:
                    (subdir / name).write_bytes(data)
                print(f"· {eid}: {name} ({len(data) // 1_000_000} MB)", flush=True)
            (licencias / f"{eid}.txt").write_text(licencia_txt(extra), encoding="utf-8")
        except Exception as e:  # noqa: BLE001  (lo que falle se omite; el resto del lote sigue valiendo)
            failed.append(f"{eid}: {e}")
            print(f"! {eid}: {e}", flush=True)
    (licencias / "LEEME.txt").write_text(
        "Aviso de licencias de los programas descargados que incluye G3 (edición completa).\n"
        "Cada archivo resume la licencia de cada componente y dónde consultar el texto completo.\n", encoding="utf-8")
    if sin_suma:
        print("Sin SHA-256 en extras.json (descarga sin verificación):", ", ".join(sin_suma))
    (dest / "LEEME.txt").write_text(
        "Programas y modelos incluidos en la edición completa de G3. La app los usa automáticamente;\n"
        "no hace falta instalarlos. Cada uno conserva su licencia (ver la carpeta licencias).\n", encoding="utf-8")
    if failed:
        print("Omitidos:\n  " + "\n  ".join(failed))
    return 0 if len(failed) < len(extras) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
