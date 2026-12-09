# Fase 5 ejecutada en el sandbox (2026-12-10)

Rama `g3/fase5-sandbox` (local, sin empujar), sobre `91b1111` = `origin/g3/plantillas-a`.
Motivo: Sophos es política corporativa en el equipo Windows del usuario (no se puede desactivar ni excluir), así que la suite completa corrió en un sandbox Linux: 43 archivos, **40 OK · 3 FALLO diagnosticados · 0 truncados · 0 muertos**, 630 s en total (con la Fase 5 reanudable en `tests_fase5.tsv` y salidas por archivo en `tests_fase5_out/`).

## Parches aplicados durante la ejecución (commits locales, sin empujar)

| Parche | Commit | Qué arregla |
|---|---|---|
| P8 | `191985f` | `updater.py`: sin `os._exit(0)` bajo pytest y sondeo de PID sin matar en Windows. Era la causa probable de las muertes «silenciosas» del runner en el equipo del usuario. |
| P6 | `f53e7eb` | Freno de razonamiento (`reasoning_effort`, «low» por defecto) con degradación si el proveedor no lo admite. Venía sin commitear de la sesión cortada. |
| P9 | `7246a49` | **chat.js moría entero** al chocar `const fmtTok` (models-ui.js:761) con `function fmtTok` (chat.js:119) en scripts clásicos. Mataba `send`, `loadConversations`, `openConversation`… y con ello 5 archivos de test. El conflicto entró en `e688809` (Lote 22 A3). |
| P10 | `65eca9f` | El bloque del plan (`providers.py:1074/1212`) reventaba si el contexto no tenía `state` (`ToolContext.state=None` por defecto, o fakes). Bomba latente de P1–P5. |
| P11 | `038f9a5` | Un 4xx antes de arrancar (p. ej. adjunto inexistente) no devolvía el texto al cuadro en un chat **nuevo** (`here` exigía `live.conv`); el error sí se mostraba. |

## Los 3 FALLO restantes, con causa

1. **`test_app.py::test_hub_search_enriched` — entorno, no código.** `recommend()` reserva 4,0 GB fijos para el sistema y el sandbox tiene justo ~4 GB → `budget_gb = 0`. En cualquier equipo con ≥ 8 GB pasa. Nada que arreglar en el código.
2. **`test_lote13.py::test_stop_ends_in_done_without_generator_error` — artefacto del TestClient.** El TestClient entrega el cuerpo del stream en bloque al final (aquí: los 9 eventos llegaron a la vez a los 3,19 s), así que el stop llega siempre tarde y devuelve `ok:false`. **Verificado contra servidor uvicorn real: primer evento a 0,08 s, stop `{'ok': True}` en 0,00 s y cancelación limpia.** El producto funciona; el test necesitaría una variante con servidor real para poder pasar. Diagnósticos: `scripts/test_debug_stop.py` y `scripts/test_debug_stop_live.py` (fuera del repo).
3. **`test_lote22_a4_cache.py::test_pasos_de_herramientas_son_append_only` — hallazgo de producto real.** El escaneo de programas del PC (pc_apps) termina en segundo plano y, al terminar, la herramienta `run_app` y su sección del system prompt aparecen **a mitad de la conversación**: la 5.ª petición ya no empieza por los mensajes de la 4.ª (rompe el append-only entre turnos y la caché de prefijo de llama.cpp). Decisión de diseño pendiente del usuario: congelar el juego de herramientas por conversación, o asumir el coste de caché.

## Cruce con el estado de Windows (relevo del 09-12)

- Los 2 FALLO de Windows (`test_browser.py`, `test_lote14.py`) pasan aquí limpios.
- Las filas OK de Windows para `test_lote13.py` y `test_lote18.py` **no podían ser ciertas en esta rama**: con el choque de `fmtTok` (P9), los tests de UI de esos archivos no pueden pasar en ningún navegador. Eran filas rancias del `.tsv`.
- `test_app.py` en Windows era una anotación manual («209 passed, 5 skipped»), no una ejecución real.

## Pendiente

1. Decidir si se empuja `g3/fase5-sandbox` (P6+P8+P9+P10+P11) a origin — validados por esta suite.
2. Decidir el hallazgo de a4 (herramientas estables por conversación o no).
3. Opcional: variante con servidor real para el test del stop.
4. Fase 6 (tag `v0.49.0-pre`, Actions, updater) y Fase 7 (`HANDOFF.md`, memoria, mini-plan), según el plan del relevo.
