# Handoff — registro de sesiones

Fuente compartida entre OpenCode y Claude. Cada sesión de trabajo deja aquí un resumen:
qué se cambió, por qué, qué queda pendiente y cómo verificarlo. El detalle fino está en
los commits y los PRs; esto es el mapa para que cualquiera de los dos agentes retome
el hilo sin leer la transcripción.

## Convención

- Al terminar cada sesión: añadir una entrada nueva arriba con fecha, quién y resumen.
- Enlazar commits/PRs cuando existan.
- No pegar secretos ni transcripciones completas. Si hace falta el detalle crudo,
  exportar la sesión con `opencode session export <id> --sanitize`.

---

## 2026-11-21 · OpenCode — sesión inicial

**Objetivo:** integrar el trabajo de OpenCode en G3G3AI de la misma forma que Claude,
con todo centralizado en OpenCode y con Claude como director del proyecto.

**Hecho:**

- Instalados Git 2.56.1, GitHub CLI 2.105.0 y Tailscale 1.104.7 (winget).
- `C:\Github\G3G3AI-ccr-0ee08766-rvyi3x` convertido de ZIP a clon real:
  `origin` → `https://github.com/varelacambon15/G3G3AI.git`, rama por defecto
  `ccr-0ee08766-rvyi3x` en seguimiento, HEAD en `60b4d9a`.
- Rama de trabajo nueva: `feat/opencode-integration`.
- Añadidos `AGENTS.md` (instrucciones del proyecto), `CLAUDE.md` (puntero para Claude
  Code) y `opencode.json` (permisos: pedir confirmación en `git push` y `winget install`).
- `Guia_OpenCode.pdf` queda sin trackear a propósito (no forma parte del repo).
- PC unido a Tailscale como `pc-a` → `100.79.12.46` (G3G3AI quedará accesible en
  `http://100.79.12.46:8800` desde cualquier dispositivo de la misma cuenta).

**Fase 0 completada — PR #1 (seguridad):** https://github.com/varelacambon15/G3G3AI/pull/1

- `server.py`: el bypass de «localhost sin contraseña» exige además Host local (cierra
  el DNS rebinding); `/api/status` no filtra el token y `/api/shutdown` se limita al
  equipo con Host local.
- `server.py`: `/api/files/write` escribe solo en `write_roots`.
- `files.py`: `grep` resuelve el symlink antes de comprobar `blocked_paths`.
- 3 tests nuevos; verificado con `python -m pytest -q tests` → 77 pasan, 5 omitidos,
  2 fallan. Los 2 fallos son **preexistentes** (fallan igual en `60b4d9a`; Python 3.14
  frente al 3.12 de la CI).
- Filosofía de producto añadida a `AGENTS.md`: sencilla de entender y de usar, pero
  extremadamente completa.

**En curso — Fase 1: panel de OpenCode dentro de G3G3AI.**

- Diseño cerrado: pestaña «OpenCode» con lista de sesiones, chat con streaming,
  permisos respondibles y botón de «web completa» (proxy de la interfaz de OpenCode),
  todo con la contraseña de G3G3AI.
- API de OpenCode ya mapeada: `session.list`, `session.create`, `session.prompt`,
  `session.message.list`, `event.subscribe` (SSE), `permission.request`,
  `session.interrupt`.

**Pendiente:**

- Fase 1 (panel) y, si convence, Fase 2 (OpenCode como herramienta del agente).
- Acceso remoto: instalar Tailscale en móvil y portátiles con la misma cuenta.
- Decidir licencia del repo (está público y sin LICENSE) y nombre de la rama por defecto.

**Cómo verificar:**

- `python -m pytest -q tests` desde la raíz del repo (venv en `.venv/`, creado con `uv`).
- Arrancar G3G3AI y abrir `http://100.79.12.46:8800` desde otro dispositivo con Tailscale.

---

## 2026-11-29 · OpenCode — Pulido de G3G3AI: CSRF, túnel y medidor de contexto (trabajo de G3G3AI integrado en el PR #1)

**Objetivo:** traer al PR #1 la tanda `pulido-csrf-y-tests` (commit `2fcbc4d`) sin duplicar la
comprobación de Host que ya tenía el PR.

**Hecho:**

- **CSRF cerrado:** `cross_site()` en el middleware `auth_mw`. En peticiones que no son
  `GET/HEAD/OPTIONS` se compara `Origin` con el `Host` (y con `X-Forwarded-Host`, para un proxy
  inverso legítimo); `Origin: null` (iframe, `file://`) se bloquea y, si no hay `Origin`, se mira
  `Sec-Fetch-Site`. Responde 403 sin tocar la ruta. No afecta a `curl`, MCP ni a la app Android.
- **Un túnel ya no salta la contraseña:** se unificó en una sola función, `local_host(request)`
  (basada en `request.url.hostname`, acepta `localhost`, `127.0.0.1` y `::1`). Se eliminó
  `is_local_host`, que además aceptaba Host vacío y el nombre del equipo (más débil frente a DNS
  rebinding). Se usa en `authorized()`, `/api/status` (token), `/api/shutdown` y `/api/files/open`
  (ahí se mantiene la excepción `testserver` del TestClient).
- **Medidor de contexto honesto:** `HistoryBuilder.usage(..., system)` mide el prompt real y ya no
  suma `max_tokens` ni usa 1800 tokens fijos; el chat, `/context` y `/compact` construyen el mismo
  prompt con `compose_system()`.
- **Lista de funciones corta:** `APP_FEATURES_SHORT` + `features_for()` para modelos locales con
  contexto menor de 8192 (la completa son ~600 tokens, una cuarta parte de un contexto de 4096).
- **Pruebas:** `test_cross_site_post_is_rejected` y `test_tunnel_cannot_skip_password` (servidor
  uvicorn real en 127.0.0.1, porque el `TestClient` simula el cliente `testclient`); el fake de
  créditos baja el umbral a 256 para que vuelva a probar el reintento; `cv2`/`numpy` con
  `pytest.importorskip`; y `test_context_meter_and_compact` carga el modelo con 16384 de contexto.
- No se toca `requirements.txt`. El contenido de `ESTADO.md` (borrado) queda resumido aquí.

**Pendiente (heredado de la tanda):**

- Límite de intentos en `/api/login` y tope de tamaño en `/api/files/upload`.
- Verificar el hash de los GGUF que descarga `hub.py`.
- Registro persistente (sólo `updater.py` usa `logging`; un fallo real no deja rastro).
- La carpeta `undo/` crece sin límite hasta borrar la conversación.

**Cómo verificar:** `python -m pytest -q tests` (0 fallos esperados). La fusión revisa sólo
`g3g3ai/server.py`, `g3g3ai/context.py`, `tests/test_app.py`, `tests/fake_llama_server.py` y este
archivo.
