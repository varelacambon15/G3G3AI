"""Equipo: G3 (el modelo del chat) dirige y delega trabajo en otros modelos con un papel concreto.

Ajuste «team»: {"enabled": bool, "show_claude": bool, "members": [{id, name, role, model, tools, timeout_min}]}
- model: «proveedor::modelo» o «local::local».
- tools: «none» (solo responde), «read» (leer archivos, buscar en la web y consultar el correo, sin modificar nada)
  o «mail» (como read, pero además puede buscar y leer el correo sin pedir permiso; nunca enviar).
- timeout_min: minutos máximos que puede tardar el miembro (1-30, 5 por defecto).
- fallback: cadena de respaldo opcional, lista de «proveedor::modelo»; si su modelo falla por cuota o no
  existe, se prueba cada uno en orden (nunca se salta al director por cuota).
- can_delegate: el miembro puede encargar trabajo a sus `delegates` (un subdirector). Sólo hay dos niveles:
  el director (el modelo del chat) → el miembro que delega → sus subordinados. Un subordinado no delega.
- delegates: nombres de los miembros en los que puede delegar. Si queda vacío, no delega.
"""
from __future__ import annotations

import re
import unicodedata
import uuid

MAX_MEMBERS = 8
TOOLS = ("none", "read", "mail")
MAX_DEPTH = 2          # director (0) → miembro que delega (1) → subordinado (2); el subordinado ya no delega
DEFAULT = {"enabled": False, "show_claude": True, "members": []}
DEFAULT_TIMEOUT = 5
MAX_TIMEOUT = 30
MAX_PATCHES = 20


def _timeout(value) -> int:
    try:
        n = int(float(value))
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT
    return max(1, min(MAX_TIMEOUT, n))


def _fallback(value) -> list[str]:
    """Cadena de respaldo de un miembro: lista de «proveedor::modelo». Acepta lista o string separado por comas."""
    items = value if isinstance(value, (list, tuple)) else [value]
    out = []
    for it in items:
        for part in str(it or "").split(","):
            s = part.strip()[:200]
            if s and "::" in s:
                out.append(s)
    return out


def clean(team) -> dict:
    """Valida y normaliza el equipo que llega de la interfaz."""
    if not isinstance(team, dict):
        raise ValueError("Equipo no válido")
    out = {"enabled": bool(team.get("enabled")), "show_claude": bool(team.get("show_claude", True)), "members": []}
    seen = set()
    for m in (team.get("members") or [])[:MAX_MEMBERS]:
        if not isinstance(m, dict):
            continue
        name = re.sub(r"\s+", " ", str(m.get("name") or "").strip())[:40]
        model = str(m.get("model") or "").strip()[:200]
        if not name or "::" not in model:
            raise ValueError(f"Cada miembro necesita nombre y modelo ({name or 'sin nombre'})")
        if name.lower() in seen:
            raise ValueError(f"Hay dos miembros llamados «{name}»")
        seen.add(name.lower())
        raw_del = m.get("delegates") or []
        if isinstance(raw_del, str):
            raw_del = raw_del.split(",")
        out["members"].append({"id": str(m.get("id") or uuid.uuid4().hex[:8])[:16], "name": name,
                               "role": str(m.get("role") or "").strip()[:600], "model": model,
                               "tools": m.get("tools") if m.get("tools") in TOOLS else "none",
                               "timeout_min": _timeout(m.get("timeout_min")),
                               "fallback": _fallback(m.get("fallback")),
                               "can_delegate": bool(m.get("can_delegate")),
                               "delegates": [str(x).strip()[:40] for x in raw_del if str(x).strip()][:MAX_MEMBERS],
                               "write_mode": "diff" if m.get("write_mode") == "diff" else "none"})
    # Los subordinados tienen que existir, no pueden ser uno mismo y no se repiten.
    names = {x["name"].lower() for x in out["members"]}
    for m in out["members"]:
        seen_d = set()
        m["delegates"] = [d for d in m["delegates"]
                          if d.lower() in names and d.lower() != m["name"].lower()
                          and not (d.lower() in seen_d or seen_d.add(d.lower()))]
        if not m["delegates"]:
            m["can_delegate"] = False
        if m["can_delegate"]:
            m["write_mode"] = "none"   # el que coordina y delega no escribe: reparte y consolida
    return out


MAX_TEAMS = 30


def clean_saved(t) -> dict:
    """Un equipo guardado (con nombre): mismos miembros que el general, sin interruptor de activado."""
    if not isinstance(t, dict):
        raise ValueError("Equipo no válido")
    name = re.sub(r"\s+", " ", str(t.get("name") or "").strip())[:60]
    if not name:
        raise ValueError("Ponle un nombre al equipo")
    base = clean({**t, "enabled": True})
    return {"id": re.sub(r"[^a-z0-9]", "", str(t.get("id") or "").lower())[:16] or uuid.uuid4().hex[:10],
            "name": name, "show_claude": base["show_claude"], "members": base["members"]}


