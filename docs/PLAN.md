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
