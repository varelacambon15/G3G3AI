# Encargo lote 22 — Investigación a fondo, análisis de datos, edición de documentos y de imágenes

Carpeta de trabajo: la que indique el director al lanzar el encargo (worktree aparte; trabaja SOLO ahí).
Python: `C:\Github\G3G3AI-ccr-0ee08766-rvyi3x\.venv\Scripts\python.exe`. Lee `AGENTS.md`. Todo en español de España.
NO commit, NO push, NO instales dependencias de Python (si algo necesita una librería que no está en
`requirements.txt`, haz que funcione sin ella o que avise). Empieza a editar pronto; no razones en bucle. Sin
diálogos nativos (`uiConfirm`/`uiPrompt`/`uiForm`/`uiAlert` de `core.js`). Interfaz sin compilación: `h()` de
`core.js`, iconos con `ico()`/`ICON_PATHS` en `models-ui.js`. Cambios acotados; no reescribas archivos enteros.
La barra lateral y Ajustes ya están reorganizados (Chats, Proyectos, Code, Biblioteca, Automatizar; Ajustes en
pestañas, con «Multimedia»); el cuadro de mensaje tiene un menú `+` con secciones «Añadir» y «Cómo trabaja».

Referencias en el código: búsqueda web `g3g3ai/web.py` (`search`, `fetch`), citas `g3g3ai/citations.py`,
herramientas del agente y permisos `g3g3ai/tools.py`, bucle de chat en `g3g3ai/server.py`, artefactos y render de
mensajes en `g3g3ai/static/js/chat.js`, imágenes `g3g3ai/images.py`, tareas en segundo plano `g3g3ai/tasks.py`,
avisos de Windows `app_notify`.

## 1. Investigación a fondo
- Opción «Investigación a fondo» en el menú `+` («Cómo trabaja»), con chip visible mientras está activa.
- Flujo: (a) la IA propone un plan breve (subpreguntas) y el usuario puede aceptarlo o editarlo; (b) ejecuta
  búsquedas y lecturas de páginas en varias rondas (límite configurable, por defecto ~30 fuentes y 10 min), con
  progreso visible en el chat («Leyendo 12 de 30 · fuente…»), cancelable; (c) entrega un informe estructurado con
  resumen, secciones, citas numeradas enlazadas a las fuentes (reutiliza `citations.py`) y lista de fuentes.
- Sigue funcionando si el usuario cambia de conversación o cierra la ventana (trabajo en segundo plano en el
  servidor; al terminar, aviso con `app_notify` y marca en la conversación). Si se reinicia la app a mitad, el
  informe queda marcado como interrumpido con lo recogido hasta entonces.
- El informe se puede exportar (reutiliza la exportación existente) y abrir como documento editable (punto 3).
- Coste: usa el modelo elegido para el informe y el modelo barato/rápido (como `titling.cheapest()` pero
  permitiendo el local si el usuario está en «solo local») para resumir cada página.

## 2. Análisis de datos con gráficos
- Al adjuntar un CSV, XLSX o JSON de datos (o pedirlo sobre un archivo de la carpeta), la IA puede usar una
  herramienta `analyze_data` que ejecuta Python en un proceso aparte con tiempo máximo, sin red (bloquea sockets
  en el proceso), con directorio de trabajo temporal de la conversación y acceso de solo lectura a los datos
  adjuntos. Librerías: las que haya en el entorno (pandas/matplotlib si están; si no, `csv`/`statistics` y avisa).
- Los gráficos se devuelven como especificación JSON sencilla (tipo, series, ejes, títulos) y la interfaz los
  dibuja como gráfico interactivo en el chat con SVG propio (barras, líneas, dispersión, tarta; tooltip al pasar el
  ratón, leyenda, descargar como PNG/SVG). Sin librerías externas nuevas. Si matplotlib existe, permitir también
  imagen PNG como alternativa.
- Las tablas resultantes se muestran ordenables y se pueden descargar como CSV/XLSX.
- Mismos permisos que `run_command` (modo de permisos), pero no requiere confirmación cuando solo lee los adjuntos
  y escribe en su carpeta temporal.

## 3. Editar documentos y código sobre la marcha (tipo Canvas)
- Los artefactos (documentos, código, HTML) se abren en un panel lateral editable junto al chat.
- El usuario puede editar a mano, o seleccionar un fragmento y pedir un cambio solo sobre él (botón flotante
  «Pedir cambio» al seleccionar); la IA devuelve un cambio aplicado solo a ese fragmento.
- Acciones rápidas: para texto «Más corto», «Más largo», «Más formal», «Más sencillo», «Corregir ortografía»,
  «Traducir…»; para código «Añadir comentarios», «Buscar errores», «Convertir a…».
- Historial de versiones del artefacto con «Ver cambios» (diferencias) y «Volver a esta versión»; se guarda en la
  base de datos con la conversación y se sincroniza como el resto de mensajes.

## 4. Editar imágenes
- Adjuntar una imagen y pedir cambios («quita el fondo», «cambia el color del coche») usa una herramienta
  `edit_image` con el proveedor de imágenes configurado en Multimedia si admite edición (endpoint de edición de
  imágenes compatible con OpenAI, o modelos de imagen de OpenRouter/Gemini que aceptan imagen de entrada). Comprueba
  el formato en la documentación oficial; no inventes endpoints. Si el proveedor no admite edición, la herramienta
  no se ofrece y se explica en Multimedia.
- Opcional: pincel de máscara simple en el visor de imágenes para marcar la zona a cambiar (si el proveedor admite
  máscara).
- Operaciones locales sin IA disponibles siempre (recortar, girar, cambiar tamaño, convertir formato) con Pillow si
  está instalado, o con ImageMagick si está detectado en «Programas del PC».

## Criterio de aceptación y verificación
- Tests en `tests/test_lote22.py`: investigación con búsqueda y páginas falsas (plan, rondas, límite, cancelación,
  informe con citas válidas, continúa en segundo plano, interrupción marcada); `analyze_data` (tiempo máximo, sin
  red, solo lectura de adjuntos, devuelve especificación de gráfico válida); versiones de artefactos (guardar,
  diferencias, restaurar); edición por fragmento aplica solo al fragmento; `edit_image` solo se ofrece con proveedor
  compatible (servidor falso).
- `.venv\Scripts\python.exe -m pytest -q tests` → todo en verde; `node --check` de cada JS tocado.
- Capturas con Playwright (si está disponible) del informe, un gráfico y el panel de edición; describe en HANDOFF.
- Entrada en `docs/HANDOFF.md` y sección en `README.md`.
