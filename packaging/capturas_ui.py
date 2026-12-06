"""Capturas de la pantalla principal de G3 en claro y oscuro + contraste del acento (verificación del lote 17b).

Uso:  python packaging/capturas_ui.py docs/capturas
"""
from __future__ import annotations

import socket
import sys
import threading
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))

import tempfile

tmp = Path(tempfile.mkdtemp(prefix="g3capturas-"))
import os
os.environ["G3G3AI_CONFIG_DIR"] = str(tmp / "cfg")
os.environ["G3G3AI_DATA_DIR"] = str(tmp / "data")
os.environ["G3G3AI_NO_UPDATE_CHECK"] = "1"
for m in [m for m in sys.modules if m.startswith("g3g3ai")]:
    del sys.modules[m]
import uvicorn
from g3g3ai.config import Config
from g3g3ai.server import create_app

with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    puerto_llama = s.getsockname()[1]
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    puerto = s.getsockname()[1]

cfg = Config(tmp / "cfg" / "config.json")
cfg.data.update({"llama_port": puerto_llama, "autoload_last_model": False, "onboarded": True})
cfg.save()
server = uvicorn.Server(uvicorn.Config(create_app(cfg), host="127.0.0.1", port=puerto, log_level="warning"))
threading.Thread(target=server.run, daemon=True).start()
for _ in range(100):
    if server.started:
        break
    time.sleep(0.1)
base = f"http://127.0.0.1:{puerto}"

from playwright.sync_api import sync_playwright

salida = Path(sys.argv[1] if len(sys.argv) > 1 else "docs/capturas")
salida.mkdir(parents=True, exist_ok=True)

# Luminancia relativa y contraste WCAG sobre dos colores
def lum(hexcolor: str) -> float:
    c = [int(hexcolor[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

def contraste(a: str, b: str) -> float:
    la, lb = lum(a), lum(b)
    lo, hi = min(la, lb), max(la, lb)
    return (hi + 0.05) / (lo + 0.05)

print(f"Contraste blanco #ffffff sobre botón claro #b0572d: {contraste('#ffffff', '#b0572d'):.2f}:1")
print(f"Contraste blanco #ffffff sobre botón oscuro #ba5a2c: {contraste('#ffffff', '#ba5a2c'):.2f}:1")

with sync_playwright() as p:
  try:
    navegador = p.chromium.launch()
    token = cfg["token"]
    for modo, scheme in [("claro", "light"), ("oscuro", "dark")]:
        ctx = navegador.new_context(color_scheme=scheme, viewport={"width": 1280, "height": 840})
        pg = ctx.new_page()
        pg.goto(base)
        pg.wait_for_timeout(1200)
        if pg.is_visible("#login-token"):
            pg.fill("#login-token", token)
            pg.click("#login-form button.primary")
        pg.wait_for_selector(".empty-state", timeout=20000)
        pg.wait_for_timeout(800)
        pg.screenshot(path=str(salida / f"principal-{modo}.png"), full_page=False)
        # botón primario real: fondo y texto calculados por el navegador
        estilos = pg.evaluate("""() => {
            const b = document.querySelector('.send-btn');
            const s = getComputedStyle(b);
            return {fondo: s.backgroundColor, texto: s.color};
        }""")
        print(f"{modo}: boton de enviar -> {estilos}")
        ctx.close()
  except Exception:
    import traceback
    traceback.print_exc()
  finally:
    try:
        navegador.close()
    except Exception:
        pass
print("Capturas en", salida)
