# Plan hasta la versión definitiva de G3

Hoja de ruta acordada con el usuario el 2026-12-06, tras el prerelease 0.47.0 (`v0.47.0-pre`).
Encargos detallados en `docs/encargos/`. Cada lote se entrega con tests, entrada en `docs/HANDOFF.md` y revisión del director antes de integrarse.
Orden: 20b → 22 → 23 → 25 → 26 → 27 (Android independiente) → 24 (consolidación) → auditoría completa → versión definitiva.

## Lote 20b — Buscador de modelos y recomendador al día
1. Catálogo de modelos recomendados que se actualiza solo.
2. Buscador con filtros (tamaño, uso, idioma, visión…) sin necesidad de escribir.
3. Gestionar modelos hablando con la IA (descargar, cargar, borrar, comparar).
4. Propuestas en tarjetas con botones.

## Lote 22 — Trabajo avanzado
1. Investigación a fondo (varias búsquedas, fuentes citadas, informe).
2. Análisis de datos con gráficos (CSV/Excel → tablas y gráficos).
   - **Leer el contexto más rápido con modelos locales** (pedido el 2026-12-07; medir antes/después en el
     portátil con Qwen4 35B-A3B y la nómina de ejemplo):
     1. Pre-lectura del adjunto al adjuntarlo (prefill en segundo plano con la caché de prompts), no al enviar.
     2. Documentos grandes resumidos (ver el punto del Excel) y lectura por partes con herramientas.
     3. `-ub` mayor (1024/2048) para modelos MoE si mejora el prefill en la iGPU (hoy `-b 2048 -ub 512`, llama.py).
     4. Guardar en disco el KV del prompt de sistema + herramientas (`--slot-save-path`) y restaurarlo al cargar.
     5. Enviar sólo las herramientas relevantes al mensaje (añadir las demás si se piden a mitad), sin perder
        capacidades.
     6. KV en 8 bits (`--cache-type-k/v q8_0`) **activado por defecto**, con interruptor en Ajustes (el usuario
        acepta perder un poco de calidad a cambio de velocidad y más contexto).
   - **Razonamiento por mensaje** (pedido el 2026-12-07): hoy `local_thinking` es un interruptor global
     (Ajustes, o pidiéndoselo a la IA vía app_settings). Añadir:
     - botón «Pensar» junto al cuadro de escribir que lo activa sólo para ese mensaje;
     - que se active solo cuando el usuario lo pide expresamente en el mensaje («piénsalo bien», «razona»,
       «tómate tu tiempo»…), sin cambiar el ajuste general;
     - el ajuste general se queda como valor por defecto.
   - **Catálogo: añadir gpt-oss-20b** (pedido el 2026-12-07; ~12 GB, MoE ~3,6 B activos, niveles de razonamiento):
     verificar el GGUF y su tamaño en Hugging Face, y compararlo en el portátil con Qwen4 35B-A3B y Gemma 4 26B-A4B
     (lectura de contexto, velocidad de respuesta y calidad con la misma nómina). Prueba del usuario 2026-12-07:
     Gemma 4 26B-A4B va «ligeramente más lento» que Qwen4 35B-A3B (cuadra: ~4 B activos frente a ~3 B).
   - **Ayudante MTP de Qwen4** (pedido el 2026-12-07): `unsloth/Qwen4-35B-A3B-GGUF` trae
     `MTP/mtp-Qwen4-35B-A3B-Q8_0.gguf` (2 GB) para generar varios tokens por paso. Comprobar si el llama-server de
     G3 lo admite (ya hay soporte de modelo borrador en llama.py) y medir la velocidad de respuesta sin pérdida de calidad.
   - **Memoria y contexto en el portátil** (pedido el 2026-12-07, tras pruebas reales en Core Ultra 5 325, 32 GB,
     iGPU Intel: Qwen4 35B-A3B genera a 11-12 tok/s pero lee el contexto a ~39 tok/s, 11.206 tokens en 287 s, con
     2,9 GB libres y 3,3 GB de paginación; probablemente por paginación al tocar todos los expertos en el prefill):
     1. Etiqueta realista para MoE que no caben enteros en RAM («funciona; lento con documentos largos») en vez de
        «demasiado grande».
     2. «Medir velocidad» mide también la lectura de contexto (prefill), no sólo la generación.
     3. Aviso cuando el modelo cargado deja < ~4 GB libres / Windows pagina, sugiriendo contexto menor, KV 8 bits o
        modelo más ligero.
     4. Que la IA use los datos reales de los modelos (manage_models) y no los deduzca: en una prueba inventó
        velocidades, contextos y que Nemotron/Gemma no ven imágenes.
     5. En tareas largas con herramientas, resumir/recortar resultados viejos de herramientas al acercarse al límite
        en vez de rechazar el mensaje (con 32 k de contexto se rechazaban mensajes; una respuesta gastó 172 k), y
        que el presupuesto del historial descuente el tamaño real de las definiciones de herramientas.
   - **Elegir modelo local en el chat = cargarlo** (pedido el 2026-12-07): al seleccionar un modelo local en el
     selector del chat, si no está cargado se carga solo (con progreso visible) y se liberan los demás modelos
     locales. Comprobar antes qué hace hoy (llama.py ya libera uno si no caben dos).
     - **Decidido por el usuario (2026-12-07):** al elegir otro modelo local se libera siempre el que estaba
       cargado (uno solo a la vez), y el modelo cargado sale el PRIMERO en el selector del chat.
   - **Equipo de modelos del usuario** (elegido el 2026-12-07, para recomendaciones y pruebas): Qwen4 35B-A3B ISTA
     GSQ-RCO IQ3_XXS (máxima calidad; tabla n-gram como 2.º archivo), Inkling 2 Mini ISTA GSQ-RCO IQ3_S (diario),
     LFM2.5-8B-A1B UD-Q6_K_XL + DSpark (medio: correo, adjuntos, consultas), Ministral 3 3B Reasoning Q8_0
     (ligero). Valorar añadirlos al catálogo de recomendados y comprobar que el motor de G3 carga Inkling
     (arquitectura nueva), la tabla n-gram de Qwen4 y los borradores DSpark/MTP.
     Visto en el Ultra 5 (2026-12-07): Qwen4 ISTA carga y da 13.9 tok/s con la tabla Q8_0 bajada a mano como
     `…-00002-of-00002.gguf`. Falta en G3: (a) al descargar un Qwen4 de ISTA, bajar también `ngram/…-Q8_0.gguf` con
     ese nombre (hoy el buscador la ofrece como otra cuantización y no sirve así); (b) no marcar «descargado» un
     modelo dividido al que le falta una parte, y avisar claro en vez de volcar el registro de llama-server, sin
     liberar antes el modelo cargado; (c) la tabla n-gram apenas ocupa RAM (consulta por filas, mmap): no sumarla
     entera al cálculo de «cabe» (hoy dice «35 GB, demasiado grande» y usa ~18–20 GB); (d) activar el MTP que trae
     dentro (`--spec-type draft-mtp`, 1,1–1,3× según sus autores). DSpark ya arreglado en la tanda A1.
   - **Excel/CSV adjuntos resumidos** (pedido el 2026-12-07): hoy `expand_attachments` (server.py) mete hasta
     60.000 caracteres de todas las hojas en el mensaje (una nómina ≈ 49 k tokens con el prompt, minutos de
     lectura en el portátil con Qwen4 35B). Enviar sólo hojas, columnas y primeras filas, y que la IA lea el resto
     con sus herramientas (hoja/rango) cuando lo necesite. Objetivo: unos 5 k tokens para «¿qué es este documento?».
