# Relevo para Opus — G3 (08/12/2026)

Documento para que **otra cuenta de Claude, con Opus,** continúe esta semana el trabajo que llevaba el director anterior (Claude Sonnet/Opus en otra cuenta que se quedó sin cuota). Es autosuficiente: léelo entero antes de tocar nada.

## 0. Primeros pasos (10 minutos)

1. Abre `C:\Github\G3G3AI-ccr-0ee08766-rvyi3x` (rama `feat/opencode-integration`).
2. **La sección 10 de este documento es la más reciente (noche del 08/12/2026) y manda sobre lo anterior.** Lee, en este orden: este documento, `CLAUDE.md`, `AGENTS.md` (fuente única de instrucciones del proyecto), la cola de `docs/HANDOFF.md` (entradas 0.48.1, 0.48.2 y 0.48.3) y `docs/ENCARGOS_G3.md` (encargos 22 a 32).
3. Comprueba el estado: `git status --short`, `git log --oneline -8`. Debe haber **solo** estos archivos sin seguimiento, que **no se commitean nunca**: `.delegaciones/`, `Guia_OpenCode.pdf`, `android/.gradle/`, `docs/ENCARGO_OPENCODE_GO.md`.
4. Lee `C:\Users\varel\.config\opencode\glm_en_uso.md` (registro de uso de GLM) antes de lanzar cualquier encargo a GLM.
5. Saluda al usuario en español, di qué vas a hacer primero y empieza por la sección 3.

## 1. Cómo se trabaja aquí

- **Tu papel:** director técnico y auditor. Diseñas, redactas encargos autocontenidos, los lanzas a los modelos de trabajo, lees el `git diff`, pasas las pruebas y publicas. El código mecánico lo escriben otros modelos; tú solo editas cosas de una o dos líneas, y lo grande cuando es un diseño que no se puede delegar.
- **Modelo y esfuerzo.** Por defecto, Sonnet con esfuerzo medio; sube a Opus con esfuerzo completo solo cuando toca diseñar un sistema que afecta a 3 o más módulos, tras dos fallos seguidos de un worker o ante decisiones difíciles de deshacer. Los encargos 30, 31 y 32 cumplen el primer caso. **Al final de cada trabajo, di qué modelo y esfuerzo usaste y por qué.**
- **Cuota:** el usuario tiene poca. No metas archivos grandes en el contexto; explora con subagentes; trabaja en lotes con resumen.
- **Idioma:** español. El mensaje final de cada turno debe entenderse solo (el usuario lo lee a veces desde el móvil).
- **Permisos concedidos por el usuario para G3:** commit, push y prereleases sin preguntar, **siempre con las pruebas en verde**. Para cualquier otra cosa (borrados masivos, `reset --hard`, instalar dependencias, secretos) sí hay que preguntar.
- **Secretos:** nunca imprimas ni toques `.env`, claves ni tokens. El usuario pega sus claves él mismo.
- **Modelos «prohibidos» por entrenar con los datos del usuario (`iceman*`, `muse-spark*`): regla RETIRADA por el usuario el 09/12/2026.** Ya no hay que evitar ningún proveedor por esa razón. Siguen vigentes las reglas de **coste** (gratuitos primero; Vercel solo `-free`; OpenRouter solo `:free`). Sentido común con los datos de terceros (por ejemplo, correos con datos personales de otras personas): mejor modelos locales.
- **Orden de uso de modelos de trabajo:** primero los gratuitos, después los de pago bajo cuota. Vercel solo con modelos terminados en `-free`; OpenRouter solo `:free`.

## 2. Estado real a las 17:00 del 08/12/2026

- **Publicadas (prereleases):** `v0.48.0-pre`, `v0.48.1-pre`, `v0.48.2-pre` y `v0.48.3-pre` (MTP para Qwen4). Enlaces: `https://github.com/varelacambon15/G3G3AI/releases/tag/<tag>`.
- **Rama:** `feat/opencode-integration`, todo subido. Los últimos commits solo añaden encargos a `docs/ENCARGOS_G3.md`.
- **Pruebas:** la batería completa da unos 590 pasan y 6 se omiten (≈30 minutos; lánzala en segundo plano). En CI hay una prueba intermitente, `test_conversacion_600_mensajes_abre_en_menos_de_un_segundo` (a veces agota el tiempo en el servidor de GitHub). Si falla solo esa, relanza el trabajo con `gh run rerun <id> --failed`.
- **Atención con los nombres:** `tests/test_lote23.py`, `test_lote24.py` y `test_lote25_mtp.py` son pruebas de los encargos de esta semana (9-12, 13-21 y 29). **No** son los «lotes» de la hoja de ruta de `docs/PLAN.md`.