def for_project(cfg_team: dict | None, saved: list | None, project: dict | None) -> dict | None:
    """Equipo que trabaja en una conversación: el que tenga asignado su proyecto, ninguno si el proyecto lo
    indica («none») o, si no, el equipo general cuando está activo."""
    tid = (project or {}).get("team_id") or ""
    if tid == "none":
        return None
    if tid:
        t = next((x for x in saved or [] if x.get("id") == tid), None)
        if t and t.get("members"):
            return {"enabled": True, "name": t["name"], "members": t["members"],
                    "show_claude": bool(t.get("show_claude", True))}
    g = cfg_team or {}
    return g if g.get("enabled") and g.get("members") else None


def _norm(s: str) -> str:
    """Texto comparable: sin mayúsculas, sin acentos y sin espacios sobrantes."""
    t = unicodedata.normalize("NFKD", str(s or ""))
    return re.sub(r"\s+", " ", "".join(c for c in t if not unicodedata.combining(c))).strip().lower()


def resolve_model(text: str, choices: list[str], preferred: list[str] | None = None) -> str | None:
    """«glm-5.3-flash», «OpenCode Go / glm-5.3-flash», «go::glm-5.3-flash» o «local» → «proveedor::modelo» de choices.

    Si el mismo modelo lo ofrecen varios proveedores, se prefiere uno de `preferred` (el activo con clave, los
    favoritos o el del director, en ese orden) y, si no, el primero de choices (que ya viene ordenado así)."""
    t = (text or "").strip()
    if not t:
        return None
    low = _norm(t)
    if low in ("local", "local::local", "modelo local"):
        return "local::local"
    by_low = {_norm(c): c for c in choices}
    if low in by_low:
        return by_low[low]
    tail = _norm(t).split("::")[-1].split("/")[-1].strip()
    same = [c for c in choices if _norm(c).split("::", 1)[-1] == tail
            or _norm(c).split("::", 1)[-1].split("/")[-1] == tail]
    if len(same) >= 1:
        pref = [p for p in (preferred or []) if p in same]
        return pref[0] if pref else same[0]
    near = [c for c in choices if tail and tail in _norm(c)]
    return near[0] if len(near) == 1 else None


def proposal(args: dict, choices: list[str], preferred: list[str] | None = None) -> tuple[dict | None, str | None]:
    """Valida la propuesta de equipo de la IA. (propuesta, error para que la IA la corrija).

    Los miembros con un modelo que no existe se quitan (y se avisa en `dropped`), en vez de rechazar la propuesta
    entera: el resto del equipo sigue siendo útil."""
    name = re.sub(r"\s+", " ", str(args.get("name") or "").strip())[:60]
    if not name:
        return None, "Falta el nombre del equipo (name)."
    members, dropped = [], []
    for m in (args.get("members") or [])[:MAX_MEMBERS]:
        if not isinstance(m, dict):
            continue
        model = resolve_model(str(m.get("model") or ""), choices, preferred)
        if not model:
            dropped.append(f"{m.get('name') or '?'} → «{m.get('model')}»")
            continue
        members.append({"id": uuid.uuid4().hex[:8], "name": re.sub(r"\s+", " ", str(m.get("name") or "Miembro").strip())[:40],
                        "role": str(m.get("role") or "").strip()[:600], "model": model,
                        "tools": ("read" if str(m.get("tools") or "") in ("read", "lectura", "leer")
                                  else "mail" if str(m.get("tools") or "") in ("mail", "correo")
                                  else "none"),
                        "why": str(m.get("why") or "").strip()[:200]})
    if not members:
        return None, ("Ningún miembro tiene un modelo disponible. Usa uno de esta lista (escríbelo tal cual): "
                      + ", ".join(choices[:10]))
    seen = set()
    for m in members:                                   # nombres únicos
        base, i = m["name"], 2
        while m["name"].lower() in seen:
            m["name"] = f"{base} {i}"
            i += 1
        seen.add(m["name"].lower())
    return {"id": uuid.uuid4().hex[:10], "name": name, "purpose": str(args.get("purpose") or "").strip()[:400],
            "director": str(args.get("director") or "").strip()[:300], "members": members,
            "dropped": dropped}, None


