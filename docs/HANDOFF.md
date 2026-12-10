# Handoff — registro de sesiones

Fuente compartida entre OpenCode y Claude. Cada sesión de trabajo deja aquí un resumen:
qué se cambió, por qué, qué queda pendiente y cómo verificarlo. El detalle fino está en
los commits y los PRs; esto es el mapa para que cualquiera de los dos agentes retome
el hilo sin leer la transcripción.

## Convención

- Al terminar cada sesión: añadir una entrada nueva arriba con fecha, quién y resumen.
- Enlazar commits/PRs cuando existan.
- No pegar secretos ni transcripciones completas. Si hace falta el detalle crudo,
  exportar la sesión con `opencode session export <id> --sanitize`.

---

## 2026-12-10 — Autonomía Code: a4 resuelto (opción C), obreros que escriben en copia y git_stage/git_commit

Quién: Muse Ember 1.1 (director, OpenCode), por decisión del usuario tras la auditoría («la C, sin perder agilidad ni capacidades»; «sobre el resto, tienes mi ok»). Rama `g3/fusion-0491`, sin publicar hasta suite completa verde. Coste de cuota en todo el trabajo: cero (fakes + lecturas de cuota).

- **Hallazgo a4 resuelto (opción C híbrida)**: en conversaciones con modelo local el juego de herramientas se congela al terminar de construir el contexto (`make_ctx`, ya con subagent/diagnostics/equipo asignados — una foto antes de tiempo dejaba fuera `delegate*`/`diagnose`) y `pcapps` se calienta al arrancar para que `run_app` nazca en el primer turno. En la nube no se congela. Cambiar Agente/Web a mitad vuelve a fijar el juego. El test `test_pasos_de_herramientas_son_append_only` pasa ya sin `xfail` (queda como guarda).
- **Obreros que escriben (`write_mode=diff`)**: el miembro trabaja en la copia aislada de `subagent` con SU modelo/proveedor (nunca el del Director) y devuelve una propuesta de diff; el Director la aplica con `apply_patch` (conflictos + permiso + deshacer). Quien delega (`can_delegate`) queda fijado a solo-lectura. Verificado de punta a punta con fakes: escribe en la copia → propuesta → aplicar → archivo real, sin tocar el repo antes de aplicar. Limitación conocida: si el modelo del obrero falla por cuota dentro de la copia, el fallo viene como texto (la cadena de respaldo no reintenta la escritura).
- **Git de escritura local**: `git_stage`/`git_commit` con argv fijo, rutas dentro del repo y mensaje obligatorio, bajo el permiso de comandos («siempre aquí» incluido). El push sigue por `run_command` con su confirmación de publicación. Cazado con test real: la identidad git se toma del repo (config local), no se inventa.
- **Progreso anidado**: los eventos `member_progress` de un subordinado se reenvían a la UI (rescatado de la sesión posterior de la copia principal, que se detuvo con el anidamiento local×local en bucle; en la tarjeta recomendada el Subdirector va por nube y el timeout de miembro es la red de seguridad — `-np 1` de llama.cpp se mantiene a propósito: partir el contexto entre ranuras costaría agilidad).
- **Pendiente**: suite completa sobre esta ronda → publicación 0.49.1 (push + tag) → tarjeta «Desarrollo G3 v2» en la versión instalada → siguientes piezas (verificación post-edición, panel git, libro de misión, perfil solo-código, carril rápido de tests, extracción del monolito).

---

## 2026-12-10 — Pulido Code: «permitir siempre» con aviso fuerte, selector de razonamiento, AGENTS automático y git de lectura

Quién: Muse Ember 1.1 (director, OpenCode) por encargo del usuario («mayor autonomía, menor coste», revisión de bugs antes de publicar). Rama `g3/fusion-0491`, **sin publicar** y sin gastar cuota de ningún proveedor (solo análisis estático, tests con servidor falso y lecturas gratuitas de cuotas/modelos de la instancia instalada).

- **Permisos**: «Permitir siempre aquí» ahora también cubre los avisos fuertes normales (`sudo`, abrir programas, editar fuera de las carpetas…): antes cualquier aviso fuerte lo bloqueaba y el usuario tenía que permitir constantemente. Siguen preguntando siempre: rutas protegidas, acciones sensibles, borrado recursivo y avisos de coste; y publicar fuera (`git push`, PRs…) pregunta aparte. Test actualizado (`test_blocked_command_never_runs_and_always_allow`).
- **Razonamiento por mensaje**: selector en el menú «+» (Bajo/Medio/Alto/Sin freno/Según ajustes) como el botón «Pensar»: vale solo para el próximo envío, gana al ajuste global validado en servidor (`low|medium|high|auto`), y se restaura si el envío falla antes de salir.
- **AGENTS.md/HANDOFF.md automáticos**: con carpeta de trabajo, `projects.notes_text` inyecta `AGENTS.md` (≤6000) y el principio de `HANDOFF.md` (≤3000) en el prompt del sistema, respetando carpetas permitidas y presupuesto. Antes había que adjuntarlos a mano.
- **Git de solo lectura**: herramientas `git_status`, `git_diff`, `git_log`, `git_branch` con argv fijo (sin shell), salida acotada, solo con carpeta de trabajo; escribir en git sigue por `run_command` con sus permisos (primer paso seguro del Encargo 31). Cazado con test: con «path» de archivo el `-C` apuntaba al archivo; ahora a su carpeta.
- **Tests** (`tests/test_team_delegation.py`, 5): `clean()` filtra auto-delegación/fantasmas/duplicados; `names()` solo ofrece `team_delegate` con runner; delegación anidada real Director→Subdirector→Obrero con fakes (el obrero, nivel 2, nace sin runner); notas acotadas; git en repo real.
- **Pendiente**: suite completa (lanzada tras los commits), smoke local con Qwen (sin nube; Qwen4 35B A3B es el local potente/rápido a usar bajo demanda), tarjeta «Desarrollo G3 v2», y decisión de publicación 0.49.1.
- **Cuotas medidas en la instancia instalada** (solo lectura, 10/12): Go mensual 100 % hasta el 21/12; Z.ai un medidor al 100 % hasta el 13/12; Command Code sano (1/26/13 %); OpenRouter con clave pero desactivado en G3. Director de trabajo: Muse Ember free (OpenCode Go) + obreros Command Code/locales.

---

## 2026-12-10 — Fusión 0.49.1: la línea 0.48.4–0.48.6 entra en la 0.49.0 (encargos 32-37 recuperados)

Quién: Muse Ember 1.1 (director), a petición del usuario tras el cierre de GLM («Fusionalos» quedó sin ejecutar por agotar la cuota). Rama de trabajo `g3/fusion-0491` (worktree `C:\Github\G3G3AI-fusion`), **sin publicar**: falta decisión del usuario para push/tag `v0.49.1-pre`.

- **Diagnóstico confirmado**: la 0.49.0-pre salió de `g3/plantillas-a`, rama hermana de `feat/opencode-integration` (0.48.4→0.48.6, encargos 32-37 de Claude). Nada se perdió en git; faltaba fusionar.
- **Merge** `origin/feat/opencode-integration` (22 commits) sobre `6ceabaa`: solo 2 conflictos reales — `g3g3ai/__init__.py` (versión → **0.49.1**) y `chat.js` (`stopActive`).
- **Resolución de `stopActive`**: se conserva la arquitectura multichat de la 0.49 (`stopStream`) con la semántica de la 0.48.5 «Parar sin perder lo escrito» (no cortar hasta que el servidor guarda la respuesta parcial y cierra; 8 s de margen; segunda pulsación corta ya). `stoppedByUser` se mantiene.
- **Verificado**: `py_compile` y `node --check` en todo; tests nuevos de la línea 0.48.x (lotes 26, 27, 28, 28b, 29-borrados, 29-uso) **18 passed, 1 skipped**; tests de la línea G3 sobre lo fusionado (29-sync-plantillas, 30-failover, 31-multichat, team, 15, 22-a4) **63 passed, 1 xpassed**. **Pendiente antes de publicar: suite completa** (~1 h; las dos tandas dirigidas no la sustituyen) y revisión visual del chip de nivel de acceso.
- **Feature local aparcada**: los cambios sin commitear de la copia principal (equipo por conversación `team_id` + subdirectores) no entraron en la fusión; siguen en `C:\Github\G3G3AI` para rescatarlos después.
- **Proveedores (revisión 10/12)**: catálogo de 22 en `g3g3ai/catalog.py`; endpoints vivos comprobados (Go/Zen/OpenRouter/HF/NVIDIA listan modelos en público; el resto 401 sin clave = correcto). En **esta** máquina la config de AppData no tiene ninguna clave (7 de fábrica desactivadas): cuotas/medidores solo consultables cuando exista clave en la config. Gemini devolvió 404 sin clave (a confirmar con clave).

---

## 2026-12-10 — Cierre 0.49.0-pre: CI verde, tag y release publicadas (Fases 6-7)

Quién: Z (agente del sandbox Linux, con autorización del usuario). Rama `g3/plantillas-a`,
remoto en `abf7c0c`. Detalle completo: `docs/RELEVO_FASE6-7_2026-12-10.md`.

- **Se empujaron al remoto los 10 commits del sandbox** (P6, P8, P9, P10, P11, P12, 3 ajustes del
  RC y cierre de la Fase 5 con `tests_fase5.tsv` en 43/43 OK) más 1 de docs.
- **P10 (`65eca9f`) era la corrección del rojo del CI**: `6ac533c` leía `ctx.state.get("todos")`
  sin comprobar `state` (rutas OpenAI y Anthropic de `providers.py`); los fakes sin `state`
  reventaban. Con el push, el job `tests` pasó de failure (runs 183-185) a **success**.
- **CI verde completo**: run de rama `48496775146` (5 jobs) y run del tag `48505242817`
  (6 jobs, incluido `release`).
- **Tag `v0.49.0-pre`** → `abf7c0c` y **release «G3 0.49.0»** publicada (2026-12-10T09:15:47Z,
  `prerelease: true`, 5 assets: Setup Windows 154 MB, portable Windows 838 MB, Linux 271 MB,
  macOS 182 MB, APK 0,1 MB). El updater no la ofrece (correcto: `releases/latest` sigue en 0.45.0).
- **Pendiente vivo**: selector de razonamiento en el chat (petición del usuario), decisión de
  diseño del hallazgo a4 (append-only/pc_apps, xfail), datos del usuario (MTP, DSpark, correo),
  encargos 22-26/28 y 31, y el `git pull` del usuario en Windows (su copia quedó en `91b1111`).

---

## 2026-12-09 — Plantillas B/C, failover por cuota, cuota de Command Code, panel «Equipo» y varios chats a la vez (pre-release 0.49.0)

Quién: Muse Ember 1.1 (director) con el equipo «Desarrollo G3» (obreros Flash de Command Code;
Revisor glm-5.4). Rama `g3/plantillas-a`. Versión 0.49.0 (pre-release `v0.49.0-pre` en GitHub).

- **Paso B (interfaz de plantillas)** (`panels.js`, `style.css`): la sección Tareas usa el CRUD del
  paso A (galería de plantillas del servidor + «Mis plantillas»), con buscador, crear/editar/borrar
  y rellenar variables; sustituye a las plantillas escritas a mano que sólo aparecían sin tareas.
- **Paso C (crear tarea desde plantilla + sync)** (`task_templates.py`, `sync.py`): crear una tarea
  programada directamente desde una plantilla y sincronización bidireccional de plantillas de
  usuario entre dispositivos (mismo mecanismo que el resto de ajustes).
- **Paso D (failover por cuota)** (`team.py`, `server.py`, editor de Equipo en `panels.js`): campo
  opcional `fallback` por miembro (cadena `proveedor::modelo`). `run_member` prueba la cadena en
  orden ante 429/cuota o «modelo inexistente» y anota el cambio en el informe; el modelo del
  director sólo se usa como último recurso y nunca por cuota. Trampa conocida: el fixture de
  `test_app.py` recarga los módulos `g3g3ai` (dos clases `ProviderError` distintas); importar la
  excepción dentro del test tras la recarga (ver `tests/test_lote30_failover.py`).
- **Paso E (cuota de Command Code)** (`providers.py`): `limits_kind`/`provider_limits` reconocen
  `api.commandcode.ai` y consultan `/alpha/billing/credits`, `/alpha/usage/summary` y
  `/alpha/billing/subscriptions` (auth Bearer), devolviendo medidores de 5 h / semana / mes en el
  mismo formato que OpenCode Go/Z.ai: la interfaz los pinta sin cambios, igual que el resto.
- **Panel «Equipo» (Code)** (`index.html`, `chat.js`, `style.css`): pestaña nueva junto a
  Cambios/Terminal/Plan con (1) miembros del equipo trabajando ahora mismo (eventos
  `member_progress`): texto, segundos y modelo; (2) delegaciones terminadas y consumo agrupado
  por proveedor/modelo (`member_usage` ya lleva `provider`/`model`); (3) consumo del mes por
  proveedor (`/api/usage`) y límites de cada proveedor (`/api/providers/{pid}/limits`).
- **Varios chats a la vez** (`server.py`, `chat.js`, `models-ui.js`): como en Claude, cada
  conversación tiene su propio stream (`S.streams`/`S.lives`); cambiar de chat no detiene nada
  (la generación sigue en segundo plano y avisa al terminar). Tope en el servidor
  (`concurrency_block`): **máximo 3 en la nube + 1 en local (4 en total)**; la máquina sólo puede
  tener un modelo local a la vez, así que un segundo envío local se rechaza con explicación.
  `chat_internal` (tareas programadas) cuenta para el mismo tope.
- **Pruebas**: `tests/test_lote29_sync_plantillas.py`, `tests/test_lote30_failover.py`,
  `tests/test_lote31_multichat.py` y el test de límites de Command Code en `test_app.py`;
  suite completa en verde y `node --check` en los JS tocados (ver el commit).
- **Pendiente/verificar**: CI de la rama y pre-release `v0.49.0-pre` en GitHub (el tag con guion
  marca la Release como preliminar: `prerelease: contains(github.ref_name, '-')` en `build.yml`);
  probar a mano el multi-chat 3 nube + 1 local y que al volver a un chat en curso se reengancha
  la vista (el servidor ya guardaba el run por conversación).

---

## 2026-12-09 — Traspaso a esta máquina: relevo nuevo y estado del paso A de plantillas

Quién: G3 (glm-5.3-flash). Sin commit (archivos nuevos sin seguir, o commit aparte si se prefiere).

El usuario quiere que Claude continúe el desarrollo de G3 desde ESTA máquina (usuario `avarela`,
repo en `C:\Github\G3G3AI`, remoto `varelacambon15/G3G3AI` con push funcionando). Verificado el
estado real:

- **Rama `g3/plantillas-a`** (= `feat/opencode-integration` + `90b5d60`), árbol limpio. El commit
  `90b5d60` («paso A de 3») añade `g3g3ai/task_templates.py` (plantillas incluidas + CRUD de
  usuario con validación y `fill()` de `{{variables}}`), 5 JSON en `automation_templates/`,
  endpoints GET/POST/DELETE `/api/task-templates` + POST `/{tid}/fill` en `server.py` y
  `tests/test_lote28_plantillas.py`. **Sin UI** (no tocó `static/`) **ni sincronización** entre
  dispositivos.
- **Pasos B y C sin documentar** en ningún sitio (deducción: B = interfaz de plantillas;
  C = sync/crear tarea desde plantilla). Confirmar diseño con el usuario antes de programar.
- **Esta máquina NO tiene** `.venv`, `gh`, `opencode` ni Claude Code (sí Python 3.12.10 y Git con
  credenciales). Las pruebas del paso A NO se han ejecutado aquí.
- **Nuevo:** `docs/RELEVO_CLAUDE.md` — relevo autosuficiente adaptado a esta máquina (rutas,
  entorno pendiente de instalar, estado del paso A, prioridades, proveedores ya investigados y
  decisión del usuario de nada de pago por uso). Sustituye a `RELEVO_OPUS.md` para este equipo
  (aquel sigue siendo válido como contexto histórico de la máquina anterior).
- **Verificar:** leer `docs/RELEVO_CLAUDE.md`; `git status --short` limpio; primera tarea práctica:
  montar `.venv` y pasar `py -3 -m pytest -q tests/test_lote28_plantillas.py`.
- **Pendiente:** instalación del entorno (pide permiso), diseño/confirmación de pasos B y C,
  datos del usuario de `RELEVO_OPUS.md` §3.1 (MTP, DSpark, archivado de correo), encargos 22-28.

---

## 2026-12-08 — MTP para Qwen4 en llama.cpp (encargo 29, lote 25)

Quién: GLM (worker, encargo de Claude). Sin commit.

Qwen4-35B-A3B trae capa MTP dentro: el motor (build 13046) la aprovecha con `--spec-type draft-mtp`, sin modelo borrador aparte. Modelado sobre el mecanismo del borrador (lote 20c):