## 3. Pendiente, en orden de prioridad

### 3.1 Datos que espera el usuario (no hay trabajo tuyo hasta que los dé, pero pregunta)

| Tema | Qué falta |
|---|---|
| **MTP de Qwen4** (0.48.3) | Que el usuario pulse «Acelerar con MTP» en Qwen4 y diga las dos cifras (con y sin). Si el motor no admite MTP con visión, hay que apagar «Visión» en ese modelo. |
| **DSpark de Inkling** | Si el borrador ya arranca. Si falla, el aviso de la 0.48.2 muestra lo que dijo el motor: pídeselo y diagnostica. Sospechas: memoria (contexto 131 072) o motor que no admite borrador y visión a la vez. |
| **Contexto automático** | La 0.48.2 lo hizo más prudente con gráfica integrada (la mitad de la RAM menos el modelo). Con Qwen4 puede quedar bajo (4096) y rechazar mensajes. Si pasa, afina `auto_ctx_info` en `g3g3ai/hardware.py`; mientras tanto se fija a mano en 32768. |
| **Archivado semanal de correo** | Cuando el usuario conecte el portátil con las carpetas de red: ruta raíz del archivo, ejemplo de estructura (semanal, quincenal y mensual), lista de remitentes y ejemplos de nombres de archivo (oficiales y complementos). Con eso se escribe la tarea programada (encargo 27). La herramienta ya existe: `mail_save_attachments` con `unzip`, `skip_if_in` y `routes`. |
| **Veltra** (`github.com/MrRetslav/veltra-public`) | Experimento opcional, después del MTP: probarlo a mano como proveedor «OpenAI compatible». No integrarlo en G3 salvo que gane claramente. Es un proyecto de dos semanas y su comparación con llama.cpp es poco justa (ellos usan MTP y el otro no). |

### 3.2 Diseño que te toca a ti (Opus): encargos 31, 32 y 30, en ese orden

El usuario quiere que **G3 pueda programar y relevar a Claude cuando a este se le acabe la cuota**, **sin centralizar todo en Claude**: G3 tiene modelos potentes (Claude, GLM 5.4, Nemotron 3 Ultra), baratos (GLM 5.3 Flash, DeepSeek Flash, gratuitos) y locales (Qwen4, Inkling…). Detalle completo en `docs/ENCARGOS_G3.md`:

1. **Encargo 31, git y modo «programar».** Herramientas de git propias, rama automática `g3/<tarea>`, avisos de archivos sensibles, punto de guardado antes de editar, panel «Cambios» y lectura de `AGENTS.md`/`HANDOFF.md`. Es lo que hace seguro el relevo. Hazlo primero.
2. **Encargo 32, equipo por niveles.** Potentes, baratos y locales con director intercambiable, enrutado por dificultad, escalado automático y presupuesto visible. Reutiliza `team.py`, `router.py`, `costs.py`, `subagent.py` y las herramientas `team_delegate` y `suggest_team`.
3. **Encargo 30, Claude como un proveedor más** (suscripción vía el `claude` instalado, en modo no interactivo). **Antes de programar, comprueba los términos vigentes de Anthropic** sobre usar la suscripción desde aplicaciones de terceros. Si no lo permiten, esta vía se queda en «usa tu propia instalación» y la API con clave (proveedor `anthropic`, que ya existe) no cambia.

Para cada uno: escribe un diseño corto, enséñaselo al usuario y reparte la implementación en encargos pequeños para GLM Flash.

### 3.3 Encargos pequeños para delegar (22 a 28), cuando haya hueco

Cada uno está en `docs/ENCARGOS_G3.md` con archivos, criterio y pruebas. Orden sugerido: **22** (recortar el prompt local, −400/500 tokens: mejora el primer mensaje), **23** (`manage_conversations`: borrar chats en bloque), **25** («cargar este modelo al abrir G3»), **26** (medir el tiempo de carga), **24** (abrir la foto original), **27** (plantilla del archivado de correo), **28** (buscador múltiple sin claves: DuckDuckGo, Bing, Mojeek y Wikipedia; el usuario descartó SearXNG y Docker).

