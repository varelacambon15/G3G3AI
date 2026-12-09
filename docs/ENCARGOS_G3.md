# Encargos pequeños para G3 0.48.x

> **Estado (08/12/2026):** los encargos 1 a 21 están hechos y publicados en la 0.48.2. Siguen pendientes los de la sección «Siguientes encargos» del final.

Para GLM 5.3 Flash (OpenCode) o para el modelo local dentro de G3 (Qwen4 / Inkling).
Cada encargo es independiente: hazlos **de uno en uno**, en el orden de la lista.

## Reglas para quien ejecute

- Lee primero `AGENTS.md` (convenciones, cómo se prueba). Escribe en español los textos visibles y los comentarios.
- Rama: trabaja en `feat/opencode-integration` o en una rama nueva a partir de ella. **No hagas commit ni push**: el director revisa el diff.
- Toca **solo** los archivos que nombra el encargo. Si crees que hace falta otro, dilo en el informe en vez de tocarlo.
- No instales dependencias. No toques `.env`, claves ni `C:\Users\varel\.g3g3ai`.
- Pruebas: `.venv\Scripts\python -m pytest -q -p no:cacheprovider tests\<archivo>`. Añade una prueba por encargo cuando el cambio sea de servidor.
- Al terminar cada encargo, informa: archivos tocados, qué cambió, qué pruebas pasaste.

## 1. «null» bajo el título de los diálogos

**Síntoma.** En «Ajustes de este modelo» y en «Acelerar con modelo borrador» aparece el texto `null` bajo el título y al final del diálogo.

**Dónde.**
- `g3g3ai/static/js/local-models.js`: busca `openDraftDialog` y el diálogo de ajustes.
- El helper que construye diálogos, en `g3g3ai/static/js/core.js` (busca `function dialog` o `modal`).

**Probable causa.** Se pasa `null` como hijo a `h(...)` o como subtítulo, y se pinta como texto.

**Hecho cuando.** Ningún diálogo muestra `null`. Arréglalo en el helper (ignorar los hijos `null`, `undefined` y `false`), no en cada llamada.

## 2. Etiqueta «Original (enorme)» en archivos BF16 pequeños

**Síntoma.** Un archivo BF16 de 715 MB sale como «Original (enorme)».

**Dónde.** Busca el texto `Original (enorme)` con `grep -rn "enorme" g3g3ai/`.

**Hecho cuando.** La etiqueta depende también del tamaño. Por ejemplo, «Original (BF16)» si pesa menos de 4 GB y «Original (enorme)» solo si pesa más.

## 3. Los borradores (DSpark) no son modelos de chat

**Síntoma.** `dspark-Inkling-2-Mini-Q8_0.gguf` aparece en la lista de modelos con el botón «Cargar», y en el selector del chat.

**Dónde.**
- `g3g3ai/llama.py`: ya existe `is_dspark(path)`.
- `g3g3ai/hub.py`: busca `local_models`.
- `g3g3ai/static/js/local-models.js` y `models-ui.js`: la lista y el selector.

**Hecho cuando.**
- Los archivos DSpark salen en «Otros archivos» con la nota «borrador para acelerar <modelo>», sin «Cargar», y no salen en el selector del chat.
- Siguen apareciendo como candidatos en `/api/models/local/draft`. La función `_same_family` de `server.py` ya los acepta.
- Hay una prueba de servidor.

## 4. Botón visible para probar la gráfica (Vulkan)

**Síntoma.** La comparación procesador/gráfica solo está en Configuración → «Comprobar todo» → «Comparar procesador y gráfica».

**Hecho cuando.**
- En el panel Modelos, junto a «Medir velocidad» del modelo cargado, hay un botón «Probar con la gráfica». Llama al mismo endpoint que usa «Comparar procesador y gráfica»: búscalo con `grep -rn "Comparar procesador" g3g3ai/static/js`.
- El botón muestra el resultado: «procesador X tok/s · gráfica Y tok/s».

## 5. Cargar desde «Recomendados» libera el modelo anterior

**Dónde.** `g3g3ai/static/js/panels.js`, cerca de la línea 648 (la carga desde Recomendados).

**Hecho cuando.** Esa carga manda `exclusive: true`, igual que el selector del chat (busca `exclusive` en `models-ui.js`). Decisión del usuario: un modelo local cada vez.

## 6. Valores automáticos más sensatos

**Dónde.** `g3g3ai/server.py` y `g3g3ai/hardware.py`. Busca `max_loaded` o «Modelos locales cargados a la vez», y `gpu_layers` o «Capas en GPU».

**Hecho cuando.**
- «Modelos locales cargados a la vez = 0 (auto)» significa 1.
- «Capas en GPU = auto» usa 99 si el motor elegido es Vulkan, CUDA o ROCm, y 0 si es el de procesador.
- Hay una prueba de servidor por cada regla.

## 7. Instrucciones y herramientas más cortas para modelos locales (medir primero)

**Contexto.** Un «Hola» en un chat nuevo con Inkling lee unos 8 k tokens de instrucciones y herramientas. A 30 tok/s son unos 4 minutos. La 0.48.1 ya lo pre-lee al cargar el modelo y al abrir un chat nuevo, pero cuanto más corto, mejor.

**Paso 1: medir.** Escribe un script en `scripts/medir_prompt_local.py` que monte el prompt de un chat nuevo local (las mismas funciones que usa `chat_turn` en `server.py`: `fixed_tools` en `tools.py`, el sistema de `agent_prompt.py` y `profiles.py`). El script imprime los caracteres por bloque: sistema, cada herramienta y total.

