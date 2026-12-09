"""Fotos en el chat (show_images) y parar sin perder la respuesta parcial."""
import asyncio
from pathlib import Path

from g3g3ai import tools

ROOT = Path(__file__).resolve().parent.parent


class _R:
    def __init__(self, status, data):
        self.status_code, self._d = status, data

    def json(self):
        return self._d


def _cliente(search=None, commons=None):
    class C:
        async def get(self, url, params=None):
            if "/page/summary/" in url:
                return _R(404, {})                      # ningún título exacto
            if "/w/rest.php/v1/search/page" in url:
                return _R(200, {"pages": search or []})
            if "commons.wikimedia.org" in url:
                return _R(200, {"query": {"pages": commons or {}}})
            raise AssertionError(url)
    return C()


def test_busqueda_de_wikipedia_desambigua_y_pide_miniatura_grande():
    pag = [{"title": "Èze", "key": "Èze", "thumbnail": {"url": "//upload.wikimedia.org/x/60px-Eze.jpg"}}]
    hit = asyncio.run(tools._imagen_de(_cliente(search=pag), "Eze, Costa Azul"))
    assert hit["title"] == "Èze" and hit["url"] == "https://upload.wikimedia.org/x/400px-Eze.jpg"
    assert hit["source"].endswith("/wiki/%C3%88ze")


def test_commons_no_devuelve_pdfs():
    com = {"1": {"index": 1, "title": "File:a.pdf", "imageinfo": [{"url": "https://x/a.pdf", "thumburl": "https://x/p-640px-a.pdf.jpg"}]},
           "2": {"index": 2, "title": "File:b.jpg", "imageinfo": [{"url": "https://x/b.jpg", "thumburl": "https://x/640px-b.jpg"}]}}
    hit = asyncio.run(tools._imagen_de(_cliente(commons=com), "algo raro"))
    assert hit["title"] == "File:b.jpg"


def test_galeria_junto_a_su_fila_y_parar_espera_al_servidor():
    js = (ROOT / "g3g3ai/static/js/chat.js").read_text(encoding="utf-8")
    assert "galShown = true" in js and "gal.length && !galShown" in js        # la galería va junto a show_images
    assert "ctrl.stopping = true" in js and "setTimeout(() => ctrl.abort(), 8000)" in js   # parar no corta al instante


def test_panel_de_code_se_oculta_y_se_redimensiona():
    html = (ROOT / "g3g3ai/static/index.html").read_text(encoding="utf-8")
    js = (ROOT / "g3g3ai/static/js/core.js").read_text(encoding="utf-8")
    css = (ROOT / "g3g3ai/static/style.css").read_text(encoding="utf-8")
    assert 'id="code-panel-btn"' in html and 'id="code-resizer"' in html
    assert "toggleCodePanel" in js and "setCodePanelWidth" in js and "code_panel_w" in js
    assert "body.code-mode.code-panel-hidden .code-panel" in css and "var(--code-w, 360px)" in css


def test_chips_del_cuadro_de_mensaje_no_se_deforman():
    """La regla de las etiquetas de herramientas solo vale para sus hijos directos: si se aplica a todos los span,
    la etiqueta y la ✕ de «Control total» o «Aceptar ediciones» se pintan como píldoras dentro de otra píldora."""
    css = (ROOT / "g3g3ai/static/style.css").read_text(encoding="utf-8")
    assert ".active-tools > span {" in css and ".active-tools span {" not in css


def test_chip_de_uso_no_se_parte_en_dos_lineas():
    css = (ROOT / "g3g3ai/static/style.css").read_text(encoding="utf-8")
    assert ".usage-chip { white-space: nowrap; flex: none; }" in css
