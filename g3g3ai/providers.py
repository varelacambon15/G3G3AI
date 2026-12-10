"""Proveedores de IA: llama.cpp local, APIs compatibles con OpenAI y Anthropic.

`chat_stream` produce eventos dict:
  {"type": "content", "text": ...}
  {"type": "reasoning", "text": ...}
  {"type": "tool_call", "name": ..., "args": ...}
  {"type": "tool_result", "name": ..., "result": ...}
  {"type": "stats", ...}
"""
from __future__ import annotations

import contextvars
import json
import os
import re
import time
import uuid
from typing import AsyncIterator

import httpx

from . import tools as T

MAX_TOOL_STEPS = 100          # pasos con herramientas por defecto (sincronizado con «agent_max_steps» en config)
HARD_STEP_CAP = 500           # tope duro interno incluso con «sin límite»: corta bucles sin fin
ANTHROPIC_MIN_TOKENS = 16000
OPENAI_MIN_TOKENS = 8192      # los modelos que razonan gastan parte del límite antes de responder
MAX_CONTINUATIONS = 3         # reanudaciones automáticas si la respuesta se corta por longitud
EMPTY_MSG = ("No has escrito ninguna respuesta. Responde ahora al usuario con lo que has encontrado con las herramientas; "
             "si no encontraste nada, dilo claramente.")
EMPTY_NOTE = ("[⚠ El modelo no escribió ninguna respuesta. Es típico de modelos muy pequeños: pulsa ↻ para reintentarlo o prueba "
              "un modelo mayor.]")
MAX_NUDGES = 4                # avisos si el modelo anuncia una acción y termina sin hacerla
CONTINUE_MSG = "Continúa exactamente donde lo dejaste (tu respuesta se cortó por el límite de longitud)."
NUDGE_MSG = ("Continúa: haz ahora la acción que acabas de anunciar llamando a la herramienta correspondiente. "
             "No describas el siguiente paso: ejecútalo. Termina sólo cuando la tarea esté hecha "
             "o necesites que el usuario decida algo.")
_ANNOUNCE = re.compile(
    r"\b(ahora|a continuaci[oó]n|voy a|vamos a|paso a|procedo a|leo|reviso|compruebo|busco|miro|edito|abro|"
    r"ejecuto|cambio|aplico|let me|now i|next,? i|i'll|i will)\b", re.I)


FINISH_NOTES = {
    "length": "[⚠ Respuesta cortada por el límite de longitud. Pulsa «Continuar» o sube «Máx. tokens» en Ajustes.]",
    "content_filter": "[⚠ El proveedor detuvo la respuesta por su filtro de contenido. Reformula la petición o prueba otro modelo.]",
    "error": "[⚠ El proveedor terminó la respuesta con un error. Pulsa «Continuar» para reintentar.]",
    "dropped": "[⚠ La conexión se cerró antes de terminar y la respuesta quedó incompleta. Pulsa «Continuar».]",
    "max_tokens": "[⚠ Respuesta cortada por el límite de longitud. Pulsa «Continuar» o sube «Máx. tokens» en Ajustes.]",
    "refusal": "[⚠ El modelo se negó a continuar con esta petición.]",
}

_TOOL_TAG = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.S)
_FENCE = re.compile(r"```(?:json|tool_call|tool)?\s*(\{.*?\})\s*```", re.S)


def _as_call(obj, names: set):
    if not isinstance(obj, dict):
        return None
    name = obj.get("name") or obj.get("tool") or obj.get("tool_name")
    if not isinstance(name, str) or name not in names:
        return None
    args = obj.get("arguments", obj.get("parameters", obj.get("args", obj.get("input", {}))))
    if isinstance(args, str):
        try:
            json.loads(args)
        except json.JSONDecodeError:
            return None
        return name, args
    return (name, json.dumps(args or {}, ensure_ascii=False)) if isinstance(args, dict) else None


def extract_text_tool_calls(content: str, names: set) -> tuple[list[tuple[str, str]], str]:
    """Algunos modelos (sobre todo locales o por OpenRouter) escriben la llamada como texto en vez de usar la
    función de herramientas: <tool_call>{...}</tool_call>, un bloque ```json o un JSON suelto. Se rescatan
    sólo si el nombre es una herramienta disponible. Devuelve (llamadas, texto sin ellas)."""
    for rx in (_TOOL_TAG, _FENCE):
        found, spans = [], []
        for m in rx.finditer(content):
            try:
                call = _as_call(json.loads(m.group(1)), names)
            except json.JSONDecodeError:
                continue
            if call:
                found.append(call)
                spans.append(m.span())
        if found:
            out, last = [], 0
            for a, b in spans:
                out.append(content[last:a])
                last = b
            out.append(content[last:])
            return found, "".join(out).strip()
    stripped = content.strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        try:
            call = _as_call(json.loads(stripped), names)
        except json.JSONDecodeError:
            call = None
        if call:
            return [call], ""
    return [], content


def steps_for(ctx) -> int:
    """Pasos con herramientas de una respuesta: el valor configurado («agent_max_steps»); 0 = sin límite
    para el usuario, aunque se aplica un tope duro interno (HARD_STEP_CAP) por seguridad contra bucles."""
    if not ctx:
        return MAX_CONTINUATIONS + 2  # charla normal: sólo hacen falta reanudaciones por longitud
    try:
        n = int(ctx.cfg["agent_max_steps"])
    except (TypeError, ValueError):
        n = MAX_TOOL_STEPS
    if n <= 0:
        return HARD_STEP_CAP
    return max(5, min(n, HARD_STEP_CAP))


def limit_message(ctx) -> str:
    return (f"\n\n[Se alcanzó el límite de {steps_for(ctx)} pasos con herramientas. Escribe «continúa» para seguir "
            "o sube el límite en Ajustes.]")


VERIFY_MSG = ("Has modificado archivos pero aún no has comprobado el resultado. Ejecuta {cmd} (o la verificación "
              "que corresponda a lo que cambiaste), corrige lo que falle y entonces resume qué hiciste.")


def verify_message(ctx) -> str | None:
    """Mensaje para exigir una comprobación si hubo ediciones y el proyecto tiene pruebas reconocibles."""
    if not ctx or not ctx.dirty or "run_command" not in ctx.names():
        return None
    hint = ctx.verify_hint()
    return VERIFY_MSG.format(cmd=f"`{hint}`") if hint else None


TOOL_TO_USER_MSG = ("No le pidas al usuario que use herramientas ni le expliques cuál usar: tú tienes «{tool}». "
                    "Llámala ahora con los datos que ya tienes (deduce la búsqueda o el identificador de lo que te ha "
                    "pedido) y después respóndele con el resultado.")


# Sólo cuenta si el modelo le pide al USUARIO usar la herramienta (o le pregunta qué hacer con ella). Hablar de
# ella («create_document genera el Excel en JSON…») es normal y no debe cortar la respuesta.
_TOOL_TO_USER = (r"(?:necesitas?|tienes que|hay que|deber[ií]as|puedes|podr[ií]as|usa|usar|utiliza|utilizar|ejecuta|lanza|"
                 r"llama a|pide(?:me)?|dime qu[eé] (?:quieres que )?(?:busque|lea|haga)[^.\n]{0,40}?(?:usando|con))"
                 r"\s+(?:la herramienta\s+|el comando\s+)?`?{tool}`?")


def tool_left_to_user(text: str, names) -> str | None:
    """Herramienta que el modelo le dice al usuario que use en vez de llamarla («usa mail_read con el ID…»)."""
    low = (text or "").lower()
    for n in names:
        if len(n) > 4 and "_" in n and n in low and re.search(_TOOL_TO_USER.replace("{tool}", re.escape(n)), low):
            return n
    return None


# --- Respuestas descontroladas -------------------------------------------------------------------
# Algunos modelos, a veces, se desbocan: cambian a otro alfabeto (chino…) o repiten lo mismo en bucle. Se corta,
# se retira lo escrito y se reintenta una vez con un modelo más «sereno»; si vuelve a pasar, se avisa.
_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")
DEGEN_MSG = ("⚠ El modelo empezó a escribir texto sin sentido y se ha detenido. Repite la pregunta, pídela de otra forma "
             "o cambia de modelo.")


class Degenerate(Exception):
    pass


