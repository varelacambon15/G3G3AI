"""Búsqueda web y lectura de páginas para la IA.

- web_search: DuckDuckGo (sin clave), Brave Search o Tavily (con clave, más fiables).
- fetch_url: descarga una página y extrae su texto. Por seguridad no accede a la red local
  (127.0.0.1, 192.168.x.x…), para que una página no pueda hacer que la IA toque tus dispositivos.
"""
from __future__ import annotations

import asyncio
import html
import ipaddress
import re
import socket
import unicodedata
from datetime import date
from html.parser import HTMLParser
from urllib.parse import parse_qs, unquote, urlparse

import httpx

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/130.0 Safari/537.36 G3")
MAX_BYTES = 3_000_000
TEXT_LIMIT = 25_000


class WebError(Exception):
    pass


# --- Cuándo hace falta buscar --------------------------------------------------------
# El modo automático no busca siempre: sólo si el usuario lo pide o la pregunta depende de datos actuales.
_WEB_INTENT = re.compile(
    r"\b(?:b[uú]sc(?:a|ar|ame|arlo|arla|arme|o|as|ando|ado)|"
    r"search(?: for)?|look up|google(?:a|ar|é)?|internet|en la web|online|"
    r"noticias?|news|hoy|ahora|actual(?:es|mente)?|reciente(?:s)?|[uú]ltim[oa]s?|latest|"
    r"precios?|cu[aá]nto (?:cuesta|vale|sale|cuestan|valen)|price|cost|"
    r"versi(?:o|ó)n(?:es)?|version|"
    r"resultados?|marcador|score|"
    r"el tiempo|tiempo que hace|weather|temperatura|forecast|"
    r"qui[eé]n gan[oó]|qu[eé] pas[oó]|cu[aá]ndo (?:es|fue|juega|sale|empieza)|"
    r"año actual|este año|this year|"
    r"20(?:2[6-9]|[3-9]\d))\b",
    re.I)
_URL = re.compile(r"https?://[^\s<>'\")\]]+", re.I)


def wants_search(text: str) -> bool:
    """¿El mensaje pide buscar o depende de información actual? (heurística en español e inglés)."""
    text = str(text or "")
    return bool(_URL.search(text) or _WEB_INTENT.search(text))


# Para la búsqueda PREVIA automática (modelos locales) se pide una intención clara: «hoy», «actual», «resultados»
# o «versión» solos aparecen en muchas peticiones sobre documentos («resume los resultados del informe») y harían
# buscar en internet sin motivo. Para ofrecer la herramienta basta wants_search(); para buscar sin que el modelo
# lo decida, hace falta esto.
_WEB_EXPLICIT = re.compile(
    r"\b(?:b[uú]sc(?:a|ar|ame|arlo|arla|o)\b.{0,40}\b(?:internet|en la web|online|google|en la red)|"
    r"search(?: the web| online| for)|look up|google(?:a|ar|é)?|en internet|en la web|"
    r"noticias?|news|el tiempo (?:en|de|para|hoy|mañana)|tiempo que hace|qu[eé] tiempo hace|weather|forecast|"
    r"cu[aá]nto (?:cuesta|vale|cuestan|valen)|precio (?:de|del|actual)|"
    r"qui[eé]n gan[oó]|[uú]ltima versi[oó]n|latest version)",
    re.I)


def wants_presearch(text: str) -> bool:
    """¿Buscar YA, antes de que responda el modelo local? Solo con una URL o una petición clara de datos de fuera."""
    text = str(text or "")
    if _URL.search(text) or _WEB_EXPLICIT.search(text):
        return True
    # «busca X» a secas también cuenta, salvo que sea en archivos, carpetas, correo o documentos del usuario.
    m = _BUSCA.search(text)
    return bool(m) and not _LOCAL_PLACE.search(text[m.end():m.end() + 60])


