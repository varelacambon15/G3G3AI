# Encargo lote 23 — Conversación por voz en tiempo real y resumen en audio

Carpeta de trabajo: la que indique el director al lanzar el encargo (worktree aparte; trabaja SOLO ahí).
Python: `C:\Github\G3G3AI-ccr-0ee08766-rvyi3x\.venv\Scripts\python.exe`. Lee `AGENTS.md`. Todo en español de España.
NO commit, NO push, NO instales dependencias de Python ni programas. Empieza a editar pronto; no razones en bucle.
Sin diálogos nativos (`uiConfirm`/`uiPrompt`/`uiForm`/`uiAlert` de `core.js`). Interfaz sin compilación: `h()` de
`core.js`, iconos con `ico()`/`ICON_PATHS` en `models-ui.js`. Cambios acotados; no reescribas archivos enteros.

Contexto existente: dictado en `g3g3ai/voice.py` (whisper.cpp local o Groq/OpenAI en la nube, con respaldo del
navegador); lectura en voz alta con `speechSynthesis` del navegador en `g3g3ai/static/js/chat.js` (`speak`);
Ajustes con pestaña «Multimedia» (bloque Voz); app Android con WebView en `android/` (comprueba permisos de
micrófono). Proveedores en `g3g3ai/providers.py`.

## 1. Modo conversación por voz
- Botón «Hablar» junto al micrófono del cuadro de mensaje (y en la ventana rápida): abre una vista de voz a pantalla
  completa (círculo animado según volumen, estado «Escuchando / Pensando / Hablando», botón colgar, silenciar y
  «Ver texto»). Toda la conversación se guarda como mensajes normales del chat.
- Cadena por defecto, válida con cualquier modelo: detección de voz (VAD) en el navegador con Web Audio (umbral de
  energía + silencio de ~700 ms, ajustable) → transcripción con `voice.py` → respuesta del modelo en streaming →
  síntesis de voz por frases a medida que llega el texto (no esperar al final), para que empiece a hablar enseguida.
- Interrupción: si el usuario habla mientras la IA habla, se corta la voz y la generación y se escucha lo nuevo.
  Usa cancelación de eco del navegador (`echoCancellation: true`).
- Respuestas pensadas para voz: en este modo se añade al sistema una instrucción de responder breve, hablado, sin
  tablas, markdown ni listas largas; si hace falta algo visual, lo pone en el texto y dice «te lo dejo en el chat».
- Síntesis de voz (bloque Voz de Multimedia): «Navegador» (por defecto, elige una voz en español), «Local» (Piper o
  Kokoro si el usuario configura la ruta al ejecutable y al modelo; no los descargues) y «Nube» (OpenAI TTS,
  ElevenLabs u otros SOLO si compruebas su API en la documentación oficial). Velocidad y voz configurables, botón
  «Probar voz».
- Opcional, solo si se puede verificar en la documentación oficial: modo nativo en tiempo real con proveedores que
  lo ofrezcan (API Realtime de OpenAI, Gemini Live) por WebSocket/WebRTC, elegible en Multimedia. Si no da tiempo,
  déjalo anotado en HANDOFF.
- Latencia: mide y muestra en «Ver texto» el tiempo hasta la primera palabra hablada; objetivo < 2,5 s con modelo
  en la nube y transcripción en la nube. Anota en HANDOFF lo medido con local y con nube.
- Android: funciona dentro de la app (permiso de micrófono concedido al WebView, pantalla encendida mientras dura).

## 2. Resumen en audio (tipo podcast)
- En un proyecto, un documento adjunto, un informe de investigación o una conversación larga: acción «Resumen en
  audio». La IA escribe un guion de diálogo entre dos voces (5-10 min, en español, natural, sin inventar datos que
  no estén en las fuentes) y lo convierte en un archivo de audio con dos voces distintas.
- Motores: los mismos de síntesis (local o nube). Con «Navegador» no se puede grabar archivo: entonces se reproduce
  en directo frase a frase y se ofrece descargar el guion. Unir los trozos en un MP3/WAV con FFmpeg si está detectado
  en «Programas del PC»; si no, WAV con el módulo `wave` de Python.
- Trabajo en segundo plano con progreso y aviso al terminar; el audio queda en la conversación con reproductor
  (velocidad 1x/1,25x/1,5x) y en la carpeta de salida de Multimedia.

## Criterio de aceptación y verificación
- Tests en `tests/test_lote23.py`: división en frases para síntesis en streaming (no corta números, abreviaturas ni
  URLs), instrucción de modo voz añadida solo en ese modo, interrupción cancela la generación en curso (servidor
  falso), selección de motor de síntesis y error claro si falta, guion de dos voces con formato válido, unión de
  audio (WAV de prueba), trabajo en segundo plano con aviso.
- `.venv\Scripts\python.exe -m pytest -q tests` → todo en verde; `node --check` de cada JS tocado.
- Prueba manual documentada en HANDOFF (qué se probó y latencias).
- Entrada en `docs/HANDOFF.md` y sección en `README.md`.
