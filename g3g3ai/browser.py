"""Navegador real para el agente: la IA mira y actúa en páginas web con Playwright.

- Una sola ventana compartida, con el perfil propio del usuario (DATA_DIR/browser-profile): inicia sesión una
  vez en sus webs y queda guardado. Visible por defecto (Edge del sistema, si no Chrome, si no el Chromium de
  Playwright) y se cierra sola tras 15 minutos sin uso.
- La herramienta `browser` (ver tools.py) trabaja con referencias `eN` del snapshot, como los agentes de
  navegador: snapshot() devuelve el texto de la página y los elementos interactivos con sus referencias;
  click/type/select/press actúan sobre ellas (si la página cambió, la referencia caduca y hay que hacer otro).
- Nunca se escribe en campos de contraseña ni de tarjeta: eso lo hace el usuario en la propia ventana.
- Si Playwright no está instalado (p. ej. en el .exe empaquetado), available() es False, la herramienta no se
  ofrece y «Comprobar todo» lo explica.
"""
from __future__ import annotations

import asyncio
import base64
import os
import re
import sys
import threading
import time
import uuid
from pathlib import Path

try:
    from playwright.async_api import async_playwright
    HAVE_PW = True
except Exception:  # noqa: BLE001  (Playwright es opcional: sin él simplemente no hay navegador)
    async_playwright = None
    HAVE_PW = False

IDLE_CLOSE_SECS = 15 * 60      # se cierra sola tras 15 min sin uso
ACTION_TIMEOUT = 90            # segundos máximos por acción (open 60)
SNAPSHOT_LIMIT = 6_000         # el snapshot se recorta para modelos con poco contexto
EXTRACT_LIMIT = 12_000
MAX_ELEMENTS = 120
KEEP_SHOTS = 40                # capturas que se conservan en la carpeta de imágenes
HEADLESS = False               # visible por defecto; los tests lo ponen en True
CHANNELS = ("msedge", "chrome", None)   # Edge del sistema, si no Chrome, si no el Chromium de Playwright

# Acciones que interactúan con la página: piden permiso como una escritura (ver tools.py).
WRITE_ACTIONS = {"click", "type", "select", "press"}

# Texto de botones/formularios que sugiere enviar, comprar, pagar, borrar, publicar o confirmar:
# SIEMPRE se pide permiso con aviso fuerte, también con «Control total».
DANGEROUS = re.compile(
    r"\b(enviar|env[ií]a|send|submit|comprar|compras?|buy now|buy|purchase|pagar|pay|checkout|confirmar|confirm|"
    r"borrar|delete|eliminar|remove|publicar|publish|post|pedido|order|place order|finalizar|aceptar|"
    r"suscri\w*|donar|donate|t[eé]rminos|terms)\b", re.I)

# Campos en los que la IA nunca escribe (contraseñas y tarjetas): lo hace el usuario en la ventana.
SENSITIVE_FIELD = re.compile(
    r"contraseñ|password|passwd|\bpwd\b|\bclave\b|tarjeta|\bcard\b|cvv|cvc|credit|cr[eé]dito|\biban\b|"
    r"cc-num|cc-csc|cc-exp|current-password|new-password", re.I)

LOGIN_NOTE = "Inicia sesión tú en la ventana del navegador y dime cuando esté."


class BrowserError(Exception):
    pass


def available() -> bool:
    """¿Se puede ofrecer la herramienta del navegador? (Playwright instalado)."""
    return HAVE_PW


def profile_dir() -> Path:
    """Perfil propio del navegador del agente (las sesiones del usuario quedan guardadas)."""
    from .config import DATA_DIR
    return DATA_DIR / "browser-profile"


def extension_dir() -> Path:
    """Carpeta de la extensión de Chrome/Edge: junto al código, o junto al ejecutable empaquetado."""
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    else:
        base = Path(__file__).resolve().parent.parent
    return base / "browser-extension"


def is_write_action(action) -> bool:
    return str(action or "") in WRITE_ACTIONS


def _sensitive(info: dict) -> bool:
    """¿Parece un campo de contraseña o de tarjeta?"""
    hay = " ".join(str(info.get(k) or "") for k in ("type", "name", "ac", "label", "text"))
    return (info.get("type") or "").lower() == "password" or bool(SENSITIVE_FIELD.search(hay))


def _matches_danger(*texts: str) -> str | None:
    for t in texts:
        m = DANGEROUS.search(str(t or ""))
        if m:
            return m.group(0).lower()
    return None