def find(team: dict, who: str) -> dict | None:
    """Miembro por id o nombre. Coincidencia exacta (sin mayúsculas ni acentos) antes que prefijo; una
    subcadena sólo cuenta si tiene 3 letras o más, para que «a» no case con cualquier miembro."""
    w = _norm(who)
    if not w:
        return None
    members = team.get("members", [])
    for m in members:
        if w in (_norm(m.get("id", "")), _norm(m["name"])):
            return m
    bare = re.sub(r"^(el|la|los|las|un|una)\s+", "", w)
    for m in members:
        if bare and bare == _norm(m["name"]):
            return m
    if len(w) < 3:
        return None
    pref = [m for m in members if _norm(m["name"]).startswith(bare)]
    if len(pref) == 1:
        return pref[0]
    near = [m for m in members if bare in _norm(m["name"]) or _norm(m["name"]) in bare]
    return near[0] if len(near) == 1 else None


def roster(team: dict) -> str:
    label = {"read": " [puede leer archivos, web y correo]", "mail": " [puede leer archivos, web y el correo]"}.get
    return "\n".join(f"- {m['name']} ({m['model'].split('::', 1)[-1]}): {m['role'] or 'sin papel definido'}"
                     + label(m["tools"], "")
                     + (" [coordina y delega en " + ", ".join(m["delegates"]) + "]"
                        if m.get("can_delegate") and m.get("delegates") else "")
                     for m in team.get("members", []))


def member_prompt(m: dict) -> str:
    tools = {"read": ("Puedes leer archivos, buscar en la web y consultar el correo del usuario, siempre en solo lectura "
                      "(no modificas nada)."),
             "mail": ("Puedes buscar y leer el correo del usuario sin pedir permiso, además de leer archivos y la web. "
                      "Sólo lectura: nunca envías, borras ni modificas correos.")}.get(m.get("tools") or "none", "")
    coord = ""
    if m.get("can_delegate") and m.get("delegates"):
        coord = ("Coordinas a otros miembros: " + ", ".join(f"«{d}»" for d in m["delegates"])
                 + ". Reparte el trabajo con team_delegate (puedes encargar varias tareas a la vez), revisa lo que te "
                 "devuelven y consolídalo. No hagas tú su trabajo. No puedes delegar en nadie más ni en el director. "
                 "Devuelve el informe en este formato exacto:\n"
                 "HECHO:\nPENDIENTE:\nRIESGOS:\nARCHIVOS:\nPRUEBAS:\nSIGUIENTE:\n")
    write_note = ""
    if m.get("write_mode") == "diff":
        write_note = ("Trabajas sobre una copia aislada del proyecto: crea y edita archivos ahí con tus herramientas. "
                      "Tus cambios NO se aplican solos: quedan como propuesta de diff que revisará el Director, "
                      "que decide si la aplica. No hagas commits ni pushes.\n")
    return (f"Eres «{m['name']}», miembro del equipo de G3. Tu papel: {m['role'] or 'ayudar en lo que se te pida'}.\n"
            + (tools + "\n" if tools else "")
            + (write_note if write_note else "")
            + (coord + "\n" if coord else "")
            + "El director del equipo te encarga una tarea concreta. Hazla bien y devuélvele un informe claro, breve y "
            "verificable (datos concretos, rutas, fuentes). Si algo no lo sabes o no lo pudiste comprobar, dilo. "
            "Escribe TODO tu texto en el idioma del usuario (el de la tarea), también las frases que acompañan a las "
            "herramientas. No hables con el usuario: tu respuesta la lee el director.")


# Frase corta para el progreso en vivo de un miembro («leyendo README.md»), que el chat muestra en su tarjeta.
TOOL_VERBS = {
    "read_file": "leyendo", "list_dir": "mirando la carpeta", "grep_files": "buscando", "search_files": "buscando",
    "web_search": "buscando en la web", "fetch_url": "leyendo una página", "mail_search": "buscando en el correo",
    "mail_read": "leyendo un correo", "compare_dirs": "comparando carpetas", "system_info": "mirando el equipo",
    "todo_write": "organizando el plan", "github": "consultando GitHub",
}


def tool_phrase(name: str, args_json) -> str:
    """Texto breve de lo que hace el miembro: «leyendo README.md», «buscando en la web “precio del cobre”»…"""
    import json
    verb = TOOL_VERBS.get(name, f"usando {name}")
    arg = ""
    try:
        a = json.loads(args_json) if isinstance(args_json, str) else (args_json or {})
    except (TypeError, ValueError):
        a = {}
    if isinstance(a, dict):
        for key in ("path", "query", "pattern", "url", "member", "id", "action"):
            if a.get(key) not in (None, ""):
                arg = str(a[key]).replace("\\", "/")
                if key in ("path", "url"):
                    arg = "/".join(arg.split("/")[-2:])
                break
    return (verb + (" " + arg if arg else "")).strip()[:120]