3. Editar documentos y código sobre la marcha (panel tipo Canvas).
4. Editar imágenes.
5. **Programar con G3** (añadido el 2026-12-06), objetivo: muy bueno en scripts, automatizar el PC y arreglos
   rápidos (no competir con Claude Code en proyectos grandes):
   - puntos de restauración por tarea: YA EXISTE deshacer por conversación (`/api/conversations/{id}/changes` y
     `/undo`); ampliarlo a puntos dentro de la conversación y hacerlo visible en el panel de cambios;
   - revisar los cambios trozo a trozo (aceptar / rechazar), en el panel tipo Canvas;
   - bucle automático «cambiar → pasar tests → corregir» con límite de intentos y resumen final;
   - leer las instrucciones del propio proyecto (`AGENTS.md`, `CLAUDE.md`, `README`) al trabajar en una carpeta
     (comprobar antes si ya lo hace);
   - git en la interfaz: rama, ver diferencias, commit con mensaje propuesto (nunca push sin permiso).

## Lote 23 — Voz
1. Conversación por voz en tiempo real.
2. Resumen en audio tipo podcast. Aquí empiezan a usarse Piper o Kokoro (hoy se instalan pero G3 no los usa).

## Lote 25 — Alcance
1. Compartir una conversación con un enlace.
2. G3 como asistente del sistema en Android.
3. Primer arranque guiado.
4. Catálogo de conectores en un clic.
5. Móvil al nivel del PC: notificaciones, compartir con G3 desde cualquier app, dictado rápido y uso básico sin conexión.

