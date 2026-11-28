# Estado del proyecto

Rama de trabajo: `pulido-csrf-y-tests`, creada desde la rama por defecto `ccr-0ee08766-rvyi3x` (versión 0.45.0).
La rama `android-remoto-macos` quedó obsoleta: duplicaba en local lo que ya está fusionado en la rama por defecto.

## Tanda del 28/11/2026 — seguridad de acceso y medidor de contexto

### 1. Cualquier web podía mandar órdenes a G3G3AI (CSRF) — corregido

`localhost_without_token` daba por buena cualquier petición desde `127.0.0.1` sin mirar de dónde venía. Una página
abierta en el navegador puede hacer un `POST` a `localhost` (un formulario `multipart` ni siquiera dispara CORS), así
que podía escribir archivos o mandar mensajes sin contraseña.

- `server.py`: nuevo `cross_site()` en el middleware. En peticiones que no son `GET/HEAD/OPTIONS` se compara `Origin`
  con el `Host` (y con `X-Forwarded-Host`, para un proxy inverso legítimo). `Origin: null` (iframe, `file://`) se
  bloquea. Si no hay `Origin`, se mira `Sec-Fetch-Site`. Responde 403 sin tocar la ruta.
- No afecta a: `curl`, Claude Code (MCP), la app Android (puente nativo), el WebView de la app (va por `http://IP`).
- Los `GET` no se filtran: leer no cambia nada.

### 2. Un túnel saltaba la contraseña — corregido

Detrás de un túnel o proxy inverso **todas** las peticiones llegan desde `127.0.0.1`, así que el modo sin contraseña
se aplicaba a cualquiera de internet. Ahora `authorized()` exige además que el `Host` sea el de este equipo
(`is_local_host()`), y lo mismo para `is_local` en `/api/status` (que entregaba el token completo), `/api/shutdown` y
`/api/files/open`.

### 3. El medidor de contexto mentía — corregido

`context.py::usage()` sumaba `max_tokens` (8192) al presupuesto y usaba un overhead fijo de 1800 tokens. Resultado
medido: decía «2310 de 10854» justo en el turno en que el builder resumía por no caber.

- Ya no se suma `max_tokens` al presupuesto (la respuesta local ya se descuenta en `budget()`).
- `usage()` acepta el prompt de sistema real; los endpoints `/context` y `/compact` lo construyen con la misma
  función que el chat (`compose_system()`), así que el indicador mide lo que de verdad se envía.

### 4. Lista de funciones recortada en contextos pequeños — nuevo

`APP_FEATURES` son ~592 tokens en todos los chats. Con un contexto de 4096 es una cuarta parte del presupuesto antes
de escribir nada y provoca resúmenes prematuros. `features_for()` usa `APP_FEATURES_SHORT` (~163 tokens): sólo en
modelo local con contexto menor de 8192.

### 5. Pruebas

- Nuevas: `test_cross_site_post_is_rejected` y `test_tunnel_cannot_skip_password` (servidor uvicorn real en
  127.0.0.1: el `TestClient` simula el cliente `testclient`, no una IP).
- `test_attach_file_and_open_from_this_pc`: ahora manda `Host: 127.0.0.1` y comprueba que por un túnel no se abre.
- `test_cut_off_reasons...`: el fake sólo devolvía el error de créditos con `max_tokens > 4096`, que a local ya nunca
  se le pide; el umbral baja a 256 para que la prueba vuelva a probar el reintento.
- `test_qr_encodes...`: `cv2`/`numpy` no están en `requirements.txt`; con `importorskip` se omite en vez de fallar.
- `test_context_meter_and_compact`: usa 16384 de contexto (con 4096 el prompt real ya no cabe, y eso es correcto).

**Resultado: 132 pasan, 12 omitidas, 0 fallos** (`pytest tests --ignore=tests/test_ui.py`, ~4 min).

## Pendiente / ideas siguientes

- Límite de intentos en `/api/login` (fuerza bruta desde la LAN) y tope de tamaño en `/api/files/upload`.
- Verificar el hash de los GGUF que descarga `hub.py` (el updater ya lo hace).
- Registro persistente: sólo `updater.py` usa `logging`; un fallo real no deja rastro.
- La carpeta `undo/` crece sin límite hasta borrar la conversación (hasta 25 MB por archivo).
- macOS: la `.app` va firmada ad hoc; Gatekeeper la bloqueará salvo `xattr -dr com.apple.quarantine` documentado.
- Reiniciar el servicio tras cambiar de rama: la app instalada (`C:\Programas\G3G3AI`) va por su cuenta.

## Cómo revertir esta tanda

    git checkout ccr-0ee08766-rvyi3x      # volver a la rama por defecto
    # o, si ya está fusionada:
    git revert <commit de esta tanda>

Los cambios están sólo en `g3g3ai/server.py`, `g3g3ai/context.py`, `tests/test_app.py` y
`tests/fake_llama_server.py`; ningún archivo fuera del repo se ha tocado.
