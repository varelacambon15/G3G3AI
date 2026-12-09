"""Uso de tokens y coste estimado.

Los precios son ORIENTATIVOS (dólares por millón de tokens, entrada/salida) y cambian con el tiempo: se pueden
sobrescribir en Ajustes → «Precios por modelo» con líneas «modelo = entrada, salida». Los modelos locales cuestan 0.
Si un modelo de API no tiene precio, se cuentan sus tokens pero no se estima el coste.
"""
from __future__ import annotations

import calendar
import re
import time

# (patrón del nombre del modelo, entrada, salida) por millón de tokens. El primero que coincide gana.
DEFAULT_PRICES: list[tuple[str, float, float]] = [
    (r"claude.*haiku", 1.0, 5.0),
    (r"claude.*sonnet", 3.0, 15.0),
    (r"claude.*opus", 5.0, 25.0),
    (r"deepseek.*(reasoner|r1)", 0.55, 2.19),
    (r"deepseek", 0.27, 1.10),
    (r"gpt-?4o-?mini|gpt-?4\.1-?(mini|nano)|gpt-?5-?(mini|nano)", 0.25, 1.0),
    (r"gpt-?5|gpt-?4\.1|gpt-?4o", 2.0, 8.0),
    (r"gemini.*flash", 0.30, 2.5),
    (r"gemini.*pro", 1.25, 10.0),
]


def parse_prices(lines) -> dict[str, tuple[float, float]]:
    """«modelo = entrada, salida» (una por línea) → {modelo: (entrada, salida)}."""
    out = {}
    for ln in lines or []:
        m = re.match(r"\s*(.+?)\s*=\s*([\d.]+)\s*[,;/ ]\s*([\d.]+)\s*$", str(ln))
        if m:
            out[m.group(1).lower()] = (float(m.group(2)), float(m.group(3)))
    return out


KNOWN_PRICES: dict[tuple[str, str], tuple[float, float]] = {}   # los que publica el proveedor en su lista de modelos


def price_for(cfg, provider: str, model: str) -> tuple[float, float] | None:
    if provider in ("local", "ollama") or not model:
        return (0.0, 0.0)
    name = model.lower()
    custom = parse_prices(cfg["model_prices"])
    for key, pr in custom.items():
        if key in name:
            return pr
    if (provider, model) in KNOWN_PRICES:
        return KNOWN_PRICES[(provider, model)]
    for pat, pin, pout in DEFAULT_PRICES:
        if re.search(pat, name):
            return (pin, pout)
    return None


def cost_of(cfg, provider: str, model: str, tin: int, tout: int) -> float | None:
    pr = price_for(cfg, provider, model)
    if pr is None:
        return None
    return (tin * pr[0] + tout * pr[1]) / 1_000_000


def is_paid(cfg, provider: str, model: str = "") -> bool:
    """¿Este proveedor/modelo puede cobrar? Los locales, Ollama y los modelos `:free` no cuentan."""
    if provider in ("local", "ollama", "", "auto"):
        return provider == "auto"     # «auto» se resuelve después; se comprueba otra vez con el proveedor real
    if model and model.lower().endswith(":free"):
        return False
    pr = price_for(cfg, provider, model)
    return pr is None or pr[0] > 0 or pr[1] > 0


# --- Meses ---------------------------------------------------------------------------
def month_start(now: float | None = None) -> float:
    t = time.localtime(now or time.time())
    return time.mktime((t.tm_year, t.tm_mon, 1, 0, 0, 0, 0, 0, -1))


def month_key(now: float | None = None) -> str:
    return time.strftime("%Y-%m", time.localtime(now or time.time()))


def parse_month(month: str | None, now: float | None = None) -> tuple[str, float, float]:
    """«YYYY-MM» → (clave, inicio, fin). Vacío o inválido = mes actual."""
    now = now or time.time()
    t = time.localtime(now)
    y, m = t.tm_year, t.tm_mon
    if month:
        try:
            y, m = (int(x) for x in str(month).split("-")[:2])
            if not (1 <= m <= 12) or y < 1970:
                raise ValueError
        except (TypeError, ValueError):
            y, m = t.tm_year, t.tm_mon
    start = time.mktime((y, m, 1, 0, 0, 0, 0, 0, -1))
    days = calendar.monthrange(y, m)[1]
    end = time.mktime((y, m, days, 23, 59, 59, 0, 0, -1)) + 1
    return f"{y:04d}-{m:02d}", start, end


def prev_month(month: str) -> tuple[str, float, float]:
    y, m = (int(x) for x in month.split("-")[:2])
    y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    return parse_month(f"{y:04d}-{m:02d}")


def budget_limit(cfg) -> float:
    """Tope mensual: la clave nueva y, si está a 0, la antigua (compatibilidad)."""
    try:
        return float(cfg["budget_monthly"] or cfg["monthly_budget_usd"] or 0)
    except (TypeError, ValueError):
        return 0.0


def _days_in_month(month: str) -> list[str]:
    y, m = (int(x) for x in month.split("-")[:2])
    return [f"{d:02d}" for d in range(1, calendar.monthrange(y, m)[1] + 1)]


