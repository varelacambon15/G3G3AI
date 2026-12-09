# Encargo lote 20b — Buscador de modelos y recomendador al día

Carpeta de trabajo: la que indique el director al lanzar el encargo (worktree aparte; trabaja SOLO ahí).
Python: `C:\Github\G3G3AI-ccr-0ee08766-rvyi3x\.venv\Scripts\python.exe`. Lee `AGENTS.md`. Todo en español de España.
NO commit, NO push, NO instales dependencias. Sé eficiente: lee solo las partes de los archivos que necesites.
Empieza a editar pronto; no razones en bucle. Sin diálogos nativos (`uiConfirm`/`uiPrompt`/`uiForm`/`uiAlert`).
Interfaz sin compilación: `h()`, `ico()`/`ICON_PATHS`. Cambios acotados; no reescribas archivos enteros.

Código actual: búsqueda en Hugging Face en `g3g3ai/hub.py` (`_list_models`, `search`, `files`, `analyze`,
`quant_info`), recomendación en `g3g3ai/hardware.py` (`TIERS`, `PICKS`, `TIER_PICKS`, `picks_for`, `recommend`),
interfaz en `g3g3ai/static/js/local-models.js`. Un lote anterior (20) añadió selector con todos los GGUF, insignias
«Cabe/Justo/No cabe», tok/s medidos y ajustes por modelo: reutilízalo, no lo dupliques.

## Problema
La lista de recomendados está anticuada (Qwen3, Gemma 3) y fijada en el código; el buscador exige escribir texto y
tiene pocas opciones.

## 1. Catálogo de recomendados actualizable
- Saca `PICKS`/`TIER_PICKS` a un archivo `g3g3ai/model_catalog.json` (incluido en el paquete) con, por modelo:
  nombre, repo, archivo GGUF Q4_K_M exacto, `mmproj` si tiene visión, GB del archivo, parámetros totales y activos
  (MoE), familia, licencia, capacidades (`chat`, `tools`, `vision`, `code`, `reasoning`, `embeddings`), idiomas
  fuertes, fecha de publicación, texto corto «para qué» en español y RAM mínima recomendada.
- Al abrir Modelos (como mucho una vez al día) la app descarga la versión más nueva de ese JSON desde el repositorio
  de GitHub del proyecto (`raw.githubusercontent.com/<repo configurado en el updater>/main/g3g3ai/model_catalog.json`)
  y la usa si es válida (esquema y versión); si falla, usa la incluida. Así las recomendaciones se actualizan sin
  sacar versión. Muestra «Recomendaciones actualizadas el …».
- Contenido inicial, comprobando en Hugging Face (API `GET /api/models/<repo>` y `/tree/main`) que cada repo y
  archivo EXISTE y anotando el tamaño real; si uno no existe, no lo pongas:
  Gemma 4 E2B, Gemma 4 E4B, Gemma 4 12B, Gemma 4 26B-A4B, Gemma 4 31B (todos con visión), Qwen 3.5 2B, 4B, 9B,
  27B y 35B-A3B, Qwen 3.8 27B, Qwen4 35B-A3B, Granite 4 3B (herramientas), SmolLM3 3B, y modelos de código y de
  embeddings pequeños y actuales. Prefiere repos `unsloth`, `ggml-org` u oficiales.
- `recommend(hw)` elige por memoria disponible real (con la lógica de contexto primero de `hardware.py`), por si hay
  gráfica y por capacidades pedidas; devuelve para cada nivel un «mejor opción» y dos alternativas, con el motivo.
- El modelo por defecto del instalador es Gemma 4 E2B; el recomendador debe proponer el salto siguiente según el
  equipo («Tu equipo puede con algo mejor: …»).

## 2. Buscador con filtros (sin necesidad de escribir)
- Buscar con el cuadro vacío funciona: lista GGUF según filtros y orden.
- Filtros (combinables, con chips quitables y «Limpiar filtros»):
  · **Cabe en este equipo** (por tamaño de archivo frente a RAM/VRAM, usando la misma lógica que las insignias);
  · **Tamaño**: rango de parámetros (≤2B, 3-4B, 7-9B, 12-14B, 20-35B, >35B) y rango de GB del archivo;
  · **Tipo**: denso / MoE;
  · **Capacidad**: chat, herramientas/agente, visión, código, razonamiento, embeddings, voz (ASR/TTS);
  · **Familia**: Qwen, Gemma, Llama, Mistral, Granite, Phi, DeepSeek, SmolLM, otras;
  · **Autor**: oficiales, unsloth, bartowski, ggml-org, cualquiera;
  · **Cuantización disponible**: Q4_K_M, Q5/Q6, Q8, IQ;
  · **Licencia**: abierta (Apache/MIT), con condiciones (Gemma, Llama…), cualquiera;
  · **Idioma**: español/multilingüe;
  · **Actualizado**: última semana, mes, 3 meses, año.
- Orden: tendencia, descargas, me gusta, más recientes, actualizados, tamaño.
- Usa los parámetros de la API de Hugging Face (`filter`, `author`, `sort`, `pipeline_tag`, `library`, `expand[]`)
  para filtrar en el servidor; lo que la API no filtre (parámetros, GB, cabe), fíltralo en G3 con `analyze()`
  sobre los nombres/etiquetas y con la info de archivos (pide `siblings`/tamaños con `expand[]` o `/tree` solo de
  los resultados visibles, con caché de 1 h, sin cientos de peticiones).
- Paginación «Cargar más». Guarda los últimos filtros usados.
- Cada resultado: nombre, autor, parámetros, MoE, visión, licencia, fecha, descargas, insignia de si cabe y botón
  «Ver archivos» (cuantizaciones con tamaño y la recomendada marcada).