## Lote 27 — G3 para Android independiente del PC (añadido el 2026-12-06)
Hoy la app de Android (`android/`, ~120 KB) es un cliente: una WebView que carga la interfaz del PC más
notificaciones, compartir y accesos directos; sin el PC no sirve. El usuario quiere que sea **más independiente**
(precisó: «más que app propia, que sea más independiente»), aunque gran parte del uso sea dirigir el G3 del
ordenador. Lo que importa es que funcione por sí sola; cómo se pinta la interfaz es secundario. Decisión de
arquitectura antes de repartir (cambio grande e irreversible):
- la interfaz va dentro de la app (no se descarga del PC), así abre y funciona sin conexión con él; puede reutilizar
  la interfaz web de G3 empaquetada o ser nativa: elegir lo que dé mejor resultado con menos mantenimiento;
- funciona sola sin el PC: conversaciones guardadas en el móvil, proveedores en la nube con sus propias claves
  (guardadas en el almacén seguro de Android) y, si el móvil puede, un modelo local pequeño;
- con el PC encendido, lo dirige como ahora: chat con los modelos y herramientas del PC, tareas, archivos,
  agente y navegador, aprobaciones de permisos desde el móvil;
- sincroniza conversaciones, memoria y ajustes con el PC (mismo esquema que `sync.py`, sin claves salvo que el
  usuario lo pida);