**Paso 2: proponer.** No cambies todavía las descripciones. Escribe en el informe qué herramientas y frases se pueden acortar sin perder función, ordenadas por ahorro.

**Restricción.** Las herramientas de un modelo local deben ser **fijas** dentro de una conversación (la caché A4 depende de ello). No las hagas variables por mensaje.

## 8. «Capas en GPU» en dos sitios confunde

**Síntoma.** El usuario puso 99 en Configuración y no cambió nada: mandaba el valor de «Ajustes de este modelo» (panel Modelos).

**Hecho cuando.**
- En «Ajustes de este modelo», el campo muestra de dónde sale el valor: «auto (usa el general: 99)» o «propio de este modelo».
- En Configuración, bajo «Capas en GPU», aparece un aviso si algún modelo tiene un valor propio que lo anula, con su nombre.
- Debajo del campo se indica que el cambio se aplica al recargar el modelo.

## 9. Editar un archivo cuya ruta da el usuario en el mensaje

**Síntoma.** El usuario escribe «actualízame C:\Users\…\Downloads\x.xlsx». La IA puede leerlo, pero no editarlo, porque Downloads no está en `write_roots`.

**Hecho cuando.**
- Si la ruta aparece **literalmente en el mensaje del usuario**, y está dentro de `file_roots` y fuera de `blocked_paths`, la escritura en **ese archivo** (no en su carpeta) se permite con confirmación: el modo «ask» de `ai_write`, aunque la carpeta no esté en `write_roots`.
- La confirmación indica: «Vas a permitir editar <archivo> (está fuera de tus carpetas de trabajo)».
- Antes de escribir se guarda una copia, con el mismo mecanismo de «deshacer cambios».

**Dónde.** Busca `write_roots` en `g3g3ai/tools.py` y en `g3g3ai/server.py`.

**Pruebas.**
- Ruta en el mensaje: se pide confirmación y se permite.
- Ruta no mencionada: se rechaza como hasta ahora.
- Ruta dentro de `blocked_paths`: se rechaza siempre.

## 10. Abrir un archivo o programa en el escritorio

**Síntoma.** «¿Puedes abrirme Excel?» → la IA responde «no puedo».

**Hecho cuando.**
- Hay una herramienta `open_file(path)` que abre el archivo con su programa predeterminado (`os.startfile` en Windows) y pide confirmación la primera vez en cada conversación.
- Solo acepta rutas dentro de `file_roots`. Nunca abre ejecutables (`.exe`, `.bat`, `.cmd`, `.ps1`, `.vbs`, `.lnk`, `.msi`).
- Para «abre Excel» sin archivo, la IA crea un .xlsx vacío y lo abre.

**Ojo con la caché.** La lista de herramientas de los modelos locales es fija (`fixed_tools`). Añádela ahí y comprueba que las pruebas de `test_lote22_a4_cache.py` siguen pasando.

## 11. La IA inventa la ruta de su propia base de datos

**Síntoma.** Respondió que la base de datos está en «~/.local/share/g3g3ai/g3g3ai.db», una ruta de Linux, en Windows.

**Hecho cuando.**
- El sistema no da rutas internas; la IA dice simplemente que no gestiona chats.
- Opcional, mejor: la herramienta `manage_conversations` (listar con filtros y borrar con confirmación, a la papelera si existe) responde a «borra mis chats basura».

## 12. Parece colgado mientras lee resultados de herramientas

**Síntoma.**
- Tras una búsqueda web, «Leyendo el contexto… 8 k de 13 k».
- El botón de enviar se convierte en un círculo girando, sin texto.
- El interruptor «Aceptar ediciones» se monta encima.

**Hecho cuando.**
- La barra indica qué lee: «Leyendo 4 páginas web (5 k tokens)».
- El botón de parar se ve como «Parar», no como un círculo girando.
- Nada se superpone a 380 px de ancho.

**Comprobar además.** Que «reaprovechó X k» aparece tras el uso de herramientas, es decir, que solo se lee lo nuevo.

---

**Ya hecho en 0.48.1** (no repetir):
- caché de `--help` del motor;
- el DSpark se acepta como borrador de la misma familia;
- pre-lectura de instrucciones y herramientas en chat nuevo y al cargar el modelo.


---

# Siguientes encargos (después de la 0.48.2)

Pensados para que **G3 los haga con un modelo local** (Qwen4 o Inkling) o con GLM 5.3 Flash. Cada uno es pequeño y va en una rama nueva a partir de `feat/opencode-integration` (por ejemplo `g3/22-recorte-prompt`). Las reglas de arriba siguen valiendo: sin commit ni push, solo los archivos nombrados y un informe al final.

## 22. Recortar las instrucciones del modelo local

**Contexto.** El script `scripts/medir_prompt_local.py` (`--todo`) mide unos 8.091 caracteres (~2.000 tokens) con el perfil por defecto.

**Qué recortar,** por orden de ahorro, sin perder función:
1. La descripción de `propose_options`: de 737 a ~350 caracteres.
2. El bloque «Cómo trabajar con herramientas» de `agent_prompt.py`: de 1.245 a ~800, fusionando reglas repetidas.
3. El párrafo de Blender en «## Entorno»: llévalo a la primera vez que se use Blender.
4. `edit_file`: de 524 a ~330.
5. `read_table`: de 415 a ~280.
6. `compare_dirs`: de 400 a ~180.
7. La nota de búsqueda web: de 325 a ~160.