def degenerate(text: str, cjk_ok: bool = False) -> str | None:
    """«alfabeto» si se ha ido a otro alfabeto, «bucle» si repite lo mismo una y otra vez, o None."""
    if not cjk_ok and len(_CJK.findall(text[-300:])) >= 25:
        return "alfabeto"
    tt = text[-1200:]
    for p in range(6, 141):
        if len(tt) < p * 8:
            break
        seg = tt[-p:]
        if tt.endswith(seg * 8) and seg.strip() and not set(seg) <= set("-=_*.|:# \n\t"):
            return "bucle"
    return None


def announces_action(text: str) -> bool:
    """¿La respuesta termina anunciando un paso («Ahora leo X…») en vez de preguntar o concluir?"""
    tail = (text or "").strip()[-240:]
    if not tail or tail.endswith("?"):
        return False
    last = re.split(r"(?<=[.!])\s+", tail)[-1] or tail
    return bool(_ANNOUNCE.search(last))


def _merge_reasoning_details(acc: list, items: list) -> None:
    """OpenRouter envía reasoning_details por trozos; se reconstruyen para devolverlos en el bucle de herramientas."""
    for it in items or []:
        if not isinstance(it, dict):
            continue
        idx = it.get("index", len(acc))
        while len(acc) <= idx:
            acc.append({})
        cur = acc[idx]
        for k, v in it.items():
            if k == "index":
                continue
            if isinstance(v, str) and k in ("text", "summary", "data") and isinstance(cur.get(k), str):
                cur[k] += v
            else:
                cur[k] = v
KEEP_STEPS = 2                 # los resultados de los 2 últimos pasos se envían siempre completos
TOOL_BUDGET_CHARS = 400_000    # ~100k tokens de resultados de herramientas antes de recortar los antiguos
TRIM_TO = 0.6                  # al recortar se baja hasta el 60 %: así se recorta pocas veces (la caché del proveedor se conserva)
TRIM_HEAD = 800                # lo que se conserva del principio de un resultado recortado
TRIMMED_MARK = "[… resto recortado para ahorrar contexto"
# Modelos locales: el historial es de SOLO-AÑADIR (la caché de prefijo de llama-server relee todo lo que
# cambie hacia atrás, y con memoria híbrida/recurrente ni siquiera puede rebobinar). Por eso NO se recortan resultados
# de pasos anteriores en cada paso: un resultado enorme se recorta una vez al crearlo (run_tool, result_limit) y
# sólo el recorte de emergencia (_squeeze_openai, al 90 % del contexto o tras un error de contexto) toca lo ya enviado.
# Estas constantes sólo las conserva _trim_openai para quien quiera compactar de golpe.
LOCAL_KEEP_STEPS = 1
LOCAL_TRIM_TO = 0.45


def _debug_request(payload: dict) -> None:
    """G3G3AI_DEBUG_PROMPTS=1: guarda cada petición al modelo (messages + tools) en DATA_DIR/debug/
    para poder compararlas y ver qué cambia entre una y la siguiente."""
    if not os.environ.get("G3G3AI_DEBUG_PROMPTS"):
        return
    try:
        from .config import DATA_DIR
        d = DATA_DIR / "debug"
        d.mkdir(parents=True, exist_ok=True)
        name = f"req-{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 1_000_000:06d}.json"
        (d / name).write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass  # la depuración nunca debe tumbar una respuesta


def _trimmed(text: str) -> str:
    return (text[:TRIM_HEAD].rstrip() + f"\n{TRIMMED_MARK} ({len(text) - TRIM_HEAD} caracteres). Ya lo usaste en un paso "
            "anterior; si vuelves a necesitar ese detalle, léelo de nuevo (por ejemplo con start_line/max_lines).]")


def _trim_results(holders: list[tuple[int, object, object]], budget: int,
                  keep_steps: int = KEEP_STEPS, target: float = TRIM_TO) -> None:
    """holders: (paso, contenedor, clave) de cada resultado de herramienta, en orden. Recorta los más antiguos
    (nunca los de los últimos `keep_steps` pasos) sólo si los resultados superan el presupuesto; al recortar,
    baja de golpe hasta `target` veces el presupuesto para no tener que volver a tocarlos en cada paso."""
    def size(h):
        return len(str(h[1][h[2]] or ""))
    if sum(size(h) for h in holders) <= budget:
        return
    last = max((h[0] for h in holders), default=0)
    total = sum(size(h) for h in holders)
    for step, box, key in holders:
        if total <= budget * target or step > last - keep_steps:
            break
        text = box[key]
        if not isinstance(text, str) or len(text) <= TRIM_HEAD + 200 or TRIMMED_MARK in text:
            continue
        box[key] = _trimmed(text)
        total -= len(text) - len(box[key])


def _budget(opts: dict | None) -> int:
    n_ctx = int((opts or {}).get("n_ctx") or 0)
    return min(TOOL_BUDGET_CHARS, int(n_ctx * 3 * 0.5)) if n_ctx else TOOL_BUDGET_CHARS


def _pop_tool_image(ctx: T.ToolContext | None) -> tuple[str, str] | None:
    """(media, base64) que una herramienta dejó para el modelo (p. ej. la captura del navegador). Se consume:
    sólo se envía una vez, junto al resultado de la llamada que la hizo."""
    img = getattr(ctx, "tool_image", None) if ctx is not None else None
    if img is not None:
        ctx.tool_image = None
    return img


def _prompt_estimate(messages: list[dict], tools: list | None = None) -> int:
    """Estimación del tamaño del prompt en tokens (≈4 caracteres por token), para avisar mientras se lee.
    Incluye las definiciones de herramientas, que también se procesan en cada petición."""
    chars = 0
    for m in messages:
        c = m.get("content")
        if isinstance(c, str):
            chars += len(c)
        elif isinstance(c, list):
            for blk in c:
                if isinstance(blk, dict) and isinstance(blk.get("content"), str):
                    chars += len(blk["content"])
                elif isinstance(blk, dict) and isinstance(blk.get("text"), str):
                    chars += len(blk["text"])
    if tools:
        chars += len(json.dumps(tools, ensure_ascii=False))
    return chars // 4


def _read_what(ctx) -> str:
    """Qué material nuevo hay que leer esta vuelta (p. ej. «4 páginas web (5 k tokens)»): lo traído con
    fetch_url en este turno. Vacío si no hay nada señalable y la barra dice «el contexto» como siempre."""
    pages = getattr(ctx, "read_pages", 0) if ctx else 0
    if not pages:
        return ""
    k = max(1, round(getattr(ctx, "read_chars", 0) / 4 / 1000))
    return f"{pages} página{'s' if pages != 1 else ''} web ({k} k tokens)"


def _trim_openai(msgs: list[dict], budget: int = TOOL_BUDGET_CHARS,
                 keep_steps: int = KEEP_STEPS, target: float = TRIM_TO) -> None:
    holders, step = [], 0
    for m in msgs:
        if m.get("role") == "assistant":
            step += 1
        elif m.get("role") == "tool":
            holders.append((step, m, "content"))
    _trim_results(holders, budget, keep_steps, target)


SQUEEZE_HEAD = 300                       # lo que queda de un resultado antiguo al recortar a la fuerza
SQUEEZE_MARK = "[resultado recortado para que quepa en el contexto"
LOCAL_SQUEEZE_AT = 0.9                   # con más del 90 % del contexto ocupado se recorta antes de enviar


def is_context_error(msg: str) -> bool:
    """¿El error es de llama-server (u otro) por exceder el tamaño del contexto?"""
    return bool(re.search(r"exceed_context_size|context (length|size|window)|n_ctx|too many tokens", msg, re.I)
                or (re.search(r"exceed", msg, re.I) and re.search(r"context", msg, re.I)))