- mantiene lo que ya funciona: notificaciones, compartir con G3, accesos directos, varios PCs/servidores;
- incluye lo del lote 25 que es del móvil (asistente del sistema, dictado rápido, uso sin conexión);
- **conexión por IP:** desde la 0.47 (`network_security_config.xml`, lote 16 #20) Android sólo permite HTTP a
  localhost, `*.local` y `*.ts.net`, así que conectar por `192.168.x.x` o por la IP de Tailscale falla. El usuario
  no tiene prisa («sería más bien para el futuro»). Propuesta: volver a permitir HTTP por IP y avisar en la app si
  la dirección no es de la red local ni de Tailscale;
- partir del «chat directo» que ya existe (`android/app/src/main/assets/direct/`, chat con la nube sin el PC).

## Lote 26 — Que G3 te conozca y decida por ti (añadido el 2026-12-06)
1. **Mejorar la memoria que ya existe** (`g3g3ai/memory.py`: `memory_save`/`memory_delete`, Ajustes → Memoria,
   filtro de secretos; hoy inyecta TODOS los recuerdos hasta 3.500 caracteres y el resto se pierde sin avisar):
   - elegir sólo los recuerdos relevantes para cada mensaje (embeddings) y avisar si se acerca el límite;
   - al terminar una conversación, proponer recuerdos en tarjetas «¿Recuerdo que…? Sí / No» (nada sin confirmar);
   - memoria por proyecto o perfil, además de la general;
   - buscar en conversaciones pasadas («¿qué me dijiste sobre el router?»);
   - fusionar duplicados y contradicciones, y mostrar qué recuerdos se usaron en cada respuesta.
2. **Preguntar a tus documentos:** respuestas sobre carpetas elegidas, con citas exactas (usa los embeddings).
3. **Elección automática de modelo por mensaje:** local y gratis para lo sencillo, potente para lo difícil,
   el más barato cuando se acerca el tope de gasto. Siempre se puede fijar a mano; se explica qué eligió y por qué.
4. **Disparadores:** además de las tareas programadas, actuar cuando llega un correo, aparece un archivo en una
   carpeta o se acerca un evento del calendario, con aviso al móvil al terminar. Pide permiso como cualquier acción.
5. **Banco de pruebas de calidad:** unas 50 preguntas y tareas reales del usuario que se pasan a cada modelo y en
   cada versión, con resultado comparable (mejoró / empeoró).
6. **Informe de fallos con un clic:** prepara el diagnóstico (ya sin claves) listo para enviar.
7. **Cifrado de las conversaciones en el disco**, ligado al PIN o a Windows Hello.
8. **Notas propias de G3 — o trabajar con Joplin directamente** (el usuario deja abiertas las dos opciones; decidir al llegar al lote) (pedido el 2026-12-07: «que cuente con una base de datos de notas, que le vaya diciendo
   "anota esto" y lo guarde y agrupe donde corresponde»; antes pidió Joplin, ahora prefiere esto). Distinto de la
   memoria: la memoria son datos sobre el usuario que van en cada mensaje; las notas son su contenido y se buscan
   sólo cuando hacen falta.
   - «Anota esto» / «apunta que…» desde el chat (también por voz y desde el móvil): la IA guarda la nota con título,
     la clasifica sola en una libreta/tema existente o crea uno nuevo (si duda, lo propone en una tarjeta), le pone
     etiquetas y fecha, y si ya hay una nota del mismo asunto la amplía en vez de duplicar (avisando).
   - «¿Qué tenía apuntado sobre…?», «dame mis notas de…»: búsqueda por texto y por significado (embeddings), con la
     nota citada y enlace para abrirla.
   - Sección «Notas» en la barra lateral: libretas, notas en Markdown, editar, mover, fusionar, borrar (a la papelera).
   - Herramientas pequeñas (anotar, buscar, leer, mover) para que funcione también con modelos locales; guardar no
     pide permiso (es lo que se pidió), borrar o reorganizar en bloque sí.
   - Se sincroniza con el móvil como las conversaciones; exportar a Markdown. Importar desde Joplin (exportación
     JEX/Markdown) como opción, para traer las notas que ya existen.
   - **Alternativa: Joplin directo.** Joplin de escritorio trae una API local (Opciones → Web Clipper,
     `http://localhost:41184`, token pegado una vez en Ajustes → Conectores). Mismas herramientas (anotar, buscar,
     leer, mover) pero sobre las libretas de Joplin; las notas viven en Joplin y su sincronización. Pega: sólo
     funciona con Joplin abierto en el PC y la búsqueda por significado necesitaría un índice propio.

## Lote 24 — Consolidación (antes de la definitiva)
1. Arreglos de seguridad pendientes de la auditoría externa: contador de intentos del PIN persistente (5), cierre
   ordenado al actualizar en vez de `os._exit` (4b), no instalar una descarga con SHA-256 incorrecto (9), restos al
   desinstalar (11), ImageMagick frente al `convert.exe` de Windows y `--version` de binarios de carpetas de usuario
   (12), `digest` obligatorio en el actualizador (13), actualización en Linux sin `rm -rf` (14), `--reset-lock` en
   `G3.exe` (15).
2. SHA-256 fijado para todos los extras (instalador y `extras.json`).
3. Del lote 20c: temperatura por modelo limitada por `agent_temperature` con herramientas; `local_only` en `selfconfig`.
4. Embeddings y visión cargados sólo cuando hacen falta.
5. **Actualizaciones seguras:** actualización firmada y vuelta atrás automática si la nueva versión no arranca.
6. **Pruebas de uso completas:** un robot recorre la app instalada desde el instalador real (Windows) antes de cada
   versión: instalar con componentes, primer arranque, chat, modelo local, navegador, desinstalar conservando datos.
   El instalador se compila en local con Inno Setup antes de subir (ver HANDOFF del prerelease).

7. **Paso de la 0.45 a la definitiva:** el actualizador de la 0.45.0 (la última «Latest») busca un archivo llamado
   `G3G3AI.exe` / `G3G3AI-linux-x64` / `G3G3AI-macos.zip`, y desde la 0.47 se publican `G3-Setup-…exe`, `G3-…`.
   Sin un archivo con el nombre antiguo (o equivalente), quien tenga la 0.45 no podrá actualizarse solo.

8. **Instalador sin `cmd.exe` → PowerShell:** Sophos («Lockdown») bloquea ese patrón en el PC del usuario
   (visto el 2026-12-06 con otros programas). El instalador lo usa para cerrar G3 y descomprimir los .zip:
   pasar a las funciones de Inno Setup (`ExtractArchive`, cierre por mutex/`CloseApplications`) y probarlo con Sophos.
   **Prioridad baja** (usuario, 2026-12-07): en el equipo con Sophos (Ultra 5) usa el portátil, así que no bloquea nada;
   se hace en el lote 24 si da tiempo, por limpieza y por otros usuarios con antivirus estrictos.

## Auditoría completa
Revisión del director de todo el código y de la app instalada antes de publicar la definitiva.
Pruebas reales: portátil con Qwen 35B-A3B (192.168.0.138:8800) y proveedores de música y vídeo con claves reales.

## Depende del usuario
- **Certificado de firma de código** (para que Windows no muestre el aviso de SmartScreen): lo contrata el usuario
  (unos 100–200 €/año; con algunos la reputación ante Windows tarda en ganarse). Cuando lo tenga, se integra en CI.

## Para más adelante
Otros idiomas, accesibilidad (lector de pantalla, sólo teclado), versión para iPhone como app web instalable y
escritorio de Mac/Linux tan pulido como Windows.