### 3.4 Hoja de ruta de fondo

Está en `docs/PLAN.md` y en la memoria del proyecto: tandas B a G de modelos locales (catálogo, descarga automática del archivo n-gram de Qwen4 como `...-00002-of-00002.gguf`), después los lotes 23, 25, 26 (notas), 27 (Android, independiente), 24 y auditoría final antes de la versión estable. **Notas** (lote 26, punto 8): el usuario quiere una sección como Joplin que se alimente al decir «anota esto» en el chat, o trabajar directamente con Joplin; las dos opciones siguen abiertas. El certificado de firma lo paga el usuario.

### 3.5 Ideas sin encargo (pregunta antes de hacerlas)

- **ik_llama.cpp** como segundo motor opcional (mismo GGUF, mejor en procesador con MoE) y **OpenVINO** para la gráfica y la NPU de Intel. Se propusieron al usuario, que no ha decidido.
- **Nemotron 3.5 Bolt E4B** (~4 GB) como modelo local ligero entre LFM e Inkling; solo hay GGUF de la comunidad (TurinTech «Artemis»). **Gemma 4 12B** Q4_K_M y **Qwen3.5-9B** normal (no la versión «Heretic») como alternativas.
- **Conectar G3 a Claude Code por MCP** para que el director delegue en sus modelos: `claude mcp add --transport http g3g3ai http://127.0.0.1:8800/mcp` (añade `--header "Authorization: Bearer <token>"` si responde 401). En el equipo de desarrollo no está conectado.

## 4. Mecánica y trampas conocidas

**Lanzar un encargo a GLM** (uno solo a la vez, siempre `glm-5.3-flash`, nunca `glm-5.4` para trabajos grandes):

```bash
printf '\nG3 director · <encargo> · glm-5.3-flash · %s\n' "$(date '+%d/%m %H:%M')" >> "C:/Users/varel/.config/opencode/glm_en_uso.md"
timeout 3600 opencode run --auto --agent coder --model zai-coding-plan/glm-5.3-flash --title "<título>" --file .delegaciones/<encargo>.md "Ejecuta el encargo adjunto." < /dev/null > .delegaciones/<encargo>.log 2>&1
```

- **Cierra siempre la entrada con `< /dev/null`.** Sin eso, `opencode` se queda esperando y se pierde una hora (pasó el 08/12).
- Lánzalo con `run_in_background`; al terminar, **borra tu línea** de `glm_en_uso.md`.
- Un worker a la vez en el mismo árbol: dos escribiendo a la vez se pisan.
- Cuando acabe, lee el informe del `.log` y, de verdad, `git diff`. Los workers a veces dejan textos desactualizados o pruebas que fijaban el comportamiento antiguo: pasa la batería completa antes de publicar.
- **Preferencia del usuario (09/12/2026): cuando se renueve la cuota de OpenCode Go, usar mucho más DeepSeek de pago (`opencode-go/deepseek-v4.1-flash`) como trabajador principal**, por delante de los gratuitos (sale muy barato y rinde bastante más). Los `-free` quedan para tareas triviales o cuando la cuota se agote. Los modelos caros siguen restringidos.
- Si GLM no está disponible: `opencode-go/hy4-flash-free`, `opencode/deepseek-v4.1-flash-free` o `opencode/mimo-v2.6-flash-free`. Nemotron 3 Ultra también funciona gratis por `console-nvidia/nvidia/nemotron-3-ultra-550b-a55b` (probado).
- El modo automático puede denegar `taskkill`: para parar un trabajo en segundo plano usa `TaskStop`.

**Publicar una versión:**
1. Sube `__version__` en `g3g3ai/__init__.py` y `AppVersion` en `packaging/g3-setup.iss`.
2. Añade la entrada a `docs/HANDOFF.md` (qué cambió, por qué, cómo verificar y qué queda pendiente).
3. Pasa la batería completa: `.venv\Scripts\python -m pytest -q -p no:cacheprovider tests` (≈30 min; en segundo plano, con la salida a un archivo, que luego se lee con `tail` o `grep -a`).
4. `git add` de **archivos concretos** (nunca `git add -A`), commit, `git tag vX.Y.Z-pre`, `git push origin feat/opencode-integration vX.Y.Z-pre`.
5. El flujo «Compilar G3G3AI» de GitHub compila y publica la versión (prerelease porque la etiqueta lleva un guion), unos 20 minutos. Vigílalo con `gh run watch`.
6. **GitHub prueba en Linux.** Un `assert` que solo valga en Windows (rutas, `AppData`) debe protegerse con `sys.platform`; falló una vez por eso.