- **Detección** (`hardware.py`): el lector GGUF guarda ahora `nextn_predict_layers` (`.nextn_predict_layers` en `_GGUF_WANTED`); `llama.gguf_has_mtp()` = capa > 0.
- **Opción del motor** (`llama.py`): `mtp_flags()` comprueba en `--help` que hay `--spec-type` y el valor `draft-mtp` (y el nombre real de `--draft-max`). `build_cmd(..., mtp_opts=…)` añade `--spec-type draft-mtp --draft-max 3`; excluyente con el borrador (no se añade si hay `draft_path` ni si el usuario ya fija `--spec-type`/`-md` en argumentos extra). `load()` admite `mtp=None/True/False` (None = ajuste guardado), también vía `LlamaSlots`.
- **Ajuste por modelo**: `local_model_settings[nombre]["mtp"]` = true/false (ausente = automático); se valida en `_clean_model_settings` («on»/«off»/«auto»). En automático, «Medir velocidad» (`POST /api/models/local/speed`) mide sin y con MTP (`_mtp_measure`) y SÓLO activa si mejora un 10 % o más; si no, guarda `mtp: false`. Con MTP activado deja el modelo cargado con él. Si la carga con MTP falla, se informa de qué dijo el motor y se ofrece desactivar la visión (mmproj puede no ir con MTP).
- **Endpoint nuevo** `POST /api/models/local/mtp` (botón de la ficha) y exclusión en los dos sentidos: `POST /api/models/local/draft` rechaza (409) con MTP activado, y la medición de MTP rechaza (409) con borrador configurado; en la carga, si hubiera ambos en la configuración, manda el borrador.
- **Interfaz** (`local-models.js`): en la ficha de modelos con MTP, botón «Acelerar con MTP» (mide con y sin y activa sólo si mejora) y al lado el estado «MTP activo» / «MTP probado: no mejora»; en «Ajustes de este modelo», selector automático/activado/desactivado (sólo si el GGUF trae la capa). El aviso de «Medir velocidad» incluye el resultado del MTP. README actualizado.
- **Pruebas**: `tests/test_lote25_mtp.py` (detección GGUF/`--help`, comando, ajustes guardados, medición activada y no activada, medición automática en «Medir velocidad», exclusiones con borrador). Pasan `test_lote20c.py`, `test_lote22_a1_kv_contexto.py` y el resto de la suite (592 passed, 6 skipped).
- **Verificar**: `.venv\Scripts\python -m pytest -q -p no:cacheprovider tests\test_lote20c.py tests\test_lote22_a1_kv_contexto.py tests\test_lote25_mtp.py` → 31 passed.
- **Pendiente/decisión**: `--draft-max` empieza en 3; probar también 2 y 4 exige recargar el motor por cada valor (caro con un 35B) y no se hace — el valor se puede fijar a mano con «Argumentos extra».

---

## 2026-12-07 — Botón Pensar por mensaje (GLM)

Quién: GLM (worker, encargo de Claude). Rama `lote/22a4`, sobre los cambios sin commit de A2/A4. Sin commit.

El razonamiento de los modelos locales era sólo global (`local_thinking`). Ahora se puede pedir por mensaje sin cambiar el ajuste:

- **Botón «Pensar»** (`index.html`, `chat.js`, `style.css`): icono cerebro junto al cuadro de escribir (derecha, antes del modelo/dictado), sólo visible con modelo local. Conmutador de un solo uso: activa (o apaga) el razonamiento SÓLO para el próximo mensaje y vuelve al ajuste general al enviarlo. Estado inicial = ajuste general; tooltip «Pensar antes de responder (más lento, mejor en problemas difíciles)». Se manda como `think: true|false` en el cuerpo de /api/chat (y de /api/chat/prewarm, para que el prefijo en caché siga valiendo) sólo si difiere del ajuste general. En modo Auto no se ve (no se sabe la ruta de antemano).
- **Detección en el texto** (`g3g3ai/thinking.py`, nuevo; usado por `server.py`): función pura `wants()`; activan «piénsalo bien», «piensa bien», «razónalo», «razona paso a paso», «tómate tu tiempo», «think step by step», «think carefully» (sin distinguir acentos/mayúsculas); NO activan «no lo pienses mucho», «piensa en un nombre», «sin pensar» (las negativas mandan).
- **Servidor** (`server.py` `chat_turn`): `think` del cuerpo o la detección calculan `think_opt`, que sobrescribe `run_opts["thinking"]` en `local_run_opts` SÓLO en ese turno (turno real y pre-lectura). No toca el sistema ni las herramientas: el único cambio en la petición es `chat_template_kwargs` (congelado del sistema de A4 intacto). Los miembros de equipo, «Probar herramientas» y «Comparar» siguen usando el ajuste general.
- **Meta y pie**: la respuesta guarda `meta["thinking"]=true` si pensó; el pie del mensaje muestra «pensó».
- **Pruebas**: `tests/test_lote22_pensar.py` (detección; `think:true` llega con enable_thinking true vía FAKE_LLAMA_LOG, que ahora registra `chat_template_kwargs`; `think:false` apaga con el ajuste activo; sistema+tools+historial idénticos con y sin pensar; prewarm respeta think; pie/botón en la interfaz). Pasan también `test_lote22_a4_cache.py` y `test_lote22_a1_adjuntos.py`.
- **Verificar**: `C:\Github\G3G3AI-ccr-0ee08766-rvyi3x\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_lote22_pensar.py tests/test_lote22_a4_cache.py tests/test_lote22_a1_adjuntos.py` → 33 passed.

---

## 2026-12-07 — Tanda A4: memoria de conversación (append-only para modelos locales)

Quién: Claude (subagente). Rama `lote/22a4`. Sin commit (se apoya en los cambios sin commit de A2).

Problema: con Qwen4-35B-A3B / Inkling 2 Mini (memoria híbrida/recurrente) llama-server no puede rebobinar su caché; si el
prompt cambia en cualquier punto que no sea el final, relee TODO («Leyendo el contexto… 4 k de 36 k · ~19 min» en el
2.º mensaje). Objetivo: con el proveedor local, cada petición (paso de herramientas o turno) empieza EXACTAMENTE por la
anterior y sólo añade al final. Con APIs no cambia nada.

- **Herramientas fijas** (`tools.py`, `server.py`): `ToolContext.fixed_tools` (local) salta `_relevant`/TOOL_GROUPS: el
  conjunto sale de los ajustes y del perfil (SMALL_TOOLS sigue limitando el perfil «small»), no del texto del mensaje;
  igual en todas las conversaciones. `sticky_tools` ya no se hereda en la pre-lectura; en su lugar se hereda el sistema
  congelado (`frozen_system`). `_relevant`/`TOOL_GROUPS` siguen existiendo (los usan los tests y quien ponga
  `compact_specs` sin `fixed_tools`).
- **Sistema congelado por conversación** (`server.py` `turn_system`): en local se guarda en `session_state[cid]["frozen_system"]`
  con una clave (modelo, perfil, modo, carpeta de trabajo, instrucciones de la conversación/perfil, proyecto, memoria
  sí/no, lista de herramientas, agente/web/control total, contexto, ajuste de sistema del modelo y fecha del día) y se
  reutiliza idéntico en los turnos siguientes y en la pre-lectura. **Una memoria guardada a mitad de conversación (o un
  archivo del proyecto editado) se aplica en la SIGUIENTE conversación**; la fecha sólo cambia al cambiar de día. El plan
  de la tarea (`todo_write`) ya no va en el sistema en local (`plan_in_system=False`: cambiaba a cada paso); el modelo lo
  ve en sus propias llamadas `todo_write`. Editar/regenerar/cambiar de rama (`session_state.pop`) rehace el sistema.
- **Historial append-only entre turnos** (`providers.py`, `context.py`, `server.py`, `db.py`): al terminar un turno local
  con herramientas, `_openai_chat` emite `{"type":"wire"}` con los mensajes que añadió el turno tal como se enviaron en la
  ÚLTIMA petición (assistant+tool_calls, tool, nudges…) más el texto final; el servidor lo guarda en `meta["wire"]` (tope
  `WIRE_MAX_CHARS`=400 000; con imágenes o si lo supera no se guarda) y `meta["wire_hash"]` (huella del texto: si el
  mensaje se edita, ya no vale). `HistoryBuilder.build` lo reenvía tal cual en local en vez de `activity_note` (que se
  sigue guardando y usando en APIs, en el resumen y como reserva). `db.get_conversation(cid, wire=False)` quita `wire` de lo
  que ve la interfaz (deja `has_wire`); sólo `chat_turn` pide `wire=True`.
- **Búsqueda previa web** (local): la nota que se pegaba al último mensaje del usuario se guarda ahora en su
  `meta["presearch_note"]` y `build` la reenvía idéntica; si no, ese mensaje cambiaba en el turno siguiente.
- **Dentro del turno** (`providers.py`): en local ya no se llama a `_trim_openai` en cada paso. Un resultado enorme se recorta
  UNA vez al crearlo (`run_tool` con `result_limit`, ya existía); sólo el recorte de emergencia (`_squeeze_openai`, al 90 %
  del contexto o tras error de contexto) toca pasos anteriores. La pre-lectura (`prewarm_send`) tampoco recorta.
- **Reorganización inevitable**: si el historial (con wire) no cabe en el presupuesto, se recurre al resumen de siempre y se
  emite el estado «Reorganizando la conversación para que quepa (se relee una vez)…» (en local; con /compact o APIs, el
  texto de siempre). `estimate_tokens` cuenta también `tool_calls`.
- **Puntos de control** (`llama.py` `checkpoint_flags`, usado por `build_cmd`): si `--help` tiene `--ctx-checkpoints` se añade
  `--ctx-checkpoints 32`; y `--checkpoint-every-n-tokens 2048` (o `--checkpoint-every-nb 4`, lotes de 512, en motores que
  lo llaman así) si existe. Los argumentos extra del usuario mandan. **Los nombres exactos de estas opciones no se han podido
  comprobar contra un llama-server real**: están detrás de la detección por `--help`; verificar con el motor instalado.
- **Medición**: `providers.py` añade `cache_n` (tokens reaprovechados, de `timings`) a las stats; `chat.js` muestra «reaprovechó X k»
  junto a «leído en X s» y «Reaprovechado de la caché: N tokens» en el detalle. (Con varios pasos, el valor es el del último
  paso: indica cuánto del contexto completo se aprovechó.)
- **Límites (siguen forzando una relectura)**: resumen automático / `/compact` / recorte de emergencia; editar o regenerar un
  mensaje anterior; reiniciar G3 (se pierde el sistema congelado y la caché del motor); cambiar de modelo, perfil, modo,
  carpeta de trabajo, instrucciones o alternar web/agente (cambia el sistema o las herramientas); cambio de día; que una
  imagen deje de estar «en vivo» (sólo las 6 últimas van como imagen; las anteriores pasan a descripción); conversaciones
  anteriores a este cambio (sin `wire`) se envían una vez con el registro compacto; mcp/plugins que cambian su lista de
  herramientas. Un modelo con conjunto fijo de herramientas manda más tokens de herramientas que antes (todos los grupos),
  pero se reaprovechan entre turnos y conversaciones.
- Pruebas: `tests/test_lote22_a4_cache.py` (+ `FAKE_CACHE_N` y la respuesta «qué hiciste» en `tests/fake_llama_server.py`).

## 2026-12-07 — Tanda A2 (parte modelos y memoria)

Quién: Claude (subagente). Rama `lote/22a2`. Sin commit.

- **Tamaño efectivo** (`hardware.py`): `gguf_tensor_names`, `is_lookup_table_part` (todos los tensores son de
  embedding/n-gram/por capa y token), `effective_model_bytes` (la tabla cuenta `LOOKUP_TABLE_RAM_FRACTION` = 5 %),
  `moe_active_ratio`/`local_moe_ratio` y la REGLA ÚNICA `model_fit` (lista local, en bytes) / `fits_budget_gb` (buscador
  y recomendador, en GB): etiquetas Cabe / Justo / «Funciona; lento con documentos largos» (MoE que sólo cabe por sus
  activos) / No cabe. Usada en `/api/models/local`, `hub.matches_filters` + `with_fit` + `Hub.files(repo, budget_gb)`,
  `_catalog_fits` y `manage_models`. La interfaz (`local-models.js`) pinta el `fit` del servidor.
- **Modelos divididos incompletos**: `hub.local_models` devuelve `incomplete` («incompleto: falta la parte N de M» y, en
  ISTA-DASLab, qué archivo de `ngram/` bajar y con qué nombre); `Hub.files` no marca «descargado» si el repo deja fuera
  una parte. `llama.check_model_complete`/`ModelIncompleteError` se lanza al principio de `LlamaSlots.load` y
  `LlamaManager.load`, ANTES de liberar nada; los endpoints devuelven 409 / error de chat claro.
- **Medir velocidad**: `quick_bench(n, prefill_tokens=2000)` mide también la lectura de contexto; se guarda `prefill_tps`
  y la tarjeta muestra «responde a X tok/s · lee a Y tok/s». `tests/fake_llama_server.py` responde a esas peticiones.
- **Aviso de poca memoria**: `hardware.low_memory_warning`; `/api/status` y `/api/llama/status` añaden
  `llama.memory_warning` si quedan < 4 GB (o el contexto automático salió < 16384); se muestra en Modelos sin bloquear.
- **manage_models** (`list`): datos reales por modelo (efectivo, cabe, visión por mmproj, velocidades con fecha, contexto)
  y la instrucción «no deduzcas velocidades ni capacidades» (descripción de la herramienta y prompt del agente).
- **Contexto automático** (pedido del usuario «siempre 4000»): `llama.py` usa el tamaño efectivo y, al cambiar de
  modelo, suma la RAM de los modelos liberados en esa carga; `auto_ctx_info(min_tokens=16384)` con KV 8 bits usa el margen
  del sistema antes de caer a 4096 (`below_min` lo explica). `fits_together` usa también el tamaño efectivo.
- Pruebas: `tests/test_lote22_a2_modelos.py` (+ `fake_bench` de `test_lote20c.py` acepta `prefill_tokens`).

Pendiente / límites: (a) bajar automáticamente `ngram/…Q8_0.gguf` al descargar un Qwen4 de ISTA (sólo se avisa);
(d) activar el MTP interno (`--spec-type draft-mtp`); catálogo: las entradas con `files` no reducen la tabla n-gram en
el recomendador (ninguna la trae hoy); el prefill de 2000 tokens falla (queda sin dato) con contexto < ~2.5 k;
el aviso de memoria sólo se actualiza cuando la interfaz sondea el estado.

## 2026-12-07 — Tanda A2 (parte selector del chat)

Decisión del usuario: elegir un modelo local en el selector del chat lo carga (uno solo a la vez) y el cargado sale primero.

- **Hoy (investigado):** el selector sólo precargaba en una conversación vacía (lote 20); el resto se cargaba al enviar
  (`ensure_local_loaded`). Un envío durante la carga ya esperaba (`llama.state == "loading"`), pero si se mandaba la ruta del
  modelo en carga se reiniciaba la carga: corregido (sólo se espera).
- `llama.py`: `LlamaSlots.load(..., exclusive=False)`. Con `exclusive=True` libera siempre los demás modelos locales aunque
  quepan dos, deja aviso «Se ha liberado X…» y no reinicia un modelo que ya se está cargando. Sin él, todo igual
  (`local_max_loaded`, LRU): tareas programadas, Automatizar y envíos no cambian.
- `server.py`: `POST /api/llama/load` acepta `exclusive` (bool). `ensure_local_loaded` no relanza una carga en curso.
- `models-ui.js`: `pickModel` lanza `loadLocalFromPicker` (siempre, no sólo en conversación vacía): carga exclusiva, progreso
  en la píldora de estado («◌ cargando Qwen4… 35 %») y en el botón del selector, aviso «listo»; si falla, mensaje claro y vuelve
  al modelo anterior si sigue disponible (API o local aún cargado). Elegir un modelo de API no libera el local. Con una
  respuesta en curso no se carga hasta el siguiente envío.
- Orden: grupo «Cargado ahora» el primero, en el `<select>` (opción «… · cargado») y en el desplegable; se reordena solo al
  cambiar el estado (`refreshStatus` compara las ranuras cargadas y repinta, sin recargar).
- `local-models.js`: los dos `loadModel` de Configuración → Modelos mandan `exclusive: true` (cambio mínimo de 2 líneas).
- Pruebas: `tests/test_lote22_a2_selector.py` (+ `FAKE_LLAMA_START_DELAY` en `tests/fake_llama_server.py` para simular carga lenta).
- **Pendiente:** `panels.js` (carga desde recomendaciones, línea ~648) sigue sin `exclusive`; el cálculo de «cargado» en
  `/api/models/local` sigue siendo del servidor (el JS usa las ranuras de `/api/status`).

## 2026-12-07 — Tanda A3 del lote 22: revisión del director (Claude Opus 5.5)

Origen: conversación real del usuario con LFM2.5-8B («¿cuál es el último Qwen?»): respuesta con webs de imitación,
se desdijo al «¿estás seguro?», la búsqueda previa buscó literalmente «¿Y por qué no buscas en internet?», fuentes no
citadas en la lista, cita pegada «[7891011]», desplegable «Razonamiento» vacío y no sabía el tiempo de lectura.
Dos subagentes (Sonnet) en paralelo; los cortó el límite de uso de 5 h y se retomaron al renovarse.

- Revisado: la búsqueda previa sólo cambia la consulta y la condición (`is_doubt` sólo si el turno anterior fue web);
  las fuentes se guardan con `citations.shown`; `prompt_ms` llega a la meta del mensaje.
- **Añadido por el director:** la regla «si el usuario duda de un dato de actualidad, compruébalo con web_search» también
  en `SMALL_AGENT_PROMPT` (profiles.py): los modelos locales pequeños (LFM2.5-8B) usan ese prompt, no `AGENT_PROMPT`.
- Comprobado en el navegador (servidor aislado): «[7891011]» se pinta como [7][8][9][10][11], «Fuentes» lista sólo esas
  cinco de once, sin desplegable de razonamiento vacío, pie «22.8 tok/s · leído en 41.3 s».