def _group(rows: list[dict], start: float, until: float, month: str) -> dict:
    models: dict[str, dict] = {}
    days = {d: {"date": d, "cost": 0.0, "calls": 0, "input": 0, "output": 0} for d in _days_in_month(month)}
    for r in rows:
        u = (r["meta"] or {}).get("usage")
        if not u:
            continue
        created = float(r.get("created") or 0)
        if created < start or created >= until:
            continue
        day = time.strftime("%d", time.localtime(created))
        d = days.get(day)
        if d is not None:
            d["calls"] += 1
            d["input"] += u.get("in", 0) or 0
            d["output"] += u.get("out", 0) or 0
            if u.get("cost") is not None:
                d["cost"] += u["cost"]
        key = f"{r['meta'].get('provider', '?')} · {r['meta'].get('model', '?')}"
        m = models.setdefault(key, {"input": 0, "output": 0, "cost": 0.0, "unpriced": False, "calls": 0,
                                    "allowance": 0.0, "list_cost": 0.0, "provider": r["meta"].get("provider")})
        m["allowance"] += u.get("allowance") or 0
        m["list_cost"] += u.get("list_cost") or 0
        m["input"] += u.get("in", 0) or 0
        m["output"] += u.get("out", 0) or 0
        m["calls"] += 1
        if u.get("cost") is None:
            m["unpriced"] = True
        else:
            m["cost"] += u["cost"]
    total = {"input": sum(m["input"] for m in models.values()), "output": sum(m["output"] for m in models.values()),
             "cost": sum(m["cost"] for m in models.values()),
             "allowance": sum(m["allowance"] for m in models.values()),
             "list_cost": sum(m["list_cost"] for m in models.values()),
             "calls": sum(m["calls"] for m in models.values())}
    by_provider: dict[str, dict] = {}
    for m in models.values():
        b = by_provider.setdefault(m["provider"] or "?", {"cost": 0.0, "allowance": 0.0, "list_cost": 0.0, "calls": 0})
        for k in ("cost", "allowance", "list_cost", "calls"):
            b[k] += m[k]
    return {"models": models, "total": total, "providers": by_provider, "days": list(days.values())}


def summary(db, cfg, since: float | None = None, until: float | None = None, month: str | None = None) -> dict:
    """Totales del mes (o desde `since`): total, por modelo, por proveedor, por día y mes anterior."""
    if month or since is None:
        key, start, end = parse_month(month)
    else:
        start = since
        end = until or (time.time() + 1)
        key = time.strftime("%Y-%m", time.localtime(start))
    until = end if until is None else until
    rows = db.assistant_usage(start)
    grouped = _group(rows, start, until, key)
    pkey, pstart, pend = prev_month(key)
    previous = _group(db.assistant_usage(pstart), pstart, pend, pkey)
    limit = budget_limit(cfg)
    cost = grouped["total"]["cost"]
    return {"since": start, "until": until, "month": key, "previous_month": pkey,
            "models": grouped["models"], "providers": grouped["providers"], "total": grouped["total"],
            "days": grouped["days"], "previous": previous["total"],
            "delta_pct": (round(100 * (cost - previous["total"]["cost"]) / previous["total"]["cost"])
                          if previous["total"]["cost"] else None),
            "budget": limit, "budget_pct": round(100 * cost / limit) if limit else None,
            "budget_hard_stop": bool(cfg["budget_hard_stop"]),
            "override": cfg["budget_override_month"] == month_key(),
            "blocked": bool(limit and cfg["budget_hard_stop"] and cost >= limit
                            and cfg["budget_override_month"] != month_key())}


def spent_this_month(db, cfg) -> float:
    return summary(db, cfg)["total"]["cost"]


def budget_block(cfg, db, provider: str, model: str = "") -> dict:
    """¿Debe pararse esta petición por el tope mensual? Devuelve {blocked, message, ...}."""
    limit = budget_limit(cfg)
    if not limit or not cfg["budget_hard_stop"]:
        return {"blocked": False, "limit": limit, "spent": 0.0}
    if cfg["budget_override_month"] == month_key():
        return {"blocked": False, "limit": limit, "spent": 0.0, "override": True}
    if not is_paid(cfg, provider, model):
        return {"blocked": False, "limit": limit, "spent": 0.0, "free": True}
    spent = spent_this_month(db, cfg)
    blocked = spent >= limit
    return {"blocked": blocked, "limit": limit, "spent": spent,
            "message": (f"Has llegado al tope mensual de gasto ({spent:.2f} de {limit:.2f}). "
                        "Las peticiones a proveedores de pago están paradas; los modelos locales y gratuitos "
                        "siguen funcionando.") if blocked else ""}


def check_thresholds(cfg, db) -> list[int]:
    """Avisos al 80 % y al 100 % del tope: devuelve los umbrales nuevos (una vez por umbral y mes)."""
    limit = budget_limit(cfg)
    if not limit:
        return []
    key = month_key()
    pct = 100 * spent_this_month(db, cfg) / limit
    state = cfg["budget_notices"] or {}
    if state.get("month") != key:
        state = {"month": key, "done": []}
    done = list(state.get("done") or [])
    new = [t for t in (80, 100) if pct >= t and t not in done]
    if new:
        state["done"] = sorted(set(done + new))
        cfg.set("budget_notices", state)
    return new


def set_override(cfg) -> str:
    """«Seguir este mes de todos modos»: el tope duro no se aplica hasta el mes siguiente."""
    key = month_key()
    cfg.set("budget_override_month", key)
    return key