def precheck(args: dict, *, plan: bool = False) -> tuple[str | None, list[str], list[str]]:
    """Comprobaciones de la herramienta antes de pedir permiso (ver ToolContext.precheck).

    Devuelve (error, avisos_fuertes, avisos_suaves). Los avisos fuertes de «acción sensible» obligan a
    preguntar SIEMPRE, también con «Control total» (ver tools.py SENSITIVE_REASON)."""
    action = str(args.get("action") or "")
    known = WRITE_ACTIONS | {"open", "snapshot", "click", "type", "select", "press", "scroll", "back",
                             "tabs", "switch", "screenshot", "extract", "wait"}
    if action not in known:
        return (f"Error: acción desconocida «{action}». Usa: open, snapshot, click, type, select, press, "
                "scroll, back, tabs, switch, screenshot, extract o wait."), [], []
    if is_write_action(action) and plan:
        return "Error: en modo Plan sólo puedes mirar la página (snapshot, extract, screenshot); no puedes interactuar.", [], []
    if action == "open" and not str(args.get("url") or "").strip():
        return "Error: falta «url» (p. ej. https://ejemplo.com).", [], []
    if action in ("click", "type", "select") and not str(args.get("ref") or "").strip():
        return "Error: falta «ref»: la referencia eN del último snapshot (p. ej. e3).", [], []
    if action == "type" and not str(args.get("text") or ""):
        return "Error: falta «text»: el texto que quieres escribir.", [], []
    ref = str(args.get("ref") or "")
    info = (SESSION.refs.get(ref) or {}) if SESSION else {}
    if action == "type" and info and _sensitive(info):
        return f"Error: ese campo es de contraseña o de tarjeta. {LOGIN_NOTE}", [], []
    if not is_write_action(action):
        return None, [], []
    strong: list[str] = []
    if action == "type" and args.get("submit"):
        strong.append("acción sensible: envía el formulario con la tecla Intro (puede enviar, comprar, pagar o publicar algo)")
    # Además de la etiqueta del campo: el texto/valor de la opción elegida (select) y la página.
    word = _matches_danger(*(info.get(k, "") for k in ("label", "text", "name")),
                           str(args.get("value") or ""),
                           *(() if not SESSION else (SESSION.page_title, SESSION.page_url, SESSION.page_danger)))
    if word:
        who = (f"el elemento «{(info.get('label') or ref)}»" if info
               else f"«{args.get('value')}»" if action == "select"
               else f"la tecla {args.get('key')}" if action == "press"
               else f"la referencia {ref}")
        strong.append(f"acción sensible: {who} parece de «{word}» (enviar, comprar, pagar, borrar, publicar o confirmar)")
    # Intro sin referencia: puede enviar el formulario que esté en la página (aunque el botón no diga nada peligroso)
    if action == "press" and str(args.get("key") or "").strip().lower() in ("enter", "return") and SESSION \
            and (SESSION.page_forms or SESSION.page_danger):
        strong.append("acción sensible: Intro puede enviar el formulario de la página (enviar, comprar, pagar o publicar algo)")
    return None, strong, []


def shot_data(path) -> tuple[str, str] | None:
    """(media, base64) de una captura, para enviársela al modelo si ve imágenes."""
    try:
        data = Path(path).read_bytes()
    except OSError:
        return None
    return "image/png", base64.b64encode(data).decode("ascii")


# --- Sesión única ---------------------------------------------------------------------------

_SNAPSHOT_JS = """
() => {
  const els = [];
  const sel = 'a[href],button,input,select,textarea,[role="button"],[role="link"],[role="menuitem"],' +
    '[role="tab"],[role="checkbox"],[role="radio"],[role="switch"],[role="textbox"],[role="combobox"],' +
    '[onclick],[contenteditable="true"]';
  let n = 0;
  for (const el of document.querySelectorAll(sel)) {
    if (n >= 120) break;
    const r = el.getBoundingClientRect();
    if (!r.width && !r.height) continue;
    if (el.closest('[aria-hidden="true"]')) continue;
    const label = (el.getAttribute("aria-label") || (el.labels && el.labels[0] ? el.labels[0].innerText : "") ||
      el.innerText || el.getAttribute("placeholder") ||
      el.getAttribute("title") || el.getAttribute("value") || el.getAttribute("alt") || "").trim().replace(/\\s+/g, " ");
    const ref = "e" + (++n);
    el.setAttribute("data-g3ref", ref);
    els.push({ ref, tag: el.tagName.toLowerCase(), type: (el.getAttribute("type") || "").toLowerCase(),
      role: el.getAttribute("role") || "", label: label.slice(0, 80), name: (el.getAttribute("name") || "").slice(0, 40),
      ac: (el.getAttribute("autocomplete") || "").slice(0, 30),
      href: el.tagName === "A" ? (el.getAttribute("href") || "").slice(0, 80) : "" });
  }
  const main = document.querySelector("main,article,[role=main]") || document.body;
  const text = (main.innerText || "").replace(/\\n{3,}/g, "\\n\\n").trim();
  const forms = [];
  for (const f of document.querySelectorAll("form")) {
    forms.push((f.innerText || "").trim().replace(/\\s+/g, " ").slice(0, 200));
    if (forms.length >= 8) break;
  }
  return { title: (document.title || "").slice(0, 120), url: location.href.slice(0, 300),
    els, text: text.slice(0, 2600), forms };
}
"""