**Hecho cuando.**
- El script mide al menos 1.500 caracteres menos.
- Pasan `tests/test_lote22_a4_cache.py` y `tests/test_app.py`.
- La lista de herramientas sigue siendo fija por conversación.

## 23. `manage_conversations`: listar y borrar chats en bloque

**Hecho cuando.**
- La herramienta tiene dos acciones:
  - `list`: con filtros por texto, antigüedad (más de N días), número de mensajes como máximo y sin estrella ni fijado.
  - `delete`: con confirmación que muestra cuántos chats y sus títulos; nunca borra chats fijados ni con estrella.
- El borrado va a la papelera si existe y, si no, pide doble confirmación.
- Hay pruebas en `tests/`.

## 24. Abrir la foto original

**Hecho cuando.** En la galería de `show_images`, al pulsar una miniatura se abre la imagen original. El evento lleva un campo `full` además de la miniatura.

## 25. «Cargar este modelo al abrir G3»

**Hecho cuando.**
- «Ajustes de este modelo» tiene una casilla para cargarlo al arrancar G3. Solo un modelo puede tenerla.
- Al arrancar, G3 lo carga en segundo plano y deja leídas las instrucciones y herramientas (pre-lectura de chat nuevo).

## 26. Medir el tiempo de carga de un modelo

**Hecho cuando.** En el registro y en «Comprobar todo» se separa el tiempo de lectura de disco del tiempo de copia a la gráfica, a partir de las líneas de tiempo de `llama-server.log`.

## 27. Tarea de archivado semanal de correo (pasa a ser la primera plantilla del encargo 33)

**Hecho cuando.** Hay una plantilla en `docs/plantillas/archivado_correo.md` con el encargo de la tarea programada, usando `mail_save_attachments` con `unzip`, `skip_if_in` y `routes`. Los valores van marcados entre < >.

## 28. Buscador múltiple sin claves (para más adelante)

**Decisión del usuario (08/12/2026):** nada de SearXNG ni Docker. G3 hace lo mismo por su cuenta.

**Hecho cuando.**
- `web_search` consulta en paralelo, sin claves, DuckDuckGo (lo que ya hay), Bing (HTML), Mojeek y Wikipedia.
- Elimina duplicados por URL normalizada y ordena con `rank_results`: fuentes oficiales primero y, si se pide lo último, lo reciente primero.
- Si un buscador falla o bloquea, se salta durante 10 minutos sin romper la búsqueda.
- `show_images` añade dos fuentes:
  - la imagen principal (`og:image`) de las páginas leídas con `fetch_url`;
  - las imágenes de Bing, cuando Wikipedia no tiene foto.
- Brave y Tavily siguen siendo opcionales, con clave.
- **Google Imágenes queda descartado** (pregunta del usuario, 08/12/2026): no tiene API gratuita y su HTML exige JavaScript, consentimiento de cookies y bloquea a los programas; saltarse un captcha no está permitido. Bing Imágenes (campo `murl` del HTML) y DuckDuckGo Imágenes dan resultados parecidos sin clave.
- Pruebas con respuestas HTML simuladas de cada buscador.

## 29. MTP para Qwen4 en llama.cpp (prioritario)

**Contexto.** El motor del usuario (llama-server build 13046) admite `--spec-type draft-mtp`. Qwen4-35B-A3B lleva dentro su capa MTP, así que no hace falta un modelo borrador aparte. Es la técnica que da a Veltra casi toda su ventaja, y no pierde calidad: el modelo comprueba cada palabra propuesta.

**Hecho cuando.**
- **Detección.** `llama.py` detecta si un GGUF trae capa MTP. En los metadatos aparece `nextn_predict_layers` > 0 o algo equivalente; usa el lector de metadatos que ya existe en `hardware.py`.
- **Opción del motor.** Se comprueba que el motor tiene `--spec-type` con `draft-mtp` mediante `llama_help_text` / `draft_flags`.
- **Ajuste por modelo.** En «Ajustes de este modelo» hay «Acelerar con MTP (predicción de varias palabras)», en automático, activado o desactivado.
  - En automático, al pulsar «Medir velocidad» se mide con y sin MTP, como el borrador de `/api/models/local/draft`. Solo se activa si mejora un 10 % o más; si no, se guarda desactivado.
  - Con MTP activo, `build_cmd` añade `--spec-type draft-mtp` y `--draft-max` (empieza con 3; mide también 2 y 4 si es barato).
- **Compatibilidad con otros borradores.**
  - MTP y un borrador DSpark o modelo borrador son excluyentes: si hay borrador, no se activa MTP.
  - Si `--mmproj` (visión) y MTP no pueden ir juntos en esta versión del motor, se prueba la carga. Si falla, se informa de qué dijo el motor (como ya hace el borrador) y se ofrece desactivar la visión.
- **Pruebas** con `llama_help_text` simulado y GGUF de prueba, al estilo de `tests/test_lote20c.py`: detección, comando, medición y exclusión con borrador.
- **Resultado.** Que G3 muestre «Activado: X tok/s con MTP frente a Y sin él».

## 30. Claude como proveedor de G3 (suscripción vía Claude Code) — diseño primero

**Decisión del usuario (08/12/2026).** G3 sirve para modelos locales y para modelos en la nube, ya sea con API o con suscripción. Los modelos de Claude (Opus, Sonnet, Haiku) deben aparecer en el selector de modelos del chat, junto a los locales y los de API.

