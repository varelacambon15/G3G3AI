"""Construcción del historial que se envía al modelo.

- Adjuntos: texto/documentos van como texto; imágenes y PDF escaneados como imágenes si el modelo
  ve imágenes, o como descripción hecha por un modelo con visión si no (p.ej. DeepSeek).
- Conversaciones largas: cuando no caben en el contexto, los mensajes antiguos se resumen
  automáticamente y se guarda el resumen (se ve en el chat como «🗜 resumida»).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from typing import AsyncIterator

from . import documents as D

CHARS_PER_TOKEN = 3.5
SYSTEM_OVERHEAD = 1800


def local_reply_tokens(n_ctx: int, max_tokens: int) -> int:
    """Tokens de respuesta que se piden a un modelo local: como mucho 1/4 del contexto (el resto es la conversación)."""
    return max(512, min(int(max_tokens or 2048), n_ctx // 4))  # instrucciones del sistema + herramientas (estimación)
IMAGE_TOKENS = 1000
MAX_LIVE_IMAGES = 6       # imágenes enviadas como imagen (las más recientes); el resto, como descripción
KEEP_RECENT = 6           # mensajes recientes que nunca se resumen
DESCRIBE_PROMPT = ("Describe con detalle esta imagen para alguien que no puede verla. Transcribe literalmente "
                   "todo el texto visible (incluidos números, tablas y rótulos). Sé preciso y no inventes.")
SUMMARY_PROMPT = ("Resume la conversación siguiente para poder continuarla sin el texto original. Conserva: "
                  "objetivo del usuario, decisiones tomadas, datos y cifras importantes, archivos, rutas y comandos "
                  "relevantes, y tareas pendientes. Escribe en el idioma de la conversación, en viñetas, "
                  "como máximo unas 400 palabras.")


# --- Memoria de trabajo del agente --------------------------------------------------------------
ACTIVITY_PER_MESSAGE = 2500   # caracteres máximos de registro por respuesta
_SKIP_TOOLS = {"todo_write", "memory_save", "memory_delete"}
_KEYS = ("path", "script", "command", "pattern", "query", "url", "game", "prompt")


def _short(v, n: int) -> str:
    v = " ".join(str(v).split())
    return v if len(v) <= n else v[: n - 1] + "…"


def _tool_line(name: str, args_json: str, result: str) -> str:
    try:
        a = json.loads(args_json or "{}")
        if not isinstance(a, dict):
            a = {}
    except json.JSONDecodeError:
        a = {}
    key = next((k for k in _KEYS if a.get(k)), None)
    arg = _short(a[key], 90) if key else ""
    if name == "edit_file":
        n_edits = len(a["edits"]) if isinstance(a.get("edits"), list) else 1
        arg += f" ({n_edits} cambio{'s' if n_edits != 1 else ''})"
    rows = [r for r in (result or "").splitlines() if r.strip()]
    first = _short(rows[0], 170) if rows else "(sin salida)"
    if name == "list_dir" and len(rows) > 1:  # qué había dentro es justo lo que interesa recordar
        names = []
        for r in rows[1:16]:
            r = r.strip()
            names.append(r[4:].strip() + "/" if r.startswith("[D] ") else r.split("  (")[0])
        first += " · " + ", ".join(names) + (" …" if len(rows) > 16 else "")
    # Para comandos interesa también el final de la salida (errores, resumen de pruebas…)
    if name == "run_command" and len(rows) > 2:
        first += " … " + _short(rows[-1], 120)
    return f"- {name}({arg}) → {first}"


def activity_note(meta: dict | None) -> str:
    """Registro compacto de lo que la IA hizo con herramientas en una respuesta, para que lo recuerde después."""
    meta = meta or {}
    lines, pending = [], {}
    for ev in meta.get("tools") or []:
        if ev.get("type") == "tool_call":
            pending[ev.get("name")] = ev.get("args", "")
        elif ev.get("type") == "tool_result":
            n = ev.get("name")
            if n in _SKIP_TOOLS:
                pending.pop(n, None)
                continue
            lines.append(_tool_line(n, pending.pop(n, ""), ev.get("result", "")))
    for f in meta.get("files") or []:
        lines.append(f"- entregado al usuario: {f}")
    for i in meta.get("images") or []:
        lines.append(f"- imagen generada: {i}")
    if not lines:
        return ""
    body = "\n".join(lines)
    if len(body) > ACTIVITY_PER_MESSAGE:
        body = body[:ACTIVITY_PER_MESSAGE] + "\n- … (registro recortado)"
    return f"\n\n<registro_de_herramientas>\n{body}\n</registro_de_herramientas>"


def wire_hash(content: str | None) -> str:
    """Huella del texto del mensaje del asistente al guardar `meta.wire`: si el texto se edita después, el wire ya no vale."""
    return hashlib.sha1((content or "").encode("utf-8", "replace")).hexdigest()[:16]


def valid_wire(m: dict) -> list[dict] | None:
    """Mensajes exactos (assistant con tool_calls, tool, texto final) que se enviaron en ese turno local, si siguen valiendo."""
    meta = m.get("meta") or {}
    wire = meta.get("wire")
    if not isinstance(wire, list) or not wire or meta.get("wire_hash") != wire_hash(m.get("content")):
        return None
    if not all(isinstance(w, dict) and w.get("role") in ("assistant", "tool", "user") for w in wire):
        return None
    return wire


def _expand(history: list[dict], wires: dict[int, list[dict]], start: int = 0) -> list[dict]:
    """Historial listo para enviar: donde un turno tiene `wire`, sus mensajes exactos sustituyen al texto + registro."""
    out: list[dict] = []
    for i, h in enumerate(history):
        w = wires.get(start + i)
        out.extend(dict(x) for x in w) if w else out.append(h)
    return out


def estimate_tokens(messages: list[dict]) -> int:
    total = 0
    for m in messages:
        if m.get("tool_calls"):
            total += len(json.dumps(m["tool_calls"], ensure_ascii=False)) / CHARS_PER_TOKEN
        c = m.get("content")
        if isinstance(c, list):
            for part in c:
                total += IMAGE_TOKENS if part.get("type") == "image_url" else len(part.get("text", "")) / CHARS_PER_TOKEN
        else:
            total += len(json.dumps(c, ensure_ascii=False)) / CHARS_PER_TOKEN
    return int(total)


def image_part(media: str, b64: str) -> dict:
    return {"type": "image_url", "image_url": {"url": f"data:{media};base64,{b64}"}}


class HistoryBuilder:
    def __init__(self, db, cfg, llama, provider_for, provider_available, complete_messages):
        self.db = db
        self.cfg = cfg
        self.llama = llama
        self.provider_for = provider_for
        self.available = provider_available
        self.complete = complete_messages

    # Visión ----------------------------------------------------------------------
    def supports_vision(self, pid: str) -> bool:
        if pid == "local":
            return bool(self.llama.vision)
        p = self.provider_for(pid)
        if "vision" in p and p["vision"] is not None and p["vision"] != "auto":
            return bool(p["vision"])
        base = (p.get("base_url") or "").lower()
        return not any(x in base for x in ("deepseek", "groq"))

    def describer(self) -> tuple[str, str] | None:
        """Modelo con visión para describir imágenes a modelos que no las ven."""
        spec = self.cfg["vision_fallback"] or ""
        if spec:
            pid, _, model = spec.partition("::")
            if self.available(pid) and self.supports_vision(pid):
                return pid, model or pid
        if self.llama.ready and self.llama.vision:
            return "local", "local"
        return None

    async def describe(self, media: str, b64: str) -> tuple[str, str]:
        d = self.describer()
        if not d:
            raise RuntimeError("El modelo elegido no ve imágenes y no hay ningún modelo con visión disponible. "
                               "Carga un modelo local con visión (p.ej. Gemma 3 4B + mmproj) o elige un modelo "
                               "de visión en Ajustes → Visión.")
        pid, model = d
        text = await self.complete(self.provider_for(pid), model,
                                   [{"role": "user", "content": [{"type": "text", "text": DESCRIBE_PROMPT},
                                                                 image_part(media, b64)]}], 1200)
        shown = self.llama.status()["model"] if pid == "local" else model
        return text, shown

    # Historial -------------------------------------------------------------------------
    async def build(self, conv: dict, pid: str, model: str, system: str, max_tokens: int,
                    force: bool = False, tools_tokens: int = 0) -> AsyncIterator[dict]:
        """`tools_tokens`: tamaño real de las definiciones de herramientas (`self.tools_tokens(pid, ctx)`); en local
        se descuenta del presupuesto. Los llamadores de server.py aún no lo pasan (0 = comportamiento anterior).
        Genera eventos para la interfaz y termina con {"type": "_history", "messages": [...]}."""
        vision = self.supports_vision(pid)
        local = pid == "local"
        msgs = conv["messages"]
        upto = conv.get("summary_upto") or 0
        # Imágenes que van «en vivo»: las de los mensajes más recientes
        live_budget = MAX_LIVE_IMAGES
        live_ids = set()
        for m in reversed(msgs):
            imgs = [a for a in ((m.get("meta") or {}).get("attachments") or []) if a.get("kind") in ("image", "pdf_scan")]
            if imgs and live_budget > 0 and m["id"] > upto:
                live_ids.add(m["id"])
                live_budget -= len(imgs)

        history, notes, wires = [], {}, {}
        for m in msgs:
            if m["id"] <= upto or m["role"] not in ("user", "assistant"):
                continue
            meta = m.get("meta") or {}
            text = meta.get("expanded") or m["content"]
            if local and m["role"] == "user" and meta.get("presearch_note"):
                text = (text or "") + meta["presearch_note"]   # la búsqueda previa que se envió con este mensaje, idéntica
            atts = [a for a in (meta.get("attachments") or []) if a.get("kind") in ("image", "pdf_scan")]
            if m["role"] != "user" or not atts:
                history.append({"role": m["role"], "content": text})
                if m["role"] == "assistant":
                    note = activity_note(meta)
                    if note:
                        notes[len(history) - 1] = note
                    wire = valid_wire(m) if local else None
                    if wire:   # modelo local: los mensajes exactos de ese turno (el prompt crece sólo por el final)
                        wires[len(history) - 1] = wire
                continue
            parts = [{"type": "text", "text": text or "(imagen adjunta)"}]
            descriptions = meta.setdefault("descriptions", {})
            changed = False
            for a in atts:
                path = Path(a["path"])
                live = vision and m["id"] in live_ids
                try:
                    images = []
                    if live or a["path"] not in descriptions:
                        images = D.pdf_page_images(path) if a["kind"] == "pdf_scan" else [D.image_data_url(path)]
                except (OSError, D.DocumentError) as e:
                    parts.append({"type": "text", "text": f"[No se pudo abrir {a['name']}: {e}]"})
                    continue
                if live:
                    parts += [image_part(mt, b) for mt, b in images]
                    continue
                if a["path"] not in descriptions:
                    if self.describer():
                        yield {"type": "status", "text": f"👁 Describiendo {a['name']}…"}
                        descs = []
                        for i, (mt, b) in enumerate(images, 1):
                            d, by = await self.describe(mt, b)
                            descs.append((f"Página {i}: " if len(images) > 1 else "") + d)
                        descriptions[a["path"]] = {"text": "\n".join(descs), "by": by}
                    else:
                        # Ningún modelo ve imágenes: al menos se lee su texto con OCR en este equipo
                        yield {"type": "status", "text": f"🔎 Leyendo el texto de {a['name']}…"}
                        from . import ocr
                        try:
                            t = await asyncio.to_thread(ocr.image_text, path) if a["kind"] == "image" else ""
                        except Exception:  # noqa: BLE001
                            t = ""
                        descriptions[a["path"]] = {
                            "text": t or "(no se encontró texto; el modelo elegido no ve imágenes: para describir la imagen "
                                         "usa un modelo con visión)",
                            "by": "OCR local, sólo el texto"}
                    changed = True
                d = descriptions[a["path"]]
                parts.append({"type": "text", "text": f"[Contenido de la imagen «{a['name']}» "
                                                      f"(descrito por {d['by']}):\n{d['text']}]"})
            if changed:
                self.db.update_message_meta(m["id"], meta)
            if all(p["type"] == "text" for p in parts):
                history.append({"role": "user", "content": "\n\n".join(p["text"] for p in parts)})
            else:
                history.append({"role": "user", "content": parts})

        # Memoria de trabajo: registro de las herramientas usadas en cada respuesta. La nota de cada mensaje
        # depende SÓLO de su metadata (recortada a ACTIVITY_PER_MESSAGE): si se recortara según cuántas notas
        # más nuevas hay, los mensajes antiguos cambiarían entre turno y turno y la caché de prefijo del
        # modelo local se perdería (el crecimiento total lo controla el resumen automático más abajo).
        for idx, note in notes.items():
            history[idx]["content"] = (history[idx]["content"] or "") + note

        # Resumen automático si no cabe
        # Modelo local: si el turno guardó los mensajes exactos que se enviaron (meta.wire), se reenvían tal cual en vez de
        # la nota compacta de arriba. Ese texto compacto sólo sirve para resumir.
        budget = self.budget(pid, max_tokens, tools_tokens)
        full = _expand(history, wires)
        sys_msg = [{"role": "system", "content": system}] if system else []
        summary_msg = ([{"role": "user", "content": f"[Resumen de la conversación anterior]\n{conv['summary']}"},
                        {"role": "assistant", "content": "Entendido, continúo a partir de ese resumen."}]
                       if conv.get("summary") else [])
        keep_n = 2 if force else KEEP_RECENT  # /compact: se resume todo salvo el último intercambio
        # Al compactar se baja de golpe (al 45 % en local, al 60 % en las APIs): si se bajara sólo un poco,
        # habría que volver a resumir en cada turno y cada resumen reescribe el principio del prompt.
        target = 0.45 if pid == "local" else 0.6
        if (force or estimate_tokens(sys_msg + summary_msg + full) > budget) and len(history) > keep_n:
            if local and not force:   # inevitable: se reescribe el principio del prompt y el servidor lo relee una vez
                yield {"type": "status", "text": "🗜 Reorganizando la conversación para que quepa (se relee una vez)…"}
            else:
                yield {"type": "status", "text": "🗜 Resumiendo la parte antigua de la conversación…"}
            kept_start = len(history) - keep_n
            kept = history[kept_start:]
            while len(kept) > 2 and estimate_tokens(sys_msg + _expand(kept, wires, kept_start)) > budget * target:
                kept = kept[2:]
                kept_start += 2
            old = history[:len(history) - len(kept)]
            transcript = "\n\n".join(
                f"{'USUARIO' if h['role'] == 'user' else 'ASISTENTE'}: "
                + (h["content"] if isinstance(h["content"], str)
                   else " ".join(p.get("text", "[imagen]") for p in h["content"]))
                for h in old)
            if conv.get("summary"):
                transcript = f"RESUMEN PREVIO:\n{conv['summary']}\n\n{transcript}"
            p = self.provider_for(pid)
            if pid == "local":  # el resumen lo hace el propio modelo local: que quepa en su contexto y sea breve
                max_chars, out_tokens = int(self.local_ctx() * 0.55 * CHARS_PER_TOKEN), 500
            else:
                max_chars, out_tokens = 400_000, 1500
            summary = await self.complete(p, model, [{"role": "system", "content": SUMMARY_PROMPT},
                                                     {"role": "user", "content": transcript[-max_chars:]}], out_tokens)
            # Último id de mensaje cubierto por el resumen
            visible = [m for m in msgs if m["id"] > upto and m["role"] in ("user", "assistant")]
            new_upto = visible[len(old) - 1]["id"]
            self.db.set_summary(conv["id"], summary, new_upto)
            conv["summary"], conv["summary_upto"] = summary, new_upto
            summary_msg = [{"role": "user", "content": f"[Resumen de la conversación anterior]\n{summary}"},
                           {"role": "assistant", "content": "Entendido, continúo a partir de ese resumen."}]
            full = _expand(kept, wires, kept_start)
            yield {"type": "compacted", "messages": len(old)}
        yield {"type": "_history", "messages": summary_msg + full}

    def usage(self, conv: dict, pid: str, max_tokens: int, system: str = "", ctx=None) -> dict:
        """Estimación rápida del contexto usado (sin describir imágenes): resumen + mensajes aún sin resumir +
        las definiciones de herramientas que se enviarán (pueden ser miles de tokens: antes no se contaban y el
        medidor decía «2.100» cuando la petición real gastaba 17.000). Es lo mismo que mira `build` para decidir
        si resume: prompt de sistema real + historial, contra el presupuesto. Antes se sumaba `max_tokens` al
        presupuesto y se usaba un overhead fijo de 1800: el indicador decía «21 %» justo en el turno en que se
        resumía, y con un modelo local pequeño mentía."""
        upto = conv.get("summary_upto") or 0
        msgs = [{"role": m["role"], "content": m["content"] or ""} for m in conv["messages"]
                if m["id"] > upto and m["role"] in ("user", "assistant")]
        if conv.get("summary"):
            msgs.append({"role": "user", "content": conv["summary"]})
        sys_msg = [{"role": "system", "content": system}] if system else []
        tools_tokens = self.tools_tokens(pid, ctx)
        used = max(estimate_tokens(sys_msg + msgs), estimate_tokens(msgs) + SYSTEM_OVERHEAD) + tools_tokens
        return {"used": int(used), "budget": int(self.budget(pid, max_tokens)),
                "summarized": bool(conv.get("summary"))}

    def tools_tokens(self, pid: str, ctx) -> int:
        """Tokens de las definiciones de herramientas que se enviarían con este contexto (0 si no hay)."""
        if ctx is None:
            return 0
        anthropic = False
        try:
            anthropic = (self.provider_for(pid) or {}).get("type") == "anthropic"
        except Exception:  # noqa: BLE001  proveedor desconocido: se estima con el formato OpenAI
            pass
        try:
            specs = ctx.anthropic_specs() if anthropic else ctx.openai_specs()
        except Exception:  # noqa: BLE001
            return 0
        return int(len(json.dumps(specs, ensure_ascii=False)) / CHARS_PER_TOKEN)

    def local_ctx(self) -> int:
        return int((self.llama.params or {}).get("ctx") or self.cfg["llama_ctx"] or 8192)

    def budget(self, pid: str, max_tokens: int, tools_tokens: int = 0) -> int:
        if pid == "local":
            # Antes se restaba el «Máx. tokens» entero (8192): con contextos de 5–17k el presupuesto salía negativo y se
            # resumía en cada turno. La respuesta local nunca pide más de 1/4 del contexto (ver providers).
            ctx = self.local_ctx()
            # Las definiciones de herramientas (miles de tokens) también ocupan contexto: se descuentan si se conocen.
            return max(1024, int(ctx * 0.9) - local_reply_tokens(ctx, max_tokens) - max(0, int(tools_tokens)))
        return int(self.cfg["context_budget"] or 60000)