- Plan: notas propias de G3 (lote 26, punto 8), pedido por el usuario en vez de conectar con Joplin.
- **Pendiente:** probar con LFM2.5-8B real la misma conversación; ampliar `web._OFFICIAL` (mapa de dominios oficiales).

## 2026-12-07 — Tanda A3 (parte citas, razonamiento y tiempos)

- **Citas pegadas:** `citations.split_glued` convierte «[7891011]» en «[7][8][9][10][11]» sólo si todas las partes son
  fuentes existentes y consecutivas (no toca «[12]» si la 12 existe). Lo usan `resolve` (Python) y `md()`/`shownSourcesFor` (JS, `core.js`).
- **Fuentes mostradas = citadas:** `citations.shown` (guardado en la meta desde `server.py`) y `shownSourcesFor` (interfaz,
  también en streaming) enseñan sólo las citadas; si no cita ninguna, las consultadas como antes.
- **Razonamiento vacío:** `chat.js` ya no crea el desplegable si el razonamiento es vacío o sólo espacios (streaming y recarga).
- **Tiempo de lectura:** `providers.py` añade `prompt_ms`/`predicted_ms` a `stats` (se guardan enteros en la meta). El pie del
  mensaje muestra «leído en X s» (si >= 0,1 s); su tooltip y «Detalles de la respuesta» dan tokens, s, tok/s y el total de la
  conversación. La herramienta `diagnose` añade al final las cifras de la conversación (`tools.reading_summary`, vía
  `ToolContext.conv_stats`, una línea en `server.py`); no se tocó el prompt de sistema (caché de prefijo intacta).
- Pruebas: `tests/test_lote22_a3_citas_tiempos.py` (el falso llama-server devuelve ahora `prompt_ms`).
- **Pendiente:** prueba de navegador (playwright) de «sin desplegable vacío»: sólo hay comprobación estática; revisar a ojo la
  UI; el total «leyendo» cuenta los mensajes cargados en `S.conv`.

## 2026-12-07 — Tanda A3 (parte búsqueda): consulta de la búsqueda previa, dudas de actualidad y calidad de fuentes (Claude, subagente)

Caso real (LFM2.5-8B): la búsqueda previa buscó literalmente «¿Como? Y por qué no buscas en internet?», el modelo se desdijo
de memoria al dudar y las fuentes eran webs de imitación (try-qwen-ai.com, qwen.co.com).

- **Consulta** (`web.presearch_query(text, previous_user_texts)`): quita peticiones/relleno («búscame en internet», «dame info
  actual», signos) y deja el tema, máx. 200 caracteres. Si el mensaje no tiene tema propio (sin palabras de contenido) o es una
  duda, usa el último mensaje anterior del usuario con contenido. `server.py` (sólo el bloque de búsqueda previa) la usa con los
  mensajes de usuario de `conv["messages"]`.
- **Dudas** (`web.is_doubt`): «¿estás seguro?», «verifícalo», «compruébalo», «no me lo creo», «eso es falso»… (mensajes ≤ 140
  caracteres). Disparan la búsqueda previa sólo si el turno anterior usó `web_search`/`fetch_url` o el mensaje anterior cumple
  `wants_search`. Regla nueva en `AGENT_PROMPT`: ante la duda de un dato de actualidad, volver a comprobar con la web.
- **Fuentes** (`web.rank_results(query, results)`, pura): oficiales/de confianza arriba (huggingface.co, github.com,
  wikipedia.org, arxiv.org, *.gov, *.edu, dominio igual a la marca, y un pequeño mapa de organizaciones conocidas, p. ej. Qwen →
  qwen.ai, qwenlm.github.io, alibabacloud.com); imitaciones (marca + «try/ai/app…», marca en subdominio de `co.com`, TLD raro)
  abajo con «(web no oficial)» en el título. No elimina nada. Se aplica en `web_search` (`tools.py`) y `web.format_results`.
- **Nota de la búsqueda previa:** si la consulta pide lo «último/actual/más reciente» se añade: priorizar fuentes oficiales y
  fechas recientes, avisar si se contradicen y abrir la oficial con `fetch_url` si no bastan los fragmentos.
- **Pruebas:** `tests/test_lote22_a3_busqueda.py` (18, incluye integración con 3 turnos del caso real).
- **Pendiente:** probar con LFM2.5-8B real; el mapa de organizaciones oficiales (`web._OFFICIAL`) es mínimo y habrá que ampliarlo;
  la lista de TLD raros y afijos es heurística (posibles falsos positivos con blogs que contengan la marca + «ai/app»).

## 2026-12-07 — Tanda A1 del lote 22: revisión del director (Claude Opus 5.5, esfuerzo alto)

Dos subagentes (Sonnet) en paralelo sobre archivos separados; integración y revisión del director:

- **`kv_error` era demasiado amplio:** buscaba «flash_attn»/«type_v», que salen en el log NORMAL de llama-server, así que
  cualquier fallo de carga habría disparado la recarga sólo con K. Ahora es una expresión regular con los mensajes de
  rechazo reales («V cache quantization requires flash_attn», «unsupported cache type»…) y tiene prueba.
- **`tools_tokens` conectado:** las dos llamadas a `builder.build` de `server.py` (pre-lectura y envío real) pasan
  `builder.tools_tokens(cpid, ctx)`; así el presupuesto del historial descuenta las definiciones de herramientas y los dos
  caminos recortan igual (el prefijo en caché sigue valiendo).
- **La pre-lectura borraba los permisos guardados:** se saltaba la carga de «permitir siempre aquí» de la conversación,
  pero `ToolContext` hacía `session_allow.setdefault(cid, set())` y dejaba un conjunto VACÍO; el primer envío tras abrir
  G3 ya no recuperaba los permisos de la base de datos. Ahora la pre-lectura usa una copia y no toca el registro compartido
  (`test_prewarm_keeps_saved_permissions_of_conversation`).
- **Borrador DSpark (LiquidAI) no cargaba** (informe del usuario con LFM2.5-8B-A1B + `LFM2.5-8B-A1B-DSpark-Q8_0`): es un
  acoplado (sin embeddings ni cabeza propios) y llama-server sólo lo acepta con `--spec-type draft-dspark`; G3 lo pasaba
  como borrador clásico (`-md … --draft-max 16`). Ahora `draft_flags` detecta `--spec-type` en el `--help`, `is_dspark()`
  reconoce el archivo por el nombre y `build_cmd` añade `--spec-type draft-dspark`; con un motor sin esa opción se carga
  sin borrador en vez de fallar (`test_dspark_draft_needs_spec_type`). Queda para la tanda B: MTP de Qwen4
  (`--spec-type draft-mtp`, sin archivo aparte) y la tabla n-gram de los Qwen4 de ISTA (descargarla como `…-00002-of-00002`).
- Revisado sin cambios: `read_table` usa el mismo `files.resolve` (carpetas permitidas, rutas bloqueadas) que `read_file`;
  la vista previa sólo se aplica con herramientas; la pre-lectura no guarda nada ni carga modelos.
- Comprobado en el navegador (servidor aislado): la tarjeta del adjunto con vista previa lleva su aviso y el interruptor
  «Memoria de contexto comprimida (8 bits)» aparece en Ajustes, activado por defecto.
- **Pendiente en el Ultra 5 con llama-server real:** confirmar `-fa on` + `q8_0` en K y V con el motor instalado, que la
  pre-lectura acierta en la caché (`cache_n` alto en el log al enviar) y medir el tiempo hasta la primera palabra con un
  Excel grande antes y después.

## 2026-12-07 — Tanda A1 (parte adjuntos): vista previa de adjuntos grandes, `read_table` y pre-lectura (Claude, subagente)

- **Vista previa** (`server.expand_attachments(paths, preview)`): con herramientas (`use_tools`/perfil agente), un adjunto de
  más de 12 000 caracteres de texto no se pega entero. Hojas de cálculo (xlsx/xlsm/xls/ods) y CSV/TSV: por hoja, nombre, filas
  de datos, columnas, cabecera y 15 primeras filas (≤ 6 000 caracteres, `documents.table_preview`) + «Vista previa: el archivo
  completo tiene N filas. Para leer más usa la herramienta read_table…». Resto (PDF/Word/PowerPoint/texto largo): primeros
  8 000 caracteres + aviso de «read_file con este path (y start_line)». Sin herramientas: texto completo como antes. La meta
  del adjunto lleva `"preview": true` (la tarjeta del chat avisa en su tooltip). `expand_attachments` ahora se llama
  **después** de resolver perfil/agente (antes se llamaba al principio de `chat`).
- **`read_table`** (`tools.py`, sólo lectura, mismo `files.resolve` que `read_file`): `path`, `sheet`, `rows` («1-50», por defecto
  50), `columns` (nombres de cabecera o letras), `filter` (texto en la fila). Salida «Cabecera: … / n: a | b | c» + «filas X-Y de
  N», acotada por `result_limit`/`READ_LIMIT_FOR_AI`. Soporta xlsx-familia, `.xls` (xlrd), `.ods` (parser nuevo
  `documents._ods_sheets`), CSV/TSV (separador detectado, UTF-8 con/sin BOM y Latin-1). Está en `SMALL_TOOLS`,
  `PARALLEL_TOOLS`, `FILE_TOOLS`, y **no** en un grupo de `TOOL_GROUPS` (como `read_file`, `_relevant` nunca la oculta).
  Línea nueva en `agent_prompt.py`. `documents._xls` se reescribió sobre `_xls_rows` (misma salida).
- **Pre-lectura** (`POST /api/chat/prewarm`): al adjuntar, `chat.js` (`schedulePrewarm`, 500 ms, sólo modelo local) llama al endpoint.
  El servidor ejecuta `chat_turn(body, prewarm=True)` en segundo plano: el MISMO código que `/api/chat` (misma
  `turn_system`, `compose_system`, `make_ctx`, `builder.build` y `local_run_opts`) pero con la conversación en memoria y el
  mensaje de usuario = sólo el bloque de adjuntos, y manda a llama-server `max_tokens=1`, `cache_prompt`, mismas `tools`. El
  turno real escribe `adjuntos + "\n\n" + texto`, así que el prefijo coincide. No guarda nada ni carga modelos; se omite con
  imágenes/PDF escaneados, sin modelo cargado o si no es local. Si el usuario envía mientras aún se prepara el prompt, se cancela
  la pre-lectura; si ya está en llama-server, el envío espera su turno y aprovecha la caché (`-np 1`).
- **Herramientas opcionales (`TOOL_GROUPS`)** dependen del texto (`tc.focus`) y van al principio del prompt: ahora `focus` incluye los
  nombres de los adjuntos, la pre-lectura deja fijos esos grupos y un chat nuevo los hereda por `prewarm_key`. **Límite conocido:** si el
  texto que se escribe después activa un grupo NUEVO («correo», «excel»…), ese turno relee todo (caché perdida, sin error).
- Tests: `tests/test_lote22_a1_adjuntos.py` (read_table, vista previa, prewarm vs envío real con `FAKE_LLAMA_LOG`).
  **Pendiente:** probar con un llama-server real (comprobar en los logs que el turno real reutiliza el prefijo: `cache_n`).

## 2026-12-07 — Tanda A1 (parte llama/contexto): caché KV en 8 bits y recorte de emergencia (Claude, subagente)

- **Caché KV en 8 bits** (`local_kv_q8`, por defecto sí; Ajustes → Modelos, `selfconfig`, `sync`): `llama.build_cmd` añade
  `--cache-type-k q8_0 --cache-type-v q8_0` salvo que los «Argumentos extra» ya fijen el tipo. Con V cuantizada se pasa
  `-fa on` sólo si el `--help` del motor lo admite (`flash_attn_value`). Si el motor rechaza la caché (`kv_error` sobre
  el log) se recuerda el modelo en `kv_k_only` y se recarga una vez con sólo K en 8 bits. El contexto automático
  (`hardware.auto_ctx_info`) ya cuenta la caché en 8 bits.
- **Contexto local lleno** (`providers._openai_chat`): si llama-server rechaza una petición por tamaño de contexto
  (`is_context_error`) con herramientas en el historial, `_squeeze_openai` deja los resultados antiguos en un resumen
  de 300 caracteres (y acorta el último si hace falta) y se repite el mismo paso UNA vez, con aviso «🗜 Recortando…».
  Preventivo: por encima del 90 % de `n_ctx` (estimado) se recorta antes de enviar.
- **`context.budget()`/`build()`** aceptan `tools_tokens` (se descuenta en local). Lo pasa `server.py` (revisión del
  director, arriba).
- Tests: `tests/test_lote22_a1_kv_contexto.py`. Sin probar con un llama-server real (la reserva V→K depende del texto del error).

## 2026-12-07 — G3 se abría en el navegador en el Ultra 5 (director: Claude Opus 5.5)

- **Síntoma:** el portátil (`C:\Programas\G3`) abría el navegador. `datos\g3g3ai-console.log`:
  `Failed to resolve Python.Runtime.Loader.Initialize from ...\_internal\pythonnet\runtime\Python.Runtime.dll`.
- **Causa probable:** la marca «descargado de Internet» (Zone.Identifier) que Windows pone al descomprimir el zip;
  .NET Framework no carga DLL marcadas. Desde el código la ventana propia funciona en el PC de desarrollo.
- **Arreglo:** `desktop._unblock_own_dlls()` quita la marca de las DLL de `_internal\{pythonnet,clr_loader,webview}`
  antes de importar pywebview (sólo en el .exe de Windows). Test: `tests/test_desktop_unblock.py`.
- **Pendiente:** confirmar en el Ultra 5 (al usuario se le dio `Unblock-File` como arreglo inmediato). Si sigue
  fallando, sospechar de Sophos.

## 2026-12-07 — Lote 20b (parte B): gestionar modelos hablando y tarjetas con botones (OpenCode)

Se implementan las **secciones 3 y 4** de `docs/encargos/encargo_lote20b_buscador.md` en la rama `lote/20b`,
reutilizando el catálogo, `recommend` y `search_filtered` de la parte A. Un worker anterior dejó a medias
`tools.py` (especificaciones y campos de `ToolContext`) y `db.py` (`message_with_meta`/`mark_card_choice`);
esta sesión los revisa, corrige y completa.

- **`manage_models`** (`g3g3ai/tools.py`): acciones `recommend` (objetivo + equipo simulado o real → opciones
  del catálogo con tarjetas), `search` (filtros del buscador; tarjetas con descarga Q4_K_M concreta), `list`
  (descargados con GB/carga/tok/s, descargas en curso y proveedores de nube), `download` (sistema de descargas
  existente de `hub`, deduplicada), `load`/`unload` (ranuras de `llama.py`), `use` (conversación / por defecto /
  ayudante) y `delete`. Permisos como `app_settings`: en modos que preguntan, descargar/cargar/liberar/usar/borrar
  piden confirmación; en **Control total** se hace solo, con la única excepción de una descarga que dejaría el
  disco con menos de 5 GB libres (o que no cabe), que se pregunta siempre (aviso fuerte); en modo Plan sólo
  recommend/search/list. El tamaño de la descarga sale del catálogo o de la lista de archivos de HF (caché 1 h).
- **`use`**: cambia el modelo en la base de datos (`conversation_update`) y emite `model_change` para que la
  interfaz ajuste su selector (misma lógica que tocarlo a mano); «por defecto» actualiza además el selector
  global del navegador; «ayudante» carga el modelo en la segunda ranura y activa `local_helper_for_small`.
- **`propose_options`** (`tools.py`): valida 1-6 tarjetas, 3 botones por tarjeta, textos cortos sin HTML
  (se rechaza «<») y botones con `reply` o `tool`+`args` sólo de `manage_models`/`app_settings`, validados con
  `precheck` igual que una llamada de la IA; el botón lleva `show` (qué cambiará) generado o escrito por la IA.
- **Tarjetas en el chat**: el servidor guarda los eventos `option_cards` en `meta.option_cards` del mensaje
  (se ven igual al reabrir, también en la app Android vía WebView) y los manda por SSE; `chat.js` los pinta en
  fila desplazable (`.opt-cards`, CSS nuevo reutilizando `tp-*`). Nuevo `POST /api/chat/card-action`: ejecuta
  EXACTAMENTE la acción guardada en la tarjeta (ids de tarjeta+botón; nada de lo que mande el cliente), marca la
  elección (`mark_card_choice`; tarjeta con una sola elección) y devuelve el estado para el botón en vivo
  («Descargando N %» con sondeo de `/api/hub/downloads`). «Borrar» fuera de Control total pide confirmación
  aparte en la propia tarjeta. Los botones de `manage_models` se ejecutan con un `ToolContext` mínimo que lleva
  el mismo `hub`/`llama`/hardware/conversación que el chat.
- **Prompt del agente** (`agent_prompt.py`): dos líneas nuevas (modelos → `manage_models`; 2-4 alternativas →
  `propose_options`). Etiquetas de herramientas en `models-ui.js`. `profiles.SMALL_TOOLS` incluye las dos
  herramientas nuevas para modelos locales pequeños.
- README: nueva sección «Gestionar modelos hablando y tarjetas con botones».
- Tests: `tests/test_lote20b_tarjetas.py` (18): esquema y herramientas permitidas de `propose_options`,
  guardado/recarga idéntica de tarjetas, ejecución exacta de la acción guardada (ignorando campos del cliente),
  botón inexistente o ya usado → error, «Borrar» con confirmación aparte, recommend con equipo simulado,
  download pide confirmación y respeta Control total (incluida la excepción de los 5 GB), `use` cambia la
  conversación, `delete` según modo, Plan bloquea escrituras, list/search con tarjetas, prompt, y una prueba
  Playwright que pulsa «Descargar» con descarga simulada (botón → «Descargando…»).