_FIELD_JS = """
(ref) => {
  const el = document.querySelector(`[data-g3ref="${ref}"]`);
  if (!el) return null;
  const label = (el.getAttribute("aria-label") || (el.labels && el.labels[0] ? el.labels[0].innerText : "") ||
    el.innerText || el.getAttribute("placeholder") ||
    el.getAttribute("title") || el.getAttribute("value") || "").trim().replace(/\\s+/g, " ");
  return { tag: el.tagName.toLowerCase(), type: (el.getAttribute("type") || "").toLowerCase(),
    name: el.getAttribute("name") || "", ac: el.getAttribute("autocomplete") || "",
    label: label.slice(0, 80), text: (el.innerText || "").trim().replace(/\\s+/g, " ").slice(0, 80) };
}
"""


def _kind(e: dict) -> str:
    return e.get("role") or ("textbox" if e.get("tag") in ("input", "textarea") and e.get("type") in ("text", "search", "email", "")
                             else e.get("tag") or "element")


class _Browser:
    """La ventana del agente: un perfil propio, una sola instancia, se cierra sola sin uso."""

    def __init__(self, headless: bool | None = None, channels: tuple | None = None):
        # Se leen al crear la ventana (no al importar), para que HEADLESS/CHANNELS se puedan cambiar.
        # En Linux sin pantalla (servidor, CI) no hay dónde mostrar la ventana: se abre sin ella.
        no_display = sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
        self.headless = (HEADLESS or no_display) if headless is None else headless
        self.channels = CHANNELS if channels is None else channels
        self._pw = None
        self._ctx = None
        self._page = None
        self._lock = asyncio.Lock()
        self._last = time.monotonic()
        self.refs: dict[str, dict] = {}
        self.page_title = self.page_url = self.page_danger = ""
        self.page_forms = ""          # texto de los formularios de la página (Intro puede enviarlos)

    # Ciclo de vida ---------------------------------------------------------------
    async def _ensure(self):
        if self._ctx is not None:
            return
        if not HAVE_PW:
            raise BrowserError("Playwright no está instalado (pip install playwright && playwright install chromium).")
        self._pw = await async_playwright().start()
        last = None
        for channel in self.channels:
            try:
                self._ctx = await self._pw.chromium.launch_persistent_context(
                    str(profile_dir()), headless=self.headless, channel=channel,
                    args=["--disable-blink-features=AutomationControlled"], timeout=30_000)
                break
            except Exception as e:  # noqa: BLE001  (Edge/Chrome ausentes: se prueba el siguiente)
                last = e
                self._ctx = None
        if self._ctx is None:
            await self._stop()
            raise BrowserError(f"No se pudo abrir el navegador: {last}")
        self._ctx.on("close", lambda: setattr(self, "_ctx", None))
        self._page = self._ctx.pages[0] if self._ctx.pages else await self._ctx.new_page()
        self._ctx.on("page", self._on_page)

    def _on_page(self, page):
        self._page = page     # las ventanas nuevas (enlaces target=_blank) pasan a ser la activa

    async def _stop(self):
        for fn in (lambda: self._ctx and self._ctx.close(), lambda: self._pw and self._pw.stop()):
            try:
                await fn()
            except Exception:  # noqa: BLE001
                pass
        self._ctx = self._pw = self._page = None

    async def close(self):
        async with self._lock:
            await self._stop()

    async def _watchdog(self):
        while True:
            await asyncio.sleep(30)
            if self._ctx is not None and time.monotonic() - self._last > IDLE_CLOSE_SECS:
                await self.close()

    # Acciones ----------------------------------------------------------------------
    async def do(self, cfg, args: dict) -> tuple[str, str | None]:
        action = str(args.get("action") or "")
        async with self._lock:
            self._last = time.monotonic()
            if not hasattr(self, "_wd"):
                self._wd = asyncio.ensure_future(self._watchdog())
            await self._ensure()
            try:
                coro = getattr(self, f"_a_{action}", None)
                if coro is None:
                    return f"Error: acción desconocida «{action}».", None
                return await asyncio.wait_for(coro(cfg, args), ACTION_TIMEOUT if action != "open" else 60)
            except asyncio.TimeoutError:
                return "Error: el navegador no respondió a tiempo.", None
            except BrowserError as e:
                return f"Error: {e}", None
            except Exception as e:  # noqa: BLE001  (una página rota no debe tumbar el turno)
                return f"Error: el navegador falló: {str(e)[:200]}", None

    # -- utilidades internas
    async def _page_now(self):
        if self._ctx is None:
            raise BrowserError("El navegador está cerrado; repite la acción.")
        return self._page or (self._ctx.pages[0] if self._ctx.pages else await self._ctx.new_page())

    async def _info(self, ref: str) -> dict | None:
        p = await self._page_now()
        return await p.evaluate(_FIELD_JS, ref)

    async def _label(self, ref: str) -> str:
        info = await self._info(ref) or self.refs.get(ref) or {}
        return (info.get("label") or info.get("text") or ref)[:60]

    async def _shot(self, cfg) -> str:
        from . import images
        p = await self._page_now()
        d = images.output_dir(cfg) / "capturas"
        d.mkdir(parents=True, exist_ok=True)
        out = d / f"captura-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}.png"
        await p.screenshot(path=str(out), full_page=False)
        for old in sorted(d.glob("captura-*.png"))[:-KEEP_SHOTS]:
            try:
                old.unlink()
            except OSError:
                pass
        return str(out)

    async def _title(self) -> str:
        p = await self._page_now()
        try:
            return (await p.title())[:80] or "(sin título)"
        except Exception:  # noqa: BLE001
            return "(sin título)"

    async def _settle(self, p) -> None:
        """Tras pulsar algo: margen para la navegación o el cambio de la página (sin fallar si no lo hay)."""
        try:
            await p.wait_for_load_state("domcontentloaded", timeout=3_000)
        except Exception:  # noqa: BLE001
            pass
        await asyncio.sleep(0.2)

    # -- acciones
    async def _a_open(self, cfg, a: dict) -> tuple[str, str | None]:
        url = str(a.get("url") or "").strip()
        if not re.match(r"^https?://", url, re.I):
            return "Error: indica una dirección http:// o https:// completa (p. ej. https://ejemplo.com).", None
        p = await self._page_now()
        await p.goto(url, wait_until="domcontentloaded", timeout=45_000)
        self.refs = {}
        self.page_title = self.page_url = self.page_danger = self.page_forms = ""   # página nueva: nada de la anterior
        title = await self._title()
        host = re.sub(r"^https?://([^/]+).*$", r"\1", p.url, flags=re.I)
        shot = await self._shot(cfg)
        return f"Abrió {host}\n«{title}» {p.url}", shot

    async def _a_snapshot(self, cfg, a: dict) -> tuple[str, str | None]:
        p = await self._page_now()
        data = await p.evaluate(_SNAPSHOT_JS)
        self.refs = {e["ref"]: e for e in data["els"]}
        title, url = data["title"][:80] or "(sin título)", data["url"]
        self.page_title, self.page_url = title, url
        # «La página parece de enviar/comprar/pagar…»: título, dirección y textos de botones y formularios.
        hay = " ".join([title, url] + [e["label"] for e in data["els"]] + data["forms"])
        self.page_danger = _matches_danger(hay) or ""
        self.page_forms = " ".join(data["forms"])[:2000]   # Intro en la página puede enviar alguno de ellos
        lines = [f"Miró la página «{title}»", f"URL: {url}", "", "Elementos (actúa con click/type/select y la referencia):"]
        for e in data["els"]:
            extra = (f" ({e['tag']} name={e['name']})" if e.get("name") else "")
            arrow = f" → {e['href']}" if e.get("href") else ""
            lines.append(f"{e['ref']} {_kind(e)} «{e['label']}»{extra}{arrow}")
        lines += ["", "Texto:", data["text"]]
        out = "\n".join(lines)
        if len(out) > SNAPSHOT_LIMIT:
            out = out[:SNAPSHOT_LIMIT] + "\n[… snapshot recortado: los elementos de arriba siguen siendo válidos …]"
        return out, None

    async def _a_extract(self, cfg, a: dict) -> tuple[str, str | None]:
        p = await self._page_now()
        title = await self._title()
        text = await p.evaluate(
            "() => { const m = document.querySelector('main,article,[role=main]') || document.body;"
            " return (m.innerText || '').replace(/\\n{3,}/g, '\\n\\n').trim(); }")
        text = re.sub(r"[ \t]+\n", "\n", text)[:EXTRACT_LIMIT]
        note = "\n[… texto recortado …]" if len(text) >= EXTRACT_LIMIT else ""
        return f"Leyó el texto de «{title}»\n\n{text}{note}", None

    async def _a_screenshot(self, cfg, a: dict) -> tuple[str, str | None]:
        title = await self._title()
        shot = await self._shot(cfg)
        return (f"Hizo una captura de «{title}»\nGuardada en {shot}"
                "\n(La captura se muestra en el chat y, si el modelo ve imágenes, también se la enseño al modelo.)"), shot

    async def _a_click(self, cfg, a: dict) -> tuple[str, str | None]:
        ref = str(a.get("ref") or "")
        p = await self._page_now()
        el = await p.query_selector(f'[data-g3ref="{ref}"]')
        if el is None:
            return self._stale(ref), None
        label = await self._label(ref)
        try:
            await el.click(timeout=15_000)
        except Exception as e:  # noqa: BLE001
            return f"Error: no se pudo pulsar «{label}»: {str(e)[:120]}", None
        await self._settle(p)
        shot = await self._shot(cfg)
        return f"Pulsó «{label}»\nAhora: «{await self._title()}» {p.url}", shot

    async def _a_type(self, cfg, a: dict) -> tuple[str, str | None]:
        ref = str(a.get("ref") or "")
        text = str(a.get("text") or "")
        p = await self._page_now()
        el = await p.query_selector(f'[data-g3ref="{ref}"]')
        if el is None:
            return self._stale(ref), None
        info = await self._info(ref) or {}
        if _sensitive(info):
            return f"Error: ese campo es de contraseña o de tarjeta. {LOGIN_NOTE}", None
        label = await self._label(ref)
        try:
            if (info.get("tag") or "") in ("input", "textarea"):
                await el.fill(text, timeout=15_000)
            else:
                await el.type(text, delay=10)
        except Exception as e:  # noqa: BLE001
            return f"Error: no se pudo escribir en «{label}»: {str(e)[:120]}", None
        if a.get("submit"):
            await el.press("Enter")
            await self._settle(p)
        shot = await self._shot(cfg)
        body = f"Escribió en «{label}»\nTexto: «{text[:60]}»" + (" (y pulsó Intro)" if a.get("submit") else "")
        return body, shot

    async def _a_select(self, cfg, a: dict) -> tuple[str, str | None]:
        ref, value = str(a.get("ref") or ""), str(a.get("value") or "")
        p = await self._page_now()
        el = await p.query_selector(f'[data-g3ref="{ref}"]')
        if el is None:
            return self._stale(ref), None
        label = await self._label(ref)
        try:
            try:
                await el.select_option(value, timeout=10_000)
            except Exception:  # noqa: BLE001  (a veces el value no coincide: se prueba por el texto visible)
                await el.select_option(label=value, timeout=10_000)
        except Exception as e:  # noqa: BLE001
            return f"Error: no se pudo seleccionar «{value}» en «{label}»: {str(e)[:120]}", None
        shot = await self._shot(cfg)
        return f"Seleccionó «{value}» en «{label}»", shot

    async def _a_press(self, cfg, a: dict) -> tuple[str, str | None]:
        key = str(a.get("key") or "").strip()
        if not key:
            return "Error: falta «key» (p. ej. Enter, Escape, Tab, ArrowDown).", None
        p = await self._page_now()
        await p.keyboard.press(key)
        await self._settle(p)
        shot = await self._shot(cfg)
        return f"Pulsó la tecla {key}", shot

    async def _a_scroll(self, cfg, a: dict) -> tuple[str, str | None]:
        up = str(a.get("direction") or "down").lower().startswith(("up", "arriba"))
        p = await self._page_now()
        await p.evaluate(f"() => window.scrollBy(0, {(-1 if up else 1)} * (window.innerHeight * 0.85))")
        return ("Subió" if up else "Bajó") + " la página", None

    async def _a_back(self, cfg, a: dict) -> tuple[str, str | None]:
        p = await self._page_now()
        try:
            await p.go_back(wait_until="domcontentloaded", timeout=15_000)
        except Exception:  # noqa: BLE001
            return "Error: no hay una página anterior a la que volver.", None
        self.refs = {}
        self.page_forms = ""     # hay que volver a hacer snapshot para conocer la página actual
        shot = await self._shot(cfg)
        return f"Volvió a «{await self._title()}» {p.url}", shot

    async def _a_tabs(self, cfg, a: dict) -> tuple[str, str | None]:
        assert self._ctx is not None
        lines = [f"Listó las pestañas ({len(self._ctx.pages)})"]
        for i, pg in enumerate(self._ctx.pages, 1):
            try:
                t = (await pg.title())[:60]
            except Exception:  # noqa: BLE001
                t = ""
            mark = " [activa]" if pg is self._page else ""
            lines.append(f"{i}.{mark} «{t}» {pg.url[:80]}")
        return "\n".join(lines), None

    async def _a_switch(self, cfg, a: dict) -> tuple[str, str | None]:
        assert self._ctx is not None
        want = str(a.get("tab") or "").strip()
        pages = self._ctx.pages
        pick = None
        if want.isdigit() and 1 <= int(want) <= len(pages):
            pick = pages[int(want) - 1]
        else:
            for pg in pages:
                if want.lower() in (pg.url or "").lower():
                    pick = pg
                    break
        if pick is None:
            return f"Error: no hay ninguna pestaña «{want}». Usa tabs para ver los números.", None
        self._page = pick
        await pick.bring_to_front()
        return f"Cambió a la pestaña «{await self._title()}» {pick.url[:80]}", None

    async def _a_wait(self, cfg, a: dict) -> tuple[str, str | None]:
        p = await self._page_now()
        text = str(a.get("text") or a.get("wait_text") or "").strip()
        secs = a.get("seconds")
        if text:
            try:
                await p.wait_for_selector(f"text={text}", timeout=(int(secs) if secs else 15) * 1000)
            except Exception:  # noqa: BLE001
                return f"Error: no apareció «{text}» en la página.", None
            return f"Esperó a ver «{text}»", None
        n = max(1, min(int(secs or 3), 60))
        await asyncio.sleep(n)
        return f"Esperó {n} s", None

    def _stale(self, ref: str) -> str:
        return (f"Error: la referencia {ref} ya no existe (¿cambió la página?). "
                "Haz snapshot() otra vez y usa una referencia nueva.")