**Esto no se delega a un modelo flash sin diseño previo.** Toca proveedores, selector, permisos y herramientas (3+ módulos). Primero lo diseña el director (Opus); después se reparte en encargos pequeños.

**Idea base.** G3 usa el programa `claude` (Claude Code) que el usuario ya tiene instalado y con su sesión iniciada, ejecutado en su propio equipo en modo no interactivo (`claude -p --output-format stream-json`, con la opción para mensajes parciales y `--model`). G3 nunca lee, copia ni guarda el token de la suscripción: la sesión es de Claude Code, no de G3.

**Antes de implementar, comprobar** los términos vigentes de Anthropic sobre el uso de la suscripción desde aplicaciones de terceros. Si no lo permiten, esta vía se queda como «usar tu propia instalación de Claude Code» y se documenta. La vía con clave de API (proveedor `anthropic`) ya existe y no cambia.

**Hecho cuando (por fases).**
- **Fase 1: chat.**
  - Proveedor nuevo «Claude (suscripción)» en `g3g3ai/providers.py`.
  - Detecta si `claude` está instalado y con sesión iniciada; si no, muestra cómo hacerlo.
  - Los modelos salen en el selector con su nombre y la etiqueta «suscripción»: opus, sonnet, haiku.
  - Respuesta en streaming y conversación continuada.
  - Si se acaba la cuota, G3 lo dice con claridad y propone cambiar de modelo, sin errores crudos.
- **Fase 2: herramientas y permisos.**
  - Decidir si Claude usa sus propias herramientas o las de G3 (el servidor MCP de G3 en `/mcp`).
  - Los permisos de G3 (carpetas modificables, preguntar antes, «Libertad amplia») deben seguir mandando.
- **Fase 3: alternativa inversa, opcional.** Guía «Usar Claude Code con los modelos de G3» (variables `ANTHROPIC_BASE_URL` y `ANTHROPIC_AUTH_TOKEN` apuntando a G3), con prueba de que el motor admite `/v1/messages`.

**Corrección de enfoque (08/12/2026): nada de centralizar todo en Claude.** Claude es **un** modelo potente más, intercambiable con GLM, Nemotron Ultra u otro. La continuidad de la fase 4 no es «Claude y su respaldo»: es «si el modelo potente que hace de director se agota, entra el siguiente potente disponible». Ver el encargo 32, que define los niveles y los papeles.

**Objetivo de fondo (aclarado por el usuario el 08/12/2026).** Poder trabajar desde G3 como se trabaja ahora con Claude Code: un director (Claude) que planifica, reparte y revisa. Cuando se acabe la cuota de Claude, otros modelos continúan **temporalmente**, sin perder el hilo. Por eso este encargo vuelve a ser prioritario: el selector con Claude es la base, y la continuidad es lo que lo hace útil.

- **Fase 4: continuidad sin cuota.**
  - Detectar que Claude se quedó sin cuota (el error de `claude -p`) y distinguirlo de un fallo normal.
  - Cadena de respaldo configurable en Configuración, con el orden que el usuario ya usa: primero modelos gratuitos, después los de pago bajo cuota, y los de la nube solo si el usuario los activó. Respetar las listas de modelos prohibidos y los límites de cada proveedor.
  - Al cortarse, G3 avisa («Te quedaste sin cuota de Claude. Continúo con X, más limitado») y sigue en **la misma conversación**: el historial, las instrucciones del proyecto y el rol de director pasan al nuevo modelo.
  - Modo temporal: mientras dure, no se toman decisiones difíciles de deshacer (estructura de guardado, API pública, publicar). Se anotan como pendientes para cuando vuelva Claude.
  - Cuando se renueve la cuota, G3 ofrece volver a Claude con un resumen de lo hecho mientras tanto.
  - G3 ya tiene piezas que reutilizar: el modo automático de proveedores (`AUTO_PROVIDER`), el respaldo sin conexión y `team_delegate` para repartir en modelos de trabajo. No duplicarlas.

**Pruebas.** Sustituir el ejecutable `claude` por uno falso que emita el formato de `stream-json`. Casos a cubrir: respuesta normal, sin instalar, sin sesión, cuota agotada y cancelación.

## 31. Git y modo «programar» en G3 (prioritario, antes que la fase 4 del 30)

**Decisión del usuario (08/12/2026).** Git es importantísimo. El usuario va a programar con G3 y quiere que G3 pueda continuar el trabajo de Claude cuando a Claude se le acabe la cuota. Git es lo que hace seguro ese relevo: cada paso queda guardado y se puede deshacer.

**Hecho cuando.**
- **Herramientas de git** de la IA (ni comandos a mano ni `run_command`), con respuestas cortas en lenguaje claro:
  - `git_status`, `git_diff`, `git_log`: de solo lectura, sin preguntar.
  - `git_branch` (crear y cambiar de rama) y `git_commit` (con mensaje): piden confirmación según el permiso de escritura; con «Libertad amplia» confirman una vez por conversación.
  - `git_restore`: vuelve un archivo, o toda la carpeta, a un commit. Siempre con confirmación y mostrando lo que se perdería.
  - `git_push`: siempre con confirmación explícita.
- **Reglas de seguridad fijas.**
  - Nunca `push --force`, `reset --hard` ni reescribir historial.
  - Nunca commitear en `main` o `master` sin confirmación: por defecto, G3 crea una rama `g3/<tarea>` al empezar a editar código.
  - Antes de un commit avisa si hay archivos sensibles (`.env`, claves, `*.pem`, tokens) o archivos enormes, y no los añade sin permiso.
  - Un «punto de guardado» automático antes de que la IA empiece a editar, integrado con «Deshacer cambios».