**Aviso al usuario:** cuando se pueda descargar, dale el enlace y lo principal que cambia, en lenguaje claro.

## 5. Entorno y decisiones del usuario

- **Equipo de desarrollo:** Windows 11, Git Bash y PowerShell, `.venv` en la raíz, `opencode` 2.3.2 y `gh` con sesión. **Equipo del usuario donde prueba G3:** otro portátil Windows 11 con Intel Core Ultra 5, gráfica integrada con memoria compartida, G3 instalado en `C:\Programas\G3`, motor llama.cpp build 13046 (variantes `llama-cpu` y `llama-vulkan`). Lo que ve te lo manda como capturas y zips de diagnóstico (Configuración → «Comprobar todo»).
- **Marca:** el nombre visible es «G3», icono naranja `#E2703A`; los nombres internos siguen siendo `g3g3ai`.
- **Un modelo local a la vez** y «Capas en GPU» automáticas según el motor (decisión del usuario).
- **Mediciones del usuario con Vulkan y 99 capas:** Inkling-2-Mini IQ3_S (10,6 GB) responde a ~13 tok/s y lee a ~106; Qwen4-35B-A3B IQ3_XXS ~14 tok/s; Qwen3.5-9B (versión «Heretic») 7 a 11 tok/s; LFM2.5 22 a 27 tok/s pero muy flojo (inventa fechas). **Recomendación vigente:** Inkling para el día a día, Qwen4 para lo difícil.
- **Los modelos locales fallan en cultura general** y con búsquedas de «lo último»; la 0.48.2 puso fechas en los resultados. Para datos fiables, pedirles que busquen en internet.

## 6. Riesgos y deudas pendientes (de los informes de los workers)

- Encargo 13 (parpadeo de las filas «Ejecutó…») y 12 (diseño a 380 px) están comprobados por lectura y pruebas, pero **falta una pasada visual real**.
- Encargo 18: la marca `halve_ctx` no se limpia sola salvo que el usuario fije el contexto o desactive las capas.
- Encargo 29: `--draft-max` fijo en 3; no se midió con 2 y 4 (cada valor exige recargar el motor). La compatibilidad de `--mmproj` con MTP no se sabe sin el motor real.
- `open_file` no está en `SMALL_TOOLS` de `profiles.py` (los modelos de perfil pequeño no lo ven); con «Agente: escribir archivos» en `off`, la excepción de editar por ruta no se aplica.
- `manage_conversations` (borrar chats en bloque) sigue sin hacer: es el encargo 23.
- En `show_images`, al pulsar una miniatura se abre la miniatura, no la original (encargo 24).

## 7. Al terminar cada sesión

1. Actualiza `docs/HANDOFF.md`.
2. Deja `docs/ENCARGOS_G3.md` con los encargos hechos marcados y los nuevos añadidos.
3. Dile al usuario, en lenguaje claro: qué cambió, qué verificaste, qué falta y qué modelo y esfuerzo usaste.


## 10. Actualización de la noche del 08/12/2026 (manda sobre lo anterior)

El usuario deja el trabajo **en pausa el resto de la semana** y quiere que cualquier otro modelo pueda continuar **desde GitHub**: todo lo necesario está en este repositorio (`docs/RELEVO_OPUS.md`, `docs/HANDOFF.md`, `docs/ENCARGOS_G3.md`, `AGENTS.md`, `CLAUDE.md`). No hace falta ninguna conversación previa.

### 10.1 Estado

