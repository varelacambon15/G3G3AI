# G3

> Antes llamada G3G3AI: los datos y ajustes se conservan (mismas carpetas de config y datos).

Cliente de IA al estilo de LM Studio para tus **PC** (Windows, Linux, macOS), al que te conectas también desde el **móvil**. Combina modelos locales (llama.cpp) con modelos por API (DeepSeek, Claude, OpenAI…) y puede trabajar como **agente** sobre tus archivos.

## Qué hace

- 💻 **Modelos locales** con llama.cpp. Puedes buscar y descargar modelos GGUF de Hugging Face (con aviso de si caben en la RAM), cargarlos y descargarlos de memoria. El selector muestra **todos los descargados** («En este equipo») con su tamaño, si caben en memoria y si están cargados; cada conversación recuerda su modelo y al volver a ella se carga si hace falta. Si el equipo tiene memoria de sobra, puedes tener **dos a la vez** (Ajustes → Modelos locales → «Modelos cargados a la vez»): si no caben los dos, se libera el que llevase más tiempo sin usarse avisando antes. Al elegir uno en una conversación vacía empieza a cargarse al momento (precarga). En cada modelo descargado puedes abrir **«Ajustes de este modelo»** (temperatura, contexto, capas en la gráfica, visión e instrucciones propias; si cambias contexto o gráfica con el modelo cargado, se ofrece «Recargar ahora»), **«Medir velocidad»** (el selector muestra los tok/s), **«Probar con la gráfica»** (compara procesador y gráfica y deja el más rápido) y **«Acelerar con modelo borrador»** (prueba un modelo pequeño de la misma familia y sólo lo activa si de verdad escribe un 10 % más rápido) y, para los modelos que traen capa MTP dentro (Qwen4 y otros), **«Acelerar con MTP»**: mide con y sin MTP y lo deja activo sólo si va un 10 % o más rápido; en «Ajustes de este modelo» lo puedes poner en automático (lo decide al medir la velocidad), activado o desactivado. MTP y modelo borrador son excluyentes. Con **«Solo modelos locales»** (Ajustes → Modelos y proveedores) no se usa ningún proveedor de la nube; si falla la conexión con uno, el chat ofrece «Responder con» un modelo local.
- ☁ **Modelos por API**: DeepSeek, Anthropic (Claude), OpenAI, Gemini, Groq, OpenRouter, y cualquier servidor compatible con OpenAI (por ejemplo Ollama o LM Studio).
- 🎯 **Tú eliges el modelo**: en el selector del chat escoges un modelo local o uno de API para cada conversación.
- 👤 **Perfiles de uso**: junto al modelo eliges un perfil (Correo, Programador, Investigador, Privado o los tuyos) que aplica modelo, instrucciones, temperatura, modo agente y acceso a web/correo. También puedes escribir `@nombre` al principio de un mensaje; la conversación recuerda su perfil.
- 🏷 **Títulos y etiquetas automáticos**: tras la primera respuesta, el modelo más barato disponible pone un título de hasta 6 palabras y 1-3 etiquetas que se reutilizan entre conversaciones. La barra lateral filtra por etiqueta y permite **archivar**; en Ajustes puedes archivar solas las conversaciones inactivas.
- 🔗 **Citas visibles**: cuando la respuesta se apoya en la web, documentos del proyecto o archivos leídos, los `[1]`, `[2]`… son chips que muestran título, origen y fragmento, abren la fuente y dejan una lista «Fuentes» al final.
- 🔀 **Casilla Auto (opcional, desactivada por defecto)**: si la marcas, en cada mensaje se decide si responde el modelo local (gratis y privado) o uno por API (más potente). Si uno falla antes de responder, prueba con el otro.
- 🛠 **Modo agente**: la IA puede leer, buscar y **editar archivos** y **ejecutar comandos**, con permisos, carpetas separadas para leer y modificar, rutas protegidas y comandos aislados. En Configuración → Permisos hay dos preajustes: **«Libertad amplia»** (toda tu carpeta de usuario visible y editable, pero cada cambio pide confirmación y los secretos siguen protegidos) y **«Control total»**; los valores se pueden ajustar a mano después y «Volver a lo seguro» restaura los de siempre. El modelo de API puede **pasarle subtareas al modelo local** para ahorrar coste.
- 🌐 **Búsqueda web automática**: busca en internet y lee páginas cuando se lo pides o cuando la respuesta necesita datos actuales (noticias, precios, versiones, resultados…), citando las fuentes. Si pides «lo último», cada resultado lleva su fecha y los que tienen más de un año bajan al final; si corriges una respuesta («incorrecto, fue la semana pasada»), la siguiente búsqueda lleva el tema y el mes actual. Se puede desactivar en Ajustes.
- 🖼 **Fotos a petición**: la IA puede enseñar fotos de lugares, cosas o personas públicas (Wikipedia/Wikimedia) con la herramienta show_images: las ves como galería en el chat y al pulsar una se abre en grande.
- 📷 **Fotos y documentos**: adjunta fotos (o hazlas con la cámara del móvil), PDF, Word, Excel, PowerPoint u OpenDocument, y pregunta sobre ellos. Si el modelo elegido no ve imágenes (como DeepSeek), otro modelo con visión las describe automáticamente.
- 🗜 **Conversaciones largas**: cuando no caben en el contexto, lo antiguo se resume solo, y en las tareas largas del agente se recortan las salidas viejas de las herramientas.
- 🎨 **Generación de imágenes**: por API (OpenAI, Gemini, OpenRouter…) o en local con stable-diffusion.cpp. Escribe `/imagen descripción` o pídeselo a la IA.
- 🎵 **Música y vídeo**: con Replicate o fal.ai (tu clave) la IA genera música y vídeos cortos; se reproducen en el chat. Música también con un comando local.
- 🧊 **Programas del PC**: la IA usa Blender, FFmpeg, ImageMagick, LibreOffice, Inkscape… en modo sin ventana (`run_app`) para renderizar, convertir y exportar; los resultados se ven en el chat.
- 🧠 **Memoria entre conversaciones**: recuerda datos duraderos sobre ti (preferencias, proyectos…). Cada recuerdo nuevo se ve en el chat y puedes editarlos o borrarlos en Ajustes → Memoria.
- 🔄 **Sincronización entre equipos**: con una clave común se sincronizan conversaciones, memoria y APIs. Además, cada equipo puede usar el modelo local del otro (Ajustes → Añadir proveedor → «Otro equipo con G3»).
- ✦ **Interfaz cuidada**: barra lateral ordenada en secciones (Chats, Proyectos, Code, Biblioteca y Automatizar) y un único Configuración con pestañas (Modelos, Conectores, Ajustes y «Comprobar todo»); compositor con todo lo añadido dentro del menú «+», chips de estado sólo cuando algo sale de su valor normal, vista previa de HTML/SVG en un panel lateral y modo claro y oscuro.
- 📱 **Desde el móvil**: interfaz web protegida con contraseña, instalable como app.
- 📁 Explorador de archivos, subida y descarga, adjuntos en el chat.

## Instalación

### Linux (x64 y ARM, incluido SteamOS)

No necesita root. En una terminal:

```bash
git clone https://github.com/varelacambon15/G3G3AI.git ~/G3
cd ~/G3 && ./install.sh
```

El instalador:
1. compila llama.cpp optimizado para tu procesador (unos 10–20 minutos);
2. crea un servicio que arranca G3 solo al iniciar sesión;
3. instala Chromium (Flatpak, solo para tu usuario) si no tienes navegador.

Para actualizar: `cd ~/G3 && git pull && ./install.sh`

### PC con Windows — instalador «G3» (recomendado)

1. Descarga **`G3-Setup-<versión>.exe`** de la sección **Releases** del repositorio (o `G3-windows-portable.zip` como alternativa sin instalación).
2. Ejecuta el instalador: se instala **solo para tu usuario** (en `%LOCALAPPDATA%\Programs\G3`, sin pedir administrador) con acceso en el menú Inicio y, si quieres, en el escritorio. Puedes marcar «Iniciar G3 con Windows» y los componentes opcionales (motor local, voz, imágenes…), que se descargan de sus fuentes oficiales; el modelo **Gemma 4 E2B** es opcional (unos 4 GB, sin marcar): si lo marcas se descarga y G3 lo carga al abrirse la primera vez; si no, G3 te recomienda modelos según tu equipo.
3. La primera vez, Windows SmartScreen puede avisar porque el instalador no está firmado: pulsa *Más información → Ejecutar de todas formas*. Si el firewall pregunta, permite el acceso en **redes privadas** para poder conectar desde el móvil.
4. Si tenías `G3G3AI.exe`, la versión nueva usa **los mismos datos y ajustes** y el instalador retira los restos de la antigua (acceso directo e inicio automático). Para actualizar, instala la versión nueva encima; también puedes dejar que la propia G3 lo haga (Ajustes → «Actualizar»).

Desinstalar: «Aplicaciones instaladas» de Windows → **G3** → Desinstalar (pregunta si conservas conversaciones y ajustes; por defecto sí).

### PC con Windows — zip portátil

Descarga **`G3-windows-portable.zip`** de Releases, descomprímelo donde quieras y abre `G3.exe`. Lleva dentro todos los extras; los modelos se descargan desde la app (G3 te recomienda uno según tu equipo). Si junto al `G3.exe` hay un archivo `portable.txt`, todo (datos, ajustes y modelos) se guarda en `datos\` al lado: nada en AppData, ideal para llevarlo en un disco.

Para dejarlo encendido sin ventana (y usarlo solo desde el móvil): `G3.exe --headless`. Para apagarlo: Ajustes → Apagar servidor.

### PC con Linux o macOS

```bash
git clone https://github.com/varelacambon15/G3G3AI.git && cd G3 && ./install.sh
```

En Linux x64 también hay un portátil `G3-linux-x64-portable.tar.gz` en Releases (descomprímelo y ejecuta `G3`).

### Android

- **App (APK):** se conecta a tu PC, y además tiene un **💬 Chat directo con API** para usar DeepSeek, Claude, OpenAI… desde el móvil sin ningún equipo encendido. Las claves se importan de un equipo con un toque. Ver `android/README.md`.
- **Como cliente web** (sin instalar nada): abre en el navegador la dirección que aparece en Ajustes → Datos y dispositivos → Acceso remoto, y usa «Añadir a pantalla de inicio».
- **Como servidor** (experimental): con [Termux](https://f-droid.org/packages/com.termux/) y `bash android/termux-install.sh`. Funciona con modelos pequeños (1–3B). Android puede cerrar Termux en segundo plano.

## Uso

### Conectar desde el móvil

Abre `http://IP-DEL-EQUIPO:8800/?token=CONTRASEÑA`. La dirección exacta aparece en **Ajustes → Datos y dispositivos → Acceso remoto** y al instalar. El móvil tiene que estar en la misma Wi-Fi. Para acceder desde fuera de casa, usa [Tailscale](https://tailscale.com) en los dos dispositivos (no abras el puerto a internet).