- **Panel «Cambios».** Ya existe en la interfaz: añade la lista de archivos modificados con su diff, un botón «Guardar punto» (commit con mensaje propuesto por la IA, editable) y «Volver atrás» (restore).
- **Carpeta sin git.** G3 ofrece iniciarlo (`git init`) y dice qué es, en una frase. Si git no está instalado, lo ofrece instalar con winget.
- **Modo «programar» en un proyecto.** Al abrir una carpeta con `AGENTS.md`, `CLAUDE.md` o `docs/HANDOFF.md`, G3 los lee al empezar y, al terminar un trabajo, propone anotar en `HANDOFF.md` qué cambió, por qué y qué queda pendiente. Así otro modelo, o Claude cuando vuelva, retoma sin perder el hilo.
- **Comprobación al terminar.** Propone y ejecuta las pruebas del proyecto, si se conoce el comando (por ejemplo, en `AGENTS.md`), y dice el resultado con sinceridad antes de proponer el commit.

**Pruebas.** Repositorios temporales con git real en `tests/`: estado y diff, commit en rama nueva, rechazo de `push --force`, detección de `.env`, restore con confirmación y carpeta sin git.


## 32. Equipo por niveles: potentes, baratos y locales (diseño)

**Decisión del usuario (08/12/2026).** G3 tiene tres tipos de modelos y no debe depender de uno solo:
- **Potentes:** Claude (suscripción o API), GLM 5.4, Nemotron 3 Ultra… Para decidir, diseñar y revisar.
- **Baratos:** GLM 5.3 Flash, DeepSeek Flash, modelos gratuitos de OpenCode Go, OpenRouter (`:free`) y NVIDIA. Para el volumen.
- **Locales:** Qwen4, Inkling, Qwen3.5-9B… Gratis y privados, para lo sencillo, lo rápido y lo confidencial.

**Hecho cuando.**
- **Niveles configurables** en Configuración: cada modelo (local o de proveedor) se coloca en «Potente», «Barato» o «Local». Hay valores por defecto razonables, editables.
- **Papeles:** director (planifica y revisa), trabajador (ejecuta encargos) y revisor. El director es cualquier modelo del nivel «Potente», no solo Claude.
- **Enrutado por dificultad,** con la tabla que ya usa el usuario: rutina → barato o local; tarea dura → potente; lo más difícil → el mejor potente disponible. Siempre se puede forzar a mano.
- **Escalado automático y sencillo:** dos fallos seguidos de un trabajador → sube un nivel; si un modelo potente se queda sin cuota o límite → entra el siguiente potente. G3 lo dice en voz alta, nunca en silencio.
- **Presupuesto visible:** uso y cuota por proveedor, con avisos antes de agotarlos. Respetar las reglas del usuario: gratuitos primero, de pago al final, modelos prohibidos fuera, un solo encargo grande a la vez en GLM.
- **Decisiones difíciles de deshacer** (estructura de guardado, API pública, publicar): solo las toma un modelo del nivel «Potente», con confirmación del usuario.

- **Miembros que editan (pendiente, 08/12/2026).** Hoy los miembros del equipo solo leen (`tools`: `none`, `read` o `mail` en `team.py`). Para que un modelo potente dirija a uno local que **programa**, hace falta un nivel `edit`: respeta las carpetas modificables y la confirmación del usuario, trabaja en una rama de git (encargo 31) y devuelve un resumen de lo cambiado. El miembro tampoco ve la conversación del director: cada encargo debe ir completo.

**Reutilizar, no duplicar:** `g3g3ai/team.py`, `router.py`, `costs.py` y `subagent.py`, y las herramientas `team_delegate` y `suggest_team`. Revisarlos antes de diseñar.

**Orden de trabajo:** primero el 31 (git y programar), luego este 32, y encima el 30 (Claude como un proveedor más).


## 33. Plantillas de automatización (galería en «Automatizar»)

**Decisión del usuario (08/12/2026).** La tarea de archivar correo no es un documento suelto: es **una plantilla a escoger** dentro de «Automatizar», junto con muchas otras que se irán creando (sincronizar dos carpetas y otras funciones rutinarias programables). El usuario elige una, rellena unos pocos datos y queda programada.

**Cómo encaja con lo que ya hay.** Las tareas programadas existen (`g3g3ai/tasks.py`, rutas `/api/tasks` de `server.py`). Una tarea tiene nombre, encargo (`prompt`), programación, modelo, carpeta de trabajo, `mode` («plan» solo lee, «edits» puede editar), `write_roots`, `timeout_min` y `keep_runs`. Los encargos aceptan variables en tiempo de ejecución como `{fecha}`, `{semana}` y `{mes}` (`render_prompt`). **Una plantilla es una tarea a medio rellenar**: no hace falta otro motor de ejecución.

**Hecho cuando.**
- **Formato de plantilla:** un archivo por plantilla en `g3g3ai/automation_templates/<id>.json` (las incluidas con G3) y en la carpeta de datos del usuario (las suyas). Campos:
  - `id`, `name`, `description`, `category` (Correo, Archivos, Copias, Resúmenes…), `icon`;
  - `fields`: lista de `{key, label, type, default, help, required}`. Tipos: `text`, `folder` (con «Elegir…»), `list` (uno por línea), `number` y `select`;
  - `prompt`, con los campos como `{{clave}}` (distintos de `{fecha}`, que se resuelve al ejecutar);
  - `schedule` por defecto, `mode` y `needs` (por ejemplo, `mail_enabled`, carpetas que deben estar entre las modificables);
  - `min_model`: nivel mínimo recomendado, para avisar de que LFM no vale.