## 3. Gestionar modelos hablando con la IA
Hoy la IA puede ver el equipo (`system_info`) y cambiar ajustes (`app_settings`), pero no buscar, descargar ni
cargar modelos. Añade en `g3g3ai/tools.py` (mismo patrón y permisos que `app_settings`) una herramienta
`manage_models` con acciones:
- `recommend` {objetivo en texto libre: «quiero programar», «resumir correos», «ver fotos», «lo más rápido»,
  y opcional máximo de GB}: usa el catálogo + `recommend(hw)` + el buscador con filtros para devolver 1-3 opciones
  con nombre, tamaño, si cabe, velocidad estimada o medida, capacidades y por qué encaja con ese objetivo.
- `search` {filtros del buscador}: lo mismo que la interfaz, para cuando el usuario pide algo concreto.
- `list`: modelos descargados (con tamaño, cargado o no, tok/s medidos) y proveedores/modelos de la nube configurados.
- `download` {repo, archivo}: pide confirmación al usuario con tamaño y disco libre que quedará; la descarga sigue
  en segundo plano con el sistema de descargas existente y se ve en Modelos; la IA informa del progreso si se le pregunta.
- `load` / `unload` {modelo}: carga o descarga un modelo local (confirmación si eso descarga otro que está en uso).
- `use` {modelo, ámbito: «esta conversación» | «por defecto» | «ayudante»}: cambia el modelo (local o de la nube).
- `delete` {modelo}: muestra qué se borra y cuánto espacio libera; confirmación según el modo de permisos.
Reglas (decisión del usuario): siguen el modo de permisos como el resto de herramientas. En modos que preguntan,
descargar, cargar, borrar o cambiar piden confirmación (tarjeta como la de `app_settings`). En «Control total» la IA
lo hace sola, incluido descargar y borrar modelos; la ÚNICA excepción es una descarga que dejaría el disco con menos
de 5 GB libres (o no cabe): entonces avisa y pide confirmación, porque llenar el disco rompe el equipo. Incluye ejemplos en la descripción de la herramienta y una línea en el prompt del agente
(`g3g3ai/agent_prompt.py`) para que la use cuando el usuario hable de modelos. Funciona con modelos locales pequeños
(descripción corta y esquema sencillo).

## 4. Propuestas en tarjetas con botones (gusta mucho al usuario)
- Los resultados de `manage_models` (`recommend`, `search`, `list`) se muestran en el chat como **tarjetas** en fila
  (que se desplazan en horizontal en móvil): nombre, insignias (Cabe/Justo, visión, MoE, «Recomendado»), tamaño,
  velocidad medida o estimada, 2-3 viñetas de para qué sirve y por qué encaja, y **botones de acción**: «Descargar»,
  «Cargar», «Usar en esta conversación», «Poner por defecto», «Ver ficha» (y «Borrar» solo en `list`). El estado del
  botón cambia en vivo (Descargando 45 % → Cargar → En uso). Pulsar un botón ES la confirmación del usuario para esa
  acción concreta (no hace falta otra tarjeta), salvo «Borrar», que pide confirmación aparte si el modo de permisos no es «Control total».
- Componente genérico reutilizable: herramienta `propose_options` para que la IA proponga opciones en tarjetas en
  CUALQUIER tema (planes, alternativas, ideas, configuraciones): cada tarjeta con título, subtítulo, insignias,
  viñetas y hasta 3 botones. Un botón puede ser: (a) responder al chat con un texto fijado por la IA («Elijo la
  opción B»), o (b) ejecutar una acción de una herramienta permitida (`manage_models`, `app_settings`), que se
  muestra antes de pulsar («Cambiará: temperatura → 0,3»). Nada de JavaScript ni HTML libre de la IA: solo datos
  que la interfaz pinta con `h()`. Reutiliza el estilo de las tarjetas que ya existen (p. ej. `teamProposalCard`)
  para que todo se vea igual. Las tarjetas quedan guardadas en la conversación y se ven igual al reabrirla, también
  en la app Android; una vez elegida una opción, las demás quedan atenuadas con «Elegiste: …».
- Añade una línea al prompt del agente: cuando haya 2-4 alternativas claras para que el usuario elija, usa
  `propose_options` en vez de una lista de texto.

## Criterio de aceptación y verificación
- Tests de tarjetas: `propose_options` valida el esquema (máx. 6 tarjetas, 3 botones, sin HTML), las acciones solo
  pueden ser de herramientas permitidas, pulsar un botón de acción ejecuta exactamente lo mostrado, las tarjetas se
  guardan y se recargan. Prueba de interfaz con Playwright que pulsa «Descargar» en una tarjeta (descarga simulada).
- Tests de `manage_models`: `recommend` con objetivo y equipo simulado; `download` pide confirmación y respeta los
  límites de Control total; `use` cambia el modelo de la conversación; `delete` pide confirmación salvo en Control total (ahí borra sin preguntar); `download` en Control total solo pregunta si el disco quedaría con menos de 5 GB.
- Tests en `tests/test_lote20b.py` con respuestas de Hugging Face simuladas: búsqueda sin texto con filtros,
  traducción de filtros a parámetros de API, filtros locales (parámetros, GB, cabe), catálogo remoto válido /
  inválido / caído (usa el incluido), `recommend` devuelve opciones coherentes para 8, 16, 32 y 64 GB con y sin
  gráfica.
- Una prueba real (no en tests) contra Hugging Face: anota en HANDOFF qué repos del catálogo comprobaste.
- `.venv\Scripts\python.exe -m pytest -q tests` → todo en verde; `node --check` de cada JS tocado.
- Entrada en `docs/HANDOFF.md`.
