# Relevo — misión de recuperación y release (2026-12-09, 17:00)

Rama `g3/plantillas-a` · commit de trabajo `6ac533c` (ya en origin) · ningún runner en marcha.
Todo lo de aquí está re-verificado en disco tras el corte de sesión; nada sale de memoria de la conversación.

## 1. Estado de las 7 fases
| Fase | Estado | Evidencia en disco |
|---|---|---|
| 1 · Parches P1–P5 | Hecha | `providers.py`: `MAX_NUDGES = 4` (33), bucles `while step < limit or extra > 0` con `agent_auto_continue` (849, 1117), `retract_reasoning` (962), bloque del plan (1058, 1196) y aviso de parada (1064, 1202) antes del `return`. `server.py`: P1 (3183-3185) y rama `retract_reasoning` (3680). `config.py`: `agent_auto_continue: 2` (234). |
| 2 · Saneo | Hecha | Sin `CHAIN_ERR`/`OUTER_ERR` en `g3g3ai/`. `fallback` pasa por `team._fallback` (team.py:33) y por la lista de claves al guardar un equipo propuesto (server.py:1890). `compileall` y `node --check` de los 8 scripts en verde. `test_lote30_failover.py` importa `ProviderError` dentro del test (17) y comprueba `calls` (62, 79). |
| 3 · Tests dirigidos | Verde, con reserva | La fila de `test_app.py` en `tests_fase5.tsv` es una anotación manual («209 passed, 5 skipped»): no hay salida guardada. Los otros 5 archivos del bloque los repetirá la Fase 5. |
| 4 · Commit y push | Hecha | `6ac533c` = HEAD = `origin/g3/plantillas-a`; 20 archivos. Ningún archivo trackeado está modificado. |
| 5 · Suite completa | Parada en el archivo 15 de 43 | Ver §2 y §3. |
| 6 · Release | Sin empezar | Versión 0.49.0 ya en `g3g3ai/__init__.py` y `android/app/build.gradle` (versionCode 21). Último tag: `v0.48.3-pre`. |
| 7 · Cierre | Parcial | Sólo este relevo. `docs/HANDOFF.md`, memoria y mini-plan pendientes. |

## 2. Fase 5: punto exacto
- 43 archivos (sin `test_ui.py`): 11 con fila OK · 2 con fila FALLO · 30 por correr.
- FALLO sin diagnosticar: `test_browser.py` (1 failed in 0.87s) y `test_lote14.py` (1 failed, 13 passed). No quedó su salida en `tests_fase5_out\`, así que el motivo no está en disco.
- Se repetirán solos: `test_lote15.py` (fila «OK ......» sin resumen, 6 de sus 25 tests) y `test_lote20.py` (empezó, salida de 1 byte, murió sin fila). Los otros 29 nunca arrancaron.
- No existen `tests_fase5.pid` ni `tests_fase5.done`; cero procesos python a las 16:55.

## 3. Causa de las muertes del runner
- **Antivirus Sophos** (visore de eventos, Application, «Sophos System Protection», id 42): 15:05:46 «python.exe belongs to virus/spyware Impact_9b (T1486)»; 15:05:47 «tests\test_lote15.py» y «run_fase5.py» belong to «Cleanup_3e (T1218.010)». El evento nombra el mismo archivo que quedó con la fila a medias. El registro no dice «proceso terminado»: causa muy probable, no probada.
- **La muerte en `test_lote20.py` (≈15:12): causa no determinada.** Evidencia: murió durante su 2º test (carga de modelos locales), según se vio en la sesión y sin poder re-confirmarse desde disco (la salida guardada tiene 1 byte); sin `.done`, sin fila en el `.tsv`, sin traza en el log; Sophos no registró nada a esa hora. Nada en `tests/` mata procesos y los `taskkill` de `g3g3ai/` apuntan a los PID de sus propios hijos.
- **Antecedente (`test_lote15.py`, 15:05):** exit 0 sin resumen con la fila a medias, y `tests/test_lote15.py` apareció modificado y hubo que restaurarlo con `git checkout`. Junto con lo anterior sugiere código de la app que hace `os._exit(0)` o limpieza de procesos dentro de pytest (por comprobar en el forense a fondo).
- A las 15:17:23 el equipo entró en espera por la tapeta (System, Kernel-Power 506). Un runner no sobrevive a eso.

## 4. Relanzada (desde `C:\Github\G3G3AI`; nunca dos runners a la vez; equipo despierto)
1. `.venv\Scripts\python.exe run_fase5.py --start` — lanza el runner desconectado con los 30 pendientes; se reanuda solo desde `tests_fase5.tsv` y salta `test_ui.py`.
2. `.venv\Scripts\python.exe run_fase5.py --wait 1380` — espera y muestra la tabla con «NO VERDE: …». Si el runner murió, repetir el paso 1.
3. Al terminar: `.venv\Scripts\python.exe run_fase5.py --start test_browser.py test_lote14.py` (los FALLO no se repiten solos) y leer `tests_fase5_out\`.
4. Opcional, para una pasada real de `test_app.py`: `run_fase5.py --start test_app.py`.

## 5. Mini-plan
1. Decidir sobre Sophos (excluir el repo del análisis o revisar su cuarentena: lo decide el usuario) → terminar la Fase 5, verde o con skips justificados y nota en `docs/HANDOFF.md`.
2. Fase 6: tag `v0.49.0-pre` sobre `g3/plantillas-a`, push, vigilar Actions (`runs`/`job_log`), comprobar que el updater la detecta.
3. Fase 7: `HANDOFF.md`, memoria, todos, mini-plan; esperar al usuario.

## Sin trackear y fuera del commit (sólo en este equipo)
`run_fase5.py`, `tests_fase5.tsv`, `tests_fase5_log.txt`, `tests_fase5_out\` (herramienta de la Fase 5) · `g3_planB_parches.py`, `tests_app2.txt`, `tests_app3.txt`, `tests_gh.txt`, `tests_log.txt` (descartables).