### Revisión del director (Claude, 2026-12-07)
Workers: parte A con `opencode/deepseek-v4.1-flash-free` (Go agotado); parte B empezada con el mismo (cuota
gratis agotada a medias), NVIDIA GLM sin respuesta y terminada con `zai-coding-plan/glm-5.3-flash`.
Arreglos del director tras revisar el diff y probar la interfaz en un servidor aislado:
- **«Qué cambiará» lo genera siempre G3** (`_describe_action`), sin recortar cambios: antes la IA podía
  escribir su propio `show` y un botón «Cambiará: tema» podía activar otra cosa (pulsar es la confirmación).
- **Los avisos fuertes piden confirmación aparte** también al pulsar un botón (ajustes de seguridad como
  `full_control`, descarga que deja < 5 GB): `card-action` devuelve `confirm_required`, como «Borrar».
- **Una acción fallida ya no bloquea la tarjeta** (antes quedaba «Elegiste: …» aunque fallase) y dos
  pulsaciones seguidas no la ejecutan dos veces (`CARD_BUSY`).
- **«Poner por defecto» sólo en modelos descargados** (sin descargar fallaba y bloqueaba «Descargar»).
- En propuestas de la IA, el «qué cambiará» de cada botón de acción se ve en la tarjeta (en móvil no hay
  `title`/hover).
- 4 tests nuevos en `tests/test_lote20b_tarjetas.py`. Comprobado a mano: tarjetas en escritorio y móvil
  (fila con desplazamiento), buscador con el cuadro vacío contra Hugging Face real (40 resultados) y filtro
  «Cabe en este equipo».
- Pendiente menor: con filtros locales («Cabe», GB) cada página trae pocos resultados (p. ej. 3) y hay que
  pulsar «Cargar más»; «Ver ficha» abre Modelos sin preseleccionar el modelo; el «chat directo» de Android no
  pinta tarjetas (no habla con el servidor; la app principal sí, por WebView).

---

## 2026-12-07 — Lote 20b (parte A): catálogo de recomendados actualizable y buscador con filtros (OpenCode)

Se implementan las **secciones 1 y 2** de `docs/encargos/encargo_lote20b_buscador.md` en la rama `lote/20b`.
Las secciones 3 (`manage_models`) y 4 (tarjetas/`propose_options`) quedan para el siguiente encargo.

- **Catálogo** (`g3g3ai/model_catalog.json` + nuevo `g3g3ai/model_catalog.py`): 18 modelos verificados en
  Hugging Face (Gemma 4 E2B/E4B/12B/26B-A4B/31B, Qwen 3.5 2B/4B/9B/27B/35B-A3B, Qwen 3.8 27B, Qwen4 35B-A3B,
  Granite 4.2 3B, SmolLM3 3B, Qwen3 Coder 30B-A3B, Qwen2.5 Coder 7B, Nomic Embed v1.5, BGE-M3) con archivo
  Q4_K_M exacto, bytes, mmproj, capacidades y «para qué». `load()`/`refresh()` descargan como mucho una vez al
  día desde `raw.githubusercontent.com/<repo del updater>/main/...`, con timeout de 5 s, caché en datos y
  validación de esquema/versión; si falla se usa la copia incluida. Repos y archivos comprobados en
  `.delegaciones/repos_comprobados.txt`.
- Repos verificados contra la API real de Hugging Face (`/api/models/<repo>` y `/tree/main`):
  `unsloth/gemma-4-E2B-it-GGUF`, `unsloth/gemma-4-E4B-it-GGUF`, `unsloth/gemma-4-12b-it-GGUF`,
  `unsloth/gemma-4-26B-A4B-it-GGUF`, `unsloth/gemma-4-31B-it-GGUF`, `unsloth/Qwen3.5-2B-GGUF`,
  `unsloth/Qwen3.5-4B-GGUF`, `unsloth/Qwen3.5-9B-GGUF`, `unsloth/Qwen3.5-27B-GGUF`,
  `unsloth/Qwen3.5-35B-A3B-GGUF`, `unsloth/Qwen3.8-27B-GGUF`, `unsloth/Qwen4-35B-A3B-GGUF`,
  `ibm-granite/granite-4.2-3b-GGUF`, `ggml-org/SmolLM3-3B-GGUF`,
  `unsloth/Qwen3-Coder-30B-A3B-Instruct-GGUF`, `Qwen/Qwen2.5-Coder-7B-Instruct-GGUF`,
  `nomic-ai/nomic-embed-text-v1.5-GGUF` y `gpustack/bge-m3-GGUF`.
- **Recomendador** (`g3g3ai/hardware.py`): `PICKS`/`TIER_PICKS` salen ahora del catálogo con el mismo formato;
  `recommend(hw, capabilities, max_gb)` añade `levels` (mejor + 2 alternativas por nivel), `best` y
  `next_step` desde Gemma 4 E2B. `picks_for()` lee el catálogo actual.
- **Buscador** (`g3g3ai/hub.py`, `server.py`, `static/index.html`, `static/js/local-models.js`,
  `static/style.css`): búsqueda con el cuadro vacío, filtros combinables (cabe, tamaño, GB, denso/MoE,
  capacidad, familia, autor, cuantización, licencia, idioma, actualizado), chips quitables, «Limpiar filtros»,
  orden, «Cargar más» por cursor, filtros en `localStorage` y «Recomendaciones actualizadas el …». La API
  `/api/hub/search` se mantiene igual; el UI usa la nueva `/api/hub/search/filtered`. Los archivos se piden con
  caché de 1 h y solo para los resultados visibles.
- Endpoints nuevos: `GET /api/hub/search/filtered` y `GET /api/models/catalog` (lanza la actualización diaria
  en segundo plano). `packaging/g3g3ai.spec` incluye el JSON.
- Tests: `tests/test_lote20b.py` (14). Suite completa `python -m pytest -q tests`: 448 passed, 6 skipped.
  `node --check` del JS tocado: OK. Informe en `.delegaciones/informe_20b_A.md`.

---

## 2026-12-06 (noche) — Prerelease 0.47.0 (`v0.47.0-pre`) (director: Claude Opus 5.5)

Decisión del usuario: sacar cuanto antes un prerelease funcional con lo ya hecho (lotes 9-21, 20A y resto del 20);
la versión definitiva (20b, 22, 23, 25, 24 y auditoría completa) sigue después con el método normal.

- Versión 0.47.0. Las etiquetas con guion (`v0.47.0-pre`) se publican como **versión preliminar** (`prerelease`,
  sin `make_latest`): las copias instaladas no se actualizan solas a ella (el actualizador usa `releases/latest`).
- **Gemma 4 E2B**: componente opcional SIN marcar en el instalador (sólo se descarga si se marca) y fuera del zip
  portátil (GitHub no admite archivos de más de 2 GB: Gemma pesa 3,1 GB + 1 GB de visión).
- Auditoría de seguridad de solo lectura con GLM 5.4 (informe completo en el scratchpad del director; 15 hallazgos).
  Arreglados para el prerelease:
  1. `run_app` pasa sus `args` por `sandbox.assess()` (misma lista de bloqueos que `run_command`), revisa el
     `script` de Blender con `hard_refs` y deja de admitir `unsandboxed`.
  2. Actualizador en Windows: el `.cmd` es ASCII y las rutas van por variables de entorno (cmd.exe no lee UTF-8:
     fallaba con carpetas de usuario con acentos); sin `DETACHED_PROCESS`; el portátil reabre G3 aunque falle la copia.
  3. Diagnóstico: oculta los secretos de `mcp_servers` (`*_TOKEN=`, `*_KEY=`…) y `usuario:contraseña@` en URLs.
  4a. Instalador: cierra también el `G3G3AI.exe` antiguo y mata el árbol de procesos (sin `llama-server`
      huérfano); la desinstalación cierra G3 antes de borrar.
  6/7. Al bloquearse con datos en memoria, la interfaz se recarga (nada queda detrás de la capa); una pestaña en
      segundo plano ya no bloquea la app.
  8. Portátil sin modelo incluido: `models_dir` por defecto en `datos\modelos`.
  10. Piper, embeddings, Tesseract, Pandoc y Kokoro sin marcar en el instalador y fuera del portátil («aún no lo usa
      G3»): eran ~785 MB de descargas sin efecto.
  Tests: `tests/test_prerelease_fixes.py` y prueba del actualizador adaptada.
- **Primer intento de CI fallido** (run 47675716031): Android lint (`includeSubdomains` en `network_security_config.xml`)
  y 14 tests en Linux. Causa principal, **bug real**: `llama.port_is_free` hacía `bind` sin `SO_REUSEADDR`; en
  Linux/macOS el puerto del motor recién cerrado queda en TIME_WAIT y G3 lo daba por «ocupado por otro programa»
  al cambiar de modelo (y al medir el borrador o resumir). Arreglado fuera de Windows. Además: navegador sin
  ventana en Linux sin `DISPLAY` (antes `HEADLESS` se leía al importar y los tests no podían cambiarlo), espera al
  cerrar el motor al salir, y dos tests con binarios falsos sin permiso de ejecución / nombre de GIMP de Windows.
  Commit `d5ed475`; la etiqueta `v0.47.0-pre` se movió a él (no llegó a publicarse nada con la anterior).
- **Publicado** el 2026-12-06 (run 47690643683, commit `5e39bdc`): https://github.com/varelacambon15/G3G3AI/releases/tag/v0.47.0-pre
  Tras el primer intento hicieron falta 3 vueltas más: Chromium de Playwright en CI de Windows, zip portátil sin
  Gemma (`fetch_extras.para_portable`, >2 GB) e instalador (nunca se había compilado; probado ya en local con Inno
  Setup 6.7.3: Gemma colgaba los extras y salía marcada, los .zip no se extraían, `GetSHA256OfFile`, desinstalación
  silenciosa conservando datos). Plan hasta la definitiva: `docs/PLAN.md` (incluye el lote 26 nuevo).
- **Republicado** el mismo día tras la prueba en el Ultra 5 del usuario: Sophos («Lockdown») bloqueó el
  `cmd.exe` → PowerShell del instalador (no cerró la G3 anterior ni extrajo los .zip) y la nueva G3 se cayó con
  `sqlite3.OperationalError: database is locked`. Arreglo: instancia única (`desktop._claim_instance`, mutex
  `Local\G3-instancia-unica` / `flock`), espera a la otra G3, `sqlite3.connect(timeout=30)` y aviso legible en vez
  del traceback. El instalador sin PowerShell queda en el lote 24 (`docs/PLAN.md`); en ese equipo se usa el portátil.
- **Pendiente para la definitiva (de esa auditoría):** contador de intentos del PIN persistente (5), cierre
  ordenado al actualizar en vez de `os._exit` (4b), SHA-256 incorrecto que se instala si se sigue (9) y sumas del
  resto de extras, restos al desinstalar (11), ImageMagick vs `convert.exe` de Windows y `--version` de binarios de
  carpetas de usuario (12), `digest` obligatorio en el actualizador (13), actualización Linux con `rm -rf` (14),
  `--reset-lock` en `G3.exe` (15). Del lote 20: temperatura por modelo limitada por `agent_temperature` con
  herramientas; `local_only` no está en `selfconfig`.

## 2026-12-06 · Claude (Sonnet 5.5) · Lote 20c: ajustes por modelo, velocidad, borrador y «solo local»

- **Ajustes por modelo** (`local_model_settings[nombre.gguf]` = temperatura, contexto, capas en la gráfica, instrucciones, borrador):
  `GET/PUT /api/models/local/settings?name=`. `LlamaManager.load` los usa si el llamador no fija `ctx`/`gpu_layers`; en el chat local la
  temperatura del modelo se combina con la del agente (mínimo de ambas, como antes) y las instrucciones se AÑADEN al prompt de sistema.
- **Velocidad medida**: `POST /api/models/local/speed {name}` (carga si hace falta, `quick_bench(64)`, guarda tok/s, fecha y motor en
  `local_speed_tests`). El listado `/api/models/local` trae también `speed`, `settings` y `family`.
- **Borrador especulativo**: `GET/POST/DELETE /api/models/local/draft`. Las opciones (`--model-draft`/`-md`, `--draft-max`,
  `--gpu-layers-draft`/`-ngld`) se leen del `--help` real del motor (`llama.draft_flags`) y sólo se usan las que existen. El POST mide sin y con
  borrador y SÓLO guarda si mejora >= 10 %. El tamaño del borrador cuenta en el contexto automático y en `fits_together`.
- **Solo modelos locales** (`local_only`, sincronizable): `provider_for` rechaza la nube con «Modo solo local activo» (chat, equipo, comparar),
  `provider_available` la da por no disponible (Auto, perfiles) y las tareas programadas no se ejecutan. El selector oculta la nube.
- **Respaldo sin conexión**: un `ConnectError/ConnectTimeout` de la nube añade `offline_fallback: {model}` al evento de error y el chat
  muestra «Responder con <modelo>» (reenvía con ese modelo local sólo para ese envío).
- Interfaz: tres botones en cada ficha de modelo (Ajustes de este modelo, Medir velocidad, Acelerar con modelo borrador) en `local-models.js`.
- Pruebas: `tests/test_lote20c.py` (10) + `test_lote20.py` + `test_lote15.py` en verde. NO se ha lanzado la suite completa.
- **Pendiente (fuera de alcance)**: búsqueda semántica con embeddings (punto 9) y cargar la visión bajo demanda. Contexto y capas del modelo
  se aplican en la siguiente carga (no recargan solos); la temperatura sólo se aplica en el chat principal (no en comparar).


## 2026-12-06 (noche) — Lote 21 Parte A: música y vídeo + integración 21B (director: Claude Opus 5.5, hecho a mano)

**Integrado:** lote 21B (programas del PC, `run_app`, Blender; worker GLM 5.3 Flash) revisado y fusionado
(conflicto sólo en este archivo; se conservaron ambas entradas).

**Parte A (escrita por el director, a petición del usuario):**
- `g3g3ai/media.py` (nuevo): trabajos largos enviar → consultar → descargar, con progreso, cancelación
  (`threading.Event`, también cancela en el proveedor) y tiempo máximo (`media_timeout_min`, 15 min).
  - **Replicate** (comprobado en replicate.com/docs/reference/http): `POST /v1/models/{dueño}/{nombre}/predictions`
    o `POST /v1/predictions` con `version` si el modelo lleva `:versión`; `Authorization: Bearer`; cancelar con
    `POST …/cancel`; los archivos de `replicate.delivery` se descargan con la misma cabecera.
  - **fal.ai** (comprobado en fal.ai/docs/model-apis/model-endpoints/queue): `POST https://queue.fal.run/<modelo>`,
    `Authorization: Key …`, se usan `status_url`/`response_url`/`cancel_url` devueltos (cancelar = `PUT`).
  - El formato de salida depende del modelo: `find_url` busca la primera URL (prefiere la extensión esperada).
  - **Música local**: comando del usuario (`music_command`) con `{prompt}` `{output}` `{duration}`, sin shell.
  - Vídeo local = montaje con FFmpeg vía `run_app` (no hay generación local con IA).
  - **No añadidos** por no comprobar su API: ElevenLabs música, OpenAI/Google vídeo (Sora/Veo). Pendiente.
- Ajustes nuevos (`config.py`): `music_*`, `video_*`, `video_confirm`, `media_timeout_min`, `replicate_api_key`,
  `fal_api_key` (estas dos en `SECRET_KEYS`: enmascaradas y fuera del diagnóstico, que ahora usa `SECRET_KEYS`).
  Proveedor/modelo/parámetros/claves en `SYNC_KEYS`; carpetas y comando local NO (son de cada equipo).
- Herramientas `generate_music` / `generate_video` (`tools.py`): sólo si hay proveedor configurado y fuera de Plan;
  progreso en vivo por el mismo canal que `run_app`; `generate_video` pide confirmación (aviso fuerte) si
  `video_confirm` y no hay «Control total». El resultado va por el canal de imágenes y el chat pinta
  `<audio>`/`<video>` según la extensión (`mediaPlayer` en `core.js`, con tarjeta de archivo).
- Interfaz: Ajustes → Multimedia reúne Imágenes, Música, Vídeo y Voz (mismas claves; sólo cambia la pestaña) y una
  tarjeta «Probar música y vídeo» (`/api/media/status`, `/api/media/generate`). Menú + → «Generar música» /
  «Generar un vídeo» (sólo con proveedor; si no, «configurar en Multimedia»).
- Tests: `tests/test_lote21a.py` (10, proveedores falsos con `httpx.MockTransport`).

**Pendiente:** prueba real con una clave de Replicate o fal.ai (no hay en este equipo); si `music_dir`/`video_dir`
apuntan fuera de las carpetas visibles, el reproductor no podrá servir el archivo (por defecto van dentro de la
carpeta de imágenes, que sí se ve).

## 2026-12-06 (tarde-noche) — Integración 16, 17, 17b, 18 y 19 + commit de seguridad (director: Claude Opus 5.5)

- **Integrados** (detalle en sus entradas): 16 datos/ajustes, 17 reorganización de la interfaz, 17b marca «G3» +
  instalador Inno Setup + zip portátil, 18 comodidad, 19 gasto/bloqueo/diagnóstico.