_BUSCA = re.compile(r"\b(?:b[uú]sc(?:a|ar|ame|o)|search for|look for)\b", re.I)
_LOCAL_PLACE = re.compile(r"\b(?:carpetas?|archivos?|ficheros?|correos?|e-?mails?|mail|documentos?|proyecto|disco|"
                          r"escritorio|descargas|pc|ordenador|equipo|c[oó]digo|repo|excel|pdf|word|hoja|tabla|"
                          r"conversaci[oó]n|chat|memoria|notas?|folder|files?|inbox)\b", re.I)


# --- Consulta de la búsqueda previa -------------------------------------------------------
# Un mensaje como «¿Y por qué no buscas en internet?» o «¿estás seguro?» no trae tema propio: buscarlo literalmente da
# resultados sin relación. Si tras quitar las palabras de petición y relleno no queda contenido, la consulta se arma con el
# tema del mensaje anterior del usuario.
def _plain(text: str) -> str:
    """Minúsculas y sin acentos (para comparar), conservando la ñ."""
    t = unicodedata.normalize("NFD", str(text or "").lower().replace("ñ", "\x00"))
    return "".join(c for c in t if not unicodedata.combining(c)).replace("\x00", "ñ")


_FILLER = set((
    "a al algo ante aqui asi aun bien bueno como con cual cuales cuando de del dime dame darme decir desde donde el ella "
    "ellos en entonces era eres es esa ese eso esta estas este esto estoy fue ha han has hay he la las le les lo los me mi "
    "mas mucho muy ni no nos o os para pero por porque pues que quien se sea ser si sido sin sobre solo son soy su sus "
    "te tengo ti tu tus un una uno unas unos y ya yo vale vamos puedes puede podrias podria quiero quisiera quiero "
    "saber favor porfa please can you could do does did is are was were the a an of to in on for it this that why not "
    "busca buscas busques buscar buscarlo buscarla buscalo buscala buscame buscarme busco buscando buscado "
    "search find look up google googlea googlear internet web red online "
    "comprueba compruebas compruebalo comprobar comprobarlo comprobado verifica verificalo verificar verificarlo "
    "mira miras mirar miralo revisa revisalo revisar confirma confirmalo confirmar "
    "seguro segura seguros segur falso falsa cierto cierta verdad creo creer creo mentira miente "
    "info informacion datos dato actual actuales actualizada actualizado actualidad ahora hoy "
    "oye hey hola gracias ok vale entonces", ))
_FILLER = set(" ".join(_FILLER).split())

# Frases de petición que se quitan de la consulta (el resto se conserva tal cual lo escribió el usuario).
_REQ_PHRASES = re.compile(
    r"\b(?:por favor|porfa|please|b[uú]sca(?:me|lo|la|r|rme)?|b[uú]sc(?:o|as|ando) |search(?: the web| online| for)?|"
    r"look(?: it)? up|googlea(?:me|lo)?|"
    r"(?:en|por) (?:internet|la web|la red|google|online)|online|"
    r"d[aá]me (?:info(?:rmaci[oó]n)?|datos)(?: (?:actual(?:es|izad[oa])?|reciente(?:s)?))?|"
    r"dime|quiero saber|necesito saber|me puedes (?:decir|dar)|"
    r"(?:info(?:rmaci[oó]n)?|datos) (?:actual(?:es|izad[oa])?|reciente(?:s)?)|con datos actuales|"
    r"cu[aá]l es|qu[eé] es)\b", re.I)

_DOUBT = re.compile(
    r"(?:est[aá]s? (?:seguro|segura|cierto|segur[oa]s?)|seguro que|\bseguro\?|\bseguro\b.{0,6}$|"
    r"verif[ií]ca(?:lo|la|me)?|comprueba(?:lo|la|me)?|compru[eé]balo|conf[ií]rma(?:lo|me)?|"
    r"no me lo creo|no (?:te )?creo|eso es falso|es falso|no es (?:cierto|verdad)|eso no es (?:cierto|verdad)|"
    r"de verdad\?|en serio\?|are you sure|double.?check|is that (?:true|right|correct)|that'?s (?:wrong|false))", re.I)

