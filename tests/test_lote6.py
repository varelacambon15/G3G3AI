"""Lote 6: diálogos propios (sin prompt/confirm/alert nativos) y reglas de prompt y memoria."""
from __future__ import annotations

import re
from pathlib import Path

from g3g3ai.agent_prompt import AGENT_PROMPT, BASE_PROMPT
from g3g3ai.memory import SAVE_GUIDE

JS_DIR = Path(__file__).resolve().parent.parent / "g3g3ai" / "static" / "js"
# Llamadas nativas del navegador. Se excluye cualquier identificador propio (uiConfirm, uiAlert…).
NATIVE_DIALOG = re.compile(r"(?<![\w.])(prompt|confirm|alert)\s*\(")


def test_no_native_browser_dialogs_in_static_js():
    offenders: dict[str, str] = {}
    for path in sorted(JS_DIR.glob("*.js")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if NATIVE_DIALOG.search(line):
                offenders[path.name] = f"{number}: {line.strip()}"
    assert not offenders, offenders


def test_base_prompt_uses_user_language_for_every_visible_text():
    assert "Todo el texto visible" in BASE_PROMPT
    assert "inglés" in BASE_PROMPT


def test_agent_prompt_does_not_use_tools_for_simple_chat():
    assert "Charla simple" in AGENT_PROMPT
    assert "sin llamar a ninguna herramienta" in AGENT_PROMPT


def test_save_guide_asks_for_short_second_person_memories():
    assert "segunda persona" in SAVE_GUIDE
    assert "«Tu " in SAVE_GUIDE
    assert "usted" in SAVE_GUIDE