- **Interfaz:** en «Automatizar», un botón «Desde plantilla» que abre la galería con tarjetas agrupadas por categoría y buscador. Al elegir una:
  1. se genera el formulario a partir de `fields`;
  2. G3 comprueba los requisitos (correo activado, carpetas con permiso) y ofrece arreglarlos con un clic, reutilizando `request_folder_access`;
  3. muestra el encargo final para revisarlo y, si el usuario quiere, editarlo;
  4. tiene dos botones, **«Probar sin cambiar nada»** (se ejecuta una vez con `mode` «plan»: la IA cuenta qué haría) y **«Programar»**.
- **Guardar como plantilla:** cualquier tarea existente se puede convertir en plantilla propia, marcando qué partes son campos.
- **Seguridad de las plantillas que tocan archivos:**
  - nunca borran: mueven o copian, y lo que se sustituye se guarda aparte (se aprovecha «Deshacer cambios»);
  - cada ejecución termina con un resumen de lo hecho, que queda en el historial de la tarea.
- **Plantillas iniciales (las dos que pidió el usuario):**
  1. **Archivar adjuntos del correo.** Usa `mail_save_attachments` con `unzip`, `skip_if_in` y `routes` (reparto por nombre: «oficiales», «complementos»…). Campos: carpeta raíz del archivo, remitentes, reglas de reparto, días hacia atrás.
  2. **Sincronizar dos carpetas.** Campos: carpeta A, carpeta B, sentido (de A a B, o en los dos sentidos), frecuencia. **Decisión de diseño pendiente:** esta plantilla debería ser una acción de código (`kind: "builtin"`), no un encargo a un modelo. Es más rápida, no gasta modelo y no se equivoca. Reutiliza la lógica de `compare_dirs`. Para el resto de plantillas, el modelo decide.
- **Ideas para después** (cada una es un archivo `.json` nuevo, sin tocar código):
  - resumen diario de los correos importantes;
  - limpiar Descargas moviendo por tipo;
  - copia de seguridad con fecha de una carpeta a otra;
  - avisar cuando aparezcan archivos nuevos en una carpeta;
  - resumen de noticias de un tema cada mañana;
  - informe semanal de uso y gasto de G3;
  - renombrar archivos por un patrón.
- **Pruebas** en `tests/`: carga y validación de las plantillas incluidas, sustitución de `{{clave}}` (con un campo que falta), creación de la tarea desde una plantilla y que «Probar» ejecute con `mode` «plan».

**Orden.** Primero el formato y las dos plantillas iniciales; después la galería; las demás, de una en una.

**Dónde está hoy (referencias para quien lo haga).** La pantalla «Tareas programadas» ya tiene cuatro ejemplos fijos en `g3g3ai/static/js/panels.js`: la constante `TASK_TEMPLATES`, `renderTaskTemplates(tasks)` (solo se muestran cuando aún no hay tareas) y `applyTaskTemplate(tpl)`, que rellena el formulario `#task-form` (`name`, `prompt`, `kind`, `when`, `days`, `what`, `write_roots`). Los valores de `what` son `read`, `create`, `edit` y `editcmd`. La lista de plantillas debe verse **siempre** en esa pantalla, no solo con cero tareas, y esos cuatro ejemplos pasan a ser plantillas incluidas.

**Reparto en pasos pequeños** (decisión del 08/12/2026; cada paso se revisa antes del siguiente):
- **Paso A, servidor:** módulo `g3g3ai/task_templates.py`, carpeta `g3g3ai/automation_templates/` con las plantillas incluidas, rutas `GET/POST /api/task-templates`, `DELETE /api/task-templates/{id}` y `POST /api/task-templates/{id}/fill`, y pruebas. Sin tocar la interfaz.
- **Paso B, lista en la pantalla:** sustituir `TASK_TEMPLATES` por la lista del servidor, siempre visible, con «Usar» (pide los campos y rellena el formulario).
- **Paso C, crear y editar:** «Guardar como plantilla» desde el formulario y «Editar» o «Eliminar» en las plantillas propias.


## 34. Nivel de acceso en el chat: Seguro, Amplio y Total en un solo selector

**Petición del usuario (08/12/2026).** «Libertad amplia» y «Control total» están en Configuración → Permisos, entre muchísimas opciones, y para cambiar de uno a otro hay que ir allí. Quiere tenerlas dentro del chat, como el resto de opciones del desplegable, agrupadas y sin tantas casillas.

**Hecho cuando.**
- **Un selector «Acceso» en el menú «+» del cuadro de mensaje** (donde ya están «Modo» y «Permisos»), con tres opciones y una frase cada una:
  - **Seguro:** los valores de siempre (carpetas de trabajo; la IA pregunta).
  - **Amplio:** el preajuste «Libertad amplia» (ver y editar la carpeta del usuario, preguntando cada vez).
  - **Total:** el «Control total» (sin preguntas, con lo destructivo bloqueado).