# Corrección de una respuesta anterior («incorrecto», «pero si jugó la semana pasada»): no trae tema propio,
# pero indica que lo que se le dijo no era actual. La siguiente búsqueda lleva el tema y el mes actual.
_CORRECTION = re.compile(
    r"\b(?:incorrect[oa]s?|equivocad[oa]s?|te has (?:equivocado|confundido)|esa no es|eso no es|"
    r"no es (?:correcto|cierto|as[ií]|eso)|pero si |pero eso|en realidad (?:fue|jug|gan|pas|es)|"
    r"la semana pasada|el mes pasado|el otro d[ií]a)\b", re.I)


def is_doubt(text: str) -> bool:
    """¿El mensaje duda o pide comprobar lo dicho («¿estás seguro?», «verifícalo», «eso es falso»)? Sólo mensajes cortos."""
    t = str(text or "").strip()
    return 0 < len(t) <= 140 and bool(_DOUBT.search(t))


def is_correction(text: str) -> bool:
    """¿El mensaje corrige una respuesta anterior («incorrecto», «pero si jugó la semana pasada»)? Mensajes cortos."""
    t = str(text or "").strip()
    return 0 < len(t) <= 140 and bool(_CORRECTION.search(t))


# Meses en español, para la búsqueda tras una corrección: «<tema> diciembre 2026».
MESES_ES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
            "septiembre", "octubre", "noviembre", "diciembre")


def _mes_actual(hoy: date | None = None) -> str:
    n = hoy or date.today()
    return f"{MESES_ES[n.month - 1]} {n.year}"


def _content_words(text: str) -> list[str]:
    words = re.findall(r"[\w.]+", _plain(_URL.sub(" ", str(text or ""))))
    return [w for w in (x.strip(".") for x in words) if w and w not in _FILLER]


def _clean_topic(text: str, limit: int = 200) -> str:
    t = _URL.sub(" ", str(text or ""))
    t = _REQ_PHRASES.sub(" ", t)
    t = re.sub(r"[¿?¡!\"«»“”]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip(" ,.;:-")
    return t[:limit].strip()


def presearch_query(text: str, previous_user_texts=(), hoy: date | None = None) -> str:
    """Consulta de la búsqueda previa: el tema del mensaje limpio de peticiones («búscame en internet», «dame info
    actual»). Si el mensaje no tiene tema propio (meta: «¿por qué no buscas?», «¿estás seguro?») o es una duda o una
    corrección de la respuesta anterior, se usa el tema del último mensaje anterior del usuario que sí lo tenga; en la
    corrección se añade el mes y el año actual para forzar lo más reciente («deportivo diciembre 2026»). Máx. ~200 caracteres."""
    text = str(text or "")
    corrige = is_correction(text)
    meta = not _content_words(text) or is_doubt(text) or corrige
    if meta:
        for prev in reversed([str(p or "") for p in previous_user_texts]):
            if prev.strip() == text.strip() or is_doubt(prev) or not _content_words(prev):
                continue
            topic = _clean_topic(prev)
            if topic:
                return f"{topic} {_mes_actual(hoy)}" if corrige else topic
    return _clean_topic(text) or text.strip()[:200]


_LATEST = re.compile(r"\b(?:[uú]ltim[oa]s?|m[aá]s reciente(?:s)?|actual(?:es)?|reciente(?:s)?|nuev[oa]s?|latest|newest|current|recent)\b", re.I)


def wants_latest(query: str) -> bool:
    """¿La consulta pide lo último/actual/más reciente? (para recordar al modelo que priorice fuentes oficiales y fechas)."""
    return bool(_LATEST.search(str(query or "")))


# --- Fechas de los resultados ---------------------------------------------------------------
# Los buscadores no devuelven la fecha estructurada: se saca de la URL o del propio texto del resultado.
# Los modelos pequeños ignoran las fechas y contestan con lo primero que leen (p. ej. un partido de 2000),
# así que la fecha va escrita en cada resultado y los muy viejos bajan al final.
_ANIO = r"(?:19|20)\d{2}"
_MESES_NOMBRE = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7, "agosto": 8,
    "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12,
    "january": 1, "february": 2, "march": 3, "april": 4, "june": 6, "july": 7, "august": 8,
    "september": 9, "october": 10, "november": 11, "december": 12,
}
_RE_F_ISO = re.compile(rf"\b({_ANIO})-(\d{{2}})-(\d{{2}})\b")
_RE_F_URL = re.compile(rf"/({_ANIO})/(\d{{1,2}})/(\d{{1,2}})(?:/|\.)")
_RE_F_ES = re.compile(rf"\b(\d{{1,2}})\s+de\s+([a-záéíóú]+)\s+(?:de\s+)?({_ANIO})\b", re.I)
_RE_F_TXT = re.compile(rf"\b(\d{{1,2}})\s+([a-záéíóú]+)\s+(?:de\s+)?({_ANIO})\b", re.I)
_RE_F_MES = re.compile(rf"\b([a-záéíóú]+)\s+(?:del\s+|de\s+)?({_ANIO})\b", re.I)
_RE_F_EN = re.compile(rf"\b([A-Z][a-z]+)\s+(\d{{1,2}}),\s*({_ANIO})\b")