# La sesión se guarda en el propio módulo: una sola compartida por toda la aplicación.
SESSION: _Browser | None = None
_worker_loop: asyncio.AbstractEventLoop | None = None
_worker_thread: threading.Thread | None = None
_wd_lock = threading.Lock()


def _worker() -> asyncio.AbstractEventLoop:
    """El navegador vive en su hilo y su bucle propios: da igual desde qué bucle se le llame (servidor o tests)."""
    global _worker_loop, _worker_thread
    with _wd_lock:
        if _worker_loop is None:
            loop = asyncio.new_event_loop()

            def main():
                asyncio.set_event_loop(loop)
                loop.run_forever()

            _worker_thread = threading.Thread(target=main, daemon=True, name="g3g3ai-browser")
            _worker_thread.start()
            _worker_loop = loop
        return _worker_loop


def _session() -> _Browser:
    global SESSION
    if SESSION is None:
        SESSION = _Browser()
    return SESSION


async def run(cfg, args: dict) -> tuple[str, str | None]:
    """Ejecuta una acción de la herramienta browser. Devuelve (resultado, ruta de captura o None)."""
    if not HAVE_PW:
        return ("Error: Playwright no está instalado; la herramienta del navegador no está disponible "
                "(«Comprobar todo» lo explica)."), None
    fut = asyncio.run_coroutine_threadsafe(_session().do(cfg, args), _worker())
    try:
        return await asyncio.wait_for(asyncio.wrap_future(fut), ACTION_TIMEOUT + 30)
    except asyncio.TimeoutError:
        return "Error: el navegador no respondió a tiempo.", None


async def close() -> None:
    """Cierra la ventana y el perfil (los tests la usan al terminar)."""
    if SESSION is not None:
        await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(SESSION.close(), _worker()))
