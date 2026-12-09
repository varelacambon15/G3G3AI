# Encargo lote 25 — Compartir, asistente de Android, primer arranque guiado y conectores en un clic

Carpeta de trabajo: la que indique el director al lanzar el encargo (worktree aparte; trabaja SOLO ahí).
Python: `C:\Github\G3G3AI-ccr-0ee08766-rvyi3x\.venv\Scripts\python.exe`. Lee `AGENTS.md`. Todo en español de España.
NO commit, NO push, NO instales dependencias. Empieza a editar pronto; no razones en bucle. Sin diálogos nativos
(`uiConfirm`/`uiPrompt`/`uiForm`/`uiAlert` de `core.js`). Interfaz sin compilación: `h()`, `ico()`/`ICON_PATHS`.
Cambios acotados; no reescribas archivos enteros. Lee las últimas entradas de `docs/HANDOFF.md` para ver la
interfaz actual (barra lateral Chats/Proyectos/Code/Biblioteca/Automatizar, Configuración, menú `+`).

## 1. Compartir una conversación con un enlace
- En el menú «⋯» de la conversación: «Compartir enlace». Crea una instantánea de solo lectura (los mensajes hasta
  ese momento; sin adjuntos privados salvo que el usuario marque incluirlos; nunca rutas locales, claves ni datos de
  herramientas internas) con un identificador aleatorio largo.
- La página pública `/s/<id>` muestra la conversación con el mismo estilo (markdown, código, diagramas) sin login,
  sin acceso a nada más de la app (el middleware de autenticación debe dejar pasar SOLO esa ruta y sus recursos).
- Solo es accesible desde fuera si el usuario ya tiene el acceso remoto activado (Tailscale, etc.); si no, el
  diálogo lo explica y ofrece copiar el enlace igualmente (funcionará en su red) o exportar a HTML/PDF.
- Lista «Enlaces compartidos» en Ajustes › Datos y dispositivos con «Dejar de compartir». Caducidad opcional.

## 2. Asistente del sistema en Android
- La app Android (`android/`) se registra como asistente digital (`ACTION_ASSIST` / `VoiceInteractionService` o la
  vía mínima compatible que permita elegirla en Ajustes de Android › Asistente digital). Al invocarla abre una hoja
  inferior con el cuadro de mensaje y micrófono listos.
- «Preguntar sobre la pantalla»: si el sistema entrega captura/contexto de la pantalla al asistente, adjúntalo
  (con aviso claro y solo tras pulsar el usuario); si no se concede, funciona sin él.
- «Compartir con G3G3AI» desde el menú de compartir de Android (texto, enlaces, imágenes, PDF) abre un chat nuevo
  con el contenido adjunto.
- Sube `versionCode`/`versionName` como en lotes anteriores y documenta en HANDOFF cómo elegirla como asistente.

## 3. Primer arranque guiado
- La primera vez (y desde «Ayuda › Ver recorrido» en Configuración): recorrido de 4-6 pasos con resaltado de cada
  zona (barra lateral, menú `+`, selector de modelo, Configuración, Comprobar todo). Saltable, no vuelve a salir.
- Pantalla de bienvenida de un chat vacío: 4 sugerencias de qué pedir según lo configurado (si hay modelo local,
  imágenes, Blender detectado, correo, proyecto con carpeta…), que cambian con el tiempo; al pulsarlas rellenan el
  cuadro de mensaje sin enviar.
- Si no hay ningún modelo configurado, el primer arranque guía para elegir: «Usar un modelo en este PC» (lleva a
  descargar uno recomendado según `hardware.py`) o «Conectar un proveedor» (lleva a pegar la clave).

## 4. Catálogo de conectores en un clic
- En Configuración › Conectores: catálogo con tarjetas (icono, descripción, qué permite hacer) de servidores MCP
  conocidos y verificados: Google Calendar, Google Drive, Gmail, Notion, GitHub, Slack, Spotify, Home Assistant,
  sistema de archivos y otros útiles. Solo incluye los que tengan paquete/servidor oficial o muy usado y cuya forma
  de instalación compruebes en su documentación; no inventes paquetes.
- «Añadir» rellena la configuración MCP existente, pide solo lo necesario (clave o inicio de sesión OAuth en el
  navegador cuando el servidor lo soporte) y comprueba la conexión con un «Probar». Si el conector necesita Node o
  Python y no están, lo explica con el enlace de descarga oficial (no instala nada solo).
- Los conectores añadidos aparecen con su estado (conectado / error con mensaje claro) y se pueden desactivar.

## Criterio de aceptación y verificación
- Tests en `tests/test_lote25.py`: instantánea compartida sin secretos ni rutas, `/s/<id>` accesible sin login y
  nada más accesible sin login, dejar de compartir y caducidad; sugerencias de bienvenida según configuración;
  catálogo de conectores genera configuración MCP válida y no guarda claves en texto plano.
- Android: compila con el Gradle del proyecto si está disponible (si no, valida los XML como en tests anteriores).
- `.venv\Scripts\python.exe -m pytest -q tests` → todo en verde; `node --check` de cada JS tocado.
- Entrada en `docs/HANDOFF.md` y sección en `README.md`.