def _fecha_iso(anio: int, mes: int, dia: int) -> str | None:
    if not (1 <= mes <= 12 and 1 <= dia <= 31 and 1900 <= anio <= 2100):
        return None
    try:
        return date(anio, mes, dia).isoformat()
    except ValueError:
        return None


def result_date(r: dict) -> str | None:
    """Fecha del resultado («2026-12-05»), sacada de la URL o del título/extracto. None si no se ve ninguna."""
    texto = " ".join(str(r.get(k) or "") for k in ("title", "snippet"))
    url = str(r.get("url") or "")
    m = _RE_F_URL.search(url)
    if m:
        d = _fecha_iso(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if d:
            return d
    m = _RE_F_ISO.search(texto)
    if m:
        d = _fecha_iso(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if d:
            return d
    m = _RE_F_ES.search(texto) or _RE_F_TXT.search(texto)
    if m and m.group(2).lower() in _MESES_NOMBRE:
        d = _fecha_iso(int(m.group(3)), _MESES_NOMBRE[m.group(2).lower()], int(m.group(1)))
        if d:
            return d
    m = _RE_F_EN.search(texto)
    if m and m.group(1).lower() in _MESES_NOMBRE:
        d = _fecha_iso(int(m.group(3)), _MESES_NOMBRE[m.group(1).lower()], int(m.group(2)))
        if d:
            return d
    m = _RE_F_MES.search(texto)
    if m and m.group(1).lower() in _MESES_NOMBRE:
        d = _fecha_iso(int(m.group(2)), _MESES_NOMBRE[m.group(1).lower()], 1)   # mes sin día: día 1
        if d:
            return d
    return None


def latest_note(hoy: date | None = None) -> str:
    """Primera línea del bloque de resultados cuando se pide lo último: el modelo pequeño la lee antes que nada."""
    return f"Hoy es {(hoy or date.today()).isoformat()}. Pide lo más reciente: descarta resultados antiguos."


# --- Calidad de las fuentes ----------------------------------------------------------------
_TRUSTED_HOSTS = ("huggingface.co", "github.com", "wikipedia.org", "arxiv.org")
# Organizaciones conocidas cuyo dominio oficial no se deduce del nombre.
_OFFICIAL = {
    "qwen": ("qwen.ai", "qwenlm.github.io", "alibabacloud.com", "qwen.readthedocs.io"),
    "llama": ("llama.com", "ai.meta.com", "meta.com"),
    "gemma": ("ai.google.dev", "deepmind.google", "google.com"),
    "gemini": ("deepmind.google", "ai.google.dev", "google.com"),
    "mistral": ("mistral.ai",),
    "deepseek": ("deepseek.com", "api-docs.deepseek.com"),
    "claude": ("anthropic.com", "claude.ai"),
    "gpt": ("openai.com",),
    "chatgpt": ("openai.com",),
}
_WEIRD_TLDS = {"xyz", "top", "site", "online", "shop", "club", "info", "biz", "live", "store", "tech", "pro", "cc", "co",
               "ws", "vip", "icu", "click", "buzz", "cfd", "sbs", "fun", "space", "website", "cyou", "work", "life"}
_AFFIXES = {"try", "ai", "app", "apps", "chat", "online", "free", "the", "get", "use", "llm", "web", "official", "model",
            "models", "demo", "new", "pro", "co", "com", "net", "org", "io", "gpt", "bot", "hub", "now", "ia", "download",
            "api", "go", "my", "best", "plus", "x", "site", "info", "home", "login", "studio"}
_GENERIC_Q = {"ultimo", "ultima", "ultimos", "ultimas", "modelo", "modelos", "version", "versiones", "nuevo", "nueva",
              "latest", "newest", "current", "reciente", "recientes", "precio", "noticias", "news", "tiempo", "cuanto",
              "cuesta", "vale", "quien", "gano", "pasa", "paso", "release", "lanzamiento", "sale", "salio", "available"}
_MARK = " (web no oficial)"


def _host(url: str) -> str:
    try:
        h = (urlparse(str(url or "")).hostname or "").lower().strip(".")
    except ValueError:
        return ""
    return h[4:] if h.startswith("www.") else h


def _is_host(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def _brands(query: str) -> list[str]:
    out = []
    for w in re.findall(r"[a-z0-9ñ]+", _plain(query)):
        if len(w) >= 3 and w not in _FILLER and w not in _GENERIC_Q and not w.isdigit() and w not in out:
            out.append(w)
    return out


def _source_tier(host: str, brands: list[str]) -> int:
    """0 = oficial o de confianza, 1 = neutral, 2 = imitación probable."""
    if not host:
        return 1
    labels = host.split(".")
    tld = labels[-1]
    if any(_is_host(host, d) for d in _TRUSTED_HOSTS) or tld in ("gov", "edu") or (
            len(labels) >= 3 and labels[-2] in ("gov", "edu", "ac") and len(tld) == 2):
        return 0
    for b in brands:
        if any(_is_host(host, d) for d in _OFFICIAL.get(b, ())):
            return 0
    sld = labels[-2] if len(labels) >= 2 else labels[0]
    for b in brands:
        if sld == b and tld not in _WEIRD_TLDS:
            return 0      # dominio cuyo nombre coincide exacto con la marca (qwen.ai)
    bad = False
    for i, label in enumerate(labels[:-1]):
        for b in brands:
            if b not in label:
                continue
            rest = [x for x in re.split(r"[-_\d]+", label.replace(b, "-")) if x]
            if all(x in _AFFIXES for x in rest):
                # marca sola pero en una posición que no es el dominio principal (qwen.co.com), o marca + «try/ai/app…»,
                # o marca exacta con un TLD raro
                if label != b or i != len(labels) - 2 or tld in _WEIRD_TLDS:
                    bad = True
    return 2 if bad else 1


def rank_results(query: str, results: list[dict], hoy: date | None = None) -> list[dict]:
    """Reordena resultados de búsqueda: fuentes oficiales/de confianza arriba e imitaciones abajo (marcadas con
    «(web no oficial)» en el título). No elimina nada; el orden dentro de cada grupo se conserva. Función pura.
    Si la consulta pide lo último («wants_latest»), los resultados fechados hace más de 1 año bajan al final."""
    brands = _brands(query)
    recentes = wants_latest(query)
    hoy = hoy or date.today()
    ranked = []
    for i, r in enumerate(results or []):
        r = dict(r)
        tier = _source_tier(_host(r.get("url", "")), brands)
        if tier == 2:
            r["unofficial"] = True
            title = str(r.get("title") or r.get("url") or "")
            if not title.endswith(_MARK):
                r["title"] = title + _MARK
        viejo = 0
        if recentes:
            d = result_date(r)
            if d:
                try:
                    if (hoy - date.fromisoformat(d)).days > 365:
                        viejo = 1
                except ValueError:
                    pass
        ranked.append((tier, viejo, i, r))
    ranked.sort(key=lambda x: (x[0], x[1], x[2]))
    return [r for _, _, _, r in ranked]


def first_url(text: str) -> str | None:
    """Primera URL del mensaje (para abrirla directamente con fetch_url), sin puntuación final."""
    m = _URL.search(str(text or ""))
    return m.group(0).rstrip(".,;:!?") if m else None


def available(cfg) -> bool:
    """¿Hay un buscador utilizable? DuckDuckGo no necesita clave; Brave y Tavily sí."""
    provider = str(cfg.get("web_provider") or "duckduckgo").strip().lower()
    if provider in ("brave", "tavily"):
        return bool(str(cfg.get("web_api_key") or "").strip())
    return True


def tools_enabled(cfg, forced: bool | None = None) -> bool:
    """¿Se ofrecen web_search/fetch_url? `forced=True` los activa (clientes antiguos, MCP, tareas);
    `None` aplica el ajuste automático; `False` los desactiva aunque el modo sea automático."""
    if forced is not None:
        return bool(forced)
    return str(cfg.get("web_mode") or "auto") != "off" and available(cfg)


# --- Búsqueda -----------------------------------------------------------------------
def parse_duckduckgo(page: str, limit: int) -> list[dict]:
    out = []
    blocks = re.split(r'<div[^>]+class="[^"]*result[ _][^"]*results_links', page)
    for b in blocks[1:]:
        a = re.search(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', b, re.S)
        if not a:
            continue
        href = html.unescape(a.group(1))
        if "uddg=" in href:
            href = unquote(parse_qs(urlparse(href).query).get("uddg", [href])[0])
        if href.startswith("//"):
            href = "https:" + href
        if "duckduckgo.com/y.js" in href:  # anuncios
            continue
        snip = re.search(r'class="result__snippet"[^>]*>(.*?)</(a|div|td)>', b, re.S)
        out.append({"title": _strip(a.group(2)), "url": href, "snippet": _strip(snip.group(1)) if snip else ""})
        if len(out) >= limit:
            break
    return out


def _strip(s: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", s)).strip()


async def search(cfg, query: str, limit: int = 8) -> list[dict]:
    provider = cfg["web_provider"] or "duckduckgo"
    key = cfg["web_api_key"] or ""
    async with httpx.AsyncClient(timeout=20, follow_redirects=True, headers={"User-Agent": UA}) as c:
        if provider == "brave":
            if not key:
                raise WebError("Falta la clave de Brave Search (Ajustes → Búsqueda web).")
            r = await c.get("https://api.search.brave.com/res/v1/web/search",
                            params={"q": query, "count": limit},
                            headers={"X-Subscription-Token": key, "Accept": "application/json"})
            r.raise_for_status()
            return [{"title": x.get("title", ""), "url": x.get("url", ""), "snippet": _strip(x.get("description", ""))}
                    for x in r.json().get("web", {}).get("results", [])[:limit]]
        if provider == "tavily":
            if not key:
                raise WebError("Falta la clave de Tavily (Ajustes → Búsqueda web).")
            r = await c.post("https://api.tavily.com/search",
                             json={"query": query, "max_results": limit},
                             headers={"Authorization": f"Bearer {key}"})
            r.raise_for_status()
            return [{"title": x.get("title", ""), "url": x.get("url", ""), "snippet": x.get("content", "")[:400]}
                    for x in r.json().get("results", [])[:limit]]
        r = await c.post("https://html.duckduckgo.com/html/", data={"q": query, "kl": "es-es"})
        r.raise_for_status()
        results = parse_duckduckgo(r.text, limit)
        if not results and ("anomaly" in r.text or "captcha" in r.text.lower()):
            raise WebError("DuckDuckGo ha bloqueado la búsqueda temporalmente. Configura Brave o Tavily en Ajustes.")
        return results


def format_results(query: str, results: list[dict], hoy: date | None = None) -> str:
    if not results:
        return f"Sin resultados para «{query}»."
    lines = []
    if wants_latest(query):
        lines.append(latest_note(hoy))
    lines.append(f"Resultados para «{query}»:")
    for i, r in enumerate(rank_results(query, results, hoy), 1):
        d = result_date(r)
        lines.append(f"{i}. " + (f"[fecha: {d}] " if d else "") + f"{r['title']}\n   {r['url']}\n   {r['snippet']}")
    lines.append("\nUsa fetch_url para leer una página y cita las fuentes con su enlace.")
    return "\n".join(lines)


# --- Lectura de páginas ---------------------------------------------------------------
def _is_public_ip(ip: str) -> bool:
    a = ipaddress.ip_address(ip)
    return not (a.is_private or a.is_loopback or a.is_link_local or a.is_multicast or a.is_reserved
                or a.is_unspecified or getattr(a, "is_site_local", False))


async def check_public(url: str) -> None:
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise WebError("Sólo se pueden abrir direcciones http(s).")
    host = u.hostname
    if host.lower() in ("localhost",) or host.lower().endswith((".local", ".lan", ".internal", ".home")):
        raise WebError("Por seguridad, la IA no puede acceder a tu red local.")
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, u.port or 443, type=socket.SOCK_STREAM)
    except socket.gaierror as e:
        raise WebError(f"No se encuentra el dominio {host}") from e
    for info in infos:
        if not _is_public_ip(info[4][0]):
            raise WebError("Por seguridad, la IA no puede acceder a tu red local.")


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "template", "iframe", "head"}
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article",
             "header", "footer", "blockquote", "pre", "table", "ul", "ol"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")
        if tag in ("h1", "h2", "h3"):
            self.parts.append("#" * int(tag[1]) + " ")
        if tag == "li":
            self.parts.append("- ")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self.skip:
            self.parts.append(data)


def html_to_text(page: str) -> tuple[str, str]:
    p = _Text()
    try:
        p.feed(page)
    except Exception:  # noqa: BLE001 — HTML roto: devolvemos lo que haya
        pass
    text = "".join(p.parts)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return p.title.strip(), text.strip()


async def fetch(url: str) -> str:
    async def hook(request: httpx.Request):
        await check_public(str(request.url))  # también en cada redirección

    async with httpx.AsyncClient(timeout=httpx.Timeout(20, read=30), follow_redirects=True,
                                 headers={"User-Agent": UA, "Accept-Language": "es,en;q=0.8"},
                                 event_hooks={"request": [hook]}) as c:
        async with c.stream("GET", url) as r:
            r.raise_for_status()
            ctype = r.headers.get("content-type", "").lower()
            body = b""
            async for chunk in r.aiter_bytes():
                body += chunk
                if len(body) > MAX_BYTES:
                    break
            final = str(r.url)
    if "pdf" in ctype:
        return f"URL: {final}\n(Es un PDF; no se puede leer como texto desde aquí. Descárgalo con run_command si lo necesitas.)"
    if not any(t in ctype for t in ("html", "text", "json", "xml")) and ctype:
        return f"URL: {final}\n(Tipo de contenido no legible: {ctype})"
    text = body.decode(r.encoding or "utf-8", errors="replace")
    title = ""
    if "html" in ctype or "<html" in text[:2000].lower():
        title, text = html_to_text(text)
    cut = ""
    if len(text) > TEXT_LIMIT:
        text, cut = text[:TEXT_LIMIT], "\n\n[... página recortada ...]"
    return f"Título: {title}\nURL: {final}\n\n{text}{cut}"
