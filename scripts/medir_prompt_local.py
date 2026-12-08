"""Mide el prompt de un chat nuevo con modelo local (encargo 7 de docs/ENCARGOS_G3.md).

Monta el mismo prompt que monta `chat_turn` (server.py) para un «Hola» en un chat nuevo local:
- el sistema: `ctx.system_hint()` (agent_prompt.py + entorno + citas; los perfiles de profiles.py);
- las herramientas: `ctx.openai_specs()` con `fixed_tools` activo (el conjunto completo, sin recortes).

Imprime los caracteres por bloque —sistema (por secciones) y cada herramienta— y el total, con una
estimación de tokens (~4 caracteres por token), para decidir qué acortar. No cambia nada: sólo mide
(no guarda la configuración ni ejecuta herramientas; sólo lee).

Uso:
    .venv\\Scripts\\python scripts\\medir_prompt_local.py            # perfil del ajuste agent_profile
    .venv\\Scripts\\python scripts\\medir_prompt_local.py --perfil small
    .venv\\Scripts\\python scripts\\medir_prompt_local.py --todo     # añade memoria, correo y MCP si están
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main() -> int:
    ap = argparse.ArgumentParser(description="Mide el prompt local de un chat nuevo (sólo lectura).")
    ap.add_argument("--perfil", default="", help="small | standard | full (vacío = el ajuste agent_profile)")
    ap.add_argument("--todo", action="store_true", help="incluir memoria, correo y MCP si están configurados")
    args = ap.parse_args()

    from g3g3ai.config import Config
    from g3g3ai.files import Files
    from g3g3ai import profiles
    from g3g3ai.tools import ToolContext

    cfg_dir = os.environ.get("G3G3AI_CONFIG_DIR") or str(Path.home() / ".g3g3ai" / "cfg")
    cfg = Config(Path(cfg_dir) / "config.json")   # sólo lectura: este script no guarda nada

    ctx = ToolContext(Files(cfg), cfg, None, agent=True, web=None, memory=None, source=None,
                      state={}, perm_mode="normal")
    ctx.compact_specs = True          # igual que el chat con modelos locales
    ctx.fixed_tools = True            # el conjunto fijo (sin recortes de _relevant)
    ctx.plan_in_system = False
    perfil = args.perfil or (cfg["agent_profile"] or "auto")
    ctx.profile = profiles.profile_for("local", "local", True, perfil)
    if args.todo:
        try:
            from g3g3ai.mail import MailIndex
            if cfg["mail_enabled"]:
                ctx.mail = MailIndex(cfg)
        except Exception as e:  # noqa: BLE001
            print(f"(correo no disponible: {e})")
        try:
            from g3g3ai.memory import Memory
            ctx.memory = Memory(cfg)
        except Exception as e:  # noqa: BLE001
            print(f"(memoria no disponible: {e})")

    system = ctx.system_hint()
    specs = ctx.openai_specs()
    tools_json = json.dumps([s["function"] for s in specs], ensure_ascii=False)

    print(f"Perfil: {perfil} · herramientas: {len(specs)}\n")
    print("== SISTEMA (por secciones) ==")
    for bloque in system.split("\n\n"):
        if bloque.strip():
            print(f"  {len(bloque):>6} car  · {bloque.strip().splitlines()[0][:76]}")
    print(f"  {len(system):>6} car  TOTAL del sistema (~{len(system) // 4:,} tokens)".replace(",", "."))
    print("\n== HERRAMIENTAS (nombre + descripción + esquema) ==")
    filas = []
    for s in specs:
        f = s["function"]
        car = len(f["name"]) + len(f.get("description") or "") + len(json.dumps(f.get("parameters") or {}, ensure_ascii=False))
        filas.append((car, f["name"], (f.get("description") or "").splitlines()[0][:64]))
    for car, nombre, desc in sorted(filas, reverse=True):
        print(f"  {car:>6} car  · {nombre:<24} {desc}")
    print(f"  {sum(c for c, _, _ in filas):>6} car  en las herramientas (~{sum(c for c, _, _ in filas) // 4:,} tokens)".replace(",", "."))
    total = len(system) + len(tools_json)
    print(f"\n== TOTAL del pre-lectura local: {total:,} caracteres (~{total // 4:,} tokens) ==".replace(",", "."))
    return 0


if __name__ == "__main__":
    sys.exit(main())
