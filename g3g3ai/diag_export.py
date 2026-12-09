"""Exportar un diagnóstico completo en .zip, sin secretos.

Incluye versión y sistema, el resultado de «Comprobar todo», las últimas 2000 líneas de los registros de
G3 y de llama-server, los ajustes enmascarados, la lista de proveedores sin claves y las versiones de
las dependencias. Antes de comprimir se sustituyen los valores secretos reales por una máscara.
"""
from __future__ import annotations

import importlib.metadata as metadata
import io
import json
import platform
import re
import sys
import time
import zipfile
from pathlib import Path

MASK = "••••••••"
TAIL = 2000


def _tail(path: Path, lines: int = TAIL) -> str:
    try:
        text = path.read_text("utf-8", errors="replace")
    except OSError:
        return ""
    return "\n".join(text.splitlines()[-lines:])


def _logger_tail(data_dir: Path, lines: int = TAIL) -> str:
    """Últimas líneas de g3g3ai.log sumando las copias rotadas, de la más antigua a la actual."""
    data_dir = Path(data_dir)
    files = [data_dir / f"g3g3ai.log.{i}" for i in (3, 2, 1)] + [data_dir / "g3g3ai.log"]
    parts = [t for t in (_tail(f, lines) for f in files if f.exists()) if t]
    return "\n".join("\n".join(parts).splitlines()[-lines:])


def _secret_values(cfg) -> list[str]:
    vals: list[str] = []
    from .config import SECRET_KEYS
    for key in sorted(SECRET_KEYS | {"token", "hf_token", "web_api_key", "sync_key", "github_token",
                                     "cloud_password", "lock_pin_hash", "lock_pin_salt", "lock_webauthn"}):
        v = cfg.get(key)
        if v:
            vals.append(str(v))
    for p in cfg.get("providers") or []:
        if isinstance(p, dict) and p.get("api_key"):
            vals.append(str(p["api_key"]))
    for peer in cfg.get("sync_peers") or []:
        if isinstance(peer, dict) and peer.get("key"):
            vals.append(str(peer["key"]))
    # Conectores MCP: sus líneas guardan variables de entorno con tokens (NOTION_TOKEN=…, HEADER_X_API_KEY=…).
    for line in cfg.get("mcp_servers") or []:
        for m in _ENV_SECRET.finditer(str(line)):
            vals.append(m.group(2))
    return sorted({v for v in vals if v and v != MASK}, key=len, reverse=True)


# VAR=valor de un conector cuyo nombre indica un secreto (el valor acaba en espacio, coma o «]»)
_ENV_SECRET = re.compile(r"\b([A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASS|AUTH)[A-Z0-9_]*)=([^\s,\]]+)")


def _redact(text: str, secrets: list[str]) -> str:
    for s in secrets:
        text = text.replace(s, MASK)
    # Patrones habituales de claves aunque no estén en la configuración (logs de errores del proveedor).
    text = re.sub(r"\b(sk-[A-Za-z0-9_\-]{8,}|ghp_[A-Za-z0-9]{8,}|hf_[A-Za-z0-9]{8,})", MASK, text)
    text = re.sub(r"(?i)\b(bearer\s+)[A-Za-z0-9._\-]+", r"\1" + MASK, text)
    text = re.sub(r"(?i)\b((?:api[_-]?key|token|password|contrase[ñn]a|secret)\s*[=:]\s*)\S+",
                  r"\1" + MASK, text)
    text = _ENV_SECRET.sub(lambda m: f"{m.group(1)}={MASK}", text)
    text = re.sub(r"(\w+://[^:/\s@]+:)[^@\s]+@", r"\1" + MASK + "@", text)   # usuario:contraseña@ en URLs
    return text


def _dependencies() -> list[tuple[str, str]]:
    names = ["fastapi", "uvicorn", "httpx", "python-multipart", "pillow", "pypdf", "pdfplumber", "pypdfium2",
             "cryptography", "xlrd", "oletools", "python-docx", "openpyxl", "python-pptx", "fpdf2",
             "rapidocr", "onnxruntime", "playwright", "pytest"]
    out = []
    for n in names:
        try:
            out.append((n, metadata.version(n)))
        except metadata.PackageNotFoundError:
            out.append((n, "no instalado"))
    return out


def build_zip(data_dir: Path, cfg, llama, diagnostics: dict | None = None) -> bytes:
    from . import __version__

    data_dir = Path(data_dir)
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    settings = cfg.public()
    providers = [{k: p.get(k) for k in ("id", "name", "type", "base_url", "enabled")}
                 | {"api_key_set": bool(p.get("api_key"))}
                 for p in (cfg.get("providers") or []) if isinstance(p, dict)]
    deps = _dependencies()
    llama_log = "\n".join(list(getattr(llama, "logs", []) or [])[-TAIL:])
    log_text = _logger_tail(data_dir)

    lines = [
        "Diagnóstico de G3",
        f"Generado: {now}",
        f"Versión: {__version__}",
        f"Sistema: {platform.platform()} · {platform.machine()}",
        f"Python: {sys.version.split()[0]} · SQLite: {__import__('sqlite3').sqlite_version}",
        "",
        f"Ajustes: {len(settings)} claves (secretos enmascarados)",
        f"Proveedores: {', '.join(p['id'] for p in providers) or 'ninguno'}",
        "",
        "Dependencias:",
        *[f"  {n}: {v}" for n, v in deps],
        "",
        "Últimas líneas del registro de G3:",
        log_text or "(vacío)",
        "",
        "Últimas líneas de llama-server:",
        llama_log or "(vacío)",
    ]
    files: dict[str, str] = {
        "informe.txt": "\n".join(lines),
        "diagnostico.json": json.dumps(diagnostics or {}, ensure_ascii=False, indent=2),
        "ajustes.json": json.dumps(settings, ensure_ascii=False, indent=2),
        "proveedores.json": json.dumps(providers, ensure_ascii=False, indent=2),
        "dependencias.txt": "\n".join(f"{n}: {v}" for n, v in deps),
        "sistema.json": json.dumps({"version": __version__, "generated": now,
                                    "platform": platform.platform(), "machine": platform.machine(),
                                    "python": sys.version.split()[0],
                                    "sqlite": __import__("sqlite3").sqlite_version}, ensure_ascii=False, indent=2),
        "logs/g3g3ai.log": log_text,
        "logs/llama-server.log": llama_log,
    }
    secrets = _secret_values(cfg)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, text in files.items():
            zf.writestr(name, _redact(text, secrets))
    return buf.getvalue()