- **Publicadas:** `v0.48.0-pre` a `v0.48.4-pre`. **`v0.48.5-pre`** se publica al terminar su batería de pruebas (≈30 min) y su compilación (≈20 min): compruébalo con `gh release list --limit 3`. Si no existe, mira `git tag --sort=-creatordate | head -3` y `gh run list --limit 3`. En la 0.48.4, el trabajo de macOS fue cancelado por GitHub (relánzalo con `gh run rerun <id> --failed`); no afecta a Windows.
- **Contenido de la 0.48.5** (detalle en `docs/HANDOFF.md`): fotos del chat bien colocadas, «Parar» que conserva lo escrito, anillo único de carga, panel de Code ajustable (Ctrl+J), etiquetas sin deformar, estado de «Libertad amplia», «Permitir siempre aquí» con Python y las plantillas de tareas (solo servidor).
- **Rama de trabajo:** `feat/opencode-integration`. Todo subido, salvo que la 0.48.5 esté a medias.

### 10.2 Encargos pendientes (todos en `docs/ENCARGOS_G3.md`)

- **Plantillas de tareas (33).** El **paso A (servidor)** está hecho y revisado. Faltan el **B** (lista siempre visible en «Tareas programadas», con «Usar» que pide los campos) y el **C** (crear, editar y «Guardar como plantilla»). Referencias: `TASK_TEMPLATES`, `renderTaskTemplates` y `applyTaskTemplate` en `g3g3ai/static/js/panels.js`. Para JavaScript en un archivo largo, mejor GLM Flash que un modelo local.
- **Hoja de ruta de Code (35)**, en 4 lotes. El usuario aún **no ha elegido el orden**; mi recomendación fue el lote 1: selector de acceso (**34**), abrir proyecto desde una URL de GitHub y detección del entorno con «Preparar entorno».
- **Git y modo programar (31)**, **equipo por niveles (32)** y **Claude como un proveedor más (30)**: diseño primero, con Opus. Orden: 31, 32, 30.
- **Varios chats a la vez (36)**, con el caso principal «uno en la nube y otro local».
- **Pequeños (22 a 28):** recortar el prompt local, `manage_conversations`, foto original, «cargar al abrir», tiempo de carga, plantilla de correo (ya cubierta por el 33) y buscador múltiple sin claves.

### 10.3 Datos que espera el usuario / que hay que pedirle

- **MTP de Qwen4:** sus cifras con y sin MTP. **Atención:** el usuario tiene un archivo aparte, `mtp-Qwen4-35B-A3B-Q4_0.gguf` (1,1 GB). El botón «Acelerar con MTP» de la 0.48.3 busca la capa **dentro** del GGUF del modelo (`nextn_predict_layers`), así que **puede no aparecer en su Qwen4**. Pregúntale si lo ve; si no, hay que adaptar `gguf_has_mtp` y `build_cmd` para usar ese archivo (mira cómo pasa llama-server el MTP separado en su `--help`).
- **DSpark de Inkling:** si ya arranca (el aviso de la 0.48.2 muestra lo que dice el motor).
- **Archivado de correo:** ruta raíz, estructura de carpetas, remitentes y ejemplos de nombres (oficiales, complementos). Hace falta el portátil con las carpetas de red.
- **Veltra** (experimento opcional) y **«Prueba lo de varios chats»**: sin hacer.

### 10.4 Cómo trabaja el usuario con modelos locales (patrón a seguir)

- Ejecuta **Qwen4 dentro de G3** (vista Code) en un **clon de su portátil** (`C:\Github\G3G3AI`) y le **pega encargos autocontenidos** (como los de `docs/ENCARGOS_G3.md`). El modelo trabaja en una rama `g3/<tarea>`, hace commit y, con confirmación del usuario, `git push -u origin g3/<tarea>`.
- **El director revisa siempre:** `git fetch origin g3/<tarea>`, `git worktree add --detach <carpeta temporal> origin/g3/<tarea>`, leer el diff, ejecutar las pruebas y probar a mano los casos raros. Luego fusiona (`git merge origin/g3/<tarea>`) y corrige lo que haga falta.
- **Resultado del primer encargo (plantillas, paso A): aprobado justo.** Bien: alcance respetado, informe honesto, pruebas que pasan. Fallos que **todos** los encargos a modelos locales deben vigilar: ignora casos que el encargo no nombra (valores por defecto, listas, el número 0), no distingue «crear» de «actualizar», y escribe textos que no usan las herramientas reales si no se le dan literalmente. **Dale siempre el texto exacto de los prompts importantes y los casos límite.**
- El clon necesita Python y un entorno virtual para ejecutar pruebas (`python -m venv .venv`, `pip install -r requirements.txt`, `pip install pytest`). Qwen instaló dependencias en el Python global; conviene pedirle que use el `.venv`.

