# Relevo para Claude — G3 (09/12/2026)

Documento para que **Claude continúe el desarrollo de G3 en ESTA máquina**. Sustituye, para este
equipo, a `docs/RELEVO_OPUS.md` (que sigue siendo válido como contexto histórico, pero apunta a
rutas y ramas de la máquina anterior). Es autosuficiente: léelo entero antes de tocar nada.

## 0. Primeros pasos (10 minutos)

1. Abre `C:\Github\G3G3AI` (rama actual `g3/plantillas-a`).
2. Lee, en este orden: `CLAUDE.md`, `AGENTS.md` (fuente única de instrucciones), `G3G3AI.md`
   (guía de ciclo completo), la cola de `docs/HANDOFF.md` y `docs/ENCARGOS_G3.md` (encargos 22 a 32).
3. Comprueba el estado: `git status --short` (debe estar limpio) y `git log --oneline -8`.
4. Saluda al usuario en español, di qué vas a hacer primero y empieza por la sección 3.

## 1. Diferencias con la máquina anterior (IMPORTANTES)

El relevo anterior (`RELEVO_OPUS.md`, 08/12) se escribió en otro equipo. Aquí:

| Antes (máquina vieja) | Ahora (esta máquina) |
|---|---|
| Repo en `C:\Github\G3G3AI-ccr-0ee08766-rvyi3x` | Repo en `C:\Github\G3G3AI` |
| Usuario `varel` | Usuario `avarela` |
| Rama de trabajo `feat/opencode-integration` | Rama actual `g3/plantillas-a` (= aquélla + commit 90b5d60) |
| `.venv` montada, `gh`, `opencode` CLI instalados | **NADA de eso está instalado aquí todavía** |

**Entorno de esta máquina (verificado el 09/12/2026):**
- Windows 11, Python 3.12.10 (invocar con `py -3`, NO con `python -c "..."` anidado: ver trampas).
- Git 2.56.1, credenciales de push al remoto `varelacambon15/G3G3AI` **funcionando** (probado con dry-run).
- **Falta por instalar** (preguntar al usuario antes de instalar nada):
  1. `.venv` + `pip install -r requirements.txt pytest playwright` + `playwright install chromium`.
     Sin esto NO se pueden pasar las pruebas; `AGENTS.md` prohíbe dar un cambio por bueno sin pytest.
     La batería completa: ~590 tests, ≈30 min.
  2. `gh` (GitHub CLI) autenticado — necesario para ver el CI y publicar releases.
  3. Claude Code con sesión iniciada (lo hace el usuario con su cuenta).
  4. `opencode` CLI **si** se quiere repetir el flujo de workers GLM de la máquina anterior.
     Alternativa ya disponible sin instalar nada: usar G3 mismo como orquestador
     (`team_delegate` a GLM-5.3-flash) desde la app instalada en `C:\Programas\G3`.

## 2. Estado real del código (09/12/2026)

- Rama `g3/plantillas-a` = `feat/opencode-integration` + 1 commit propio:
  - `90b5d60` **Plantillas de tareas programadas en el servidor (paso A de 3)**:
    `g3g3ai/task_templates.py` (plantillas incluidas de solo lectura en `automation_templates/` +
    plantillas de usuario con CRUD en `DATA_DIR/task_templates/`, validación y `fill()` con
    `{{variable}}`), 5 plantillas JSON incluidas, endpoints en `server.py`
    (GET/POST/DELETE `/api/task-templates`, POST `/api/task-templates/{tid}/fill`) y
    `tests/test_lote28_plantillas.py` (231 líneas).
- **Los pasos B y C NO están documentados en ningún sitio.** El commit solo dice «paso A de 3».
  Por el código se deduce (deducción, no diseño escrito: confirmar con el usuario):
  - **Paso B (probable): interfaz** — galería/panel de plantillas en `static/` (listar, rellenar
    campos `{{...}}`, crear la tarea programada desde la plantilla). El paso A no tocó `static/`.
  - **Paso C (probable): sincronización** de plantillas de usuario entre dispositivos
    (tombstones en `db.py`, como ya hace `prompts.py`), y/o endpoint «crear tarea desde plantilla».
  - Si el agente anterior dejó el diseño de B/C en algún sitio (papel, otro chat), pedírselo al
    usuario ANTES de programar. Si no, diseñarlo corto, enseñárselo al usuario y delegarlo.
- Pruebas del paso A: NO se han podido ejecutar en esta máquina (no hay `.venv`). Primera tarea
  práctica recomendada: montar el entorno (sección 1) y pasar `py -3 -m pytest -q tests/test_lote28_plantillas.py`.

## 3. Pendiente, en orden de prioridad

1. **Montar el entorno** (sección 1) y pasar la batería completa. Nada de confiar en código sin pruebas.
2. **Aclarar y documentar los pasos B y C** de plantillas (sección 2) y hacerlos.
3. **Datos que espera el usuario** (de `RELEVO_OPUS.md` §3.1, siguen pendientes): MTP de Qwen4
   (que pulse «Acelerar con MTP» y diga las dos cifras), arranque de DSpark de Inkling,
   archivado semanal de correo (rutas/remitentes/ejemplos de nombres para el encargo 27).