- **Correcciones del director al revisar:**
  - 19: `Config.update_public` ya no acepta claves de bloqueo (se podía quitar el PIN guardando Ajustes); test nuevo.
  - 17+19: tarjeta de bloqueo en la pestaña «Permisos»; `budget_monthly`/`budget_hard_stop` en «Datos y dispositivos».
  - 17b: bloque `_PORTATIL` duplicado en `config.py`; iconos binarios restaurados tras la fusión; **9 URLs rotas** del
    instalador (`g3-setup.iss`, `extras.json`) corregidas y fijadas a versiones reales: llama.cpp b13028 (CPU/Vulkan),
    whisper.cpp b5907 + modelo de `ggerganov/whisper.cpp`, FFmpeg 7.1.1 (GyanD), Python 3.12.16 (pbs 20261201),
    MinGit 2.56.1.2, stable-diffusion.cpp master-1202 (Vulkan), Tesseract 5.4.0 (UB-Mannheim en GitHub), Kokoro
    (thewh1teagle/kokoro-onnx). Las 22 URLs responden.
- **Decisiones del usuario:** nombre visible «G3», icono monograma naranja `#E2703A` (interno sigue `g3g3ai`);
  instalador + zip portátil (sin `.exe` suelto ni puente de actualización: instalará a mano); modelo incluido solo
  Gemma 4 E2B (~3,1 GB con visión); en Control total la gestión de modelos no pregunta salvo si el disco quedaría
  con < 5 GB.
- **Pendiente:** lote 20 parte A en curso (Radeon), 21B en curso (programas del PC), luego 20 resto, 20b
  (buscador/recomendador/tarjetas `propose_options`), 21A, 22, 23, 25 y 24 (consolidación). Antes de la release:
  auditoría completa del director y corrección directa. Las versiones fijadas del instalador deberían regenerarse en
  la compilación (anotado para el 24). SHA-256 de los extras salvo Gemma: sin rellenar.
- **Verificación:** suites por lote en verde (último completo del 18: 386 passed, 6 skipped).
## 2026-12-06 · OpenCode (coder) — Lote 21, Parte B: Programas del PC (Blender y compañía)

**Objetivo:** que la IA use programas instalados en el equipo (Blender, FFmpeg, ImageMagick, Inkscape,
GIMP, LibreOffice, Krita, Audacity, Godot) en modo sin ventana con una herramienta nueva `run_app`,
con detección, vista del resultado y ayudas específicas para Blender. La Parte A (música, vídeo, voz)
se hará en otra tanda: la pestaña «Multimedia» de Ajustes se crea SOLO con el bloque «Programas del PC».

**Hecho:**

- **`g3g3ai/pcapps.py` (nuevo):** detección de programas aunque no estén en el PATH: busca en PATH,
  registro de Windows (App Paths y Uninstall, HKLM/HKCU 64/32 bits), Program Files (2 niveles),
  `steamapps/common` (Steam) y rutas típicas de Linux/macOS. Guarda ruta y versión. Caché de 10 min
  (`find`/`cached`/`detected`, refresco en segundo plano para no relanzar la detección en cada mensaje)
  y rutas a mano del usuario en `pc_apps_paths` (nueva clave en `config.py` DEFAULTS; **no** está en
  `SYNC_KEYS`: son rutas de este equipo). `blender_script()` genera el .py para
  `blender --background --python`: plantilla base antepuesta (limpia la escena salvo `keep_scene`,
  unidades métricas, guarda `escena.blend` en la carpeta de trabajo, vista previa PNG baja resolución
  con Eevee/Workbench que restaura el motor pedido; cámara y sol temporales si la escena no tiene,
  encuadre con `to_track_quat('-Z','Y')` —las cámaras miran por -Z—) y errores de Python marcados
  con `G3_ERROR_PYTHON`.
- **Herramienta `run_app` en `tools.py`:** mismo permiso que `run_command` (está en `COMMAND_TOOLS`:
  modo `ai_commands`, rutas protegidas en `args`, `sandbox.wrap` en Linux, `unsandboxed`, aprobación
  con aviso). `app="pc_apps"` lista lo detectado. Salida en vivo, cancelación y tiempo máximo
  (600 s por defecto) por el mismo camino que `run_command` (`tool_events`); listado de **archivos
  producidos** (mtime ≥ inicio, 2 niveles, sin `tarea_blender.py`); salida al modelo limitada (últimas
  150 líneas + errores). Imágenes: al chat (`ctx.generated`) y, si el modelo ve (`ctx.vision`),
  adjuntadas como `ctx.tool_image` para que revise y corrija; sin visión devuelve nombre,
  dimensiones (cabecera PNG/JPEG) y tamaño. Se ofrece sólo si `pcapps.detected()` (caché, no escaneo).
  Instrucciones de Blender en `system_hint()` (vista previa tras cada cambio, exportar GLB/FBX/OBJ,
  no usar operadores de interfaz).
- **Interfaz:** pestaña nueva **Multimedia** en Ajustes (`data-stab="media"`, alias `multimedia`) con
  el bloque «Programas del PC»: lista con estado/versión, campo de ruta corregible, «Volver a buscar»
  y «Guardar rutas». Endpoints `GET/PUT /api/pcapps` (el PUT valida que la ruta exista e invalida caché).
- **Tests (`tests/test_lote21.py`, 13):** detección con carpetas falsas, registro simulado, caché y
  prioridad de rutas manuales; `run_app` sólo se ofrece con programas detectados y respeta permisos
  (Plan/off, rutas protegidas, cwd fuera de modificables); tiempo agotado y cancelación matan el
  proceso; archivos producidos con dimensiones y adjunto al modelo con visión; plantilla de Blender
  ejecutada de verdad contra `tests/fake_blender.py` (bpy mínimo: guarda .blend, escribe PNG 64x48,
  captura `ValueError('boom')` como `G3_ERROR_PYTHON`); endpoints `/api/pcapps`; `pc_apps_paths`
  fuera de SYNC_KEYS.
- **Prueba real (Blender 5.3.0 instalado en este PC):** detectado vía registro en
  `C:\Program Files\Blender Foundation\Blender 5.3\blender.exe`; tarea de cubo con la plantilla:
  **G3_OK en ~10–18 s** por corrida, render en
  `C:\Users\varel\AppData\Local\Temp\opencode\l21_blender\vista_previa.png` (cubo encuadrado y con
  luz; las primeras corridas salían grises: se corrigió el eje de la cámara temporal y se añadieron
  luz/cámara temporales). `escena.blend` y `vista_previa.png` quedan en la carpeta de trabajo.
- **Verificación:** `pytest -q tests` completa en verde (ver abajo); `node --check` de `settings.js`.
- **Pendiente (Parte A, otra tanda):** bloque Música/Vídeo/Imágenes en la pestaña Multimedia,
  `g3g3ai/media.py`, `generate_music`/`generate_video`, menú «+», reproductores en el chat. La
  pestaña Multimedia queda creada pero sólo con «Programas del PC».

---

## 2026-12-06 · OpenCode (coder) — Lote 18: comodidad de uso diario


**Objetivo:** atajos de teclado con chuleta, búsqueda con resaltado en Ajustes, conversaciones muy largas
fluidas (paginación) y pequeñas comodidades (borradores, arrastrar y soltar, pegar imagen).

**Hecho:**

- **Buscador de Ajustes (ya existía, completado):** el filtrado sin acentos, entre pestañas y con Esc ya
  funcionaba (y la paleta Ctrl+K ya buscaba ajustes). Añadido el **resaltado de la coincidencia**:
  `<mark data-hl>` en los textos de las opciones visibles (`settings.js`, `highlightSettingMatches`),
  con restauración limpia al borrar la búsqueda.