def _squeeze_openai(msgs: list[dict], n_ctx: int, tools: list | None, reply_tokens: int = 0,
                    force: bool = False) -> bool:
    """Recorte agresivo de resultados de herramientas cuando el contexto local se llena: los de pasos
    anteriores quedan en un resumen corto y, si aun así no cabe, también se acorta el último. Devuelve si
    cambió algo."""
    last_asst = max((i for i, m in enumerate(msgs) if m.get("role") == "assistant"), default=-1)
    changed = False
    for i, m in enumerate(msgs):
        if m.get("role") != "tool" or i > last_asst:
            continue
        c = m.get("content")
        if isinstance(c, str) and len(c) > SQUEEZE_HEAD + 100 and not c.startswith(SQUEEZE_MARK):
            m["content"] = f"{SQUEEZE_MARK}: {c[:SQUEEZE_HEAD].rstrip()}…]"
            changed = True
    limit = int((n_ctx or 8192) * 0.8) - reply_tokens
    over = (_prompt_estimate(msgs, tools) - max(512, limit)) * 4   # caracteres de más
    latest = [m for i, m in enumerate(msgs) if m.get("role") == "tool" and i > last_asst
              and isinstance(m.get("content"), str)]
    if force and latest:   # el servidor ya dijo que no cabe aunque la estimación diga que sí: se acorta a la mitad
        over = max(over, sum(len(m["content"]) for m in latest) // 2)
    if over > 0 and latest:
        for m in latest:
            c = m["content"]
            keep = max(SQUEEZE_HEAD, len(c) - over // len(latest) - 200)
            if keep < len(c):
                m["content"] = f"{SQUEEZE_MARK}: {c[:keep].rstrip()}…]"
                changed = True
    return changed


def _trim_anthropic(msgs: list[dict], budget: int = TOOL_BUDGET_CHARS) -> None:
    holders, step = [], 0
    for m in msgs:
        if m.get("role") == "assistant":
            step += 1
        if isinstance(m.get("content"), list):
            holders += [(step, blk, "content") for blk in m["content"]
                        if isinstance(blk, dict) and blk.get("type") == "tool_result" and isinstance(blk.get("content"), str)]
    _trim_results(holders, budget)


def _anthropic_content(content):
    """Convierte partes estilo OpenAI (texto + image_url data:) al formato de Anthropic."""
    if not isinstance(content, list):
        return content
    out = []
    for part in content:
        if part.get("type") == "image_url":
            url = part["image_url"]["url"]
            media, _, data = url.partition(";base64,")
            out.append({"type": "image", "source": {"type": "base64", "media_type": media.removeprefix("data:"),
                                                     "data": data}})
        elif part.get("type") == "text":
            out.append({"type": "text", "text": part["text"]})
    return out


class ProviderError(Exception):
    pass


async def _raise_for(r: httpx.Response):
    if r.status_code >= 400:
        body = (await r.aread()).decode("utf-8", errors="replace")
        try:
            j = json.loads(body)
            msg = j.get("error", {}).get("message") if isinstance(j.get("error"), dict) else j.get("error")
            body = msg or body
        except json.JSONDecodeError:
            pass
        raise ProviderError(f"HTTP {r.status_code}: {hint_for(body)[:800]}")


_CAP_PATTERNS = (r"can only afford (\d+)", r"\[1,\s*(\d+)\]", r"at most (\d+)", r"maximum (?:of )?(\d+)",
                 r"max_tokens(?: is)? (?:too large|must be)[^0-9]*(\d+)")


def cap_from_error(msg: str, current: int) -> int | None:
    """Algunos proveedores rechazan max_tokens si es demasiado alto (créditos de OpenRouter, tope de DeepSeek…)
    y dicen cuál es el máximo admitido. Devuelve un valor menor para reintentar, o None."""
    if not re.search(r"max_tokens|max_completion_tokens|credits|afford|maximum|valid range", msg, re.I):
        return None
    for rx in _CAP_PATTERNS:
        m = re.search(rx, msg, re.I)
        if m:
            n = int(m.group(1))
            if 256 <= n < current:
                return n
    return None


def hint_for(body: str) -> str:
    if re.search(r"exceed_context_size|context (length|size|window)|n_ctx|too many tokens", body, re.I):
        return (body + " — Se llenó el contexto del modelo. Sube el «Contexto» del modelo local en Ajustes "
                "(según tu RAM) o abre una conversación nueva.")
    return body


async def _sse(r: httpx.Response) -> AsyncIterator[dict]:
    async for line in r.aiter_lines():
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            return
        try:
            yield json.loads(data)
        except json.JSONDecodeError:
            continue


# --- Cabeceras ------------------------------------------------------------------
# Conversación en curso: OpenCode Go rechaza (400 MissingSessionID) las peticiones sin «x-opencode-session»,
# un identificador estable por conversación. También las auxiliares (títulos, resúmenes).
SESSION: contextvars.ContextVar[str] = contextvars.ContextVar("g3g3ai_session", default="")
_PROCESS_SESSION = "g3g3ai-" + uuid.uuid4().hex


def auth_headers(p: dict) -> dict:
    from . import __version__
    h = {"User-Agent": f"G3/{__version__}"}
    if p.get("api_key"):
        h["Authorization"] = f"Bearer {p['api_key']}"
    if "opencode.ai" in (p.get("base_url") or ""):
        h["x-opencode-session"] = SESSION.get() or _PROCESS_SESSION
    return h


def _billed(u: dict) -> dict:
    """Lo que el propio proveedor dice que costó (si lo dice): coste cobrado, valor a precio de lista y, en
    OpenCode Go, cuánto descontó del cupo del plan (en dólares del límite mensual)."""
    out = {}
    if isinstance(u.get("cost"), (int, float)):
        out["cost"] = float(u["cost"])
    oc = u.get("opencode") if isinstance(u.get("opencode"), dict) else {}
    if isinstance(oc.get("allowance"), (int, float)):
        out["allowance"] = float(oc["allowance"])
    if isinstance(oc.get("list_cost"), (int, float)):
        out["list_cost"] = float(oc["list_cost"])
    if oc.get("billing_source"):
        out["billing"] = str(oc["billing_source"])[:20]
    return out


# --- Saldo y límites del proveedor ------------------------------------------------
_LIMITS_CACHE: dict[str, tuple[float, dict]] = {}


def limits_kind(p: dict) -> str | None:
    b = (p.get("base_url") or "").lower()
    if "opencode.ai" in b and "/go" in b:
        return "opencode-go"
    if "openrouter.ai" in b:
        return "openrouter"
    if "api.deepseek.com" in b:
        return "deepseek"
    if "moonshot.ai" in b or "moonshot.cn" in b:
        return "moonshot"
    if "api.z.ai" in b or "open.bigmodel.cn" in b:
        return "zai"   # pago por uso y suscripción GLM Coding Plan comparten el monitor de cuota
    if "api.commandcode.ai" in b:
        return "commandcode"   # los /alpha/* viven en la raíz del host, no bajo /provider/v1
    return None


_ZAI_METER_NAMES = [
    ("hour", "5 horas"), ("5h", "5 horas"), ("rolling", "5 horas"),
    ("week", "Semana"), ("month", "Mes"), ("mcp", "Herramientas MCP"), ("tool", "Herramientas MCP"),
]


def _zai_meter_name(tid: str) -> str:
    """Nombre legible de un medidor de Z.ai a partir de su tipo (formato no garantizado)."""
    t = str(tid or "").lower()
    for k, n in _ZAI_METER_NAMES:
        if k in t:
            return n
    return (str(tid or "").replace("_", " ").strip().capitalize() or "Uso")


def _zai_reset(v) -> str | None:
    """nextResetTime en milisegundos o segundos → ISO 8601 UTC (lo que pinta la interfaz ya entiende)."""
    import time as _time
    if v in (None, "", 0):
        return None
    if isinstance(v, (int, float)):
        ts = v / 1000 if v > 1e11 else v
        try:
            return _time.strftime("%Y-%m-%dT%H:%M:%SZ", _time.gmtime(ts))
        except (ValueError, OverflowError):
            return None
    return str(v)


def _name_by_reset(resets_at: str | None) -> str | None:
    """«5 horas», «Semana» o «Mes» según lo que falta para el reinicio (ISO 8601 UTC)."""
    import datetime as _dt
    if not resets_at:
        return None
    try:
        when = _dt.datetime.fromisoformat(str(resets_at).replace("Z", "+00:00"))
    except ValueError:
        return None
    secs = (when - _dt.datetime.now(when.tzinfo or _dt.timezone.utc)).total_seconds()
    return "5 horas" if secs <= 6 * 3600 else "Semana" if secs <= 8 * 86400 else "Mes"


def _zai_meters(payload, code: int) -> dict:
    """Convierte la respuesta del monitor de cuota de Z.ai (formato NO garantizado) en medidores.
    Busca en data.limits (o data) elementos con type/unit, percentage/percent o usage/currentValue más
    total/limit, y nextResetTime. Si no se reconoce nada, lanza ProviderError; nunca muestra la clave."""
    d = payload.get("data") if isinstance(payload, dict) else None
    items = None
    if isinstance(d, dict) and isinstance(d.get("limits"), list):
        items = d["limits"]
    elif isinstance(d, list):
        items = d
    elif isinstance(payload, dict) and isinstance(payload.get("limits"), list):
        items = payload["limits"]
    meters = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        pct = _num(it.get("percentage"))
        if pct is None:
            pct = _num(it.get("percent"))
        if pct is not None and 0 < pct < 1:
            pct *= 100   # alguna respuesta lo da como fracción (0.35) en vez de porcentaje
        if pct is None:
            used = _num(it.get("usage"))
            if used is None:
                used = _num(it.get("currentValue"))
            if used is None:
                used = _num(it.get("used"))
            total = _num(it.get("total"))
            if total is None:
                total = _num(it.get("limit"))
            if used is not None and total:
                pct = used / total * 100
        if pct is None:
            continue
        tid = str(it.get("type") or it.get("unit") or it.get("name") or it.get("id") or "uso")
        pct = max(0.0, min(100.0, pct))
        resets = _zai_reset(it.get("nextResetTime") or it.get("next_reset_time"))
        name = _zai_meter_name(tid)
        if not any(k in tid.lower() for k, _ in _ZAI_METER_NAMES):
            name = _name_by_reset(resets) or name   # tipo genérico («credit_limit»): se nombra por lo que tarda en reiniciarse
        meters.append({"id": tid, "name": name, "percent": int(round(pct)),
                       "status": "rate-limited" if pct >= 100 else "ok", "resets_at": resets})
    if not meters:
        raise ProviderError(f"No se pudo interpretar la respuesta del monitor de cuota de Z.ai (HTTP {code}).")
    return {"kind": "zai", "meters": meters}


def _cc_meters(usage, credits, subs) -> dict:
    """Convierte las respuestas de /alpha/* de Command Code en medidores [5 horas, Semana, Mes].
    Cada endpoint puede ser None (falló): se degrada de forma independiente. Si no queda nada
    interpretable, lanza ProviderError; nunca muestra la clave."""
    u = usage if isinstance(usage, dict) else {}
    used = _num(u.get("totalCredits"))
    cd = wl = {}
    if isinstance(credits, dict):
        cd = credits.get("credits") if isinstance(credits.get("credits"), dict) else {}
        wl = credits.get("windowLimits") if isinstance(credits.get("windowLimits"), dict) else {}
    remaining = _num(cd.get("monthlyCredits"))

    meters = []

    def _win(name, block):
        if not isinstance(block, dict):
            return None
        used_w = _num(block.get("used"))
        cap = _num(block.get("cap"))
        if used_w is None or not cap:
            return None
        pct = max(0.0, min(100.0, used_w / cap * 100))
        return {"id": name, "name": name, "percent": int(round(pct)),
                "status": "rate-limited" if pct >= 100 else "ok",
                "resets_at": _zai_reset(block.get("resetAt"))}

    for name, key in (("5 horas", "fiveHour"), ("Semana", "weekly")):
        m = _win(name, wl.get(key))
        if m:
            meters.append(m)

    # Mes: usado (usage.totalCredits) frente al total derivado (usado + restante), como el dashboard oficial.
    cap_m = (used + remaining) if (used is not None and remaining is not None and used + remaining > 0) else None
    if used is not None and cap_m:
        pct = max(0.0, min(100.0, used / cap_m * 100))
        reset = None
        if isinstance(subs, dict):
            sd = subs.get("data") if isinstance(subs.get("data"), dict) else subs
            reset = _zai_reset(sd.get("currentPeriodEnd")) if isinstance(sd, dict) else None
        meters.append({"id": "Mes", "name": "Mes", "percent": int(round(pct)),
                       "status": "rate-limited" if pct >= 100 else "ok",
                       "resets_at": reset})
    if not meters:
        raise ProviderError("No se pudo interpretar la respuesta de cuota de Command Code.")
    return {"kind": "commandcode", "meters": meters}


async def provider_limits(p: dict, fresh: bool = False) -> dict:
    """Uso del plan o saldo de la cuenta, preguntando al proveedor. {"kind", "meters": [...]} o {"kind", "credits"}."""
    import time as _time
    kind = limits_kind(p)
    if not kind:
        return {"kind": None}
    key = f"{p.get('id')}|{p.get('base_url')}"
    hit = _LIMITS_CACHE.get(key)
    if hit and not fresh and _time.time() - hit[0] < 60:
        return hit[1]
    h = {k: v for k, v in auth_headers(p).items() if k != "x-opencode-session"}
    async with httpx.AsyncClient(timeout=15) as c:
        if kind == "opencode-go":
            base = p["base_url"].rstrip("/")
            urls = [base + "/usage", "https://opencode.ai/inference/go/v1/usage"]
            r = None
            for url in dict.fromkeys(urls):
                r = await c.get(url, headers=h)
                if r.status_code != 404:
                    break
            if r.status_code in (401, 403):
                try:
                    msg = r.json()["error"]["message"]
                except Exception:  # noqa: BLE001
                    msg = "La clave no tiene una suscripción de OpenCode Go activa."
                raise ProviderError(msg)
            r.raise_for_status()
            u = (r.json() or {}).get("usage") or {}
            names = {"rolling": "5 horas", "weekly": "Semana", "monthly": "Mes"}
            out = {"kind": kind, "meters": [{"id": k, "name": names[k], "percent": int((u.get(k) or {}).get("percent") or 0),
                                             "status": (u.get(k) or {}).get("status") or "ok",
                                             "resets_at": (u.get(k) or {}).get("resetsAt")} for k in names if k in u]}
        elif kind == "openrouter":
            r = await c.get("https://openrouter.ai/api/v1/key", headers=h)
            r.raise_for_status()
            d = (r.json() or {}).get("data") or {}
            out = {"kind": kind, "credits": {"used": d.get("usage"), "limit": d.get("limit"),
                                              "remaining": d.get("limit_remaining"), "currency": "USD"}}
        elif kind == "moonshot":
            base = re.match(r"(https?://[^/]+)", p.get("base_url") or "").group(1)
            r = await c.get(base + "/v1/users/me/balance", headers=h)
            r.raise_for_status()
            d = (r.json() or {}).get("data") or {}
            out = {"kind": kind, "credits": {"remaining": float(d.get("available_balance") or 0),
                                              "currency": "CNY" if "moonshot.cn" in base else "USD"}}
        elif kind == "zai":
            m = re.match(r"(https?://[^/]+)", p.get("base_url") or "")
            url = (m.group(1) if m else "https://api.z.ai") + "/api/monitor/usage/quota/limit"
            apikey = p.get("api_key") or ""
            hh = {k: v for k, v in h.items() if k != "Authorization"}
            # El plan de Z.ai autentica con la clave tal cual (sin «Bearer»); si pide OAuth, se reintenta con él.
            r = await c.get(url, headers={**hh, "Authorization": apikey})
            if r.status_code == 401 and apikey:
                r = await c.get(url, headers={**hh, "Authorization": f"Bearer {apikey}"})
            if r.status_code in (401, 403):
                raise ProviderError(f"La clave de Z.ai no es válida para consultar el plan (HTTP {r.status_code}).")
            r.raise_for_status()
            out = _zai_meters(r.json(), r.status_code)
        elif kind == "commandcode":
            m = re.match(r"(https?://[^/]+)", p.get("base_url") or "")
            host = m.group(1) if m else "https://api.commandcode.ai"
            apikey = p.get("api_key") or ""
            hh = {**h, "Authorization": f"Bearer {apikey}"}

            async def _get(path):
                try:
                    r = await c.get(host + path, headers=hh)
                    if r.status_code in (401, 403):
                        raise ProviderError(f"La clave de Command Code no es válida para consultar la cuota (HTTP {r.status_code}).")
                    if r.status_code >= 400:
                        return None
                    return r.json()
                except ProviderError:
                    raise
                except Exception:  # noqa: BLE001
                    return None
            out = _cc_meters(await _get("/alpha/usage/summary"),
                             await _get("/alpha/billing/credits"),
                             await _get("/alpha/billing/subscriptions"))
        else:
            r = await c.get("https://api.deepseek.com/user/balance", headers=h)
            r.raise_for_status()
            infos = (r.json() or {}).get("balance_infos") or [{}]
            b = infos[0]
            out = {"kind": kind, "credits": {"remaining": float(b.get("total_balance") or 0), "currency": b.get("currency") or "USD"}}
    _LIMITS_CACHE[key] = (_time.time(), out)
    return out


# --- Listado de modelos ---------------------------------------------------------
async def list_models(p: dict) -> list[str]:
    async with httpx.AsyncClient(timeout=15) as c:
        if p["type"] == "anthropic":
            r = await c.get(p["base_url"].rstrip("/") + "/v1/models", params={"limit": 100},
                            headers={"x-api-key": p.get("api_key", ""), "anthropic-version": "2023-06-01"})
        else:
            r = await c.get(p["base_url"].rstrip("/") + "/models", headers=auth_headers(p))
        if r.status_code >= 400:
            raise ProviderError(f"HTTP {r.status_code}: {r.text[:300]}")
        return sorted(m["id"] for m in r.json().get("data", []))


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def parse_model_info(m: dict) -> dict:
    """Datos útiles de un modelo según lo que publique el proveedor: OpenCode/models.dev (cost, limit, go…),
    OpenRouter (pricing por token, context_length, description) u otros. Precios en $ por millón de tokens."""
    info: dict = {}
    if m.get("name") and m.get("name") != m.get("id"):
        info["name"] = str(m["name"])[:80]
    desc = m.get("description")
    if isinstance(desc, str) and desc.strip():
        info["desc"] = " ".join(desc.split())[:400]
    cost = (m.get("cost") or {}).get("text") if isinstance(m.get("cost"), dict) else None
    if isinstance(cost, dict):                                   # OpenCode / models.dev v2
        i, o = cost.get("input") or {}, cost.get("output") or {}
        info["in"], info["out"] = _num(i.get("price")), _num(o.get("price"))
        if isinstance(i.get("cache"), dict):
            info["cache_read"] = _num(i["cache"].get("read"))
        if (m.get("cost") or {}).get("multipliers"):
            info["peak"] = True
    elif isinstance(m.get("cost"), dict) and ("input" in m["cost"] or "output" in m["cost"]):   # models.dev v1
        info["in"], info["out"] = _num(m["cost"].get("input")), _num(m["cost"].get("output"))
        info["cache_read"] = _num(m["cost"].get("cache_read"))
    elif isinstance(m.get("pricing"), dict):                     # OpenRouter: $ por token
        pr = m["pricing"]
        for k, src in (("in", "prompt"), ("out", "completion"), ("cache_read", "input_cache_read")):
            v = _num(pr.get(src))
            if v is not None:
                info[k] = round(v * 1_000_000, 4)
    lim = m.get("limit") if isinstance(m.get("limit"), dict) else {}
    ctx = lim.get("context") or m.get("context_length") or (m.get("top_provider") or {}).get("context_length")
    if ctx:
        info["ctx"] = int(ctx)
    if lim.get("output"):
        info["out_max"] = int(lim["output"])
    mods = m.get("modalities") or {}
    inputs = mods.get("input") if isinstance(mods, dict) else None
    inputs = inputs or (m.get("architecture") or {}).get("input_modalities") or []
    if inputs:
        info["vision"] = any(str(x).startswith("image") for x in inputs)
        info["pdf"] = any("pdf" in str(x) for x in inputs)
    caps = m.get("capabilities") or {}
    if isinstance(caps, dict):
        if isinstance(caps.get("tools"), dict):
            info["tools"] = bool(caps["tools"].get("supported"))
        if isinstance(caps.get("reasoning"), dict):
            info["reasoning"] = bool(caps["reasoning"].get("supported"))
    elif isinstance(m.get("supported_parameters"), list):
        info["tools"] = "tools" in m["supported_parameters"]
        info["reasoning"] = "reasoning" in m["supported_parameters"]
    for k in ("release_date", "knowledge"):
        if m.get(k):
            info[k] = str(m[k])[:20]
    if m.get("open_weights") is not None:
        info["open_weights"] = bool(m["open_weights"])
    go = m.get("go") if isinstance(m.get("go"), dict) else None
    if go:                                                       # OpenCode Go: cupo del plan
        mu = go.get("monthly_usage")
        info["go"] = {"monthly": mu if isinstance(mu, (dict, int, float)) else None, "training": go.get("training"),
                      "zdr": go.get("zdr"), "limited_regions": go.get("limited_regions")}
    return {k: v for k, v in info.items() if v is not None}


async def model_details(p: dict) -> dict[str, dict]:
    """{modelo: datos} con lo que el proveedor publique en su lista de modelos ({} si no publica nada útil)."""
    if p["type"] == "anthropic":
        return {}
    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.get(p["base_url"].rstrip("/") + "/models", headers=auth_headers(p))
        if r.status_code >= 400:
            raise ProviderError(f"HTTP {r.status_code}")
        out = {}
        for m in (r.json() or {}).get("data", []) or []:
            if isinstance(m, dict) and m.get("id"):
                info = parse_model_info(m)
                if info:
                    out[m["id"]] = info
        return out


# --- OpenAI compatible (incluye llama-server local) -----------------------------------
WIRE_MAX_CHARS = 400_000   # tope de lo que se guarda de los pasos de un turno (meta.wire); si se supera, no se guarda


def wire_messages(msgs: list[dict], base: int, final: str | None) -> list[dict] | None:
    """Mensajes que añadió un turno local, tal como se enviaron en su ÚLTIMA petición (assistant con tool_calls, tool con
    su contenido…) más la respuesta final. Se guardan para reenviarlos idénticos en el turno siguiente: el servidor local
    (memoria híbrida/recurrente) no puede rebobinar su caché y, si cambia algo anterior, relee todo. None si el turno no
    usó herramientas, si lleva imágenes (pesan demasiado) o si supera WIRE_MAX_CHARS."""
    added = msgs[base:]
    if not final or not final.strip() or not any(m.get("role") == "tool" for m in added):
        return None
    out = added + [{"role": "assistant", "content": final}]
    if any(isinstance(m.get("content"), list) for m in out):
        return None
    try:
        raw = json.dumps(out, ensure_ascii=False)
    except (TypeError, ValueError):
        return None
    return json.loads(raw) if len(raw) <= WIRE_MAX_CHARS else None


async def _openai_chat(p: dict, model: str, messages: list[dict], opts: dict,
                       ctx: T.ToolContext | None) -> AsyncIterator[dict]:
    """Envoltorio: ejecuta los pasos y, en local, al terminar emite {"type": "wire"} con lo que añadió el turno."""
    local = p["base_url"].startswith(("http://127.0.0.1", "http://localhost"))
    track: dict = {}
    async for ev in _openai_chat_steps(p, model, messages, opts, ctx, track):
        yield ev
    if local and ctx is not None and track.get("msgs") is not None:
        wire = wire_messages(track["msgs"], len(messages), track.get("final"))
        if wire:
            yield {"type": "wire", "messages": wire}


async def _openai_chat_steps(p: dict, model: str, messages: list[dict], opts: dict,
                             ctx: T.ToolContext | None, track: dict) -> AsyncIterator[dict]:
    url = p["base_url"].rstrip("/") + "/chat/completions"
    headers = auth_headers(p)
    msgs = list(messages)
    track["msgs"] = msgs   # el envoltorio lo lee al final para guardar lo que añadió el turno (meta.wire)
    local = p["base_url"].startswith(("http://127.0.0.1", "http://localhost"))
    max_tokens = max(int(opts.get("max_tokens") or 0), OPENAI_MIN_TOKENS)
    if local and opts.get("n_ctx"):  # nunca pedir más salida de la que cabe: lo demás es contexto para la conversación
        from .context import local_reply_tokens
        max_tokens = local_reply_tokens(int(opts["n_ctx"]), int(opts.get("max_tokens") or 2048))
    continuations = nudges = verifies = empties = thinking_retries = degen_retries = plan_nudges = effort_dropped = 0
    billing_seen: dict = {}
    reasoning_seen = False
    cjk_ok = any(_CJK.search(str(m.get("content") or "")) for m in messages if m.get("role") == "user")
    used_tools = False
    tail, after_length = "", False   # último carácter mostrado y si el paso anterior se cortó por longitud
    # Las herramientas se congelan al empezar: si cambiaran entre pasos (p. ej. al activarse un grupo), cambiaría
    # también el principio del prompt y la caché de prefijo dejaría de servir.
    tools_spec = ctx.openai_specs() if ctx else None
    announced = False  # aviso «Leyendo el contexto» una vez, antes de la primera palabra
    async with httpx.AsyncClient(timeout=httpx.Timeout(30, read=600), trust_env=not local) as c:
        limit = steps_for(ctx)
        step = 0
        extra = int(ctx.cfg.get("agent_auto_continue", 2) or 0) if ctx else 0
        while step < limit or extra > 0:
            if step >= limit:
                extra -= 1
                msgs.append({"role": "user", "content": "Continúa exactamente donde lo dejaste."})
                step = 0
            step += 1
            # Un paso nuevo (tras herramientas o un aviso) empieza párrafo; una continuación por longitud, no.
            sep_pending, after_length = bool(tail) and not after_length, False
            squeezed = False   # el recorte de emergencia se intenta una sola vez por paso
            track["final"] = None
            if local:
                # Historial de SOLO AÑADIR: lo ya enviado no se toca en cada paso (el servidor local, con memoria
                # híbrida/recurrente, releería todo). Los resultados enormes se recortan una vez al crearlos
                # (run_tool, result_limit); sólo el recorte de emergencia de abajo puede tocar pasos anteriores.
                n_ctx = int(opts.get("n_ctx") or 0)
                if n_ctx and used_tools and _prompt_estimate(msgs, tools_spec) > n_ctx * LOCAL_SQUEEZE_AT                         and _squeeze_openai(msgs, n_ctx, tools_spec, max_tokens):
                    yield {"type": "status", "text": "🗜 Recortando resultados antiguos para que quepa…"}
            else:
                _trim_openai(msgs, _budget(opts))
            body = {"model": model, "messages": msgs, "stream": True,
                    "temperature": opts.get("temperature"), "max_tokens": max_tokens,
                    "stream_options": {"include_usage": True}}
            body = {k: v for k, v in body.items() if v is not None}
            if not local and not effort_dropped:
                # P6 freno de razonamiento: los modelos de nube que «piensan» reciben un
                # esfuerzo acotado para no quemar cientos de miles de tokens razonando.
                effort = str(opts.get("reasoning_effort") or (ctx.cfg.get("reasoning_effort") if ctx else None)
                             or "").strip().lower()
                if effort in ("low", "medium", "high"):
                    body["reasoning_effort"] = effort
            if local:
                body["cache_prompt"] = True  # reutiliza el prefijo ya procesado: el turno siguiente no relee todo el prompt
                body["return_progress"] = True  # llama.cpp informa de cuánto lleva leído del prompt (barra de progreso)
                if not opts.get("thinking"):
                    body["chat_template_kwargs"] = {"enable_thinking": False}  # Qwen3 y similares: sin «pensar» (más rápido)
            if tools_spec is not None:
                body["tools"] = tools_spec
            _debug_request({"model": model, "messages": msgs, "tools": tools_spec})
            if local and not announced:  # si el motor no manda progreso, al menos se ve que está leyendo
                announced = True
                est = _prompt_estimate(msgs, tools_spec)
                what = _read_what(ctx)
                if est >= 4000:  # sólo cuando de verdad hay mucho que leer (no en cada mensaje)
                    yield {"type": "status", "text": (f"Leyendo {what}…" if what else
                                                      f"Leyendo el contexto (~{format(est, ',').replace(',', '.')} tokens)…")}
            content, calls, finish, details = "", {}, None, []
            usage_seen = None
            for attempt in range(3):
                last_check = 0
                try:
                    async with c.stream("POST", url, json=body, headers=headers) as r:
                        await _raise_for(r)
                        last_pct = -5          # el 0 % también se muestra: la barra aparece en cuanto empieza a leer
                        async for j in _sse(r):
                            pp = j.get("prompt_progress")
                            if pp and local:
                                todo = int(pp.get("total") or 0) - int(pp.get("cache") or 0)
                                done = int(pp.get("processed") or 0) - int(pp.get("cache") or 0)
                                pct = int(100 * done / todo) if todo > 0 else 100
                                if todo >= 512 and (pct >= last_pct + 5 or pct >= 100):   # sólo si hay mucho que leer
                                    last_pct = pct
                                    ev = {"type": "progress", "done": max(0, done), "total": todo,
                                          "ms": pp.get("time_ms")}
                                    what = _read_what(ctx)
                                    if what:
                                        ev["what"] = what   # «Leyendo 4 páginas web (5 k tokens)» en la barra
                                    yield ev
                            if j.get("error"):  # error a mitad de la respuesta
                                e = j["error"]
                                raise ProviderError(hint_for(str(e.get("message") if isinstance(e, dict) else e)))
                            if j.get("timings"):
                                t = j["timings"]
                                yield {"type": "stats", "tokens_per_second": t.get("predicted_per_second"),
                                       "prompt_tokens_per_second": t.get("prompt_per_second"),
                                       "tokens": t.get("predicted_n"), "prompt_tokens": t.get("prompt_n"),
                                       "prompt_ms": t.get("prompt_ms"), "predicted_ms": t.get("predicted_ms"),
                                       "cache_n": t.get("cache_n")}
                            elif j.get("usage"):
                                u = j["usage"]
                                yield {"type": "stats", "tokens": u.get("completion_tokens"),
                                       "prompt_tokens": u.get("prompt_tokens")}
                            u = j.get("usage") or {}
                            if u:
                                billed = _billed(u)
                                if billed:
                                    billing_seen.update(billed)
                            tin, tout = u.get("prompt_tokens"), u.get("completion_tokens")
                            if tin is None and j.get("timings"):
                                tin, tout = j["timings"].get("prompt_n"), j["timings"].get("predicted_n")
                            if tin is not None or tout is not None:
                                usage_seen = (tin or 0, tout or 0)
                            if not j.get("choices"):
                                continue
                            finish = j["choices"][0].get("finish_reason") or finish
                            delta = j["choices"][0].get("delta") or {}
                            if delta.get("reasoning_details"):
                                _merge_reasoning_details(details, delta["reasoning_details"])
                            if delta.get("reasoning_content") or delta.get("reasoning"):
                                reasoning_seen = True
                                yield {"type": "reasoning", "text": delta.get("reasoning_content") or delta.get("reasoning")}
                            if delta.get("content"):
                                if sep_pending and not tail.isspace():
                                    yield {"type": "content", "text": "\n\n"}
                                sep_pending = False
                                content += delta["content"]
                                tail = delta["content"][-1:] or tail
                                yield {"type": "content", "text": delta["content"]}
                                if len(content) - last_check >= 120:
                                    last_check = len(content)
                                    if degenerate(content, cjk_ok):
                                        raise Degenerate()
                            for tc in delta.get("tool_calls") or []:
                                slot = calls.setdefault(tc.get("index", 0), {"id": "", "name": "", "args": ""})
                                slot["id"] = tc.get("id") or slot["id"]
                                fn = tc.get("function") or {}
                                slot["name"] += fn.get("name") or ""
                                slot["args"] += fn.get("arguments") or ""
                    break
                except Degenerate:
                    yield {"type": "retract", "text": content}
                    yield {"type": "retract_reasoning"}
                    content, calls, finish = "", {}, None
                    if degen_retries < 1:
                        degen_retries += 1
                        body["temperature"] = 0.2
                        body["frequency_penalty"] = 0.4
                        yield {"type": "status", "text": "↪ La respuesta se descontroló (texto sin sentido); se repite…"}
                        continue
                    yield {"type": "content", "text": DEGEN_MSG}
                    return
                except (ProviderError, httpx.TransportError) as e:
                    if (isinstance(e, ProviderError) and body.get("reasoning_effort")
                            and not content and not calls
                            and re.search(r"reasoning|unsupported|unknown|not support|unexpected", str(e), re.I)):
                        # P6: este proveedor no admite ajustar el razonamiento; se retira y se reintenta sin él
                        effort_dropped = 1
                        del body["reasoning_effort"]
                        yield {"type": "status", "text": "↪ El proveedor no admite el freno de razonamiento; sigue sin él…"}
                        continue
                    smaller = cap_from_error(str(e), max_tokens) if isinstance(e, ProviderError) else None
                    if smaller and not content and not calls and attempt < 2:
                        max_tokens = body["max_tokens"] = smaller
                        yield {"type": "status", "text": f"↪ El proveedor limita la respuesta a {smaller} tokens; reintentando…"}
                        continue
                    if (local and not squeezed and isinstance(e, ProviderError) and is_context_error(str(e))
                            and not content and not calls and any(m.get("role") == "tool" for m in msgs)):
                        # El contexto local se llenó en pleno turno: se recorta de golpe y se repite el MISMO paso.
                        squeezed = True
                        if _squeeze_openai(msgs, int(opts.get("n_ctx") or 0), tools_spec, max_tokens, force=True):
                            yield {"type": "status", "text": "🗜 Recortando resultados antiguos para que quepa…"}
                            continue
                    if isinstance(e, httpx.TransportError) and (content or calls):
                        yield {"type": "finish", "reason": "dropped", "truncated": True}
                        yield {"type": "content", "text": "\n\n[⚠ Se perdió la conexión con el modelo y la respuesta quedó "
                                                          "incompleta. Pulsa «Continuar».]"}
                        return
                    raise
            if usage_seen:
                yield {"type": "usage", "input": usage_seen[0], "output": usage_seen[1], **billing_seen}
            billing_seen = {}
            if ctx and not calls and content:
                found, cleaned = extract_text_tool_calls(content, set(ctx.names()))
                if found:  # el modelo escribió la llamada como texto: se retira del chat y se ejecuta de verdad
                    yield {"type": "retract", "text": content}
                    if cleaned:
                        yield {"type": "content", "text": cleaned}
                    content = cleaned
                    calls = {i: {"id": "", "name": n, "args": a} for i, (n, a) in enumerate(found)}
                    finish = "tool_calls"
            track["final"] = content   # texto de este paso: si es el último, es la respuesta que se guarda en meta.wire
            if finish == "length" and not content.strip() and not calls and reasoning_seen:
                # Un modelo que razona agotó el límite pensando, sin escribir nada: pedir «continúa» lo haría
                # empezar a pensar otra vez. Se reintenta con más margen.
                bigger = min(max_tokens * 2, 32768 if not local else max_tokens)
                if bigger > max_tokens and thinking_retries < 2:
                    thinking_retries += 1
                    max_tokens = bigger
                    yield {"type": "status", "text": f"↪ El modelo gastó el límite pensando; reintento con más margen ({bigger} tokens)…"}
                    continue
                yield {"type": "content", "text": "⚠ El modelo agotó el límite de longitud razonando y no llegó a escribir "
                                                  "la respuesta. Sube «Máximo de tokens por respuesta» en Ajustes, pide algo "
                                                  "más concreto o usa un modelo sin razonamiento."}
                return
            if finish == "length" and continuations < MAX_CONTINUATIONS:
                # Cortada por longitud: las llamadas a medias no sirven; se pide que siga
                continuations += 1
                after_length = True
                yield {"type": "status", "text": "↪ La respuesta se cortó por longitud; continúa automáticamente…"}
                if content:
                    msgs.append({"role": "assistant", "content": content})
                msgs.append({"role": "user", "content": CONTINUE_MSG})
                continue
            if not calls:
                left = tool_left_to_user(content, ctx.names()) if ctx else None
                if left and nudges < MAX_NUDGES:
                    nudges += 1
                    yield {"type": "status", "text": f"↪ El modelo mencionó «{left}» en vez de usarla; se le pide que la use…"}
                    yield {"type": "retract", "text": content}
                    msgs.append({"role": "assistant", "content": content})
                    msgs.append({"role": "user", "content": TOOL_TO_USER_MSG.format(tool=left)})
                    continue
                if ctx and used_tools and nudges < MAX_NUDGES and announces_action(content):
                    nudges += 1
                    yield {"type": "status", "text": "↪ El modelo anunció un paso sin hacerlo; se le pide que continúe…"}
                    msgs.append({"role": "assistant", "content": content})
                    msgs.append({"role": "user", "content": NUDGE_MSG})
                    continue
                if not content.strip() and finish in ("stop", None) and empties < 1 and (used_tools or msgs):
                    empties += 1  # terminó sin escribir nada: se le pide una vez que responda
                    yield {"type": "status", "text": "↪ El modelo no respondió; se le pide que conteste…"}
                    if used_tools:
                        msgs.append({"role": "user", "content": EMPTY_MSG})
                    continue
                if not content.strip() and finish in ("stop", None):
                    yield {"type": "finish", "reason": "empty", "truncated": True}
                    yield {"type": "content", "text": EMPTY_NOTE}
                    return
                vmsg = verify_message(ctx) if verifies < 1 and finish in ("stop", None) else None
                if vmsg:
                    verifies += 1
                    yield {"type": "status", "text": "↪ Se pide comprobar los cambios antes de terminar…"}
                    msgs.append({"role": "assistant", "content": content or "(sin texto)"})
                    msgs.append({"role": "user", "content": vmsg})
                    continue
                if ctx and used_tools and plan_nudges < 1 and any(
                        t.get("status") != "completed" for t in ((getattr(ctx, "state", None) or {}).get("todos") or [])):
                    plan_nudges += 1
                    msgs.append({"role": "assistant", "content": content})
                    msgs.append({"role": "user", "content": "Quedan tareas del plan sin completar. Continúa o explica por qué paras."})
                    continue
                if nudges >= MAX_NUDGES and announces_action(content):
                    yield {"type": "content", "text": "\n\n[⚠ Me detuve tras anunciar acciones sin ejecutarlas. Di «continúa» para que siga.]"}
                note = FINISH_NOTES.get(finish or "")
                if finish is None and content:
                    note = FINISH_NOTES["dropped"]
                    finish = "dropped"
                if note:
                    yield {"type": "finish", "reason": finish, "truncated": True}
                    yield {"type": "content", "text": "\n\n" + note}
                return
            used_tools = True
            ordered = [calls[i] for i in sorted(calls)]
            assistant = {"role": "assistant", "content": content or None, "tool_calls": [
                {"id": k["id"] or f"call_{i}", "type": "function",
                 "function": {"name": k["name"], "arguments": k["args"] or "{}"}}
                for i, k in enumerate(ordered)]}
            if details:  # OpenRouter: devolver el razonamiento para que el modelo siga su hilo
                assistant["reasoning_details"] = details
            msgs.append(assistant)
            sinks: list[list[str]] = [[] for _ in ordered]
            async for ev in T.run_batch(ctx, [(k["name"], k["args"]) for k in ordered], sinks):
                yield ev
            for i, k in enumerate(ordered):
                msgs.append({"role": "tool", "tool_call_id": k["id"] or f"call_{i}", "content": sinks[i][0]})
            img = _pop_tool_image(ctx)
            if img:   # la captura del navegador va como imagen del turno siguiente (sólo si el modelo ve imágenes)
                media, b64 = img
                msgs.append({"role": "user", "content": [
                    {"type": "text", "text": "(Captura de pantalla del navegador)"},
                    {"type": "image_url", "image_url": {"url": f"data:{media};base64,{b64}"}}]})
            if ctx.abort_loop:
                yield {"type": "content", "text": "\n\n[Detenido: repetí la misma acción varias veces sin avanzar. "
                                                  "Dime cómo quieres que siga.]"}
                return
        yield {"type": "content", "text": limit_message(ctx)}


# --- Anthropic ---------------------------------------------------------------------
async def _anthropic_chat(p: dict, model: str, messages: list[dict], opts: dict,
                          ctx: T.ToolContext | None) -> AsyncIterator[dict]:
    url = p["base_url"].rstrip("/") + "/v1/messages"
    headers = {"x-api-key": p.get("api_key", ""), "anthropic-version": "2023-06-01"}
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    msgs = [{"role": m["role"], "content": _anthropic_content(m["content"])}
            for m in messages if m["role"] in ("user", "assistant")]
    continuations = nudges = verifies = plan_nudges = 0
    used_tools = False
    tail, after_length = "", False
    tools_spec = ctx.anthropic_specs() if ctx else None   # congeladas: mismas herramientas en cada paso (caché)
    async with httpx.AsyncClient(timeout=httpx.Timeout(30, read=600)) as c:
        limit = steps_for(ctx)
        step = 0
        extra = int(ctx.cfg.get("agent_auto_continue", 2) or 0) if ctx else 0
        while step < limit or extra > 0:
            if step >= limit:
                extra -= 1
                msgs.append({"role": "user", "content": "Continúa exactamente donde lo dejaste."})
                step = 0
            step += 1
            sep_pending, after_length = bool(tail) and not after_length, False
            _trim_anthropic(msgs, _budget(opts))
            # Los modelos actuales de Claude piensan antes de responder y ese razonamiento cuenta en
            # max_tokens: se deja margen suficiente. Tampoco admiten temperature (devuelven 400).
            body = {"model": model, "messages": msgs, "stream": True,
                    "max_tokens": max(int(opts.get("max_tokens") or 0), ANTHROPIC_MIN_TOKENS)}
            if system:
                body["system"] = system
            if tools_spec is not None:
                body["tools"] = tools_spec
            _debug_request({"model": model, "system": system, "messages": msgs, "tools": tools_spec})
            blocks: dict[int, dict] = {}
            stop_reason = None
            a_in = 0
            async with c.stream("POST", url, json=body, headers=headers) as r:
                await _raise_for(r)
                async for j in _sse(r):
                    t = j.get("type")
                    if t == "message_start":
                        u0 = (j.get("message") or {}).get("usage") or {}
                        a_in = (u0.get("input_tokens") or 0) + (u0.get("cache_read_input_tokens") or 0) \
                            + (u0.get("cache_creation_input_tokens") or 0)
                        continue
                    if t == "content_block_start":
                        b = dict(j["content_block"])
                        if b.get("type") == "tool_use":
                            b["_json"] = ""
                        blocks[j["index"]] = b
                    elif t == "content_block_delta":
                        d, b = j["delta"], blocks.get(j["index"])
                        if d["type"] == "text_delta":
                            if sep_pending and not tail.isspace():
                                yield {"type": "content", "text": "\n\n"}
                            sep_pending = False
                            b["text"] = b.get("text", "") + d["text"]
                            tail = d["text"][-1:] or tail
                            yield {"type": "content", "text": d["text"]}
                        elif d["type"] == "thinking_delta":
                            yield {"type": "reasoning", "text": d["thinking"]}
                        elif d["type"] == "input_json_delta":
                            b["_json"] += d["partial_json"]
                    elif t == "message_delta":
                        stop_reason = j.get("delta", {}).get("stop_reason")
                        if j.get("usage"):
                            yield {"type": "stats", "tokens": j["usage"].get("output_tokens"), "prompt_tokens": a_in or None}
                            yield {"type": "usage", "input": a_in, "output": j["usage"].get("output_tokens") or 0,
                                   **_billed(j["usage"])}
                    elif t == "error":
                        raise ProviderError(j.get("error", {}).get("message", "error"))
            uses = [b for _, b in sorted(blocks.items()) if b.get("type") == "tool_use"]
            text = "".join(b.get("text", "") for _, b in sorted(blocks.items()) if b.get("type") == "text")
            if stop_reason == "max_tokens" and continuations < MAX_CONTINUATIONS:
                continuations += 1
                after_length = True
                yield {"type": "status", "text": "↪ La respuesta se cortó por longitud; continúa automáticamente…"}
                if text:
                    msgs.append({"role": "assistant", "content": [{"type": "text", "text": text}]})
                msgs.append({"role": "user", "content": CONTINUE_MSG})
                continue
            if stop_reason != "tool_use" or not uses:
                if ctx and used_tools and nudges < MAX_NUDGES and announces_action(text):
                    nudges += 1
                    yield {"type": "status", "text": "↪ El modelo anunció un paso sin hacerlo; se le pide que continúe…"}
                    msgs.append({"role": "assistant", "content": [{"type": "text", "text": text}]})
                    msgs.append({"role": "user", "content": NUDGE_MSG})
                    continue
                vmsg = verify_message(ctx) if verifies < 1 and stop_reason in ("end_turn", None) else None
                if vmsg:
                    verifies += 1
                    yield {"type": "status", "text": "↪ Se pide comprobar los cambios antes de terminar…"}
                    msgs.append({"role": "assistant", "content": [{"type": "text", "text": text or "(sin texto)"}]})
                    msgs.append({"role": "user", "content": vmsg})
                    continue
                if ctx and used_tools and plan_nudges < 1 and any(
                        t.get("status") != "completed" for t in ((getattr(ctx, "state", None) or {}).get("todos") or [])):
                    plan_nudges += 1
                    msgs.append({"role": "assistant", "content": [{"type": "text", "text": text}]})
                    msgs.append({"role": "user", "content": "Quedan tareas del plan sin completar. Continúa o explica por qué paras."})
                    continue
                if nudges >= MAX_NUDGES and announces_action(text):
                    yield {"type": "content", "text": "\n\n[⚠ Me detuve tras anunciar acciones sin ejecutarlas. Di «continúa» para que siga.]"}
                note = FINISH_NOTES.get(stop_reason or "")
                if stop_reason is None and text:
                    stop_reason, note = "dropped", FINISH_NOTES["dropped"]
                if note:
                    yield {"type": "finish", "reason": stop_reason, "truncated": True}
                    yield {"type": "content", "text": "\n\n" + note}
                return
            used_tools = True
            assistant_content = []
            for _, b in sorted(blocks.items()):
                if b.get("type") == "text" and b.get("text"):
                    assistant_content.append({"type": "text", "text": b["text"]})
                elif b.get("type") == "tool_use":
                    try:
                        b["input"] = json.loads(b["_json"] or "{}")
                    except json.JSONDecodeError:
                        b["input"] = {}
                    assistant_content.append({"type": "tool_use", "id": b["id"], "name": b["name"], "input": b["input"]})
            msgs.append({"role": "assistant", "content": assistant_content})
            results = []
            sinks = [[] for _ in uses]
            async for ev in T.run_batch(ctx, [(b["name"], b["input"]) for b in uses], sinks):
                yield ev
            for b, sk in zip(uses, sinks):
                results.append({"type": "tool_result", "tool_use_id": b["id"], "content": sk[0]})
            img = _pop_tool_image(ctx)
            if img:   # la captura del navegador se adjunta al mismo mensaje de resultados
                media, b64 = img
                results.append({"type": "text", "text": "(Captura de pantalla del navegador)"})
                results.append({"type": "image", "source": {"type": "base64", "media_type": media, "data": b64}})
            msgs.append({"role": "user", "content": results})
            if ctx.abort_loop:
                yield {"type": "content", "text": "\n\n[Detenido: repetí la misma acción varias veces sin avanzar. "
                                                  "Dime cómo quieres que siga.]"}
                return
        yield {"type": "content", "text": limit_message(ctx)}


def chat_stream(p: dict, model: str, messages: list[dict], opts: dict,
                ctx: T.ToolContext | None = None) -> AsyncIterator[dict]:
    fn = _anthropic_chat if p["type"] == "anthropic" else _openai_chat
    return fn(p, model, messages, opts, ctx)


async def complete_messages(p: dict, model: str, messages: list[dict], max_tokens: int = 1024) -> str:
    """Respuesta completa (sin herramientas) a partir de una lista de mensajes."""
    text = ""
    async for ev in chat_stream(p, model, messages, {"max_tokens": max_tokens, "temperature": 0.3}):
        if ev["type"] == "content":
            text += ev["text"]
    text = re.sub(r"^\s*<think>.*?</think>", "", text, flags=re.S)  # modelos que piensan en el contenido
    return text.strip() or "(sin respuesta)"


async def complete(p: dict, model: str, prompt: str, max_tokens: int = 1024) -> str:
    """Respuesta completa a un único mensaje (para delegar subtareas al modelo local)."""
    return await complete_messages(p, model, [{"role": "user", "content": prompt}], max_tokens)