- **El chip actual** «Control total» (`stateChip` en `g3g3ai/static/js/models-ui.js`, línea ~587) pasa a mostrar el nivel activo, y al pulsarlo abre este mismo selector. Con «Seguro» no se muestra nada.
- **Una sola fuente de verdad:** el selector llama a `POST /api/settings/preset` (`libertad_amplia`, `seguro`) y a `full_control`; el estado se calcula con la misma función que usa la pestaña de Permisos (`presetStatus` en `settings.js`).
- **Permisos de Configuración,** simplificados: arriba, el mismo selector con su estado; las casillas y campos sueltos quedan bajo «Avanzado», plegados.
- **Se aplica a la siguiente respuesta,** sin reiniciar nada ni volver arriba la página.
- **Pruebas** con Playwright, como `tests/test_lote28_preajuste_ui.py`.


## 35. Hoja de ruta de «Code» (programar con G3)

**Petición del usuario (08/12/2026).** «Hay que trabajar mucho la parte de Code.» El objetivo: que programar con G3, con un modelo local o en la nube, sea tan cómodo como hacerlo con Claude Code, y que G3 pueda relevar a Claude cuando a este se le acabe la cuota.

**Qué se vio usándolo (problemas reales, no teóricos):**
- Cada comando pedía permiso, y con «Libertad amplia» los de Python saltaban como peligrosos y no ofrecían «Permitir siempre aquí» (arreglado en la 0.48.5).
- El panel de la derecha era fijo (arreglado en la 0.48.5: se oculta y se redimensiona).
- «Parar» hacía desaparecer lo escrito hasta ese momento (arreglado en la 0.48.5).
- El panel «Cambios» decía «Aún no hay cambios» aunque la IA hubiera editado: no hay git (encargo 31).
- Sin carpeta de proyecto, G3 intentó «leer» el repositorio desde su URL de GitHub.
- Qwen4 no podía ejecutar las pruebas: faltaba el entorno de Python en el clon.
- El primer mensaje en Code tarda mucho con un modelo local (muchas instrucciones y herramientas).

**Lote 1 — Fricción (lo que más se nota)**
1. Selector de acceso Seguro/Amplio/Total en el chat (encargo 34).
2. Aprobaciones por lotes: «Permitir estos N comandos» y avisos que se agrupan en vez de uno a uno.
3. «Abrir proyecto»: elegir carpeta, o pegar una URL de GitHub y que G3 ofrezca clonarla (con confirmación) y la use como proyecto.
4. Detección del entorno del proyecto: lenguaje, gestor de paquetes y comando de pruebas (de `AGENTS.md`, `package.json`, `pyproject.toml`…), con un botón «Preparar entorno» que pide permiso antes de instalar nada.

**Lote 2 — Git y revisión (el encargo 31, ampliado)**
5. Herramientas y panel de git: estado, diff, rama automática `g3/<tarea>`, commit con mensaje propuesto y «Volver atrás».
6. Revisión de cambios por trozos: aceptar o rechazar cada cambio del diff, no solo «deshacer todo».
7. Bucle de pruebas: tras editar, ejecutar las pruebas del proyecto y mostrar el resultado con sinceridad antes de proponer el commit.
8. Registro del proyecto: al abrir, leer `AGENTS.md` y `HANDOFF.md`; al terminar, anotar qué cambió y qué queda.

**Lote 3 — Calidad con modelos locales**
9. Mapa del repositorio: un índice corto de archivos y funciones para que el modelo no tenga que leer todo (ya existe `project_index.py`: revisarlo).
10. Edición más robusta: que `edit_file` tolere diferencias de espacios y saltos de línea, con un mensaje claro cuando el texto no coincide, y lectura por trozos de archivos grandes.
11. Instrucciones de Code más cortas para modelos locales (encargo 22) y un primer mensaje pre-leído al abrir la sesión.
12. Equipo con miembros que editan (encargo 32): un modelo potente dirige y uno local o barato ejecuta, en una rama.

**Lote 4 — Terminal y plan**
13. Pestaña Terminal con historial y salida en vivo de los comandos de la IA.
14. Pestaña Plan enlazada con la lista de tareas de la IA, con casillas que se marcan solas.

**Orden recomendado:** 1, 3 y 4 (se notan desde el primer día), después el lote 2 (es lo que hace seguro el relevo) y después el 3. Cada punto se reparte en encargos pequeños para GLM Flash o Qwen4, con revisión del director.


## 36. Varios chats trabajando a la vez en la misma ventana

**Petición del usuario (08/12/2026).** Poder escribir en varios chats a la vez.

**Cómo está hoy.** El servidor ya admite varias respuestas a la vez, una por conversación (`RUNS` en `server.py`). La interfaz solo controla una: `S.streaming` es único (`chat.js`). Si cambias de conversación, la respuesta sigue en el servidor y avisa al terminar, pero para enviar otro mensaje mientras trabaja se encola en la misma conversación. El motor local atiende una petición a la vez (`-np 1`), así que dos chats locales siempre irían por turnos.

**Hecho cuando.**
- `S.streaming` y `S.live` pasan a ser un mapa por conversación. Se puede enviar en otra conversación mientras la primera responde, con modelos de la nube en paralelo.
- La barra lateral marca las conversaciones que están trabajando (anillo) y las que terminaron sin que las vieras (punto).
- **Caso principal pedido por el usuario: uno en la nube y otro local a la vez.** Corren de verdad en paralelo, porque usan motores distintos y no se esperan entre sí.
- Con el modelo local, el segundo chat muestra «En cola: el modelo local está atendiendo otra conversación» y arranca cuando queda libre; no se pierde ni se mezcla ningún mensaje.
- Parar solo para la respuesta de la conversación abierta.
- Límite de respuestas simultáneas configurable (por defecto 3) para no agotar la cuota de un proveedor.
- Pruebas con Playwright: dos conversaciones con modelo de la nube a la vez, y una local en cola.