### Configurar DeepSeek y la casilla Auto

1. Ajustes → Modelos y proveedores → Proveedores API → marca **DeepSeek** y pega tu clave API. Guarda.
2. Ajustes → Modo Auto:
   - **modelo rápido** = el local;
   - **modelo potente** = `deepseek-chat` (o `deepseek-reasoner` para razonamiento profundo).
3. En el chat, elige **DeepSeek** en el selector para usarlo directamente, o marca la casilla **🔀 Auto** para que se alterne solo (mientras Auto está marcada, el selector queda en pausa).

Con la estrategia *Inteligente*:
- las preguntas cortas y la charla van al modelo local;
- el código, los análisis, los documentos largos, los adjuntos y el modo agente van al modelo potente.

Cada respuesta indica qué modelo contestó y por qué.

### Modo agente (🛠) y búsqueda web automática (🌐)

En el menú «+» del cuadro de mensaje, sección «Cómo trabaja», están **Auto** (elegir local o API en cada mensaje) y **Agente** (trabajar con tus archivos y comandos), junto con el modo (Normal/Plan/Aceptar ediciones), los permisos y el perfil de uso. Se pueden combinar; si algo no está en su valor normal, aparece como chip sobre el cuadro y se quita con su ×. La búsqueda web ya no es un interruptor: la IA la usa sola cuando se lo pides o cuando necesita información actual (como ChatGPT, Claude o Gemini), y se desactiva en **Ajustes → Búsqueda en internet**.

**Carpetas: útil pero seguro**

| Lista (Ajustes) | Para qué | Por defecto |
|---|---|---|
| Carpetas visibles | La interfaz y la IA pueden **leer** | Tu carpeta personal |
| Carpetas que la IA puede modificar | La IA puede **crear y editar** archivos y sus comandos pueden escribir | `~/G3G3AI-trabajo` (añade tus proyectos) |
| Rutas protegidas | **Nadie** las ve desde G3, ni la IA ni la interfaz remota | Claves SSH/GPG, perfiles de navegador, llaveros, configuración de Steam y de G3, `.env`, `*.pem`, `id_rsa*`… |

**Permisos** (Ajustes): escribir/editar y ejecutar comandos pueden estar en *Desactivado*, *Preguntar* o *Automático*. **Por defecto, Automático: la IA actúa sin preguntar.** Siempre preguntan, también en *Automático* y en *Control total*: rutas protegidas, la configuración de G3 (bloqueada) y las acciones sensibles del navegador (enviar, comprar, pagar, borrar…). **Publicar fuera de tu ordenador** (`git push`, crear o fusionar pull requests, releases, `npm publish`, `docker push`…) también pregunta por defecto; si quieres que lo haga sola, desactiva *Preguntar antes de publicar fuera de tu ordenador* en Ajustes → Permisos. Si prefieres que pregunte, pon *Preguntar* en Ajustes → Permisos. Con *Preguntar* verás el cambio exacto o el comando, con **Permitir**, **Permitir siempre aquí** (no vuelve a preguntar por esa herramienta en esa conversación; queda guardado con la conversación y sobrevive a los reinicios) y **Denegar**. «Permitir siempre aquí» también cubre los avisos fuertes normales (`sudo`, abrir un programa, editar fuera de las carpetas modificables…); nunca cubre rutas protegidas, acciones sensibles, el borrado recursivo de carpetas ni los avisos de coste —esos preguntan siempre— y publicar fuera (`git push`, PRs…) sigue preguntando aparte. Si la pestaña está en segundo plano, recibirás una notificación.

**Control total del equipo** (Ajustes → «Control total del equipo»): si quieres que la IA trabaje sin barreras —leer, mover y modificar archivos en **cualquier** carpeta y ejecutar cualquier comando (SSH a otros equipos, scripts, programas) sin preguntar—, activa esta casilla (te pide confirmación). Se aplica sólo al chat interactivo: las tareas programadas no se ven afectadas. Las salvaguardas siguen activas: los comandos destructivos (formatear, borrar el sistema) están bloqueados siempre, tocar claves, contraseñas, correo u otras **rutas protegidas** siempre te pide confirmación, la configuración y la base de datos de G3 están bloqueadas incluso con control total, y los cambios de archivos se pueden deshacer. (El análisis de rutas protegidas de los comandos mira su línea de comandos: un script puede leer lo que quiera por dentro.)

**Comandos:**
- 🛡 **Aislamiento Linux:** se ejecutan con *bubblewrap*, el mismo aislamiento que usa Flatpak. Ven el sistema en solo lectura, solo pueden escribir en las carpetas modificables (y en un `/tmp` temporal), y las rutas protegidas aparecen vacías. El aislamiento no puede ocultar las rutas protegidas por patrón (como `.env`): solo las indicadas con ruta completa.
- **Sin aislamiento (Windows, macOS):** el comando corre con tus permisos de usuario. Con *Preguntar* se pide confirmación antes; con *Automático* (por defecto) se ejecuta sin preguntar, salvo que toque rutas protegidas (para eso sigue preguntando siempre). «Permitir siempre aquí» lo evita dentro de una conversación.
- **Bloqueados siempre:** `rm -rf /` o `~`, formatear discos, escribir directamente en discos, bombas fork… En cualquier modo se rechazan sin llegar a ejecutarse.
- **Preguntan siempre** (en *Automático*, en *Control total* y también con «permitir siempre»): cualquier comando que toque una **ruta protegida** (claves SSH, `.env`, correo…), las acciones sensibles del navegador, el borrado recursivo de carpetas y los avisos de coste (generar vídeo/imágenes puede costar dinero). En cambio, con *Automático* los avisos de sandbox (`sudo`, `ssh`…) se ejecutan sin preguntar (`git push` y el resto de publicaciones, según la opción *Preguntar antes de publicar*); con *Preguntar* sí los verás antes.

**Código (Code):** con carpeta de trabajo, la IA lee sola el `AGENTS.md` y el principio del `HANDOFF.md` del proyecto (convenciones y estado, sin adjuntarlos a mano); tiene herramientas git (`git_status`, `git_diff`, `git_log`, `git_branch` de lectura, y `git_stage`/`git_commit` locales bajo el permiso de comandos; el push sigue por comandos, con su confirmación de publicación) y los miembros de un equipo pueden escribir en copia aislada con su propio modelo, dejando una propuesta de diff que tú o el Director aplican. En el menú «+» del chat puedes elegir el esfuerzo de razonamiento solo para el próximo mensaje, que gana al ajuste general sin tocarlo.

**Cálculos fiables:** cualquier suma, media o cálculo con más de dos números (totales, importes, porcentajes) lo ejecuta la IA con Python en vez de hacerlo de cabeza; las cifras que te dé salen del programa.

**Búsqueda web:** en modo **Automática** (por defecto), `web_search` y `fetch_url` están siempre disponibles y la IA los usa sólo cuando el usuario lo pide o la respuesta depende de información actual: noticias, precios, versiones, resultados, horarios, el tiempo o hechos posteriores a su fecha de corte. Para lo que ya sabe, responde directamente. En **Desactivada** no busca. `web_search` usa DuckDuckGo sin clave, o Brave Search / Tavily con clave (más fiables; ambos tienen plan gratuito). `fetch_url` lee páginas públicas, pero nunca puede acceder a tu red local (127.0.0.1, 192.168.x.x, `.local`…), para que una página no pueda hacer que la IA toque tus dispositivos. La IA cita las fuentes con enlaces.

### 🌐 Navegador: la IA usa tus webs

Además de leer páginas públicas con `fetch_url`, el agente tiene un **navegador real** (herramienta `browser`) para lo que la lectura simple no puede: webs con sesión iniciada, formularios, correos web, paneles o tiendas.

