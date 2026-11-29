# G3G3AI para Android (versión de prueba)

Dos formas de uso:

1. **Conectar a un equipo** (otro equipo con G3G3AI): todas las funciones, incluidos modelos locales,
   agente, búsqueda web y archivos.
2. **Chat directo con API**: sin equipo encendido. La app habla directamente con el proveedor que elijas, del mismo
   catálogo que el escritorio: **OpenCode Go**, OpenRouter, Claude, OpenAI, DeepSeek, Gemini, Groq, Cerebras, Mistral,
   xAI, Kimi, GLM, Qwen y más, o cualquier API compatible con OpenAI. Eliges el proveedor, pegas la clave (con enlace a
   dónde conseguirla) y pulsas **Probar**. Respuestas en streaming con formato, razonamiento, copiar, **volver a generar**
   y **editar** mensajes, conversaciones guardadas en el móvil con **búsqueda**, instrucciones del sistema y fotos para
   modelos con visión. Las claves se guardan en el almacenamiento privado de la app; con **Importar** se copian de un equipo
   guardado. Sin agente, búsqueda web ni modelos locales (para eso, conecta a tu PC).
   El catálogo se genera desde el del escritorio con `python scripts/gen_android_catalog.py`.

- **Conectar con el PC sin teclear nada**: en el PC, Ajustes → Acceso → «Conectar el móvil» muestra un QR y un código de
  6 cifras (válido 10 minutos y de un solo uso). Escanea el QR con la cámara del móvil («Abrir en la app»), o abre la app
  y pulsa «Buscar equipos en mi red» (el PC responde por UDP, puerto 8799) y escribe el código.
- Lista de equipos con su estado (en línea / sin respuesta y versión). Abre el último usado al iniciar.
- El chat directo tiene conversaciones fijadas y favoritas, precios y ficha de cada modelo, uso del plan (OpenCode Go:
  5 h / semana / mes; saldo en OpenRouter y DeepSeek), coste por respuesta y copiar la conversación como Markdown.
- Cámara y selector de archivos para adjuntar fotos y documentos.
- Descargas con la sesión iniciada (se guardan en Descargas).
- Los enlaces externos (fuentes de la búsqueda web) se abren en el navegador.

## Novedades de la versión 0.46.0

- **Varias direcciones por equipo**: se guardan todas las que descubre el PC (Wi-Fi y Tailscale) y, al abrirlo,
  la app las prueba en orden y usa la primera que responde; si cambia la red, reconnecta sola sin que hagas nada.
  En «Editar equipo» puedes ver y cambiar la lista (una dirección por línea).
- **Encender el PC**: botón «⏻ Encender» en cada equipo (y acceso directo). Envía Wake-on-LAN y espera a que
  responda. Necesitas haber conectado una vez con el PC encendido para guardar su MAC, activar Wake-on-LAN en la
  BIOS/adaptador y tener el móvil en la misma red.
- **Avisos en segundo plano**: mientras el PC responde, la app te avisa cuando termina, falla o pide permiso,
  aunque tengas la pantalla bloqueada. Si el servidor es antiguo y no ofrece `/api/activity`, simplemente no avisa.
- **Voz nativa**: graba con el micrófono del móvil (pide permiso la primera vez) y envía el audio al chat del PC.
- **Accesos directos**: mantén pulsado el icono para «Nuevo chat», «Encender PC» o «Chat directo».
- **Cerrar sesión borra la contraseña** guardada de ese equipo en el móvil.

## Instalar
1. Descarga `G3G3AI-android.apk` de la Release del repositorio.
2. Ábrelo en el móvil y permite «instalar apps de origen desconocido» para tu navegador o gestor de archivos.
   Está firmada con una clave de prueba: Android puede avisar (Play Protect); es normal en una app que no viene de la tienda.

## Compilar
`gradle -p android assembleRelease` (Gradle 8.11 y Android SDK 35). GitHub Actions lo hace en cada push.

`termux-install.sh` es otra cosa: ejecuta el servidor G3G3AI completo dentro de Termux (experimental).