- **Atajos y chuleta (`main.js`, `index.html`):** nuevos **Ctrl+N** (nueva conversación), **Ctrl+Mayús+S**
  (barra lateral), **Ctrl+,** (Ajustes), **Ctrl+/** (chuleta), **Ctrl+Mayús+C** (copiar última respuesta),
  **Ctrl+Mayús+;** (copiar último bloque de código) y **↑** en el cuadro vacío (editar el último mensaje).
  Diálogo «Atajos de teclado» agrupado (General/Conversación), también en el menú «⋯» (`#top-shortcuts`)
  y en la paleta Ctrl+K; muestra **⌘ en Mac**. Los atajos que ya existían (Ctrl+K, Ctrl+Mayús+O/M/I,
  Esc para detener, Mayús+Tab, dictado) se han dejado como estaban. El diálogo se registra en la lista
  de atajos del sistema de escritorio vía texto, sin capturar los atajos reservados del navegador
  (Ctrl+N y Ctrl+Mayús+C no llegan a la página en Chrome; sí en la app de escritorio y Android).
- **Conversaciones largas:** `GET /api/conversations/{cid}` admite ahora **`?limit=N&before=<id exclusivo>`**
  y devuelve `total`, `offset` (índice absoluto del primer mensaje) y `has_more`; las ramas se siguen
  calculando con la lista completa (índices de `branchNav` intactos). `openConversation` pide una ventana
  de 40 (centrada en el mensaje buscado cuando hay salto desde búsqueda) y el botón «Ver anteriores»
  **carga del servidor** (`?before=`) en vez de sólo repintar del caché; el pintado parcial que ya existía
  se queda igual cuando la conversación entera está en memoria (p. ej. tras una rama). Búsqueda, exportar,
  checkpoints y reenganche del streaming no cambian de endpoint.
  **Medición (600 mensajes sintéticos, local):** API completa 86 ms / 158 KB → ventana 8 ms / 11 KB
  (~11× más rápida, ~14× menos datos); apertura completa navegación→pintado: **74-100 ms** (40 mensajes
  pintados, botón «Ver 560 mensajes anteriores»).
- **Comodidades (`chat.js`):** **borrador por conversación** (`draft:<cid>` en localStorage; se guarda al
  escribir, al cambiar de conversación, al ocultar la página; se limpia al enviar o encolar; guarda que no
  pisa el borrador persistido antes de la primera carga), **arrastrar y soltar en toda la ventana** (velo
  «Suelta para adjuntar» con `body.dropping`; no duplica si el cuadro de mensajes ya gestionó la caída) y
  **pegar imagen del portapapeles** en el cuadro y fuera de él (sólo imágenes, sin robar Ctrl+V a otros
  campos).
- **CSS (`style.css`):** velo de arrastre, resaltado `mark[data-hl]` y estilos del diálogo de atajos (`kbd`).
- **Tests:** `tests/test_lote18.py` — 3 de API (ventana, `?before=`, 404) y 4 de interfaz (buscador con
  resaltado y Esc; chuleta con Ctrl+/ y desde el menú; borrador al cambiar de conversación; 600 mensajes
  abren en <1 s con ventana de 40 y carga del servidor al pulsar «Ver anteriores»).
- **README:** sección Atajos ampliada y mención de borradores/arrastrar/pegar.

**Pendiente / notas:** la ventana con salto por búsqueda carga el mensaje buscado y ~20 mensajes después
(no hay paginación hacia delante); Ctrl+N y Ctrl+Mayús+C son reservados del navegador Chrome (funcionan en
la app y en WebView); `sw.js` sin lista de precacheado, no hace falta versión nueva para los JS cambiados.

## 2026-12-06 · OpenCode (coder) — Lote 17b: nueva marca «G3» con icono naranja

**Objetivo:** la app pasa a llamarse **G3** en todo lo que ve el usuario, con el icono naranja mandarina
`#E2703A` (maestro en `scratchpad/g3icon/g3-icon.svg`, ya generado) y acento de interfaz naranja. Sin tocar
compatibilidad de datos: paquete `g3g3ai`, carpetas de datos/config, `g3g3ai.db`, `.g3bak`, cabeceras API,
`applicationId` Android, ID de extensión, claves de configuración, esquema UDP de descubrimiento (`"G3G3AI?"`)
ni User-Agent del móvil.

**Hecho:**

- **Nombre visible:** «G3» en título/`<title>`, barra lateral, diálogos, avisos, bandeja y ventana rápida
  (estáticos + Java Android), extensión del navegador (name/short_name, títulos), app Android
  (`android:label`), README (título y textos; línea «Antes llamada G3G3AI»), ejecutable e instalador
  (`packaging/g3g3ai.spec` → `G3.exe` / `G3.app` en modo carpeta COLLECT también en Windows y Linux).
  Quedan sólo usos internos justificados (rutas `~/G3G3AI-*`, `G3G3AI.md`, env vars `G3G3AI_*`, repo URL,
  `APP_ID "G3G3AI.Desktop"`, nombres en minúscula `g3g3ai` de módulo/MCP/tipos de mensaje).
- **Iconos:** copiados de `scratchpad/g3icon/out/` a `g3g3ai/static/` (icon.svg + PNG 32/192/512, añadidos al
  `manifest.webmanifest`), `packaging/` (icon.ico multi-tamaño + icon.png, usado por bandeja y PyInstaller),
  `browser-extension/icons/` (añadidos al `manifest.json`, versión 1.1.0) y `android/app/src/main/res/`
  (mipmap-* y adaptativo anydpi-v26 con fondo `#E2703A`); manifest Android con `android:icon`/`roundIcon`
  apuntando a mipmap, Java usa `R.mipmap.ic_launcher`, vector azul antiguo retirado. `versionCode 19`,
  `versionName "0.47.0"`.
- **Acento AA:** `--accent: #e2703a` (claro) / `#e8865a` (oscuro); los botones con texto blanco usan tonos más
  oscuros `--accent-btn` (#b0572d claro → **4.94:1**, #ba5a2c oscuro → **4.58:1**, ambos ≥ 4.5:1 AA verificado
  con getComputedStyle). Pantalla de bienvenida: icono naranja + «G3».
- **Instalador y portátil (Windows):** `packaging/g3-setup.iss` (Inno Setup 6.5+: por usuario sin admin en
  `{localappdata}\Programs\G3`, menú Inicio + escritorio opcional, casilla «Iniciar G3 con Windows» que escribe
  el mismo valor `Run\G3` que la app, cierra G3 de forma ordenada antes de instalar, componentes descargados
  de sus fuentes oficiales con tamaños, SHA-256 verificado con GetSHA256, licencias en `licencias\`,
  desinstalador que pregunta si se conservan conversaciones/ajustes (por defecto SÍ) y limpia restos visibles de
  `G3G3AI.exe`). `packaging/extras.json` fija versiones/sumas (fuente común del instalador, del zip portátil y
  de `fetch_extras.py`, que ahora lee de ahí y verifica SHA-256). Zip portátil con `portable.txt`: `config.py`
  guarda datos y ajustes en `datos\` al lado del exe. Gemma 4 E2B Q4_K_M + mmproj-F16 (nombres/SHA-256 reales
  de HF, repos `unsloth`) a `<programa>\modelos`; si está, `models_dir` apunta allí y el modelo se autocarga al
  primer arranque (`last_model`/`autoload_last_model`); si no, el asistente de primer arranque actúa de
  recomendador.
- **Actualizaciones:** `updater.py` distingue instalada (descarga `G3-Setup-<versión>.exe`, `/VERYSILENT
  /SUPPRESSMSGBOXES /CLOSEAPPLICATIONS` tras cerrar la app; el instalador la reabre) y portátil (zip que se
  copia encima conservando `datos\`; en Linux `G3-linux-x64-portable.tar.gz` cambiando la carpeta). Sin puente
  para versiones antiguas: no se publica `G3G3AI.exe`.
- **CI y script local:** `build.yml` compila en modo carpeta, prueba `dist\G3\G3.exe` y el portátil, instala
  Inno Setup (choco) y publica `G3-Setup-<versión>.exe`, `G3-windows-portable.zip`,
  `G3-linux-x64-portable.tar.gz`, `G3G3AI-macos.zip` (sin renombrar) y `G3-android.apk`. `compilar-windows.ps1`
  genera el portátil y avisa si falta Inno Setup (entonces sólo zip); `.bat` actualizado.
- **Autostart migrado:** `desktop_extras.py` usa valor `G3` y borra el `G3G3AI` antiguo al activar (sin
  duplicados). **Capturas:** `docs/capturas/principal-{claro,oscuro}.png` (Playwright, script
  `packaging/capturas_ui.py`).
- **Tests:** `test_app.py` (updater con releases falsas para instalada y portátil, fetch_extras desde
  extras.json, carpeta protegida sigue siendo `G3G3AI`) y `test_desktop_extras.py` (migración de la clave Run).

**Pendientes / riesgos:**

- Sumas SHA-256 vacías en `extras.json` para la mayoría de extras (sólo Gemma y mmproj tienen la real de HF):
  la verificación se activa al rellenarlas; hasta entonces esos extras se descargan sin verificación (se avisa
  por consola). Completar con las sumas oficiales de cada fuente.
- URLs de extras con versión fijada a ojo (llama.cpp y sd.cpp usan `releases/latest/download/<nombre>`, que
  exige que el nombre del asset encaje; si cambia el patrón, `fetch_extras.py` lo avisa y la app puede
  descargar el componente luego). Revisar en la primera compilación de CI.
- El instalador (.iss) requiere Inno Setup 6.5+ por `GetSHA256`; no se ha podido compilar el .iss aquí (no hay
  ISCC en este equipo).
- «Gemma ~1,5 GB» del encargo: el Q4_K_M real pesa ~3,1 GB + mmproj (~1 GB); el texto de la casilla refleja el
  tamaño real.

**Verificación:** pytest completo en verde (ver abajo), `node --check` de los JS tocados, JSON de la extensión
y XML de Android válidos, `grep -ri G3G3AI` sólo con usos internos justificados, capturas claro/oscuro con
contraste AA del acento.

---
## 2026-12-06 · OpenCode (coder) — Lote 20 (parte 1): modelos locales de primera (puntos 1, 2, 3 y 8)

**Objetivo:** selector con TODOS los GGUF descargados, modelo por conversación, dos modelos locales a la vez
(principal + ayudante, con expulsión LRU) y precarga al elegir un modelo en una conversación vacía.
Pendiente para la parte 2: puntos 4 (ajustes por modelo), 5 (medición de velocidad guardada), 6 (especulativa),
7 (solo-local) y 9 (embeddings).

**Hecho:**

- **Punto 1 · Selector con todos los modelos.** `/api/models/local` devuelve ahora, además de los datos de
  siempre, `label` (nombre legible, corta en la marca de cuantización), `fit` («Cabe»/«Justo»/«No cabe» con la
  lógica de `hardware.py::auto_ctx_info`, contando la RAM que ya ocupan los modelos cargados), `fit_detail`,
  `tps` (de `local_speed_tests`, se rellenará con el botón «Medir velocidad» de la parte 2) y `loaded`
  («Cargado»). `models-ui.js::loadProviders` construye el grupo «En este equipo» con una entrada por GGUF de chat
  (`local::<ruta>`); las insignias se ven en el selector y en la tarjeta de información. Al enviar con un modelo
  no cargado, el chat muestra el avance («Cargando X… N s») como ya hacía y la píldora de estado muestra el
  porcentaje de `progress`.
- **Punto 2 · Modelo por conversación.** La conversación ya guardaba `provider`+`model`; ahora `model` puede ser
  la ruta del GGUF (o solo su nombre: `resolve_local_model` lo busca en la carpeta de modelos). Al abrir un chat
  el selector recupera su modelo (`openConversation`, que ya existía) y al enviar sin modelo explícito se usa el
  de la conversación. Volver a un chat cuyo modelo ya está cargado en cualquier ranura lo reutiliza sin recargar
  (`LlamaSlots.slot_of`).
- **Punto 3 · Dos modelos a la vez.** Nueva clase `LlamaSlots` en `llama.py`: dos ranuras («main» en
  `llama_port` y «helper» en el primer puerto libre a partir de ese) con la MISMA interfaz que `LlamaManager`
  (delega en la ranura activa) para no cambiar a quien la usa. `LlamaManager` acepta `port` y `role`; solo
  «main» escribe `last_model`. Cargar con `local_max_loaded=2`: si el nuevo ya está cargado se reutiliza; si hay
  ranura libre se comprueba con `fits_together()` (misma cuenta de memoria que `hardware.py`: primero contexto,
  después `--cache-ram`, como el lote 15) y si no caben se libera el usado hace más tiempo (LRU) avisando con
  texto claro (`pair_notice`, que sobrevive al `touch()` de la carga). `status()` incluye `slots`, `max_loaded`,
  `helper` y `port` por ranura. `/api/models/local` (DELETE) solo para la ranura del modelo borrado.
  Elección de diseño: **procesos separados** — no hay binario de `llama-server` instalado en este PC para
  comprobar un modo router (`--help`), y dos procesos en puertos distintos es lo que ya usa el proxy `/v1` y
  evita depender de una función experimental. El ayudante solo se usa en tareas pequeñas si se activa
  `local_helper_for_small` (desactivado por defecto): por ahora en los títulos de chat (`titling.cheapest`
  devuelve el pseudo-proveedor `local-helper` y `provider_for` resuelve a su puerto); ventana rápida y equipo
  quedan para la parte 2. Ajustes nuevos en Ajustes → Modelos locales: `local_max_loaded` (0 = automático: 1 con
  menos de 16 GB de RAM, 2 con más; este PC con 8 GB → 1) y `local_helper_for_small`, con explicación sencilla.
  Ninguna se sincroniza (dependen del equipo).
- **Punto 8 · Precarga.** Al elegir un modelo local en el selector con la conversación vacía (o sin ella), la
  interfaz lanza `/api/llama/load` en el acto (toasts + píldora con porcentaje) sin esperar al primer mensaje;
  si ya se está cargando o está cargado, no se toca nada.
- **Cierre limpio:** `unload()` para las DOS ranuras y `idle_unload` las revisa ambas; `atexit` de cada
  `LlamaManager` se mantiene (ningún `llama-server` huérfano). Cubierto por tests.

**Prueba real (PC de pruebas, 8 GB RAM, RX 580 4 GB):** con la configuración real (`C:\Users\varel\Models`):
Qwen3.5-4B-Q4_K_M (2,6 GB), LFM3-1.7B-Q4_K_M (1,0 GB) y nemotron-asr-0.6b (0,6 GB, voz). Con la RAM libre real
de la sesión (0,3 GB) la insignia da «No cabe» para los tres y `fits_together` dice que NO caben dos a la vez —
coherente con el estado del equipo, no un fallo. Con el equipo despejado (~5 GB libres), Qwen3.5-4B solo cabe
justo y con `local_max_loaded=2` los dos de chat (3,6 GB) solo entrarían con contexto pequeño y sin VRAM para
ambos (4 GB de VRAM cubren el Qwen pero no los dos). **Pendiente real:** el motor llama.cpp NO está instalado
en este PC (`find_llama_server` → None), así que los tok/s reales no se pudieron medir; instálalo desde
Modelos → Motor y anótalos al validar la parte 2.

**Verificación:**

- `python -m pytest -q tests` (ver resultado de la suite completa más abajo; los 8 tests nuevos de
  `tests/test_lote20.py` van en verde: insignias, modelo por conversación, dos modelos, LRU con aviso,
  ayudante solo si se activa, precarga, cierre sin huérfanos y valor por defecto de `local_max_loaded`).
- `node --check` de `models-ui.js` y `settings.js`.

**Pendientes (parte 2):** puntos 4–7 y 9 del encargo; ayudante en ventana rápida y equipo; botón «Medir
velocidad» y tok/s reales; prueba de carga con el motor instalado.

## 2026-12-06 · OpenCode (coder) — Lote 14: agente, equipo, tareas y navegador (correcciones de auditoría)


**Objetivo:** corregir los hallazgos de `audit/informe_agente.md` (A2, M1-M4, B1-B5, B8, UX-1/4/5) sin tocar A1
(codificación de `__main__.py`) ni B7 (borrar conversación en curso), que lleva otro lote.

**Hecho:**

- **A2 (documentación honesta):** los permisos por defecto SIGUEN en «Automático» (decisión del usuario); se
  corrigen `README.md` (permisos, control total, comandos, juegos, MCP y «pasos máximos = 100»), la ayuda del
  diálogo MCP en `panels.js` y la descripción de `run_command` en `tools.py`.
- **M1** `tools.py::_protected_reasons`: los argumentos de texto de `mcp__*` barren SIEMPRE las rutas
  protegidas (nuevo `_text_values`) y dan `PROTECTED_REASON` → obliga a preguntar aunque sea «Automático».
- **M2** `tools.py::run_batch`: `finally` que cancela las tareas paralelas lanzadas al cancelar el turno.
- **M3** `server.py::run_task`: `except Exception` → `_stop_task_run(task)` antes de devolver «Falló»;
  `tasks.py::chat_attempt` cuenta `effect_*` al LLEGAR cada `tool_call`/`tool_result` (el `done` lo confirma).
- **M4** `browser.py`: `DANGEROUS` ampliada (compra, pedido, finalizar, aceptar, términos, suscri*, donar,
  order, place order, buy now…), `select` analiza también el texto de la OPCIÓN y `press` Enter es sensible
  cuando la página tiene formularios (`page_forms` se guarda en el snapshot).
- **B1** `TaskStore.delete(tid, with_convs)` + `GET /api/tasks` con `convs` + `DELETE …?with_convs=1`; el
  diálogo de `panels.js` ofrece «Borrar también sus N conversaciones» (marcada por defecto, con `uiForm`).
- **B2** «Permitir siempre aquí» persiste en la tabla nueva `conv_allow` (`db.conv_allow/add_conv_allow/
  clear_conv_allow`): el servidor lo recupera al abrir la conversación y lo guarda con `ToolContext.on_allow`.
  Nunca ampara rutas protegidas ni acciones sensibles (siguen preguntando).
- **B3** `chat.js::notifyApproval(ev, cid)`: si la aprobación es de OTRA conversación, toast global con
  botón «Ir» (y notificación del sistema).
- **B4** `server.py`: los eventos `approval` entran en `trace` y `approval_result` les pone `state`
  (approved/denied/expired) → quedan en `meta.tools` y se pintan en solo lectura.
- **B5** `Files.search` con `SEARCH_DEADLINE` (60 s) y `truncated/reason` como `grep`; el aviso llega en la
  propia herramienta y en `/api/files/search` (`local-models.js` lo enseña).
- **B8** `tasks.py`: bloqueo de instancia única por carpeta de datos (`scheduler.lock` con PID vivo;
  `acquire_instance_lock`/`release_instance_lock`). Si otra instancia viva ya lo tiene, este proceso NO arranca
  el planificador y lo registra en el log (se decide en el `lifespan` de `server.py`).
- **UX-1** cuenta atrás en la tarjeta de aprobación («Quedan 12:30; si no respondes se deniega sola») y estado
  `expired` con texto claro al caducar (`ts`/`timeout` en el evento, `timed_out` en `approval_result`).
- **UX-4** el chip `.perm-chip` de la barra del chat muestra el modo real (Automático / Preguntar / Control
  total / Plan, y «Desactivado» si no hay ninguno) y abre el selector existente (`permMenu`).
- **UX-5** botón «Reintentar» junto a la última ejecución fallida en la lista de Tareas.

**Verificación:** `python -m pytest -q tests` → **323 pasan, 6 omitidas** (13 min; antes 309). `node --check`
en todos los JS tocados. Pruebas nuevas en `tests/test_lote14.py` (14).

---

## 2026-12-06 · OpenCode (coder) — Lote 12: navegador para el agente y extensión de Chrome/Edge

**Objetivo:** que el agente use un navegador real (como «Claude in Chrome») y una extensión MV3 para el navegador.

**Hecho:**

- `g3g3ai/browser.py` (nuevo): Playwright async, ventana única y visible (Edge → Chrome → Chromium de
  Playwright) con perfil propio en `DATA_DIR/browser-profile`, auto-cierre a los 15 min sin uso y worker con
  bucle propio (da igual el bucle del llamante). Herramienta `browser` con `open/snapshot/click/type/select/
  press/scroll/back/tabs/switch/screenshot/extract/wait`; snapshot con referencias `eN` (~6.000 caracteres) y
  capturas en `image_dir/capturas` para la tarjeta del chat (y para el modelo si `tc.vision`).
- Permisos en `tools.py`: leer/navegar como lectura; `click/type/select/press` como escritura (nivel de
  «La IA puede modificar archivos»; «Control total» no pregunta) PERO «acción sensible» (enviar, comprar, pagar,
  borrar, publicar, confirmar…) pide SIEMPRE con aviso fuerte (nuevo prefijo `SENSITIVE_REASON`, como
  `PROTECTED_REASON`). Sin Playwright la herramienta no se ofrece (y «Comprobar todo» lo explica).
- `providers.py`: la captura de `screenshot()` se adjunta al resultado de la herramienta (rutas OpenAI y
  Anthropic) sólo si el modelo ve imágenes (`tc.vision` lo fija `server.py` con `builder.supports_vision`).
- `server.py`: CORS sólo para orígenes `chrome-extension://` / `extension://` y siempre con token (preflight
  incluido; `/api/pair` y `/api/login` responden con CORS para el emparejamiento por código). Nuevos
  `GET /api/browser/status` y `POST /api/browser/extension/open`. Comprobación «Navegador del agente» en
  `/api/diagnostics`.
- `browser-extension/` (MV3 sin build): manifest con permisos mínimos, `background.js` (menús contextuales y
  atajos → panel lateral con título/URL/texto recortado a 30.000 caracteres; en Gmail/Outlook toma el correo
  abierto), panel lateral con chat SSE + Markdown simple + «Abrir en G3», y Opciones con URL, contraseña y
  emparejamiento por código (reutiliza `/api/pair` de `pairing.py`). Va en el .exe (`packaging/g3g3ai.spec`).
- UI: tarjeta del navegador en lenguaje claro + captura (`chat.js`, `models-ui.js`); sección «Extensión del
  navegador» en Conectores con los pasos y botón que abre la carpeta. README: «Navegador» y «Extensión».

**Criterio tomado (ambigüedades del encargo):** `type(submit=true)` cuenta como acción sensible (puede enviar el
formulario); con «La IA puede modificar archivos» en *Desactivado*, las acciones de escritura del navegador
preguntan igual (nivel = preguntar); el navegador no se ofrece en tareas sin supervisión ni en ayudantes aislados;
las capturas se guardan en `image_dir/capturas` (visible para la interfaz) y Playwright NO se añade a
`requirements.txt` (es opcional).

**Verificación:** `python -m pytest -q tests` (venv de desarrollo) y `tests/test_browser.py` (flujo real con
Chromium headless + página local, permiso fuerte en «Enviar» con Control total, campo de contraseña rechazado,
sin Playwright no aparece, CORS y manifest).

**Objetivo:** plantillas con `/atajo`, conversación temporal, comparar dos modelos y búsqueda en documentos de proyectos. (El punto 5, avisos nativos de escritorio, queda fuera de este encargo.)

**Hecho:**

- `g3g3ai/prompts.py` + tabla `prompts` en `db.py`: CRUD, seis plantillas de oficina, variables `{texto}`, `{fecha}`…, expansión de `/atajo` (también en tareas programadas) y sincronización con tombstones.
- Conversación temporal: `kind='temp'`; fuera del historial, la búsqueda, la exportación, la sincronización y la memoria; se borra al salir o al arrancar. UI: menú +, `Ctrl+Mayús+I` / `Ctrl+Alt+T`, paleta y franja de aviso.
- Comparar dos modelos: `POST /api/chat/compare` (paralelo) y `/use-answer`; UI lado a lado con tiempo/tokens/coste y «Quedarme con esta» (la anterior queda como versión).
- Proyectos: índice por fragmentos (`project_index.py`, FTS5 o palabras clave), `GET /api/projects/{id}/search`, herramienta `project_search` y citas «(archivo, pág. N)»; el contexto avisa cuando un documento no cabe entero.
- Tests `tests/test_lote9.py` y prueba de interfaz en `tests/test_ui.py`; README actualizado.

**Verificación:** `python -m pytest -q tests` → 240 pasan, 11 omitidas; falla `test_lote6::test_base_prompt_uses_user_language_for_every_visible_text` por un cambio ajeno previo en `agent_prompt.py` (no tocado en esta sesión).
## 2026-12-06 · OpenCode (coder) — Lote 10: G3 siempre a mano en el escritorio

**Objetivo:** bandeja del sistema, atajos globales, ventana rápida, acciones sobre el texto
seleccionado, captura de pantalla y avisos nativos de Windows.

**Hecho:**

- Nuevo `g3g3ai/desktop_extras.py` (sólo se carga desde `desktop.py`): icono `pystray` con
  «Abrir», «Pregunta rápida», «Nueva conversación», pausar/reanudar tareas y «Salir»; cierre a
  la bandeja con el ajuste `close_to_tray`; arranque con Windows (`HKCU\\...\\Run`); atajos
  globales con `pynput` (Ctrl+Alt+Espacio / R / P, editables o vacíos); captura con `mss` y
  OCR de respaldo; portapapeles propio para «Reemplazar selección»; avisos `winotify`.
- `g3g3ai/desktop.py`: `--tray`, arranque de extras, cierre a la bandeja y parada ordenada.
- Página ligera `/quick` (`static/quick.html`, `static/js/quick.js`) con streaming, selector de
  modelo, acciones de selección, captura y «Abrir en la app». Preguntas en conversaciones normales.
- `server.py`: `POST /api/notify`, `GET /api/quick/actions`, ruta `/quick`, avisos de tareas
  programadas y `app.state.scheduler/notifier`; `hub.py` avisa al terminar descargas;
  `tasks.Scheduler` admite pausa/reanudar.
- Ajustes → General: cierre a la bandeja, inicio con Windows, avisos y (avanzado) atajos y
  `quick_actions`. Dependencias de escritorio en `requirements.txt` y en el `.spec`.
- Tests nuevos `tests/test_desktop_extras.py` con dobles de pystray/pynput/winotify/registro.

**Verificación:** `python -m pytest -q tests` → 249 pasan, 11 omitidos. Arranque real
`python -m g3g3ai.desktop --tray --port 8877` con carpetas temporales: bandeja y atajos activos,
`/api/desktop/status` OK y ventana rápida abierta (los atajos con teclas físicas no se pueden
simular con eventos inyectados; pynput los ignora a propósito).

**Pendiente / límites:** elegir zona de captura (fuera de alcance); el clic del aviso abre la
conversación en el navegador porque `winotify` sólo permite lanzar un protocolo/URL.

---

## 2026-11-21 · OpenCode — sesión inicial

**Objetivo:** integrar el trabajo de OpenCode en G3 de la misma forma que Claude,
con todo centralizado en OpenCode y con Claude como director del proyecto.

**Hecho:**

- Instalados Git 2.56.1, GitHub CLI 2.105.0 y Tailscale 1.104.7 (winget).
- `C:\Github\G3G3AI-ccr-0ee08766-rvyi3x` convertido de ZIP a clon real:
  `origin` → `https://github.com/varelacambon15/G3G3AI.git`, rama por defecto
  `ccr-0ee08766-rvyi3x` en seguimiento, HEAD en `60b4d9a`.
- Rama de trabajo nueva: `feat/opencode-integration`.
- Añadidos `AGENTS.md` (instrucciones del proyecto), `CLAUDE.md` (puntero para Claude
  Code) y `opencode.json` (permisos: pedir confirmación en `git push` y `winget install`).
- `Guia_OpenCode.pdf` queda sin trackear a propósito (no forma parte del repo).
- PC unido a Tailscale como `pc-a` → `100.79.12.46` (G3 quedará accesible en
  `http://100.79.12.46:8800` desde cualquier dispositivo de la misma cuenta).

**Fase 0 completada — PR #1 (seguridad):** https://github.com/varelacambon15/G3G3AI/pull/1

- `server.py`: el bypass de «localhost sin contraseña» exige además Host local (cierra
  el DNS rebinding); `/api/status` no filtra el token y `/api/shutdown` se limita al
  equipo con Host local.
- `server.py`: `/api/files/write` escribe solo en `write_roots`.
- `files.py`: `grep` resuelve el symlink antes de comprobar `blocked_paths`.
- 3 tests nuevos; verificado con `python -m pytest -q tests` → 77 pasan, 5 omitidos,
  2 fallan. Los 2 fallos son **preexistentes** (fallan igual en `60b4d9a`; Python 3.14
  frente al 3.12 de la CI).
- Filosofía de producto añadida a `AGENTS.md`: sencilla de entender y de usar, pero
  extremadamente completa.

**En curso — Fase 1: panel de OpenCode dentro de G3.**

- Diseño cerrado: pestaña «OpenCode» con lista de sesiones, chat con streaming,
  permisos respondibles y botón de «web completa» (proxy de la interfaz de OpenCode),
  todo con la contraseña de G3.
- API de OpenCode ya mapeada: `session.list`, `session.create`, `session.prompt`,
  `session.message.list`, `event.subscribe` (SSE), `permission.request`,
  `session.interrupt`.

**Pendiente:**

- Fase 1 (panel) y, si convence, Fase 2 (OpenCode como herramienta del agente).
- Acceso remoto: instalar Tailscale en móvil y portátiles con la misma cuenta.
- Decidir licencia del repo (está público y sin LICENSE) y nombre de la rama por defecto.

**Cómo verificar:**

- `python -m pytest -q tests` desde la raíz del repo (venv en `.venv/`, creado con `uv`).
- Arrancar G3 y abrir `http://100.79.12.46:8800` desde otro dispositivo con Tailscale.

---

## 2026-11-29 · OpenCode — Pulido de G3: CSRF, túnel y medidor de contexto (trabajo de G3 integrado en el PR #1)

**Objetivo:** traer al PR #1 la tanda `pulido-csrf-y-tests` (commit `2fcbc4d`) sin duplicar la
comprobación de Host que ya tenía el PR.

**Hecho:**

- **CSRF cerrado:** `cross_site()` en el middleware `auth_mw`. En peticiones que no son
  `GET/HEAD/OPTIONS` se compara `Origin` con el `Host` (y con `X-Forwarded-Host`, para un proxy
  inverso legítimo); `Origin: null` (iframe, `file://`) se bloquea y, si no hay `Origin`, se mira
  `Sec-Fetch-Site`. Responde 403 sin tocar la ruta. No afecta a `curl`, MCP ni a la app Android.
- **Un túnel ya no salta la contraseña:** se unificó en una sola función, `local_host(request)`
  (basada en `request.url.hostname`, acepta `localhost`, `127.0.0.1` y `::1`). Se eliminó
  `is_local_host`, que además aceptaba Host vacío y el nombre del equipo (más débil frente a DNS
  rebinding). Se usa en `authorized()`, `/api/status` (token), `/api/shutdown` y `/api/files/open`
  (ahí se mantiene la excepción `testserver` del TestClient).
- **Medidor de contexto honesto:** `HistoryBuilder.usage(..., system)` mide el prompt real y ya no
  suma `max_tokens` ni usa 1800 tokens fijos; el chat, `/context` y `/compact` construyen el mismo
  prompt con `compose_system()`.
- **Lista de funciones corta:** `APP_FEATURES_SHORT` + `features_for()` para modelos locales con
  contexto menor de 8192 (la completa son ~600 tokens, una cuarta parte de un contexto de 4096).
- **Pruebas:** `test_cross_site_post_is_rejected` y `test_tunnel_cannot_skip_password` (servidor
  uvicorn real en 127.0.0.1, porque el `TestClient` simula el cliente `testclient`); el fake de
  créditos baja el umbral a 256 para que vuelva a probar el reintento; `cv2`/`numpy` con
  `pytest.importorskip`; y `test_context_meter_and_compact` carga el modelo con 16384 de contexto.
- No se toca `requirements.txt`. El contenido de `ESTADO.md` (borrado) queda resumido aquí.

**Pendiente (heredado de la tanda):**

- Límite de intentos en `/api/login` y tope de tamaño en `/api/files/upload`.
- Verificar el hash de los GGUF que descarga `hub.py`.
- Registro persistente (sólo `updater.py` usa `logging`; un fallo real no deja rastro).
- La carpeta `undo/` crece sin límite hasta borrar la conversación.

**Cómo verificar:** `python -m pytest -q tests` (0 fallos esperados). La fusión revisa sólo
`g3g3ai/server.py`, `g3g3ai/context.py`, `tests/test_app.py`, `tests/fake_llama_server.py` y este
archivo.

## 2026-12-06 — Sesión de pulido grande (director: Claude Opus 5.5; workers OpenCode)
- Subido (a76d57f): Control total + lote 2 (correcciones de la prueba de uso).
- Integrado SIN commit en el repo: lote 3 (sincronización por clave, no pierde claves), lote 4 (Tareas fiables + corrección de la revisión), lote 5a/5b (modelos locales: historial de solo-añadir, contexto por metadatos GGUF, memoria compartida en iGPU), lote 6 (diálogos propios, acabado UI), lote 7 (Equipo fiable con progreso en vivo), lote 8 (búsqueda web automática).
- Última suite antes del lote 4: 235 ok / 1 fallo (ya corregido). Tras el lote 4 la suite se lanzó y no se llegó a ver el resultado: ejecutarla otra vez.
- En marcha en copias aparte (scratchpad `l9work`, `l10work`): lote 9 (plantillas /atajo, chat temporal, comparar modelos, búsqueda FTS en proyectos) y lote 10 (bandeja, atajo global, acciones sobre selección, captura, avisos Windows). Integrar con merge-file de 3 vías normalizando CRLF (base = `git show :ruta` del índice de la copia).
- Pendiente: lotes 11 (perfiles, etiquetas/archivo, citas, resumen diario) y 12 (navegador Playwright + extensión), encargos en `scratchpad/encargo_lote11_*.md` y `encargo_lote12_*.md`; prueba en navegador; commit.
- Paquetes instalados en .venv con uv: pystray, pynput, winotify, mss, pywin32, watchdog, pandas, matplotlib (falta añadirlos a requirements/spec: lo hace el lote 10).

## 2026-12-06 — Lote 11: perfiles, etiquetas/archivo, citas y resumen diario (worker OpenCode)
**Hecho:**
- **Perfiles de uso** (`g3g3ai/personas.py`, config `profiles`): nombre, icono, modelo, instrucciones,
  temperatura, modo chat/agente con permisos, web/correo, carpetas y equipo. Cuatro ejemplos (Correo,
  Programador, Investigador, Privado). CRUD en `/api/profiles` y en Ajustes → Perfiles; selector junto
  al modelo; `@nombre` al principio del mensaje; la conversación guarda `profile` y lo recuerda. Viaja
  con `SYNC_KEYS`.
- **Títulos y etiquetas** (`titling.py`): tras la primera respuesta, el modelo más barato disponible
  (local → router rápido → chat) genera ≤6 palabras y 1-3 etiquetas reutilizando las existentes. Se
  lanza como tarea aparte con 1,5 s de retardo: no bloquea. Columnas `conversations.tags`,
  `archived` y `profile` con migración segura. Barra lateral con filtro por etiqueta y vista
  «Archivadas»; ajuste `archive_after_days` (0 = desactivado) con archivado diario.
- **Citas** (`citations.py` + `ToolContext.sources`): web_search/fetch_url, project_search, read_file y
  mail_read apuntan la fuente con su número; la meta del mensaje guarda la lista normalizada. La UI
  convierte `[n]` en chips con tooltip (título, origen, fragmento), abre URL/archivo y muestra «Fuentes».
- **Resumen diario** (`activity.py`): herramienta de solo lectura `recent_activity` (correo 24 h, tareas
  de ayer, archivos cambiados) y plantilla «Resumen de mi día» (L-V 8:00) en Tareas. `/api/daily-brief`
  y tarjeta en la portada del chat por la mañana, con marca de leído.
**Pruebas:** `tests/test_lote11.py` (7) y dos pruebas nuevas en `tests/test_ui.py` (selector de perfil
y chip de cita). Suite completa: ver informe del encargo.

## 2026-12-06 (tarde) — Integración de los lotes 9 a 12 (director: Claude Opus 5.5)
- Integrados en el repo (sin commit): lote 9 (plantillas `/atajo`, chat temporal, comparar modelos, búsqueda en
  documentos de proyecto), lote 10 (bandeja, atajos globales, ventana rápida, captura, avisos de Windows),
  lote 11 (perfiles `@`, títulos y etiquetas automáticos, archivado, citas `[n]` con «Fuentes», resumen diario) y
  lote 12 (herramienta `browser` con Playwright y perfil propio; extensión MV3 en `browser-extension/`).
- Correcciones del director al integrar:
  - Tareas: se conserva la versión fiable del lote 4; los avisos de Windows salen de `run_task_notified` en `server.py`.
  - Extensión: una petición con origen de extensión SOLO se autoriza con el token en `Authorization` (ni acceso
    local sin contraseña ni cookie). Prueba: `test_extension_sin_token_no_entra_ni_con_acceso_local`.
  - Títulos automáticos: nunca con el modelo local (`-np 1`: le borraría la caché de la conversación).
  - `requirements.txt`: dependencias de escritorio (win32) y `playwright` (opcional). Instaladas en `.venv`.
- Suite completa: **309 passed, 6 skipped**.
- En curso: auditoría por áreas (informes en la carpeta temporal de la sesión) → lotes de mejora.
- Pendiente: probar a mano la extensión cargada en Edge/Chrome, la bandeja y los atajos en el exe; commit con permiso.

## 2026-12-06 (noche) — Lote 13: correcciones del chat (auditoría) (worker OpenCode)
**Hecho:**
- **A1:** borrar una conversación cancela su generación como «Parar» (sin error de clave ajena ni evento de
  error); el diálogo de la UI avisa si hay una respuesta en curso.
- **A2:** `with_keepalive` ignora el `RuntimeError` de `aclose()` al cancelar; el turno acaba en `done` con
  `stopped: true`, sin errores, y el texto parcial se guarda marcado como `finish: stopped` («Continuar»).
- **A3/B1:** editar, regenerar y cambiar de versión avisan con un toast si fallan; `fork`/`branch` validan el
  cuerpo y responden 400 en español («Falta message_id» / «Falta position»).
- **M1:** `delete_messages_from` descarta las ramas de posiciones inexistentes (conserva la recién creada al
  editar/regenerar); el diálogo de «Volver atrás» avisa de que se descartan versiones posteriores.
- **M2:** si el envío falla antes de empezar (4xx/red), el texto y los adjuntos vuelven al cuadro; «Reintentar»
  reenvía ese mismo mensaje.
- **M3/B5:** limpieza horaria de temporales (>1 h sin actividad, sin run vivo), borrado al terminar el turno si
  la pestaña desapareció y limpieza de `meta.streaming` huérfanos al arrancar.
- **M4:** «Comparar modelos» usa un SSE por panel (`/api/chat/compare/one`): cada respuesta se pinta al llegar,
  con «Generando…» y «Cancelar» independientes (cerrar el diálogo cancela ambos).
- **M5:** al reengancharse desde el principio se envía antes el texto acumulado (`run["text"]`) para no perder
  el comienzo en respuestas largas.
- **M6:** traducción única de errores de proveedor (`providerError` en `core.js`): 401/403, 404, 429, timeout y
  5xx con frase corta; el técnico queda en «Detalles».
- **B2:** tope de 200 000 caracteres por mensaje con aviso claro. **B3:** consola cp1252 con
  `reconfigure(errors="replace")`. **B4:** al borrar se limpia `queue:<cid>`. **U9:** «Deshacer» de 5 s al
  borrar una conversación (borrado diferido en el cliente, se completa al cerrar la pestaña).
- **Tests:** `tests/test_lote13.py` (11) y assert de C1 en `tests/test_ui.py`.
**Pruebas:** `python -m pytest -q tests` → **320 passed, 6 skipped**. `node --check` de los JS tocados: OK.

## 2026-12-06 (noche) — Lote 15: IA local (auditoría) (worker OpenCode)
**Hecho (hallazgos 1–21):**
- **Motor (1):** `find_llama_server` prefiere la variante Vulkan cuando se piden capas GPU y CPU cuando no, y
  evalúa `extras.llama_server` antes del `rglob` de `engine/`; ruta cacheada e invalidada al instalar el motor.
- **RAM (2):** `meminfo()` usa `hardware._ram/_ram_available` en Windows/macOS (caché 2 s); vuelven los badges
  «cabe bien / justo / demasiado grande» y la línea de RAM.
- **Sin bloqueos (3):** `local_models()`, la búsqueda y `/api/models/local` van por `asyncio.to_thread`; caché de
  `local_models()` por mtime (5 s); el `.part` sólo se hashea si Hugging Face publica hash y se hace en hilo.
- **Descargas (4, 5, 11):** no se duplican (se reutiliza la viva y la API responde 409), se valida un archivo ya
  presente (mágico `GGUF` + tamaño del HEAD) y se reanuda si no cuadra; estado persistente en
  `DATA_DIR/downloads/*.json` y reanudación en `lifespan()`; parciales visibles con «Continuar»; `quickModel`
  deja de sondear a los 20 fallos y reactiva el botón; errores de red en español y 3 reintentos (5/15/45 s)
  reutilizando el `.part`; tamaño estimado según cuantización.
- **Carga (6–9):** plazo adaptativo `max(300, GB×90)` y al agotarse se cierra el motor con texto accionable;
  tras `/health` 200 se comprueba `/props` (si es otro modelo: «el puerto X lo usa otro programa…») y se
  comprueba el puerto libre antes de arrancar; dos cargas del mismo modelo no reinician el motor; `unload`
  limpia el error anterior.
- **Validación (10, 21):** `/api/llama/load`, `/api/hub/download`, `/api/models/quick` y `/api/engine/install`
  responden 400 en español; `ctx:"auto"` y `gpu_layers:"auto"` aceptados; el modelo debe estar en `models_dir`
  o en los `file_roots`.
- **Recomendaciones (12–14, 16, 19):** al día (Qwen3.5-4B, Qwen3-30B-A3B y 35B-A3B ~20 GB; tier `moe35`);
  «ya lo tienes» por arquitectura/parámetros del GGUF; el contexto descuenta la RAM ya ocupada y el
  `--cache-ram` y explica quién puso el tope («límite del modelo» vs «máximo que aplica G3»); con iGPU y
  ≥24 GB + motor Vulkan se recomienda Vulkan con todas las capas. **Medido en este equipo:** prefill CPU
  ≈36 tok/s frente a Vulkan ≈87 tok/s (2,4×) con Qwen3.5-4B Q4_K_M.
- **Resto (15, 17, 18, 20, 22, 23):** Ollama con `cancel()`, máximo de 30 min, detección de estancamiento y
  botón «Cancelar»; mmproj por nombre de modelo (si hay varios, exige coincidencia); `/props` se guarda en
  `params.engine_props`; textos de Ajustes por plataforma; aviso de descarga según tipo; sondeo de Ollama a 5 s
  y caché de la lista de modelos.
- **M1:** panel «¿Por qué va lento?» (`/api/llama/diagnose`) con tok/s de generación y prefill, motor/dispositivo,
  contexto, RAM del proceso y libre, y hasta 3 acciones (bajar capas, bajar contexto, probar Vulkan).
- **M5:** progreso real de carga leyendo el log (`load_tensors`, `offloaded x/y layers`) con barra.
- **M7:** `llama_idle_unload` (minutos, 0 = nunca) libera el modelo tras inactividad y lo avisa.
- **Medición `--kv-unified` / `-fa on`** (llama.cpp b13019, Vulkan, Qwen3.5-4B Q4_K_M, prompts de 8.039 tokens):
  - sin flags: A 93,06 s (86,4 tok/s) · B 92,04 s (87,3) · volver a A: **234 ms** (4 tokens, caché de prefijo).
  - `--kv-unified`: 92,16 s · 92,06 s · **277 ms** (no mejora).
  - `--kv-unified -fa on`: 92,40 s · 92,12 s · **311 ms** (no mejora).
  Conclusión: **no** se añaden `--kv-unified` ni `-fa on`; la caché de prompts ya funciona con `-np 1` y
  `--cache-ram` en esta build (se deja el valor automático del motor).
- **Tests:** `tests/test_lote15.py` (25) y ajuste de las expectativas del contexto automático en `test_app.py`
  (ahora descuenta la caché de prompts, como pide el hallazgo 13).
**Pruebas:** `python -m pytest -q tests` → **345 passed, 6 skipped** (12:44). `node --check` de
`local-models.js` y `settings.js`: OK. `python -m py_compile`: OK.

## 2026-12-06 (noche) — Lote 16: datos, sincronización, copias, proyectos y ajustes (worker OpenCode)

Correcciones de la auditoría del área de datos (`informe_datos.md`), con tests en `tests/test_lote16.py` y el
test de interfaz `test_settings_save_without_desktop_fields` en `tests/test_ui.py`.

- **Restaurar copias (#2):** `backup.export_bytes` incluye marcas por clave y `import_bytes` fuerza
  `settings_synced=False`, así los ajustes de la copia sustituyen a los actuales; `backup.inspect_bytes` +
  `POST /api/backup/inspect` permiten resumir antes (ajustes, conversaciones, recuerdos, proyectos) y el toast
  usa `settings_applied` (recuento real). `settings.js` pide confirmación con ese resumen.
- **Sincronización (#3, #4, #6):** `workdir` viaja en el INSERT de `Sync.apply`; `tags` y `archived` se
  propagan por la vía «flags» comparando `marked`; se exportan e importan `branches` y se borran las locales al
  reemplazar (sin ramas fantasma). Tests de ida y vuelta.
- **config.json (#5):** si no parsea se aparta como `config.json.corrupt-<fecha>`, se avisa por log y por
  `/api/status` (`config_warning`), y `save()` mantiene `config.json.bak` de la última versión buena. Al arrancar
  con el principal corrupto se usa el `.bak` válido si existe.
- **Copias y nube (#8, #9):** importar basura devuelve 400 en español (`El archivo no parece una copia válida…`);
  la nube añade una huella sha256 del texto cifrado para distinguir contraseña incorrecta de archivo dañado. Con
  dañado no se sube automáticamente; sólo se reemplaza con confirmación («Sincronizar ahora»). El importador JS
  del móvil (`direct.js`) entiende el formato nuevo y el anterior.
- **Datos y diagnóstico (#10):** «Comprobar todo» añade la comprobación `data` (`PRAGMA integrity_check` y
  copias `g3g3ai.db.bak-*`) y `POST /api/diagnostics/restore-db` restaura una copia (antes guarda otra de la
  actual) avisando de que hay que reiniciar; la interfaz lo ofrece.
- **Descargas (#11):** `inline` de html/svg/xhtml/xml lleva `Content-Security-Policy: sandbox; default-src 'none'`
  y `X-Content-Type-Options: nosniff`.
- **Ajustes (#12, #13):** campos `upload_max_mb`, `undo_max_mb`, `undo_max_days`, `host` y `llama_port`; botón
  «Cambiar contraseña de acceso» (`POST /api/access/token`, local) con aviso de reconexión; frase guía en
  «Datos y uso»; `agent_workdir` se oculta si coincide con la primera carpeta de escritura; «Modo Auto» pasa a
  una tarjeta visible propia (sus selects ya no están en avanzadas).
- **Sync y emparejamiento (#14, #15, #16, #17, #19):** mensaje de clave/hora al fallar el descifrado; URLs, QR y
  descubrimiento usan el puerto real en escucha (`app.state.port`); «Este código ya se usó» distinto de
  «caducado»; lápidas de más de 180 días se podan a diario y `Sync.status` se limita a 20 entradas; errores del
  otro equipo traducidos y sin HTML.
- **Archivos y proyectos (#18):** `POST /api/files/rename`, `POST /api/files/delete` (papelera
  `G3G3AI-papelera` en la misma carpeta) y `GET /api/files/exists`; botones ✎/🗑 en el panel Archivos con
  confirmación; al añadir documentos a un proyecto se comprueba que existen (400 en español y aviso en el
  diálogo).
- **Android (#20):** `network_security_config.xml` con `base-config` sin texto plano y HTTP sólo para localhost,
  `*.local` y `*.ts.net` (Android no admite CIDR; si se conecta por IP, usar el nombre `.local` o Tailscale) y
  `android:allowBackup="false"`. XML validado en tests.
- **Escritorio (#21):** `/api/desktop/capture` y `/api/desktop/replace` exigen petición local
  (`is_local_request`), como la ventana rápida.
- **Búsqueda (mejora 5):** tabla `messages_fts` con tokenizador trigram y triggers de inserción/edición/borrado;
  `DB.search` la usa (LIKE sobre el índice) y mantiene la búsqueda directa si no hay FTS5 o las palabras tienen
  menos de 3 letras. Mismos resultados que antes (test comparativo).

**Pruebas:** `python -m pytest -q tests` → **358 passed, 6 skipped** (~14 min); `node --check` de
`settings.js`, `panels.js`, `local-models.js`, `projects.js` y `direct.js`: OK; `python -m py_compile`: OK.

## Lote 19 — Confianza: gasto, bloqueo y diagnóstico

- **Gasto (`costs.py`, `server.py`, `settings.js`):** `summary()` añade serie diaria, proveedores, mes anterior y
  selector `?month=YYYY-MM`; nuevas claves `budget_monthly`, `budget_hard_stop`, `budget_notices` y
  `budget_override_month` (`monthly_budget_usd` se mantiene como compatibilidad). Avisos 80/100 una vez por umbral
  y mes (`check_thresholds`), aviso nativo con `app_notify`; `POST /api/usage/override` implementa «seguir este
  mes». `/api/chat` y `/api/compare*` devuelven 402 con `budget_stop` si el tope duro afecta a un proveedor de pago;
  los locales siguen. Chip `#budget-chip` en el chat.
- **Bloqueo (`lock.py`, `server.py`, `lock.js`, `settings.js`):** PIN 4–8 con scrypt (N=2^14) + sal aleatoria,
  `lock_enabled`/`lock_pin_hash`/`lock_pin_salt` en `SECRET_KEYS` (no se sincronizan). Bloqueo al iniciar y por
  inactividad; middleware 423 para interfaz (cookie) y 200 para Bearer. 5 fallos → espera creciente. WebAuthn de
  plataforma (Windows Hello) con verificación manual de CBOR/COSE y firma ES256/RS256. `--reset-lock` limpia el
  bloqueo. Pantalla `#lock-screen` opaca y aviso de PIN olvidado.
- **Diagnóstico (`diag_export.py`, `server.py`, `panels.js`, `settings.js`):** `GET /api/diagnostics/export` genera
  un `.zip` con informe, diagnóstico JSON, ajustes enmascarados, proveedores sin claves, dependencias, sistema y
  las últimas 2000 líneas de `g3g3ai.log` y llama-server; pasa una redacción extra con los valores secretos reales.
  Botones en «Comprobar todo» y Ajustes → Datos.
- **Pruebas:** `tests/test_lote19.py` (gasto por día/proveedor, avisos únicos, tope duro + override, PIN/423/Bearer,
  `--reset-lock`, zip sin secretos). Suite completa: **378 passed, 6 skipped**.

## 2026-12-06 (noche) — Lote 17: reorganización de la interfaz y pulido visual (worker OpenCode)

Reorganización aprobada por el usuario; sin funciones nuevas salvo el puente «Continuar en Code».

- **Navegación agrupada:** la barra lateral deja sólo Chats, Proyectos, Code, **Biblioteca** (Archivos ·
  Mis instrucciones · Perfiles, como pestañas) y **Automatizar** (Tareas · Equipo), más un único
  **Configuración** (Modelos · Conectores · Ajustes · «Comprobar todo»). Las vistas se reutilizan: `setView`
  resuelve el grupo a su última pestaña (`store`) y las pestañas del grupo quedan activas. Los accesos
  antiguos siguen funcionando: `showSettingsTab` acepta los nombres de pestaña viejos (`STAB_ALIAS` en
  `settings.js`) y `diagAction` lleva a las nuevas.
- **Cuadro de mensaje:** visible sólo «+», modelo, micrófono y Enviar. Todo lo demás dentro del menú «+» con
  secciones «Añadir» y «Cómo trabaja» (auto, agente, modo, permisos con su valor, perfil, chat temporal,
  instrucciones). Chips de estado (`stateChip`) sólo cuando algo no está en su valor normal, con × para
  volver a él. Medidor de contexto y velocidad → anillo discreto (`ctx-ring`) con panel al pulsarlo
  (contexto, tok/s y «/compact»).
- **Cabecera:** título + menú «⋯» (nueva, exportar, deshacer cambios de la IA, panel de Code y
  «Continuar en Code»). El botón del panel de Code en móvil vive ahora en ese menú (test ajustado).
- **Puente «Continuar en Code»:** en el «⋯» de un chat normal (y en el menú de la conversación); pide la
  carpeta con el selector existente, crea una conversación de Code con un resumen de los últimos mensajes
  como primer mensaje (`POST /api/conversations` acepta `title`, `kind` y `message`; `workdir` vía
  `update_conversation`) y la abre.
- **Ajustes en 5 pestañas:** General · Modelos y proveedores · Permisos · Datos y dispositivos · Avanzado.
  Campos movidos sin cambiar claves (`SETTINGS_SECTION`); buscador y guardado intactos.
- **Iconos coherentes:** emojis de la interfaz sustituidos por `ico()` (nuevos en `ICON_PATHS`: flask,
  skip; antes: bolt, eye, eyeOff, library, external, shield). Se mantienen los que son contenido (elección
  de emoji de perfil) o dato (prefijo «🕒» de tareas: en la lista se pinta un icono, el título no cambia).
  Estados con texto en vez de emoji en `settings.js`, `local-models.js`, `panels.js`, `organize.js`,
  `projects.js`, `chat.js` y `hardware.py`.
- **Esqueletos y estados vacíos:** `skeleton(lines)` en `core.js` (respeta `prefers-reduced-motion`) en
  conversaciones, Modelos, Tareas, Proyectos, Conectores y Ajustes; estados vacíos con icono + frase +
  acción en chats (saludo + 4 sugerencias), lista de conversaciones/búsqueda/archivadas, Archivos, Tareas,
  Equipo, Conectores, Proyectos y Mis instrucciones.
- **Sistema de diseño:** variables de espaciado (4/8/12/16/24/32), radios, sombras y colores de estado con
  AA en claro y oscuro; `:focus-visible`, transiciones 150-200 ms en botones/menús/diálogos/toasts; toasts
  con icono de estado (`toast(msg, ms, kind)`); botón peligroso en rojo en el diálogo de confirmación;
  scroll suave al último mensaje (instantáneo con `prefers-reduced-motion`); menú «+» con altura máxima
  según el hueco disponible (`togglePopover`) para no cortarse.
- **README** actualizado a la navegación nueva (secciones de la barra lateral, menú «+», rutas de Ajustes).
- **Tests:** `tests/test_ui.py` adaptado (helper `goto()` que abre el grupo antes de la pestaña; export en
  el menú «⋯»; permisos desde el menú «+»; panel de Code desde el «⋯»; comprobaciones de que General no
  muestra opciones de otras pestañas). Capturas en `tmp_capturas/` (claro/oscuro, 1280×800 y 375×812)
  revisadas: sin desbordes en móvil; corregidos un fallo de render del estado vacío de Archivos
  (`multiple`/`hidden` sin valor) y el icono sobredimensionado en botones de estados vacíos.

## 2026-12-08 · 0.48.1 (arreglos rápidos)
- `llama.py`: `llama_help_text` solo guarda en caché una ayuda válida; un fallo puntual al ejecutar `--help` ya no marca el motor como «sin borrador» para siempre.
- `server.py`: `_same_family` acepta un DSpark cuyo nombre base es el principio de la familia del modelo (dspark-Inkling-2-Mini vale para Inkling-2-Mini-GSQ-RCO). Test `test_dspark_draft_counts_as_same_family`.
- Pendiente 0.48.x: «null» bajo títulos de diálogos, etiqueta «Original (enorme)» en BF16 pequeños, borradores listados como modelos de chat, botón visible de prueba Vulkan, `panels.js` cargar con `exclusive`.

## 2026-12-08 · 0.48.2 (lo visto en el uso real del usuario)
Encargos de `docs/ENCARGOS_G3.md` (1-12) y `.delegaciones/encargo_0482_c.md` (13-21), hechos por GLM 5.3 Flash y revisados por el director:
- Interfaz: sin «null» en diálogos; DSpark fuera de los modelos de chat; «Original (BF16)»; botón «Probar con la gráfica»; procedencia de «Capas en GPU»; «Recargar ahora» al cambiar ajustes; filas de pasos sin parpadeo; razonamiento vacío oculto; indicador de carga en anillo.
- Permisos: editar el archivo cuya ruta da el usuario (con confirmación); `open_file` (programas y scripts con el permiso de comandos y siempre confirmados); preajuste «Libertad amplia» junto a «Control total».
- Modelos: auto = 1 modelo a la vez; capas auto según motor; contexto auto con gráfica integrada = 50 % RAM − modelo; `--cache-ram` ≤ 2 GB; menos checkpoints con contexto grande; interruptor «Visión»; mensaje claro con ErrorOutOfDeviceMemory; el fallo de borrador muestra qué dijo el motor.
- Conectores: sin ventanas de cmd (`CREATE_NO_WINDOW`), sin relanzar en cada mensaje, aviso claro si falta Node.js.
- Correo: `mail_save_attachments` con `unzip`, `skip_if_in` y `routes` (archivado semanal de oficiales/complementos).
- Web: fechas en resultados y «lo último» prioriza lo reciente; `show_images` (Wikipedia/Commons) con galería.
- Arreglo: tarjetas de `manage_models` llegaban de una en una (error «Spread syntax…»).
- Pendiente: recortes del prompt local propuestos en el encargo 7 (~400-500 tokens); `manage_conversations` (borrar chats en bloque).

## 2026-12-08 · Relevo del director
La cuenta de Claude que dirigía el proyecto se quedó sin cuota. Todo lo pendiente y cómo seguir está en `docs/RELEVO_OPUS.md`. Publicadas 0.48.1, 0.48.2 y 0.48.3; encargos 22 a 32 en `docs/ENCARGOS_G3.md`.

## 2026-12-08 · 0.48.4 (puerto del motor ocupado al recargar)
- **Síntoma:** medir con borrador (que recarga el motor varias veces seguidas) daba «El puerto 8801 ya está ocupado por otro programa».
- **Causa:** `LlamaManager.load` esperaba 1,5 s a que se liberase el puerto; un modelo grande en Windows tarda más en soltarlo.
- **Arreglo:** espera hasta ~18 s; si sigue ocupado por un `llama-server` huérfano, lo cierra (`port_owner`, `kill_pid`); si lo ocupa otro programa, el aviso dice cuál (nombre y PID). `netstat` se interpreta sin depender del idioma de Windows. Prueba: `tests/test_lote26_puerto.py`.

## 2026-12-08 · 0.48.5 (lo visto usando Code y el chat)
- **Chat:** galería de fotos de `show_images` justo bajo su fila (antes al final del mensaje), con búsqueda de Wikipedia que desambigua («Eze, Costa Azul») y sin PDFs; «Parar» espera a que el servidor guarde la respuesta parcial (8 s como máximo) y no la hace desaparecer; un solo indicador de carga (anillo); etiquetas «Control total» y «Aceptar ediciones» sin píldoras anidadas; el porcentaje de uso del plan no se parte en dos líneas.
- **Code:** el panel derecho se oculta (botón o Ctrl+J) y se redimensiona arrastrando su borde (se recuerda).
- **Permisos:** «Libertad amplia» muestra su estado («ACTIVA ✓») y no vuelve arriba al aplicarse; lanzar un programa instalado en `AppData/Local/Programs` ya no cuenta como «toca rutas protegidas» (vuelve «Permitir siempre aquí» con Python).
- **Plantillas de tareas (paso A, servidor):** `g3g3ai/task_templates.py`, `g3g3ai/automation_templates/` y rutas `/api/task-templates`. Lo hizo Qwen4 desde G3 (rama `g3/plantillas-a`) y el director lo revisó y corrigió (editar, valores por defecto, listas, el 0, id seguro, `archivar_correo` con las herramientas reales). **Falta la interfaz:** pasos B y C del encargo 33.
- **Pendiente:** encargos 22 a 36 de `docs/ENCARGOS_G3.md`; ver `docs/RELEVO_OPUS.md`.

## 2026-12-09 · 0.48.6 (indicador de uso para todos los proveedores y borrados con confirmación)
- **Indicador de uso y cuota** (`models-ui.js`: `limitSummary`, `refreshUsage`, panel de uso; `server.py`: `_limits_of`, `_spend_limits`, `/api/limits/all`, `PUT /api/providers/{id}/budget`): sale con **todos** los proveedores de la nube, no solo los que publican su saldo. Si el proveedor no informa (Anthropic, OpenAI, Gemini, Groq…) o falla la consulta, muestra el gasto del mes calculado por G3 y, si el usuario se pone un límite mensual propio (`provider_budgets`), lo que queda. Moonshot (Kimi) consulta su saldo real. Los medidores genéricos de Z.ai («credit_limit») se nombran «5 horas», «Semana» o «Mes» por su reinicio. Botón «Ver todos los proveedores». Pruebas: `tests/test_lote29_uso.py`.
- **Borrados** (encargo 37; `tools.py`: `DESTRUCTIVE_REASON`): `rm -r`, `Remove-Item -Recurse`, `rd /s`… preguntan **siempre**, también con «Control total» o en modo automático, y no ofrecen «Permitir siempre». Pruebas: `tests/test_lote29_borrados.py`. Falta lo opcional del encargo (papelera para la IA).