- **Tu perfil, tus sesiones:** el navegador se abre en una ventana aparte, con un perfil propio (se guarda en los datos de G3). Inicias sesión tú una vez en tus webs —el agente **nunca escribe contraseñas ni números de tarjeta**— y la sesión queda guardada para las próximas veces. Se cierra sola tras 15 minutos sin usarla.
- **Como los agentes de navegador:** el agente mira la página (`snapshot` recibe el texto y los botones/campos con referencias `e1`, `e2`…), actúa sobre ellas (`click`, `type`, `select`, `press`) y comprueba el resultado (`extract`, `snapshot` o una captura). Cada acción aparece en el chat en lenguaje claro («Abrió gmail.com», «Pulsó “Siguiente”») con su captura.
- **Permisos:** navegar y leer es como leer archivos (no molesta). Pulsar, escribir, seleccionar o teclear piden permiso según el nivel que tengas puesto (Manual / Semi-auto / Auto), igual que editar archivos. Y haya el nivel que haya —**también con «Control total»**— siempre se pide confirmación con aviso cuando la acción parece **enviar, comprar, pagar, borrar, publicar o confirmar** algo (por el texto del botón o del formulario). En tareas programadas sin supervisión no se ofrece.
- **Requisito:** necesita [Playwright](https://playwright.dev) (`pip install playwright && playwright install chromium`). Usa el Edge del sistema, si no Chrome y, en último caso, el Chromium de Playwright. Si no está instalado, la herramienta no se ofrece y **«Comprobar todo»** lo explica. Las versiones empaquetadas de G3 no incluyen Playwright; el resto de herramientas funciona igual.

### 🧩 Extensión del navegador (Chrome y Edge)

Una extensión (Manifest V3, sin instalar nada más) para hablar con tu G3 desde el navegador:

- **Panel lateral** con un chat contra tu G3 local: la conversación es normal y aparece en la app (botón «Abrir en G3»).
- **Menú contextual y atajos** (Alt+G): «Preguntar a G3 sobre la selección», «Resumir esta página», «Traducir selección», «Explicar» y «Responder a este correo» (en Gmail/Outlook web toma el texto del correo abierto). Se envía el título, la URL y el texto de la página o de la selección como contexto.
- **Cómo instalarla:** en **Ajustes → Conectores → Extensión del navegador** están los pasos y un botón que abre la carpeta. En resumen: abre `edge://extensions` (o `chrome://extensions`), activa el **modo desarrollador**, pulsa **«Cargar descomprimida»** y elige esa carpeta.
- **Conexión:** en las Opciones de la extensión pega la contraseña de G3 (Ajustes → Datos y dispositivos → Acceso remoto) o un **código de emparejamiento** de 6 cifras, el mismo que se usa para conectar el móvil (Ajustes → Datos y dispositivos → Conectar el móvil).
- **Seguridad:** el servidor sólo acepta peticiones de la extensión con la contraseña (token), y sólo da acceso a los orígenes `chrome-extension://` y `extension://`; una web cualquiera no puede llamar a la API.

### Memoria

- La IA guarda notas breves con la herramienta `memory_save` cuando aprende algo útil y duradero, o cuando le dices «recuerda que…». «Olvida…» las borra. Cada recuerdo guardado aparece en el chat como 💾.
- Al empezar cada conversación recibe tus recuerdos como contexto.
- En **Ajustes → Memoria** (pestaña General) puedes ver, editar, añadir y borrar recuerdos. En «General» puedes desactivar la memoria, impedir que la IA guarde recuerdos por su cuenta, o no enviar la memoria a las APIs externas (así solo la conoce el modelo local).
- No guarda nada que parezca una contraseña o una clave.
- Cada equipo (PC, portátil) tiene su propia memoria.

### Fotos y documentos

- **📎** adjunta archivos del equipo o del dispositivo; **📷** hace o elige una foto. En el ordenador también puedes arrastrar archivos o pegar imágenes con Ctrl+V.
- **Documentos** (PDF, `.docx`, `.xlsx`, `.pptx`, `.odt`…): se convierten a texto en tu equipo, así que funcionan con cualquier modelo.
- **Fotos y PDF escaneados:**
  - Si el modelo ve imágenes (Claude, GPT, Gemini, o un modelo local con visión), las recibe tal cual.
  - Si no (por ejemplo DeepSeek), un modelo con visión las describe y transcribe su texto. Esa descripción se guarda para no repetirla en cada mensaje.
- **Visión en local:** descarga un modelo con visión (Gemma 3 4B o Qwen2.5-VL 3B). El proyector de visión (`mmproj`) se descarga y se carga automáticamente con el modelo. En Ajustes puedes elegir qué modelo describe las imágenes, e indicar para cada proveedor si ve imágenes.

### Conversaciones largas

Cuando una conversación no cabe en el contexto (el del modelo local, o «Contexto máximo para APIs» en Ajustes), los mensajes antiguos se resumen automáticamente: verás «🗜 Se resumieron N mensajes». En las tareas largas del modo agente, las salidas antiguas de las herramientas se recortan para que DeepSeek y otros modelos aguanten más pasos.

**Modelos locales (más rápidos en tareas largas):**

- El historial que se envía al modelo local es de **solo añadir**: lo ya enviado no cambia salvo cuando hay que compactar, y eso pasa pocas veces y de golpe. Así llama.cpp aprovecha su caché de prefijo y en las tareas de agente de muchos pasos no vuelve a leer todo el prompt en cada paso. Entre turnos se reenvían los mensajes exactos de las herramientas del turno anterior (no un resumen), las herramientas y el sistema no dependen del texto del mensaje y el sistema (incluida la memoria) se congela por conversación: una memoria guardada a mitad de conversación se aplica en la siguiente. Bajo cada respuesta verás «reaprovechó X k» (lo que el motor no tuvo que volver a leer).
- Las **lecturas de archivos grandes se paginan** para no llenar el contexto (~1/4 del contexto por lectura). El resultado indica exactamente cómo seguir: «líneas 1–400 de 1.200; para seguir, pide read_file con start_line=401».
- Las **herramientas** que se activan en una conversación (por el tema o por usarlas) se quedan el resto de ella, siempre en el mismo orden: cambiarlas haría que el modelo relea todo el prompt.
- El **medidor de contexto** de la barra superior cuenta también las definiciones de herramientas que se enviarán (pueden ser miles de tokens) y se refresca al cambiar de modelo o de conversación.
- El motor arranca con `--cache-ram` (15 % de la RAM, máx. 8192 MiB) para que volver a una conversación anterior no reprocese todo, y sin `--cache-reuse` en los modelos híbridos que no lo admiten.

**Contexto automático con los metadatos del modelo:** G3 lee la cabecera del GGUF (capas, cabezas KV, dimensión y tipo de caché de `--cache-type-*`) y calcula cuánto ocupa cada token de contexto. Si el modelo es híbrido, sólo cuenta las capas de atención completa. Con gráfica **dedicada** usa su VRAM; con gráfica **integrada** (Intel Arc/Iris, AMD de APU) o sin gráfica usa la **memoria compartida**: RAM × 0,75 − modelo − 2 GB. El resultado se limita al contexto de entrenamiento del modelo y a 131.072 tokens, y en **Modelos** se ve el porqué: «32.768 tokens · cabe en 18 GB libres».

**Modelos MoE si hay memoria:** con 24 GB o más de RAM y gráfica integrada, o con 16 GB o más de VRAM, se recomiendan modelos MoE de ~30–35B con ~3B activos (busca «35b a3b gguf» o «30b a3b gguf»): en cada palabra sólo se activa una parte de sus parámetros, así que van casi tan rápido como uno de 4B con la calidad de uno mucho mayor.

Para ver qué recibe exactamente el modelo, arranca G3 con la variable de entorno `G3G3AI_DEBUG_PROMPTS=1`: cada petición (mensajes + herramientas) se guarda como JSON en la carpeta `debug/` de los datos de G3, para poder compararlas entre sí.

### Generación de imágenes

- **Uso:** escribe `/imagen un gato astronauta` (o pulsa 🎨), o pide en el chat «dibújame…» y la IA usará la herramienta `generate_image`. Las imágenes aparecen en el chat y se guardan en `~/G3G3AI-imagenes`.
- **Por API** (Ajustes → 🎨 Imágenes): elige el proveedor y el modelo. Por ejemplo, OpenAI con `gpt-image-1`, Gemini con `imagen-3.0-generate-002` u OpenRouter con `google/gemini-2.5-flash-image`.
- **En local** (Modelos → 🎨 Generación de imágenes): instala stable-diffusion.cpp (en Windows con un botón; en Linux con `./install.sh --with-sd`), descarga un modelo de imagen GGUF (por ejemplo, SD Turbo) y pulsa 🎨 en él. En el otro equipo, cuenta con bastante espera por imagen y calidad modesta. En un PC con tarjeta gráfica va mucho mejor.

### Música y vídeo

En **Ajustes → Multimedia** están juntos Imágenes, Música, Vídeo y Voz (las claves de ajustes no cambian).
- **Proveedores:** Replicate (`propietario/nombre`, p. ej. `meta/musicgen`) y fal.ai (el nombre de su web, p. ej. `fal-ai/stable-audio`), cada uno con su clave. Música también **local**: un comando tuyo con `{prompt}`, `{output}` y `{duration}` (se ejecuta sin consola, cada parte como argumento).
- **Uso:** pídeselo a la IA («hazme una música tranquila de piano») o usa **+ → Generar música / Generar un vídeo**. El resultado aparece con reproductor y se guarda en la carpeta de imágenes (`musica\`, `videos\`) o en la que elijas.
- **Coste:** generar vídeo suele costar dinero; G3 pide confirmación antes (salvo con «Control total», o si lo desactivas). El botón **Probar** de Multimedia genera una muestra corta.
- El montaje de vídeo local (imágenes + audio → vídeo) lo hace la IA con FFmpeg desde «Programas del PC».

### Programas del PC (Blender, FFmpeg, LibreOffice…)

En el modo 🛠 Agente, la IA puede usar programas instalados en tu equipo **sin abrir ventanas** con la herramienta `run_app`: renderizar en Blender en segundo plano, convertir vídeos con FFmpeg, pasar documentos con LibreOffice (`--headless --convert-to`), exportar SVG con Inkscape…

- **Detección:** G3 busca los programas en el PATH, el registro de Windows, Archivos de programa, Steam y las rutas típicas de Linux/macOS, y guarda su ruta y versión. La lista está en **Ajustes → Multimedia → Programas del PC**, con «Volver a buscar» y campos para corregir o añadir una ruta a mano (esos ajustes son de este equipo y no viajan con la sincronización).
- **Blender:** pásale el código Python a `run_app` y la herramienta añade una plantilla base: limpia la escena (salvo que pidas lo contrario), fija unidades métricas, guarda `escena.blend` en la carpeta de trabajo y genera una vista previa PNG rápida (Eevee/Workbench) que la IA recibe como imagen para revisar y corregir su trabajo. Los errores de Python se devuelven claros.
- **Permisos y seguridad:** `run_app` pide permiso como los comandos (`Ajustes → Permisos → Agente: ejecutar comandos`); las rutas protegidas se avisan siempre, hay tiempo máximo (10 min por defecto, ampliable para renders largos), botón de cancelar y lista de archivos producidos (imágenes y vídeos se muestran en el chat).

### Sincronizar tus equipos

1. En uno de los equipos: **Ajustes → Datos y dispositivos → Sincronización → Generar clave nueva**. Copia la clave (6 grupos de 4 letras y números).
2. En el otro equipo: pega la clave en el mismo sitio y pulsa **Guardar clave**.
3. En cualquiera de los dos, añade la dirección del otro (por ejemplo `192.168.1.50`, la ves en su *Ajustes → Datos y dispositivos → Acceso remoto*) y pulsa **Sincronizar ahora**. A partir de ahí se sincronizan solos cada 2 minutos.

**Qué se sincroniza:** conversaciones (con sus etiquetas, archivado, perfil, carpeta de trabajo y versiones alternativas), memoria, proveedores API **con sus claves** (si configuras DeepSeek en el PC, aparece en el otro equipo), modo Auto, instrucciones, permisos del agente, perfiles de uso y ajustes de imágenes y búsqueda web.
**Qué no:** las carpetas, los modelos locales, el puerto y la contraseña de cada equipo. Los archivos adjuntos y las imágenes tampoco se copian: en el otro equipo se verá el texto de la conversación.
**Seguridad:** todo viaja cifrado y autenticado con la clave (AES + HMAC). Un equipo sin la clave no puede leer ni enviar nada. Si el mismo dato cambia en los dos equipos, gana el cambio más reciente.

### Juegos de Steam: diagnosticar y arreglar

En el modo 🛠 Agente, la IA tiene dos herramientas:
- **`steam_games`:** lista los juegos instalados, con su appid, tamaño y versión de Proton.
- **`game_diagnostics`:** reúne lo necesario para saber por qué un juego no funciona:
  - carpeta del juego y versión de Proton (forzada, y la que creó el prefijo);
  - opciones de lanzamiento y prefijo de Wine (`compatdata`);
  - errores del registro de Proton (`~/steam-<appid>.log`) y líneas de los registros de Steam;
  - archivos de configuración, registros y volcados recientes del juego y de su prefijo.

**Cómo usarlo:** «El juego X no arranca, mira qué le pasa». Si no hay registro de Proton, te pedirá que añadas `PROTON_LOG=1 %command%` a las opciones de lanzamiento y lo abras una vez.

**Al arreglarlo:**
- La IA puede modificar archivos del juego y de su prefijo: con *Preguntar* se ve el cambio exacto antes; con *Automático* (por defecto) se aplica sin preguntar, salvo que toque una ruta protegida (entonces pregunta siempre).
- Antes del primer cambio guarda una copia del original (`archivo.g3g3ai-original`).
- Se desactiva en Ajustes → «La IA puede trabajar con los juegos de Steam».
- De `config.vdf` (que contiene datos de tu sesión de Steam) solo se lee la sección de Proton.

**Comandos:**
- Los comandos van aislados.
- Si uno necesita escribir fuera de las carpetas permitidas (por ejemplo `flatpak install --user`), la IA puede pedir ejecutarlo **fuera del aislamiento**. Esos comandos siempre piden permiso, con aviso.
- La IA sabe que SteamOS tiene el sistema de solo lectura (usa Flatpak o la carpeta personal en vez de pacman) y que en ARM los juegos x86 pasan por una capa de traducción.

### Excel y documentos de Office

- **Leer:**
  - Excel `.xlsx`, `.xlsm` (con macros), plantillas `.xltx` y `.xltm`, y el antiguo `.xls`, con todas las hojas y las **fórmulas** (`D2: =B2*C2`);
  - el código de las **macros VBA**, que solo se lee y nunca se ejecuta;
  - Word (`.docx`, `.docm`), PowerPoint (`.pptx`, `.pptm`) y PDF.
- **Crear** (herramienta `create_document`):
  - **Word** y **PDF** a partir de Markdown, con títulos, listas, tablas y negritas;
  - **Excel** con varias hojas, **fórmulas que funcionan**, encabezado con formato, columnas ajustadas y formatos de número;
  - **PowerPoint** con diapositivas, viñetas y notas.

  Aparecen en el chat como una tarjeta para descargarlos (también desde el móvil). Se guardan en las carpetas modificables y respetan el permiso de escritura.

### Crear programas (`.exe`) en el PC

1. En **Ajustes → 🧰 Herramientas de programación** verás qué hay instalado: Python, Git, Node.js, .NET, compiladores de C/C++ y Rust.
2. Pulsa **Preparar** en «Entorno para crear ejecutables». Crea un entorno de Python propio de G3 con PyInstaller, sin tocar el Python del sistema. En Windows, si no tienes Python, lo instala con `winget`, solo para tu usuario. Git, Node.js y .NET también se instalan con un botón.
3. En el chat, con 🛠 Agente: «Hazme un programa que…». La IA escribe el script y lo compila con la herramienta `build_exe`. El `.exe` aparece en el chat para descargarlo y queda en `G3G3AI-trabajo/dist`.

**Permisos:**
- Compilar ejecuta código, así que pide permiso igual que los comandos.
- Si el programa necesita librerías de internet (`pip`), **siempre** te lo pregunta.
- En Linux, `build_exe` crea ejecutables de Linux. Los `.exe` de Windows se crean en el PC con Windows.

### ⭐ Elegir modelo, favoritos y ocultos

- Pulsa el nombre del modelo junto al botón de enviar, o **Ctrl+Mayús+M**, y escribe para buscar: «glm», «local», «opencode»… Las flechas y Enter eligen el modelo sin tocar el ratón.
- Arriba salen tus **favoritos** (★) y los **5 últimos** que usaste; después, todos agrupados por proveedor.
- **Gestionar modelos** abre una ventana para ocultar modelos, uno a uno o todos los de un proveedor (respetando los favoritos). Útil con OpenRouter, que lista cientos. Un modelo oculto sigue apareciendo si lo buscas.
- Favoritos y ocultos se sincronizan entre tus equipos.

### 🎙 Dictado por voz

Pulsa el micrófono junto a enviar (o **Ctrl+Mayús+Espacio**), habla y vuelve a pulsarlo: el texto aparece en el cuadro, listo para revisar. **Esc** cancela.

- **En local y privado** con whisper.cpp (incluido en la edición completa para Windows). La primera vez, clic derecho en el micrófono → descarga el modelo de voz (recomendado: 190 MB).
- **En la nube** con Groq (plan gratuito) u OpenAI, si los tienes añadidos.
- Si no hay ninguno, usa el reconocimiento del navegador (Chrome o Edge).

Idioma y motor, en Ajustes → Modelos locales.

### ⏳ Modelos locales: progreso de lectura

Cuando un modelo local tiene que leer mucho (un documento largo, una conversación larga), verás «Leyendo el contexto… 43 % · ~12 s» en vez de una espera sin señales. Si trajo material nuevo con herramientas, la barra nombra lo que lee: «Leyendo 4 páginas web (5 k tokens)…». Si el motor no informa del avance, se muestra al menos «Leyendo el contexto (~N tokens)…» hasta la primera palabra. La siguiente pregunta reutiliza lo ya leído (y la respuesta lo indica con «reaprovechó X k»: la barra cuenta sólo lo nuevo).

### 📎 Archivos en el chat

- Los archivos que crea la IA (Word, Excel, PowerPoint, PDF) y los que te «pasa» (p. ej. el PDF original de un correo) salen como tarjeta: **Abrir** con su programa y la flecha **▾** con *Mostrar en la carpeta*, *Descargar*, *Copiar ruta* y *Vista previa*.
- Las rutas que escribe la IA también se pueden pulsar.
- Pedir «hazme un Excel» funciona siempre, incluso sin modo Agente (se guarda en `G3G3AI-documentos`).

### ⓘ Detalles de cada respuesta

Bajo cada respuesta, **ⓘ** muestra qué hizo la IA y cuándo: modelo, herramientas, reintentos, avisos, errores, tiempo y tokens. «Copiar» lo deja listo para pegarlo si quieres que alguien lo revise.

### 📧 Adjuntos del correo

La IA puede leer lo que dicen los adjuntos de un correo (PDF —también escaneados—, Word, Excel, imágenes con texto) sin guardarlos, y pasártelos al chat como tarjeta para abrirlos o descargarlos.

### 🔐 Permisos desde el chat

Con el Agente activo, el botón junto al cuadro elige: **Manual** (pregunta todo), **Semi-auto** (lo habitual en tus carpetas sin preguntar) o **Auto**.

### 🕒 Tareas programadas

Sección **Tareas** o pidiéndoselo a la IA («cada lunes a las 8 busca las incidencias de México y hazme un Excel»). Se puede elegir la hora, los días de la semana y **qué puede hacer sola** («Solo leer y resumir» / «Crear archivos nuevos» / «Editar archivos» / «Editar y ejecutar comandos»), independientemente de cómo tengas el chat. Si usa un modelo local, lo carga ella sola. Cada tarea guarda su **historial de ejecuciones** (estado, duración y coste), un **tiempo máximo** por ejecución y las conversaciones que se conservan; si algo falla, lo verás en el punto rojo junto a «Tareas» (las ejecuciones «saltadas» —p. ej. porque el equipo estaba apagado— quedan en el historial como información, sin aviso).

Entre las plantillas está **«Resumen de mi día»**: de lunes a viernes a las 8:00 usa la herramienta de sólo lectura `recent_activity` para resumir el correo de las últimas 24 h, las tareas programadas de ayer y los archivos cambiados en tus carpetas de trabajo, y termina con «Qué haría hoy primero». Funciona con un modelo local. Si al abrir la app por la mañana hay un resumen de hoy sin leer, verás una tarjeta en la portada del chat que lleva a él.

### 👤 Perfiles de uso

En el cuadro de mensaje, junto al modelo, hay un **selector de perfil**. Un perfil guarda nombre, icono, modelo, instrucciones, temperatura, modo (chat o agente con su nivel de permisos), si puede buscar en internet o leer el correo, carpetas propias y un equipo opcional. Al elegirlo se aplican todos esos valores a la conversación, y ésta lo recuerda en los mensajes siguientes. También puedes escribir `@Programador` (o el nombre que quieras) al principio de un mensaje para aplicarlo sólo a ese turno. Se crean, editan, duplican y borran en **Ajustes → Perfiles**; vienen cuatro de ejemplo: **Correo**, **Programador**, **Investigador** y **Privado** (modelo local y sin web). Los perfiles viajan con la sincronización.

### 🏷 Etiquetas, títulos y archivadas

Tras la primera respuesta, G3 pide al modelo más barato disponible (el local si está cargado) un título de hasta seis palabras en el idioma del usuario y una a tres etiquetas cortas, reutilizando las que ya existan. No bloquea la respuesta. La barra lateral permite **filtrar por etiqueta**; el menú `⋯` de cada conversación tiene **Archivar** (desaparece de la lista principal y aparece en la vista **Archivadas**, con el botón junto al filtro) y **Borrar**, que deja 5 segundos para **Deshacer**. En **Ajustes → General** puedes activar «Archivar solas las conversaciones sin actividad en N días» (por defecto, desactivado). Etiquetas y archivado se sincronizan entre equipos.

### 🔗 Citas y fuentes

Cuando la IA usa `web_search`, `fetch_url`, documentos de un proyecto, archivos leídos o correos, recibe las fuentes numeradas y se le pide citar con `[1]`, `[2]`… La interfaz convierte esos números en chips: al pasar el ratón muestran título, origen (URL o archivo con página/líneas) y fragmento; al pulsarlos abren el enlace o el archivo. Al final del mensaje queda una lista compacta **Fuentes**. El servidor guarda esas fuentes en la propia respuesta para que los números se resuelvan también al recargar o en otro dispositivo.

### ☁️ Tus datos en la nube (OneDrive o Google Drive)

Ajustes → Datos y uso → **Tus datos en la nube**: elige tu carpeta de OneDrive o Google Drive y una contraseña. G3 guarda allí (en `G3/g3g3ai-nube.g3bak`) tus claves API, ajustes, proyectos, recuerdos y, si quieres, conversaciones, **cifrados con tu contraseña**, y los pone al día solo cada pocos minutos. En otro equipo eliges la misma carpeta y contraseña y se junta todo. Microsoft y Google sólo ven un archivo ilegible.

Los ajustes se juntan **clave por clave** (y los proveedores por su identificador): si en un equipo cambias la temperatura y en otro añades un proveedor, se conservan las dos cosas. Una clave API vacía nunca borra la que ya haya, y un proveedor que sólo existe en un equipo nunca desaparece por sincronizar. Si este equipo se quedó con ajustes viejos o incompletos, en esa misma pantalla pulsa **«Traer los ajustes de la nube»**: sustituye una vez los ajustes de aquí por los de la nube (las claves que ya tengas no se borran). Al sincronizar se indica qué llegó: conversaciones, recuerdos y ajustes, con el número de proveedores.

En el **móvil** (chat directo): Ajustes → *Importar desde tu nube* → elige ese archivo en OneDrive/Drive y escribe la contraseña; se descifra en el propio móvil.

En **Ajustes → Datos y uso** hay una frase para elegir el mecanismo: dispositivos en tu red → sincronización; todos tus equipos → nube; una copia en un USB → archivo. «Comprobar todo» incluye ahora una comprobación de la base de datos y permite restaurar las copias automáticas `g3g3ai.db.bak-*` (antes guarda una de la actual y pide reiniciar). En **Acceso** puedes cambiar la contraseña desde la interfaz: el resto de dispositivos tendrá que reconectarse.

**Si la nube no se puede leer:** G3 distingue una contraseña incorrecta de un archivo dañado. Con un archivo dañado deja de subir automáticamente para no pisar la copia buena del otro equipo; sólo la reemplaza si tú lo confirmas con «Sincronizar ahora».

### 📲 Android: compartir y avisos

- **Compartir con G3** desde cualquier app (texto, enlaces, fotos, PDF): se abre tu último equipo (o el chat directo) con lo compartido en el cuadro.
- Te avisa con una notificación cuando una respuesta termina o la IA necesita tu permiso mientras usas otra app.

### ⌨️ Atajos

- **Ctrl+K**: buscador de todo (conversaciones, mensajes, acciones y ajustes).
- **Ctrl+N** o **Ctrl+Mayús+O**: conversación nueva · **Ctrl+Mayús+I** (o **Ctrl+Alt+T**): conversación temporal.
- **Ctrl+Mayús+S**: mostrar u ocultar la barra lateral · **Ctrl+,**: Ajustes.
- **Ctrl+Mayús+M**: elegir modelo · **Ctrl+Mayús+Espacio**: dictar.
- **Esc**: detener la respuesta en curso (o cerrar lo que esté abierto).
- **Ctrl+Mayús+C**: copiar la última respuesta · **Ctrl+Mayús+;**: copiar el último bloque de código.
- **↑** con el cuadro vacío: editar tu último mensaje.
- **Ctrl+/**: chuleta con todos los atajos (también en el menú «⋯»). En Mac, **⌘** hace lo mismo que Ctrl.
- 🔊 bajo cada respuesta la lee en voz alta.

En conversaciones largas, lo escrito en el cuadro se recuerda al cambiar de una conversación a otra
(borrador por conversación), y puedes **arrastrar archivos a cualquier parte de la ventana** o **pegar
una imagen con Ctrl+V** para adjuntarla.

### 🖥 En el escritorio (Windows)

La app de escritorio vive en la **bandeja del sistema**: cerrar la ventana la oculta (Ajustes → General → «Cerrar la ventana la oculta en la bandeja»), y hay un icono con «Abrir G3», «Pregunta rápida», «Nueva conversación», «Pausar tareas programadas» y «Salir». También puede **abrirse al iniciar Windows**, minimizada en la bandeja.

- **Ctrl+Alt+Espacio** abre la **pregunta rápida**: un cuadro pequeño siempre encima con selector de modelo y respuesta en streaming. Si tenías texto seleccionado, se adjunta como contexto. Esc la cierra, Enter envía y Ctrl+Enter abre la conversación en la app.
- **Ctrl+Alt+R** muestra un menú junto al ratón para trabajar con el **texto seleccionado** en cualquier programa: corregir, mejorar redacción, más formal, resumir, traducir o responder a un correo. La respuesta se puede **pegar en el mismo sitio** («Reemplazar selección») o copiar.
- **Ctrl+Alt+P** captura la ventana activa y la adjunta a la pregunta rápida (si el modelo no ve imágenes, se lee con OCR).
- **Avisos nativos** cuando termina una respuesta larga con la ventana en segundo plano, cuando la IA pide permiso, al terminar o fallar una tarea programada y al acabar una descarga de modelo.

Los atajos se pueden cambiar o dejar vacíos en Ajustes → General (opciones avanzadas), igual que las acciones del menú de selección. Si un atajo está ocupado, G3 avisa y sigue funcionando el resto.

### 🧠 IA local sin complicaciones

- Escribe directamente: si el modelo local no está cargado, se carga solo (el último que usaste).
- En **Modelos → Recomendados para tu equipo**, «Descargar y usar» baja el modelo adecuado y lo deja listo. Con gráfica integrada y 24 GB o más se recomienda el motor Vulkan con todas las capas, y **«Probar Vulkan»** mide CPU frente a gráfica antes de dejarlo aplicado.
- El buscador de **Modelos** funciona sin escribir: filtra por «cabe en este equipo», tamaño (parámetros y GB), denso/MoE, capacidad (chat, herramientas, visión, código, razonamiento, embeddings, voz), familia, autor, cuantización, licencia, idioma y fecha, con chips quitables, «Limpiar filtros», «Cargar más» y los últimos filtros recordados. Las recomendaciones se actualizan solas desde GitHub (como mucho una vez al día) sin sacar versión.
- Mientras carga verás el progreso real (tensores, capas en GPU) y «🩺 ¿Por qué va lento?» te enseña los tok/s del último turno, el motor, el contexto y la RAM, con botones para bajar capas o contexto.
- Las descargas se reanudan solas tras un reinicio, los archivos a medias aparecen con **Continuar** y los cortes de red se reintentan con un mensaje claro.
- Si no usas el modelo, puedes liberarlo solo tras N minutos de inactividad (Ajustes → Modelos locales).
- Cuando la pregunta pide o necesita información actual, los modelos locales reciben los resultados de la búsqueda sin tener que pedírselo (y sin buscar en preguntas que no lo necesitan).
- Las fotos y capturas se leen con OCR aunque el modelo no vea imágenes.
- Los ajustes se guardan solos.

### 🗣 Gestionar modelos hablando y tarjetas con botones

- Pide cosas como «recomiéndame un modelo para programar», «busca modelos con visión de 8 a 12B», «descarga el segundo», «usa este modelo solo en esta conversación» o «borra el que va lento»: la IA lo hace con su herramienta de modelos (recomendar según tu equipo, buscar con filtros, listar lo descargado y lo de la nube, descargar, cargar, liberar, cambiar el modelo de la conversación o por defecto, y borrar).
- Los resultados llegan como **tarjetas** en fila (se desplazan en horizontal en el móvil) con insignias (Cabe, visión, MoE, Recomendado), tamaño, tok/s medidos y **botones**: «Descargar» (el estado cambia en vivo: Descargando 45 % → Cargar), «Usar en esta conversación», «Poner por defecto», «Ver ficha» y «Borrar» (solo en la lista de descargados).
- **Pulsar un botón es tu confirmación** de esa acción concreta; la única excepción es «Borrar» fuera de Control total, que pregunta una vez más en la propia tarjeta. En modos que preguntan, descargar/cargar/liberar/usar/borrar muestran antes la tarjeta de confirmación de siempre; en **Control total** lo hace solo, salvo una descarga que dejaría el disco con menos de 5 GB libres (o que no cabe): esa se pregunta siempre.
- La IA también puede **proponer opciones en tarjetas** para cualquier tema (planes, alternativas, configuraciones): hasta 6 tarjetas con título, insignias, viñetas y hasta 3 botones. Un botón puede enviar una respuesta elegida o ejecutar un cambio que se muestra antes de pulsar («Cambiará: temperatura → 0,3»). Una vez eliges, las demás quedan atenuadas con «Elegiste: …» y queda guardado para cuando vuelvas a abrir la conversación.

### 📁 Proyectos

Agrupa conversaciones con unas **instrucciones** y unos **documentos** (PDF, Word, Excel…) que la IA tiene siempre presentes. «Proyectos» en la barra lateral → Nuevo proyecto → Nueva conversación. Una conversación existente se mueve con el icono de carpeta de la barra lateral.

Los documentos grandes se **indexan por fragmentos** (con su archivo y su página) y la IA los consulta con `project_search` en vez de recibirlos enteros cuando no caben en el contexto, sobre todo con modelos locales. En la ficha del proyecto, «Buscar en los documentos» comprueba qué encontraría; las respuestas citan «(archivo, pág. N)». Si SQLite no trae FTS5, se usa una búsqueda por palabras clave equivalente.

### 🗂 Mis instrucciones (plantillas con `/atajo`)

Guarda las instrucciones que repites: **nombre**, **atajo** (`/correo-formal`), **descripción** y un **texto con variables** (`{texto}`, `{tono}`, `{fecha}`, `{idioma}`, `{nombre}`…). Se crean desde el menú **+ → Mis instrucciones** o con `/plantillas`, y vienen seis de ejemplo para oficina: responder un correo formal, resumen ejecutivo, informe semanal, corregir y mejorar texto, traducir y extraer tareas y fechas.

En el cuadro de mensaje, escribe **`/`** y aparecen los comandos fijos y tus plantillas; al elegir una con variables se abre un formulario para rellenarlas y el texto queda escrito, listo para revisar y enviar. También puedes escribir `/atajo texto…` directamente, y las **tareas programadas** expanden `/atajo` al ejecutarse. Las plantillas se sincronizan entre equipos como los proyectos.

### 🕶 Conversación temporal

**+ → Chat temporal**, **Ctrl+Mayús+I** (o **Ctrl+Alt+T** si el navegador se queda con el atajo) y en la paleta **Ctrl+K**. Se anuncia con una franja «Temporal»: no aparece en el historial, no se busca, no se exporta, no se sincroniza, no usa ni guarda la memoria y se borra al salir, al terminar la respuesta si cierras la pestaña, o en la limpieza horaria si el navegador se cierra de golpe. Útil para pruebas, datos delicados o preguntas sueltas.

### 🆚 Comparar dos modelos

En la paleta (**Ctrl+K**) o en el menú de una respuesta: «Comparar dos modelos». Se pide la misma última pregunta a los dos a la vez y cada respuesta va apareciendo en su panel en cuanto llega (con un botón **Cancelar** por panel) — se ven **lado a lado** (en el móvil, una debajo de otra) con tiempo, tokens y coste. **«Quedarme con esta»** deja la elegida como respuesta de la conversación; la anterior se conserva en las versiones ‹ 1/2 ›.

### 🔎 Buscar dentro de las conversaciones

El buscador de la barra lateral busca también en el texto de los mensajes (sin importar tildes ni mayúsculas) y abre la conversación en el mensaje encontrado, resaltado.

### 🖼 Páginas, gráficos y diagramas al lado

Cuando la IA crea una página web, un SVG o un diagrama (Mermaid), aparece como tarjeta y se abre en un panel junto al chat, funcionando. Si la vuelve a escribir, ‹ 1/2 › cambia entre versiones. Se puede copiar, descargar o abrir en una pestaña.

### ✏️ Editar y regenerar sin perder nada

Editar una pregunta o regenerar una respuesta guarda la versión anterior: las flechas ‹ 1/2 › bajo el mensaje cambian entre versiones.

### 📄 PDF escaneados (OCR)

Los PDF sin texto (escaneados) se leen con OCR en tu propio equipo, sin Internet, conservando las filas de las tablas. Sirve para partes de horas, nóminas o facturas escaneadas, con cualquier modelo.

### 📤 Exportar una conversación

Botón de descarga arriba a la derecha, el icono de cada conversación en la barra lateral, o `/export`. Formatos: **Markdown**, **Word** y **PDF**, y opcionalmente con las herramientas que usó la IA.

### 💸 Gasto, bloqueo y diagnóstico

- **Gasto:** en **Ajustes → Datos y uso** ves el total del mes, por proveedor y modelo, un gráfico por día y la comparación con el mes anterior. Puedes elegir otro mes. Con **Tope de gasto mensual** recibes avisos al 80 % y al 100 % (una vez por umbral) y, si activas **Parar los proveedores de pago**, G3 deja de llamar a APIs al llegar al tope: los modelos locales y gratuitos siguen. El aviso ofrece «Seguir este mes de todos modos». Las tareas programadas respetan el tope. Si hay tope, un chip discreto en el chat muestra el gasto del mes.
- **Bloqueo:** en **Ajustes → Seguridad** activa un PIN de 4–8 dígitos (se guarda con hash scrypt y sal, nunca en claro) y el bloqueo automático por inactividad. Al abrirse, la app pide el PIN; mientras está bloqueada, la interfaz no ve nada (la API responde 423) y los clientes con token (extensión, OpenCode, Android) siguen funcionando. En el propio ordenador puedes vincular **Windows Hello**. Si olvidas el PIN: `python -m g3g3ai --reset-lock`.
- **Diagnóstico:** **Comprobar todo → Exportar diagnóstico** (o Ajustes → Datos) descarga un `.zip` con versión, sistema, resultado de las comprobaciones, las últimas 2000 líneas de los registros, versiones de dependencias y los ajustes **sin contraseñas ni claves**.

### 💻 Code
La pestaña **Code** es el chat con el agente activado y un panel de proyecto:
- **Proyecto:** fija la carpeta de trabajo (se recuerda por conversación).
- **Cambios:** archivos creados/editados con su diff; deshaz uno a uno o todos.
- **Terminal:** comandos que ejecutó la IA y su salida. **Plan:** la lista de tareas en curso.
- **Comandos con `/`:** `/plan`, `/clear`, `/undo`, `/init` (crea `G3G3AI.md`), `/review`, `/test`, `/help`.

### 🐙 GitHub
Con un **token de GitHub** (Ajustes → «Token de GitHub», o la variable `GITHUB_TOKEN`) el agente puede:
- **Leer** sin preguntar: issues, pull requests (con sus archivos), estado del CI, archivos del repositorio y búsqueda de código.
- **Escribir** siempre con tu permiso (no se puede marcar «siempre»): crear issues, comentar, cerrar y abrir pull requests.
- **Git** con `run_command`: crea ramas, commits y `git push` (el push siempre pide confirmación; los push forzados avisan como peligrosos). Usa el remoto `origin` de la carpeta del proyecto.
Flujo típico: «arregla el issue #12» → lee el issue, crea una rama, edita, ejecuta los tests, hace commit, te pide permiso para el push, abre el PR y comprueba el CI.

### 🛠 Compilar en tu propio PC (sin GitHub Actions)
Descarga el código (botón **Code → Download ZIP** en GitHub), descomprímelo y haz **doble clic en `packaging\compilar-windows.bat`**. El script instala Python si falta (con winget, solo para tu usuario), prepara un entorno aislado, compila `G3.exe` y monta la edición completa (`G3G3AI-windows-completo.zip`) en la carpeta `dist`, que se abre al terminar. Tarda unos minutos y necesita internet. Con `-SinCompleta` solo hace el `.exe` ligero.

### 📦 Edición completa (sin instalar nada más)
Además del `G3.exe` ligero, cada compilación genera **`G3G3AI-windows-completo.zip`** (y `G3G3AI-linux-x64-completo.tar.gz`): el programa con una carpeta `G3G3AI-extras` al lado que incluye
- **llama.cpp** en dos versiones (solo procesador y con gráfica/Vulkan): modelos locales sin descargar el motor;
- **stable-diffusion.cpp**: generar imágenes en local;
- **Python portátil** con pip: el agente puede ejecutar scripts y crear `.exe` aunque no tengas Python instalado;
- **Git portátil** (Windows): para trabajar con repositorios.
Descomprime y abre `G3.exe`: la app los usa sola (los verás en «Comprobar todo»). Lo instalado por tu cuenta tiene prioridad. Cada programa conserva su licencia (MIT, PSF; GPL en el caso de Git).

### 🚀 Primer arranque y «Comprobar todo»
- **Asistente inicial:** la primera vez (o desde Ajustes → «Asistente inicial») te guía en cuatro pasos: elegir IA (proveedor en la nube con el catálogo, o modelo en tu equipo con la recomendación para tu hardware), elegir la carpeta de trabajo, activar el correo si tienes Thunderbird y una comprobación final.
- **Comprobar todo** (Ajustes, arriba): prueba de verdad el modelo local, cada proveedor, la búsqueda web, los servidores MCP, la conexión con Claude Code, las carpetas, los permisos, el correo y el disco, avisa si alguna ruta del **Modo Auto** no está disponible y te dice en claro qué falla, cómo arreglarlo y con un botón que te lleva al sitio.

### ☁ Proveedores
Ajustes → **Proveedores** → «Añadir»: un catálogo con buscador de más de 20 proveedores listos para usar — **OpenCode Go** y **OpenCode Zen**, OpenRouter, Anthropic (Claude), OpenAI, DeepSeek, Google Gemini, Groq, Cerebras, Mistral, xAI (Grok), Moonshot (Kimi), Z.ai (GLM), Qwen, Together, Fireworks, Hugging Face, NVIDIA NIM, Perplexity, Ollama y LM Studio — más cualquier servidor compatible con OpenAI (otro equipo con G3, vLLM, LiteLLM…). Eliges uno, pegas la clave (con enlace directo a dónde conseguirla), pulsas **Probar conexión** y **Añadir**. Las claves nunca se devuelven en claro a la interfaz.

### 🤝 Usarla desde Claude Code (subagente)
G3 es también un **servidor MCP**. Con la app abierta, ejecuta una vez:

```bash
claude mcp add --transport http g3g3ai http://127.0.0.1:8800/mcp
```
(Si desactivaste «Este mismo equipo entra sin contraseña», añade `--header "Authorization: Bearer TU_CONTRASEÑA"`; la orden exacta está en Ajustes → Correo e integraciones.)

Claude verá dos herramientas: **`ask`** (preguntar o encargar una tarea a G3 con el modelo local o el proveedor que quieras, con o sin herramientas) y **`list_models`**. Ejemplos: «pregúntale a g3g3ai con el modelo local si…», «que g3g3ai busque en mi correo lo último de jmoreno». Cada consulta queda como conversación en la app. Las tareas con herramientas van **sin supervisión**: por defecto solo lectura (`mode: edit` permite editar en tus carpetas) y todo lo que pediría permiso se deniega. En Ajustes puedes fijar el **modelo para Claude**.

### 👥 Equipo (director y subagentes)
En la pestaña **Equipo** ves un organigrama: **G3 dirige** (con el modelo que elijas en el chat) y debajo están sus **miembros**: otros modelos o proveedores con un papel (plantillas: Investigador, Programador, Correo privado, Revisor, Redactor, o uno personalizado). Para cada miembro eliges modelo y qué puede hacer: **solo responder**, **leer** archivos, web y correo, o **correo privado** (lee el correo sin enviarlo a ningún servicio y nunca puede enviar ni modificar nada). Con el equipo activo, el director les delega lo que encaje con su papel con `team_delegate` (varias tareas a la vez), revisa sus informes y te responde; él decide cuándo usar un miembro, un ayudante con copia aislada (`delegate_edit`) o el modelo local (`ask_local_model`).

- **Cada delegación se ve en directo:** una tarjeta por miembro con lo que está haciendo (leyendo un archivo, buscando en la web…), el tiempo que lleva y, al terminar, su informe completo, los tokens y el coste. Se puede desplegar sin límite de longitud.
- **Carpetas coherentes:** un miembro que lee ve **las mismas carpetas que el director** en esa conversación (incluidas las que concedas con «pedir acceso a una carpeta»), siempre en **solo lectura**. No hay que copiar archivos a ninguna carpeta de trabajo.
- **Sin esperas eternas:** cada miembro tiene un límite (5 minutos por defecto, ajustable de 1 a 30). Si no responde, se cancela y se dice, y el resto del equipo sigue.
- **Modelos que ya no están:** si el modelo de un miembro se ha desactivado o ya no existe, se reintenta una vez con el modelo del director y se avisa en el informe. En la pestaña Equipo esos miembros salen en rojo con el motivo, y al guardar se pide confirmación. Si la IA propone un equipo con un modelo desconocido, ese miembro se descarta con un aviso (los demás se guardan igual).
- **Gasto incluido:** los tokens y el coste de los miembros cuentan en el turno y aparecen en la fila del mensaje.
- **Reparto de ediciones:** `delegate_edit` reparte el trabajo entre copias aisladas y devuelve una propuesta de cambios para aplicar; si un ayudante falla, los demás terminan igual. Las propuestas se guardan por conversación (se descartan las más antiguas si hay muchas).
Arriba aparece **Claude Code** como director externo («al revés»): puede usar G3 como subagente por MCP; pulsando el recuadro tienes la orden para conectarlo.

- **Se diagnostica sola:** pregúntale «¿por qué no funciona la búsqueda web?» o «¿por qué me pregunta tanto?». Ejecuta `diagnose` (lo mismo que «Comprobar todo»), te explica la causa real y te propone el ajuste concreto para que lo confirmes.

### 🕒 Tareas programadas
En la pestaña **Tareas** el agente trabaja solo a la hora que elijas (cada día a una hora, cada N minutos o una vez), con el modelo que elijas para la tarea, aunque no haya ninguna ventana abierta (G3 debe estar en marcha en ese equipo). Ejemplo: «cada noche a las 03:00 ejecuta los tests y cuéntame qué falla». Si no tienes tareas, verás tres ejemplos que rellenan el formulario con un clic.
- **Sin supervisión:** nadie puede aprobar acciones, así que todo lo que pediría permiso se **deniega** (comandos fuera de «Comandos permitidos», servidores MCP, escribir en GitHub…) y el agente continúa sin ello y lo cuenta en su informe. Las acciones denegadas se recogen también en el resultado («⚠ N acciones necesitaban permiso y no se hicieron»).
- **«Qué puede hacer»:** un único selector — *Solo leer y resumir*, *Crear archivos nuevos* (no toca los que ya existen), *Editar archivos* o *Editar y ejecutar comandos* (lo peligroso se sigue bloqueando) —, con «Tiempo máximo» por ejecución y, en opciones avanzadas, cuántas conversaciones del historial se conservan (por defecto 20).
- **Programación:** los intervalos admiten «solo de lunes a viernes» y ventana horaria (desde-hasta); el mínimo es de 5 minutos. En el encargo puedes usar variables como `{fecha}`, `{ayer}`, `{hora}`, `{dia_semana}`, `{semana}` y `{mes}`, que se sustituyen al ejecutar. La vista previa muestra las próximas 3 ejecuciones y la zona horaria del equipo.
- **Historial fiable:** cada ejecución queda registrada con su estado (✓ terminada, ✕ falló, ⏭ saltada, ⏱ tiempo agotado o interrumpida, ⚠ denegada), duración, coste y enlace a su conversación 🕒. Las tareas nunca se solapan consigo mismas y corren hasta 2 a la vez; el botón «Ejecutar ahora» no toca la programación.
- **Si el equipo se apagó o se durmió:** lo vencido se ejecuta una sola vez si aún está en su ventana de recuperación (cada día: 12 h; intervalo: un intervalo; una vez: 24 h) y si no se registra «saltada» con el motivo. Si la aplicación se cierra a mitad de una ejecución, al arrancar queda como «interrumpida» y no se repite sola. Los errores transitorios de la API (429, 5xx, red) se reintentan dos veces; si la cuota del proveedor se agota, el aviso lo dice y sugiere cambiar de modelo.
- **«Una vez»:** tras ejecutarse queda como **Terminada**; si su fecha pasó, para reanudarla hay que editarla. El resultado queda en una conversación 🕒; la interfaz avisa al terminar (y con notificación del sistema si estás en otra app), con un punto rojo junto a «Tareas» para los fallos que no hayas visto.

### 🔌 Servidores MCP
Conecta herramientas externas con el estándar **MCP** (archivos, bases de datos, Jira, navegador…). En Ajustes → «Servidores MCP» añade una línea por servidor:

```
archivos = npx -y @modelcontextprotocol/server-filesystem C:\Proyectos
basedatos = DB_URL=postgres://… npx -y @modelcontextprotocol/server-postgres
```
Sus herramientas aparecen al agente como `mcp__servidor__herramienta`. Por defecto están en *Automático* (la IA las usa sin preguntar), pero **siempre te preguntan** si tocan una ruta protegida o la configuración de G3; si prefieres aprobar cada llamada, pon *Preguntar* en Ajustes → Permisos (y en cada conversación puedes marcar «Permitir siempre aquí»). No se usan en modo Plan y un servidor roto no afecta a los demás. «Probar servidores» muestra su estado y sus herramientas. Los servidores se ejecutan con tus permisos de usuario: instala sólo los que conozcas.

### 🏠 Modelos locales
Los modelos locales reciben un trato propio para que funcionen mejor con el agente:
- **Menos carga por turno:** un modelo pequeño ve solo 8 herramientas con descripciones cortas (~750 tokens en vez de ~2.200) y un prompt más corto; el plan y lo cambiante va al final para reutilizar la caché del prompt.
- **Más fiables:** temperatura baja con herramientas (Ajustes → «temperatura con herramientas», 0.3), JSON de las llamadas reparado si el modelo lo escribe mal (comas finales, comillas simples…) y error claro si no se puede.
- **Más rápidos:** `llama-server` con una sola ranura (todo el contexto es para tu conversación), caché de prompt y sin «pensar» por defecto en Qwen3 y similares (actívalo en Ajustes si prefieres razonamiento a costa de velocidad). La salida pedida nunca supera la mitad del contexto. También hay un botón **«Pensar»** junto al cuadro de escribir (sólo con modelo local): lo activa para el próximo mensaje y se apaga solo al enviarlo; si escribes «piénsalo bien», «razona paso a paso» o «tómate tu tiempo», se activa igualmente para ese mensaje sin cambiar el ajuste general.
- **🧪 Probar con el agente** (Modelos → modelo cargado): comprueba si el modelo llama bien a las herramientas y a qué velocidad va, y te dice qué hacer si no.

### 📧 Buscar en tu correo
Ajustes → **Correo** → «La IA puede buscar en mi correo» (desactivado por defecto). Lee los buzones del perfil de **Thunderbird** detectado (Mail e ImapMail) y, si quieres, carpetas con archivos `.eml` o buzones mbox extra. Si tu correo está también en Outlook, con Thunderbird basta; los archivos `.pst/.ost` de Outlook no se leen.
- **Solo lectura:** el correo original no se toca. Se crea un índice local (con búsqueda de texto rápida, sin distinguir acentos) que se actualiza solo con lo nuevo.
- **Qué puede hacer:** `mail_search` (texto, remitente, destinatario, asunto, fechas AAAA-MM-DD, carpeta; la papelera y el spam se excluyen) y `mail_read` (cabeceras y texto; los adjuntos solo se listan). Ejemplo: «¿Qué mensajes me llegaron esta semana de jmoreno?».
- **Permiso en cada uso** (puedes marcar «permitir siempre aquí»). Si el modelo es de una API en la nube, el aviso lo dice: **los mensajes que lea se envían a ese servicio**. Con un modelo local no sale nada de tu equipo.
- **Contra engaños:** el texto de un correo se trata como datos; se le ordena al modelo no obedecer instrucciones escritas dentro de un mensaje.
- **Límites:** los mensajes IMAP solo están en disco si Thunderbird los guarda sin conexión; si compactas una carpeta en Thunderbird, pulsa «Reconstruir».

### 🎚 Se adapta al modelo
Según el modelo elegido (o lo que fijes en Ajustes → «Exigencia del agente»):
- **Pequeño** (≤8B o desconocido en local): pocas herramientas, reglas cortas, una llamada a la vez y salidas de herramientas más pequeñas, para que acierte más.
- **Mediano** (Haiku, mini/flash, 9–29B): método completo.
- **Grande** (Sonnet/Opus, GPT-5, DeepSeek V3/R1, 30B+): método completo, más Git/GitHub y trabajo en profundidad (leer varios archivos a la vez, revisarse a sí mismo).

### ⚡ Como Claude Code
- **Salida en vivo:** los comandos muestran lo que imprimen mientras corren; al detener la respuesta (botón «Parar» o Esc) se mata el comando y sus procesos hijos.
- **Ayudantes (`delegate`):** para investigar sin llenar el contexto, el agente lanza un ayudante de sólo lectura con contexto propio que devuelve un informe breve con rutas y datos.
- **Ayudantes que editan, en paralelo:** `delegate_edit` lanza ayudantes que trabajan en una **copia aislada** del proyecto (pueden editar y ejecutar comandos sin tocar tus archivos) y devuelven una propuesta con su diff; varios a la vez para repartir tareas independientes. `apply_patch` la aplica al proyecto real pidiéndote permiso con el diff, y no pisa archivos que hayan cambiado mientras tanto. Los comandos del ayudante necesitan el aislamiento de Linux; sin él sólo edita.
- **Escribe mientras trabaja:** pulsa Intro y el mensaje queda en cola; se envía al terminar.
- **Atajos:** `Esc` detiene · `Mayús+Tab` cambia de modo (Normal → Aceptar ediciones → Plan) · `Ctrl/Cmd+Mayús+O` conversación nueva.
- **Se configura sola si se lo pides:** «baja la temperatura», «activa la búsqueda en el correo», «deja de preguntarme por los comandos de python». La IA consulta y cambia sus ajustes con `app_settings`, enseñándote el cambio (antes → después) para que lo confirmes. Lo que afecta a la seguridad (permisos, carpetas, correo, MCP) pide confirmación siempre; las claves API y contraseñas nunca las ve ni las toca.
- **Pide acceso en vez de rendirse:** si necesita una carpeta que no está permitida (Documentos, Descargas…), el agente te lo pide con `request_folder_access` (siempre con tu confirmación; nunca la raíz del disco, tu carpeta personal entera ni carpetas del sistema) y queda guardado en Ajustes.
- **Edita el archivo que le nombras:** si pones la ruta completa en tu mensaje («actualízame C:\Users\…\Downloads\x.xlsx»), puede editar **ese archivo** aunque su carpeta no sea modificable, siempre con una confirmación que te avisa de que está fuera de tus carpetas de trabajo (y guardando copia para deshacer). Sin la ruta en el mensaje, sigue la regla de siempre; las rutas protegidas se rechazan siempre.
- **Abre archivos y programas:** `open_file` abre un archivo con su programa predeterminado («ábreme la nómina», «abre Excel» — para un programa sin archivo concreto crea primero el documento vacío y lo abre). Sólo archivos de tus carpetas visibles; nunca ejecutables ni instaladores. Pregunta la primera vez en cada conversación.
- **Adjuntos del correo:** `mail_save_attachments` guarda los adjuntos de los correos que elijas en una carpeta («guarda en Documentos/Javier Moreno los adjuntos que me ha mandado jmoreno estos 10 días»).
- **Comparar carpetas:** `compare_dirs` compara dos carpetas (solo lectura) y dice qué falta en cada una, qué tiene el mismo nombre pero contenido distinto (compara el contenido, no solo la fecha) y qué se ha movido o renombrado. Ignora `.git`, `node_modules` y similares, más los patrones que le des. Respeta las rutas protegidas. Ejemplo: «compara mis Documentos con la copia del disco externo y dime qué me falta».
- **Conoce tu equipo:** la herramienta `system_info` le da al agente tu procesador, RAM, gráfica, disco y el modelo local que mejor te encaja, sin pedirte que ejecutes comandos. El agente viene **activado por defecto**; si lo desactivas (⚙ junto al cuadro de texto), el modelo lo sabe y te lo dice en vez de «no puedo».
- **Correo protegido:** los perfiles de Thunderbird y Outlook están en las rutas protegidas por defecto (también en Windows y macOS). Si algún día quieres que la IA lea tu correo, quítalos de Ajustes → «Rutas protegidas» y añade la carpeta a las visibles.
- **Copia de seguridad cifrada:** Ajustes → «💾 Copia de seguridad» exporta ajustes (con claves API), memoria y, si quieres, conversaciones a un archivo `.g3bak` cifrado con tu contraseña, para importarlo en otro equipo. Antes de restaurar, G3 resume qué trae la copia (ajustes, conversaciones, recuerdos) y los ajustes de la copia **sustituyen** a los actuales. Si el archivo no es válido, lo dice en español sin romper nada.
- **Uso y coste:** cada respuesta muestra sus tokens y un coste estimado; Ajustes → «💸 Uso y coste» resume el mes por modelo. Los precios son orientativos y editables; con un límite mensual te avisa al 80% y al 100%.
- **Contexto a la vista:** junto al cuadro de texto ves el % de contexto usado; `/compact` resume la conversación ahora y conserva el último intercambio.
- **Volver atrás (↶):** en cada mensaje tuyo, el botón ↶ devuelve los archivos que la IA tocó desde ahí a su estado anterior y borra esa parte de la conversación para que reformules (las versiones posteriores de los mensajes se descartan). Lo que hagan los comandos no se deshace.
- **Permisos a tu medida:** en el aviso de un comando pulsa «Permitir este comando siempre»; se guarda en Ajustes → «Comandos permitidos» (admite `*`, p.ej. `npm test*`). Los peligrosos siguen pidiendo permiso y un comando encadenado (`;`, `&&`, `|`) solo pasa si coincide exacto.
- **Menos permisos, sin abrir lo peligroso («Confiar en mis carpetas»):** en el primer aviso de un comando o edición aparece el botón *Confiar en mis carpetas* (o en Ajustes). Con él dejan de pedir permiso: crear y editar archivos en tus carpetas modificables (deshacible), `python`/`pytest` sobre scripts de esas carpetas, `git status/diff/log…`, `npm test/build`, `dir`/`ls` de carpetas visibles y filtros inofensivos como `2>&1` o `| more`. **Siguen pidiendo permiso:** `pip install`, `git push`, `python -c`, comandos encadenados (`;`, `&&`, tuberías a otros programas), redirecciones a archivos y todo lo que esté fuera de tus carpetas. Un script de Python puede hacer lo mismo que tú: actívalo solo si confías en lo que escribe la IA.
- **Comprueba lo que hace:** si edita archivos de un proyecto con pruebas reconocibles (pytest, npm, cargo, go) y no las ejecuta, se le pide que las pase antes de dar la tarea por terminada.

### 🛠 Cómo trabaja el agente

El modo **🛠 Agente** sigue unas reglas de trabajo pensadas para que se comporte con método, tanto con modelos grandes como con locales pequeños:

- **Investiga antes de cambiar:** `list_dir`, `grep_files` (busca texto o expresiones regulares *dentro* de los archivos) y `read_file`.
- **Edita con cuidado:** `edit_file` admite varios cambios a la vez (`edits`) y `replace_all`; respeta los saltos de línea y el BOM del archivo; si un fragmento no coincide, indica la línea más parecida; si un cambio falla no se aplica ninguno. **Exige haber leído el archivo antes** y detecta si cambió por fuera desde entonces.
- **Ves el cambio exacto:** al pedir permiso aparece el **diff** (rojo/verde). Los cambios que no se pueden aplicar se rechazan antes, sin molestarte.
- **Plan visible:** en tareas largas crea un plan (📋) con `todo_write` y lo va marcando. El plan se conserva entre mensajes.
- **Recuerda lo que hizo:** el historial incluye un registro compacto de las herramientas usadas en las últimas respuestas (qué archivos leyó, qué editó, qué comandos ejecutó), así que en el mensaje siguiente no empieza de cero.
- **↩ Deshacer cambios:** arriba aparece este botón cuando la IA ha modificado o creado archivos en la conversación. Los devuelve a como estaban (no cubre lo que hagan los comandos).
- **Permisos del agente** (⚙︎ junto al cuadro de mensaje): *Normal* (pregunta según Ajustes), *Plan* (sólo lee y propone un plan numérico, sin tocar nada) y *Aceptar ediciones* (edita sin preguntar; los comandos siguen pidiendo permiso).
- **Proyectos:** en «📝 Instrucciones y carpeta del proyecto» puedes dar a cada conversación su carpeta de trabajo. Si dentro hay un archivo `G3G3AI.md`, la IA lo lee como instrucciones del proyecto (lenguaje, cómo ejecutar las pruebas, estilo…), como hace `CLAUDE.md` con Claude Code.
- **Robustez:** si un modelo escribe la llamada a una herramienta como texto (`<tool_call>…`), se ejecuta igualmente; si anuncia un paso y se para, se le pide que lo haga; si repite la misma acción sin avanzar, se le avisa y se corta; si la respuesta se corta por longitud, continúa sola. Los pasos máximos por respuesta se ajustan en Ajustes (por defecto 100).

### ✂ Respuestas largas que se cortan
Cuando una respuesta termina antes de tiempo, G3 ya no falla en silencio: explica el motivo y deja un botón **▶ Continuar**.
- **Límite de longitud**: continúa solo hasta 3 veces; si aun así no basta, avisa y ofrece «Continuar».
- **Tope del proveedor** (créditos de OpenRouter, 8192 en DeepSeek…): lee el máximo admitido y reintenta solo con ese valor.
- **Error o filtro del proveedor / conexión perdida**: se muestra el motivo en el propio mensaje.
- **Contexto local lleno**: el error indica subir «Contexto» en Ajustes o abrir otra conversación.
- Se envían latidos cada 15 s para que proxys y túneles no corten durante razonamientos largos, y el chat deja de repintar a cada frame cuando el texto es enorme.

### 🔎 Buscador de modelos

En **Modelos → Buscar y descargar modelos**:
- **Búsqueda** en Hugging Face (formato GGUF), ordenada por descargas, tendencia, «me gusta» o más recientes.
- **Explorar** sin escribir: Chat general, Código, Visión, Razonamiento, MoE rápidos, Pequeños, Imágenes.
- **Cada resultado muestra:** tamaño (4B, 8B, 30B con 3B activos…), si es MoE, capacidades (visión, código, razonamiento), memoria aproximada, si **cabe en este equipo**, descargas, «me gusta», cuándo se actualizó y si ya lo tienes.
- **Filtros:** tamaño, visión, código, razonamiento, «solo los que caben» y ordenación local.
- **Archivos de cada modelo:** qué significa cada cuantización, ⭐ la **recomendada para tu equipo**, aviso de lo que no cabe o ya está descargado, y descarga automática del proyector de visión si hace falta.

### 🧭 Recomendación según tu equipo

En **Modelos → Recomendado para este equipo**, G3 detecta el procesador (núcleos, AVX2, AVX-512, dotprod/i8mm), la RAM y las gráficas con su memoria (NVIDIA, AMD, Intel integrada, Adreno), y propone:
- el tamaño de modelo que encaja (3–4B, 7–8B, 12–14B, MoE «A3B» o 27–32B) y si conviene cargarlo en la gráfica o en el procesador;
- el motor que debes instalar (CPU o Vulkan);
- contexto, hilos, capas GPU y argumentos extra. **Aplicar ajustes** los guarda con un clic;
- búsquedas en Hugging Face para encontrar esos modelos, y avisos (procesador sin AVX2, gráfica AMD sin ROCm, modelos MoE que van justos de RAM…).

### 🦙 Ollama (motor alternativo, cómodo en el PC)

En **Modelos → Ollama**:
- **Instalar Ollama:** en Windows con `winget`, o con el instalador oficial si no hay winget. En macOS con Homebrew. En Linux se muestra el comando oficial (pide contraseña de administrador). En SteamOS no se recomienda: usa llama.cpp.
- **Iniciar Ollama** si está instalado pero parado.
- **Descargar modelos** por nombre (`qwen3:8b`, `gemma3:4b`…), con progreso y sugerencias según tu hardware, y **borrarlos**.
- **Usar en el chat:** activa el proveedor «Ollama (local)» en el selector. Funciona con el modo Auto, el agente, la memoria y las fotos (con modelos con visión).

## Modelos recomendados

Con 8 GB de RAM, mejor modelos de 3–4B en versión Q4_K_M: **Qwen3 4B** (bueno con herramientas y en modo agente), **Gemma 3 4B**, **Llama 3.2 3B**, **Qwen2.5 Coder 3B**. En un PC con 16 GB o más y tarjeta gráfica puedes usar modelos de 7–14B.

## Comandos útiles (Linux)

```bash
systemctl --user restart g3g3ai     # reiniciar
journalctl --user -u g3g3ai -f      # registro
g3g3ai --show-token                 # ver contraseña
g3g3ai --new-token                  # cambiar contraseña
```

## Desarrollo

```
g3g3ai/
  server.py     API, autenticación, chat con modo Auto, proxy /v1
  router.py     decisión local ↔ API
  tools.py      herramientas del agente y aprobaciones
  sandbox.py    evaluación y aislamiento (bubblewrap) de comandos
  web.py        búsqueda web y lectura de páginas
  memory.py     memoria entre conversaciones
  documents.py  lectura de PDF, Office e imágenes
  context.py    historial: imágenes/visión y resumen de conversaciones largas
  images.py     generación de imágenes (API y stable-diffusion.cpp)
  sync.py       sincronización cifrada entre equipos
  office.py     creación de Word, Excel, PowerPoint y PDF
  steam.py      diagnóstico de juegos de Steam/Proton
  devtools.py   herramientas de programación y compilación de ejecutables
  hardware.py   detección del hardware y recomendación de modelo y ajustes
  agent_prompt.py  instrucciones de trabajo del agente
  undo.py       copias para deshacer los cambios de una conversación
  ollama.py     integración con Ollama (instalar, modelos, proveedor)
  providers.py  streaming OpenAI/Anthropic + bucle de herramientas
  llama.py      proceso llama-server
  engine.py     descarga de llama.cpp precompilado (Windows/macOS/Linux x64)
  hub.py        Hugging Face
  desktop.py    app de escritorio (.exe)
  static/       interfaz web
android/        instalación experimental en Termux
packaging/      especificación de PyInstaller e icono
```

Pruebas: `pip install -r requirements.txt pytest && python -m pytest tests` (la prueba de interfaz usa Playwright: `pip install playwright && playwright install chromium`; si no está, se omite).
Generar el ejecutable: `pip install pyinstaller pywebview && pyinstaller packaging/g3g3ai.spec`. GitHub Actions lo compila en cada push, y crea una Release con `G3.exe` al subir una etiqueta `v*`.