### 10.5 Cosas del uso real que conviene saber

- Con «Libertad amplia» se protege `~/AppData`; en la 0.48.5 se exime el ejecutable de `AppData/Local/Programs`. Quien tenga una versión anterior puede cambiar la línea `~/AppData` por `~/AppData/Roaming`, `~/AppData/Local/Google` y `~/AppData/Local/Microsoft` en Configuración → Permisos → «Rutas protegidas».
- **Los miembros del equipo solo leen** (`tools`: `none`, `read` o `mail` en `g3g3ai/team.py`). Al usuario se le dieron tres textos para generar equipos con `suggest_team`: General, Código y Correo y archivo.
- Los modelos locales fallan en cultura general y en «lo último»; las búsquedas llevan fechas desde la 0.48.2. El usuario descartó Google Imágenes y SearXNG (encargo 28).
- **Recomendación vigente de modelos:** Inkling (≈13 tok/s respondiendo y ≈106 leyendo, con Vulkan) para el día a día; Qwen4 (≈17 y ≈235 tok/s, contexto 44 000) para lo difícil; LFM2.5 solo para respuestas rápidas.

### 10.6 Al continuar

1. Actualiza `docs/HANDOFF.md` al terminar cada sesión y marca en `docs/ENCARGOS_G3.md` lo hecho.
2. Di al usuario, en español y sin jerga, qué cambió, qué verificaste, qué falta y **qué modelo y esfuerzo usaste**.
3. Si el trabajo se delega, sigue el patrón de la sección 4 de este documento (GLM Flash, un trabajo a la vez, entrada cerrada con `< /dev/null`).


## 11. Plan de continuidad: qué hacer si el director se queda sin cuota (09/12/2026)

**Problema (dicho por el usuario):** si el director (Claude, con cuota de suscripción) se queda sin uso, todo se paraliza. **Objetivo:** que otro modelo tome el relevo en minutos y sin perder nada.

**Qué hace posible el relevo (ya hecho):** todo el estado está en este repositorio (`docs/RELEVO_OPUS.md`, `docs/HANDOFF.md`, `docs/ENCARGOS_G3.md`, `AGENTS.md`, `CLAUDE.md`), subido a GitHub. Ningún dato importante vive solo en una conversación.

**Directores de reserva, de más a menos recomendable:**
1. **Otra cuenta de Claude** (como esta).
2. **Una segunda suscripción de otra familia, con el programa de su fabricante** (decisión del usuario, 09/12/2026: el pago por uso de las API «quema dinero» con un director que relee contextos largos). Candidatos: Kimi Code (de 19 $/mes; en los planes nuevos, ventana móvil de 5 h sin tope semanal), ChatGPT con Codex, GLM Coding Plan. Se usa leyendo este mismo relevo, sin G3 de por medio. Comprobar siempre las condiciones del fabricante.
   - **El pago por uso (clave de API, OpenRouter) queda solo como colchón pequeño y con límite**, nunca como director de diario.
3. **GLM 5.4 con el plan de Z.ai** (cuidado con su cuota: ver `glm_en_uso.md`).
4. **Modelo local (Qwen4)** para lo ligero.

**Cómo hacerlo hoy, a mano:** en G3 (vista Code, con la carpeta del repositorio como proyecto), elegir el director de reserva y pegarle:

```
Eres el nuevo director técnico de G3. Lee docs/RELEVO_OPUS.md (la sección 10 y la 11 mandan), después CLAUDE.md, AGENTS.md y docs/HANDOFF.md. Responde en español. Antes de tocar nada, dime en 5 líneas qué estado tiene el proyecto y qué vas a hacer primero. Trabaja en una rama (g3/<tarea>), no hagas commit ni push sin que yo lo confirme, no borres nada sin avisar, y al terminar actualiza docs/HANDOFF.md y dime qué modelo y esfuerzo has usado.
```

Antes de empezar, hacer `git pull` en el clon para tener la última versión de los documentos.

**Pendiente de programar** (encargos 30, 32 y 34): el relevo **automático** dentro de G3 (detectar la cuota agotada, pasar al siguiente director de una lista, avisar y dejar anotado lo hecho), para que no haga falta ningún paso manual.