4. **Encargos pequeños 22-28** (delegables a GLM flash): ver `RELEVO_OPUS.md` §3.3, orden incluido.
5. **Encargos 31 (git y modo programar) y 32 (equipo por niveles)**: ver `RELEVO_OPUS.md` §3.2.
6. **Hoja de ruta de fondo**: `docs/PLAN.md` (lotes 23, 25, 26, 27 Android, 24, auditoría, estable).

## 4. Proveedores de IA: lo ya verificado (NO re-investigar)

Investigación cerrada la semana del 02-09/12/2026 por G3 con el usuario (ver memoria del proyecto):

- **Encargo 30 (Claude como proveedor de G3): la vía de suscripción directa está descartada.**
  Los términos de Anthropic NO permiten usar la suscripción desde aplicaciones de terceros.
  La API con clave (proveedor `anthropic`, que ya existe en G3) no cambia.
- **Decisión del usuario (regla dura): NADA de pago por uso** (OpenRouter, APIs de consumo).
  Solo suscripciones de cuota plana, con paro seco al agotarse (mejor que facturas variables).
- **El proveedor plano compatible verificado es Command Code (Langbase)**: su Provider API
  (`https://api.commandcode.ai/provider/v1`, OpenAI y Anthropic compatible, 116 modelos listados)
  está hecha por contrato para usarse desde agentes externos ("use any agent, anywhere").
  GOAT 10 USD/mes (pozo 100 USD; ventanas 20/5 h, 50/semana), Pro 20 USD/mes (pozo 110; 22/5 h,
  55/semana). Techos por modelo dentro del pozo; créditos bonus revocables (lo garantizado es 1:1);
  sin reembolso salvo retracto 14 días UE; cancelar 24 h antes de renovar. El usuario aún no lo
  ha contratado (a 09/12 sigue con OpenCode Go, que se agota a mitad de mes y le deja tirado).
- **Descartados para G3 por sus términos** (solo uso interactivo en herramientas de coding):
  Alibaba Token Plan, GLM Coding Plan, Kimi Plus. Pueden usarse por el usuario dentro de
  OpenCode/Claude Code, no como backend de G3.
- Arquitectura preferida del usuario: **director potente (GLM-5.3 / Qwen3.8-Max) + pool de
  obreros ágiles (GLM-5.3-flash, hy4-flash, mimo, deepseek flash)** con suelo gratis de Z.ai
  para no quedarse nunca a cero. Encargo 32 encaja con esto.

## 5. Mecánica adaptada a esta máquina

- **Pruebas:** una vez montada la `.venv`: `.venv\Scripts\python -m pytest -q -p no:cacheprovider tests`
  (≈30 min, en segundo plano con salida a archivo). Mientras no la haya: `py -3 -m pytest -q tests`.
- **Workers:** si se instala `opencode`, vale todo el flujo de `RELEVO_OPUS.md` §4 (cerrar stdin con
  `< /dev/null`, un worker a la vez, leer el `.log` y el `git diff` siempre). Si no, delegar con G3
  (`team_delegate`, modelo glm-5.3-flash) encargos autocontenidos de `docs/ENCARGOS_G3.md`.
- **Publicar:** subir `__version__` en `g3g3ai/__init__.py` y `AppVersion` en `packaging/g3-setup.iss`,
  entrada en `docs/HANDOFF.md`, batería completa en verde, commit de archivos concretos (nunca `git add -A`),
  tag `vX.Y.Z-pre`, push, y release por CI (`gh` o la herramienta `github` de G3). Ver `G3G3AI.md`.
- **Trampas que siguen vigentes** (de `G3G3AI.md` y `RELEVO_OPUS.md` §4): comillas de `python -c` en
  Windows; CI prueba en Linux (proteger asserts de Windows con `sys.platform`); el job `release`
  publica aunque falle `macos`; prueba intermitente `test_conversacion_600_mensajes...` (rerun si
  falla solo esa); los 8 JS de `static/` comparten ámbito global (`node --check` tras editar);
  Java Android: variables finales en lambdas; modelos prohibidos `iceman*` y `muse-spark*`.

## 6. Permisos y seguridad (sin cambios)

- Los de `RELEVO_OPUS.md` §1: commit/push/prerelease sin preguntar SOLO con pruebas en verde
  (confirmar con el usuario que aquí se mantienen); borrados masivos, `reset --hard`, dependencias
  y secretos, siempre preguntando. La IA nunca ve claves; `config.json` no se lee.
- Reglas de `AGENTS.md` §Reglas de trabajo: rama propia por tema, archivos mínimos, README al día
  si cambia algo visible, `docs/HANDOFF.md` al terminar cada sesión.

## 7. Al terminar cada sesión

1. Actualiza `docs/HANDOFF.md` (entrada nueva arriba).
2. Deja `docs/ENCARGOS_G3.md` con los encargos hechos marcados.
3. Dile al usuario, en lenguaje claro: qué cambió, qué verificaste, qué falta y qué modelo y esfuerzo usaste.