**Aviso.** Es un cambio grande en `chat.js` (muchos sitios usan `S.streaming`). Se reparte en encargos pequeños y se revisa cada uno.


### Principio de diseño del director (aclarado por el usuario el 09/12/2026, aplica a los encargos 30, 31, 32, 34 y 35)

El usuario quiere **un orquestador barato, sencillo y centralizado** que dirija al resto, con la mayor autonomía posible y sin trabas innecesarias. Traducción a diseño:
- **Un solo sitio:** el chat de G3 es el centro. El director (cualquier modelo del nivel elegido) planifica, reparte con `team_delegate`, revisa y decide; no hace falta salir a otras herramientas.
- **[Matizado el 09/12/2026: el usuario prefiere un director MUY potente y de pago; no un director gratuito. Los modelos gratuitos y económicos quedan para trabajadores y para tareas rutinarias de bajo riesgo. Ver «Opción director potente de pago» más abajo.]** Planteamiento original, ya no por defecto — barato por defecto, potente solo si se atasca: el director de diario es un modelo económico o gratuito de buen manejo de herramientas (candidatos: GLM 5.3 Flash, DeepSeek Flash, Nemotron 3 Ultra por el acceso gratuito de NVIDIA). Sube de nivel tras dos fallos seguidos o ante una decisión difícil de deshacer.
- **Autonomía con red de seguridad, no con prohibiciones:** en vez de preguntar por todo, G3 trabaja en una rama de git, con presupuesto y tiempo máximo, con un registro de lo hecho y con deshacer. Los niveles Seguro, Amplio y Total (encargo 34) deciden cuánto pregunta; lo irreversible y los secretos siguen protegidos.
- **Supervisor incluido:** un miembro «Revisor» comprueba lo importante antes de darlo por bueno; el director no se corrige solo.

- **Negarse nunca implica destruir (petición del usuario, 09/12/2026).** Si el director o un miembro no quiere hacer una tarea (por política del modelo o por criterio propio), **lo dice y lo explica, y deja todo el trabajo intacto**. Nunca borra, vacía ni «deshace» un proyecto por su cuenta. Los borrados van siempre a la papelera, nombran lo que se borra y requieren confirmación; los proyectos con git solo se tocan en una rama. El usuario decide, no el modelo, y las modificaciones de juegos para uso propio (sin conexión, un jugador o juegos antiguos) no son motivo para tirar nada.


## 37. Borrados siempre con confirmación, también con «Control total» (HECHO en la 0.48.6; falta la papelera opcional)

**Petición del usuario (09/12/2026).** Quiere un director que no tire por tierra un proyecto ni lo borre por una decisión propia (el caso: un modelo creyó que un trabajo vulneraba la protección anti-trampas de un juego de 2013 y borró el proyecto). Ningún modelo puede garantizarlo; lo tiene que garantizar G3.

**Hueco encontrado.** En `g3g3ai/sandbox.py`, `borra carpetas de forma recursiva` (`rm -r`, `Remove-Item -Recurse`, `rd /s`, `del /s`) es un aviso de la lista `WARN`. En «Automático» y en «Control total», `chat_turn`/`tool_events` (`tools.py`, bloque `must_ask`) **ignora** los avisos fuertes, así que esos comandos se ejecutan **sin preguntar**.

**Hecho cuando.**
- Una constante `DESTRUCTIVE_REASON = "borra carpetas de forma recursiva"` se añade a la lista que **fuerza la confirmación pase lo que pase**, junto a `PROTECTED_REASON` y `SENSITIVE_REASON` (la línea `if any(str(w).startswith((PROTECTED_REASON, SENSITIVE_REASON)) ...: must_ask = True`). Anula «Automático», «Control total», las reglas «permitir este comando siempre» y «Permitir siempre aquí».
- El aviso nombra **qué se borra** (las rutas del comando) y dice que no se puede deshacer, salvo que la carpeta esté en git.
- Mismo tratamiento para `del`, `rm` y `Remove-Item` sobre una carpeta de proyecto (una ruta con `.git`, o una carpeta modificable de nivel superior).
- Opcional, después: una herramienta `trash` que mueve a `G3G3AI-papelera` (ya existe para la interfaz) y que la IA usa en lugar de borrar.
- **Regla en las instrucciones del director:** si un modelo se niega a una tarea, lo dice y explica por qué, y no hace ninguna acción destructiva como consecuencia. G3 muestra la negativa y deja decidir al usuario si la reintenta con otro modelo.
- **Pruebas** en `tests/`: con `full_control` activo, `Remove-Item -Recurse X`, `rm -rf X` y `rd /s /q X` piden confirmación y no ofrecen «siempre»; los comandos normales (`python`, `git status`) siguen sin preguntar.

- **Opción «director potente de pago» (09/12/2026).** El usuario también quiere poder poner un director muy potente y no le importa pagar. Debe poder elegirse como director por defecto en lugar del económico (Claude Opus o Fable por la API de Anthropic, GPT-5.5, Gemini Pro o GLM 5.4). Con él, el reparto sigue igual: director potente solo para planificar y revisar (salidas cortas), trabajadores baratos o locales para el volumen. G3 debe mostrar el gasto del mes (ya existe el indicador) y permitir un **límite mensual** que avise antes de agotarse. Como revisor conviene una familia de modelos distinta de la del director, para que no repitan los mismos errores.
