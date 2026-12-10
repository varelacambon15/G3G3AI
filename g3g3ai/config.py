"""Configuración persistente de G3 (JSON en ~/.config/g3g3ai/config.json)."""
from __future__ import annotations

import copy
import json
import logging
import os
import secrets
import sys
import threading
import time
from pathlib import Path

from .agent_prompt import BASE_PROMPT, OLD_DEFAULTS
from . import personas

APP = "g3g3ai"
HOME = Path.home()
CONFIG_VERSION = 7

log = logging.getLogger("g3g3ai.config")


def _default_dirs() -> tuple[Path, Path]:
    if sys.platform == "win32":
        roaming = Path(os.environ.get("APPDATA") or HOME / "AppData" / "Roaming")
        local = Path(os.environ.get("LOCALAPPDATA") or HOME / "AppData" / "Local")
        return roaming / "G3G3AI", local / "G3G3AI"
    if sys.platform == "darwin":
        base = HOME / "Library" / "Application Support" / "G3G3AI"
        return base, base
    return HOME / ".config" / APP, HOME / ".local" / "share" / APP


_CFG, _DATA = _default_dirs()

def _es_portatil() -> bool:
    """Modo portátil: un archivo portable.txt junto al ejecutable hace que datos y ajustes
    se guarden en datos\\ al lado del programa (nada en AppData)."""
    if not getattr(sys, "frozen", False):
        return False
    return (Path(sys.executable).resolve().parent / "portable.txt").is_file()

def _modelo_incluido() -> Path | None:
    """Modelo GGUF incluido por el instalador o el zip portátil en <programa>\\modelos (sin mmproj)."""
    if not getattr(sys, "frozen", False):
        return None
    d = Path(sys.executable).resolve().parent / "modelos"
    if not d.is_dir():
        return None
    for p in sorted(d.glob("*.gguf")):
        if "mmproj" not in p.name.lower():
            return p
    return None

_PORTATIL = _es_portatil()
if _PORTATIL:                       # el portátil vive solo de lo que lleva al lado
    _CFG = _DATA = Path(sys.executable).resolve().parent / "datos"
CONFIG_DIR = Path(os.environ.get("G3G3AI_CONFIG_DIR") or _CFG)
DATA_DIR = Path(os.environ.get("G3G3AI_DATA_DIR") or _DATA)
CONFIG_FILE = CONFIG_DIR / "config.json"

MASK = "••••••••"

DEFAULTS: dict = {
    # Red: 0.0.0.0 = accesible desde otros dispositivos de la red local.
    "host": "0.0.0.0",
    "port": 8800,
    # Contraseña de acceso para móvil/portátil. Se genera en el primer arranque.
    "token": "",
    # Si es True, el propio equipo (127.0.0.1) entra sin contraseña.
    "localhost_without_token": True,
    # Modelos GGUF descargados.
    "models_dir": str(HOME / "Models"),
    # llama.cpp
    "llama_server_path": "",  # vacío = autodetectar
    "llama_port": 8801,
    "github_token": "",         # token de GitHub para la herramienta `github` (o variable GITHUB_TOKEN)
    "model_prices": [],         # «modelo = entrada, salida» ($ por millón de tokens); sobrescribe los precios orientativos
    "monthly_budget_usd": 0,    # compatible: aviso cuando el gasto estimado del mes se acerca a esta cifra (0 = sin aviso)
    "budget_monthly": 0,        # tope de gasto mensual (misma moneda que los precios); 0 = sin tope
    "provider_budgets": {},     # {id de proveedor: límite mensual en USD que se pone el usuario}
    "budget_hard_stop": False,  # al superar el tope, parar las peticiones a proveedores de pago
    "budget_notices": {},       # umbrales ya avisados: {"month": "2026-12", "done": [80, 100]}
    "budget_override_month": "",  # mes para el que el usuario decidió «seguir de todos modos»
    # Bloqueo de la app (PIN con hash scrypt + sal; nunca en claro).
    "lock_enabled": False,
    "lock_pin_hash": "",
    "lock_pin_salt": "",
    "lock_after_minutes": 0,    # bloqueo automático por inactividad (0 = nunca)
    "lock_webauthn": "",        # credencial WebAuthn (Windows Hello) serializada; vacío = sólo PIN
    "mcp_servers": [],          # «nombre = [VAR=valor] comando args»: servidores MCP (herramientas externas)
    "team": {"enabled": False, "show_claude": True, "members": []},  # equipo: director + miembros (ver team.py)
    "teams": [],
    "plugins_disabled": [],     # plugins instalados pero apagados (los plugins viven en la carpeta «plugins»)                # equipos guardados con nombre [{id, name, members}], asignables a proyectos
    "onboarded": False,         # ya se mostró (o se saltó) el asistente de primer arranque
    "mcp_default_model": "",   # modelo que usa Claude (u otro cliente MCP) al delegar en G3 sin indicar uno
    "mail_enabled": False,      # la IA puede buscar en tu correo (solo lectura, con permiso)
    "mail_auto": True,          # usar automáticamente el perfil de Thunderbird si se encuentra
    "mail_paths": [],           # carpetas o archivos extra: buzones mbox o carpetas con .eml
    "commands_trusted": False,  # ejecutar sin preguntar los comandos de desarrollo habituales (python/pytest en tus carpetas, git de lectura, npm test…)
    "command_allow": [],        # comandos que el agente puede ejecutar sin preguntar (exactos o con comodines *)
    "agent_temperature": 0.3,   # temperatura de los modelos LOCALES cuando usan herramientas (llamar herramientas pide precisión)
    "local_thinking": False,    # dejar que los modelos locales «piensen» antes de responder (más lento; mejor en problemas difíciles)
    "local_kv_q8": True,        # caché de contexto en 8 bits en modelos locales: mitad de RAM y más contexto, con una pérdida de precisión pequeña
    "agent_profile": "auto",    # auto | small | standard | full: cuánto se le exige al modelo
    # Perfiles de uso (personas): nombre, icono, modelo, instrucciones, temperatura, modo, herramientas y carpetas.
    "profiles": personas.defaults(),
    # Archivar solas las conversaciones sin actividad en N días (0 = desactivado).
    "archive_after_days": 0,
    "llama_ctx": 0,   # 0 = automático según la memoria libre y el tamaño del modelo
    "llama_threads": 0,  # 0 = automático
    "llama_gpu_layers": 0,  # >0 sólo si compilaste con Vulkan
    "llama_extra_args": "",
    "llama_idle_unload": 0,  # minutos sin usar antes de liberar el modelo (0 = nunca)
    "autoload_last_model": True,
    "last_model": "",
    # Cuántos modelos locales pueden estar cargados a la vez (1 o 2). 0 = automático: 1 si el equipo
    # tiene menos de 16 GB de RAM y 2 si tiene más. Es de este equipo: no se sincroniza.
    "local_max_loaded": 0,
    # Usar el segundo modelo cargado («ayudante») en tareas pequeñas: títulos, ventana rápida, equipo.
    # Desactivado por defecto: nunca de madrugada ni por sorpresa. No se sincroniza (depende del equipo).
    "local_helper_for_small": False,
    # Ajustes y mediciones por archivo de modelo (temperatura, contexto, tok/s medidos…). No se sincroniza:
    # los archivos y las mediciones son de este equipo. (Los ajustes por modelo se completan en el lote 20b.)
    "local_model_settings": {},
    "local_speed_tests": {},
    # Solo modelos locales: oculta y bloquea los proveedores de la nube (sí se sincroniza).
    "local_only": False,
    # Hugging Face (opcional, para modelos restringidos)
    "hf_token": "",
    # Archivos: carpetas a las que la interfaz y la IA pueden acceder.
    "file_roots": [str(HOME)],
    # Carpetas que la IA puede modificar (y únicas escribibles por sus comandos aislados).
    "write_roots": [str(HOME / "G3G3AI-trabajo")],
    # Rutas protegidas: nadie las ve desde G3 (ni la IA ni la interfaz remota).
    "blocked_paths": [],  # se rellena con default_blocked() al crear la configuración
    # Tamaño máximo de un archivo que se sube desde la interfaz o el móvil (en MB; 0 = sin límite).
    "upload_max_mb": 0,
    # Copias de «deshacer» que se conservan (DATA_DIR/undo): se borran las conversaciones más antiguas al pasar el
    # límite total o los días indicados (0 = sin límite en cada caso).
    "undo_max_mb": 0,
    "undo_max_days": 0,
    # Aislamiento de comandos (Linux: bubblewrap). "auto" = usarlo si está disponible.
    "command_sandbox": "auto",
    # Visión: modelo que describe imágenes a los modelos que no las ven ("" = el local si tiene visión)
    "vision_fallback": "",
    # Contexto máximo (tokens aprox.) que se envía a modelos por API antes de resumir lo antiguo
    "context_budget": 60000,
    # Generación de imágenes: "" (desactivada) | "local" | id de un proveedor API
    "image_provider": "",
    "image_model": "",          # p.ej. gpt-image-1, imagen-3.0-generate-002, google/gemini-2.5-flash-image
    "image_mode": "auto",       # auto | images (/images/generations) | chat (OpenRouter)
    "image_size": "1024x1024",
    "image_dir": "",            # vacío = ~/G3G3AI-imagenes
    # Música y vídeo (ver media.py): proveedor «replicate» | «fal» | «local» (sólo música) | "" (desactivado)
    "music_provider": "",
    "music_model": "",          # p. ej. meta/musicgen (Replicate) o fal-ai/stable-audio (fal.ai)
    "music_input": "",          # parámetros extra en JSON que se añaden a la petición (opcional)
    "music_dir": "",            # vacío = <carpeta de imágenes>/musica
    "music_command": "",        # música local: comando con {prompt} {output} {duration} (sin shell)
    "video_provider": "",
    "video_model": "",          # p. ej. minimax/video-01 (Replicate) o fal-ai/… (fal.ai)
    "video_input": "",
    "video_dir": "",            # vacío = <carpeta de imágenes>/videos
    "video_confirm": True,      # pedir confirmación antes de generar vídeo (suele ser caro), salvo «Control total»
    "media_timeout_min": 15,    # tiempo máximo de un trabajo de música/vídeo
    "replicate_api_key": "",
    "fal_api_key": "",
    "sd_path": "",              # ejecutable de stable-diffusion.cpp (vacío = autodetectar)
    "sd_model": "",             # modelo local de imagen (.gguf / .safetensors)
    "sd_steps": 4,              # 1-4 para modelos «turbo»; 20+ para modelos normales
    "sd_cfg": 1.0,              # 1.0 para «turbo»; ~7 para modelos normales
    "sd_max_side": 512,         # límite de tamaño en local (en equipos lentos las imágenes grandes tardan mucho)
    # Selector de modelos: favoritos (arriba) y ocultos ("proveedor::modelo")
    "model_favorites": [],
    "model_hidden": [],
    # Ollama (motor local alternativo)
    "ollama_url": "http://127.0.0.1:11434",
    # Python del entorno de compilación (vacío = el de G3 en la carpeta de datos)
    "devenv_python": "",
    # Juegos de Steam: la IA puede leer y (siempre pidiendo permiso) modificar carpetas de juegos y prefijos de Proton
    "ai_game_write": True,
    "steam_dir": "",            # vacío = autodetectar
    # Programas del PC (Blender, FFmpeg, LibreOffice…): rutas que corrige/añade el usuario a mano en
    # Ajustes → Multimedia. Son de ESTE equipo: no viajan con la sincronización de ajustes.
    "pc_apps_paths": {},        # {programa: ruta del ejecutable}; vacío = lo detectado automáticamente
    # Sincronización entre equipos
    "device_id": "",
    "sync_key": "",             # clave común en todos los equipos que se sincronizan
    # Copia en la nube (carpeta de OneDrive / Google Drive): archivo cifrado con contraseña (ver cloudsync.py)
    "cloud_dir": "",
    "cloud_password": "",       # sólo en este equipo; nunca se sincroniza ni se muestra
    "cloud_conversations": True,
    "sync_peers": [],           # [{"url": "http://192.168.1.50:8800", "name": "..."}]
    "settings_updated": 0,      # cuándo se cambiaron por última vez los ajustes comunes (compatibilidad)
    # Marca de tiempo de cada ajuste común (y «providers:<id>» de cada proveedor): permite mezclar por clave
    # al sincronizar y no perder claves API. Interno: no se edita desde la interfaz ni se envía como valor.
    "settings_stamps": {},
    # Este equipo ya recibió ajustes de otro (en la nube o por emparejamiento). Mientras sea False, al aplicar
    # ajustes remotos gana el remoto en todas las claves.
    "settings_synced": False,
    # Memoria entre conversaciones
    "memory_enabled": True,     # usar los recuerdos como contexto
    "memory_auto": True,        # la IA puede guardar recuerdos por su cuenta (se ve en el chat)
    "memory_api": True,         # enviar la memoria también a modelos por API (si no, sólo al local)
    # Búsqueda web
    "web_mode": "auto",            # auto (la IA busca cuando hace falta) | off (desactivada)
    "web_provider": "duckduckgo",  # duckduckgo | brave | tavily
    "web_api_key": "",
    # Dictado por voz (ver voice.py)
    "voice_engine": "auto",     # auto | local | cloud | browser
    "voice_language": "auto",   # auto | es | en | …
    "voice_model": "ggml-small-q5_1.bin",
    "voice_binary": "",         # ruta a whisper-cli (vacío = autodetectar)
    # Permisos del modo agente: "off" | "ask" (pide confirmación) | "auto"
    "ai_write": "auto",
    "ai_commands": "auto",
    "publish_confirm": True,    # preguntar antes de publicar fuera (git push, PR, releases, paquetes), también en Automático
    "ai_email": "ask",          # el correo es lo más privado: por defecto pide permiso
    "ai_mcp": "auto",           # herramientas MCP externas (servidores propios del usuario)
    # «Control total del equipo»: la IA lee, crea, mueve y borra archivos en cualquier carpeta y ejecuta cualquier
    # comando sin preguntar. Sólo en el chat interactivo (las tareas programadas no se ven afectadas) y con
    # salvaguardas: lo peligroso sigue bloqueado y las rutas protegidas (claves, contraseñas, correo) preguntan.
    "full_control": False,
    "agent_workdir": str(HOME / "G3G3AI-trabajo"),
    # Modo Auto: alterna entre un modelo rápido (local) y uno potente (API).
    "router_mode": "smart",  # smart | local_first | api_first
    "router_fast": "local::local",
    "router_strong": "deepseek::deepseek-chat",
    # Chat
    "default_system_prompt": BASE_PROMPT,
    # Pasos máximos (llamadas a herramientas) por respuesta del agente (0 = sin límite)
    "agent_max_steps": 100,
    "agent_auto_continue": 2,
    "temperature": 0.7,
    "max_tokens": 8192,
    "reasoning_effort": "low",  # P6: freno de razonamiento (low | medium | high | auto = sin enviar)
    # Escritorio de Windows (bandeja, atajos globales y avisos). En el resto de sistemas no hacen nada.
    "close_to_tray": True,       # cerrar la ventana la oculta en la bandeja del sistema
    "desktop_open_at_login": False,      # abrir G3 al iniciar Windows (minimizado en la bandeja)
    "desktop_notifications": True,       # avisos nativos de Windows (toasts)
    "desktop_quick_hotkey": "ctrl+alt+space",
    "desktop_actions_hotkey": "ctrl+alt+r",
    "desktop_capture_hotkey": "ctrl+alt+p",
    # Acciones del menú sobre el texto seleccionado: «Etiqueta = instrucción» (una por línea).
    "quick_actions": [
        "Corregir = Corrige la ortografía, la gramática y la puntuación del texto. Devuelve sólo el texto corregido.",
        "Mejorar redacción = Reescribe el texto para que se lea mejor, con un tono natural y claro. Devuelve sólo el texto.",
        "Más formal = Reescribe el texto con un tono más formal y profesional. Devuelve sólo el texto.",
        "Resumir = Resume el texto en pocas líneas, conservando lo importante.",
        "Traducir al inglés = Traduce el texto al inglés natural, conservando el tono. Devuelve sólo la traducción.",
        "Traducir al español = Traduce el texto al español natural, conservando el tono. Devuelve sólo la traducción.",
        "Responder a este correo = Redacta una respuesta breve, cordial y clara a este correo.",
    ],
    "desktop_tray_hint_shown": False,    # interno: ya se avisó de que la app sigue en la bandeja
    # Proveedores API externos.
    "providers": [
        {
            "id": "ollama",
            "name": "Ollama (local)",
            "type": "openai",
            "base_url": "http://127.0.0.1:11434/v1",
            "api_key": "",
            "enabled": False,
        },
        {
            "id": "deepseek",
            "name": "DeepSeek",
            "type": "openai",
            "base_url": "https://api.deepseek.com",
            "api_key": "",
            "enabled": False,
        },
        {
            "id": "openai",
            "name": "OpenAI",
            "type": "openai",
            "base_url": "https://api.openai.com/v1",
            "api_key": "",
            "enabled": False,
        },
        {
            "id": "anthropic",
            "name": "Anthropic (Claude)",
            "type": "anthropic",
            "base_url": "https://api.anthropic.com",
            "api_key": "",
            "enabled": False,
        },
        {
            "id": "openrouter",
            "name": "OpenRouter",
            "type": "openai",
            "base_url": "https://openrouter.ai/api/v1",
            "api_key": "",
            "enabled": False,
        },
        {
            "id": "gemini",
            "name": "Google Gemini",
            "type": "openai",
            "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
            "api_key": "",
            "enabled": False,
        },
        {
            "id": "groq",
            "name": "Groq",
            "type": "openai",
            "base_url": "https://api.groq.com/openai/v1",
            "api_key": "",
            "enabled": False,
        },
    ],
    "config_version": CONFIG_VERSION,
}

# Instalación con «Gemma 4 E2B» marcada (instalador o zip portátil): el modelo viene en
# <programa>\modelos, la carpeta de modelos apunta allí y el modelo se carga solo al
# abrirse por primera vez (ver lifespan en server.py).
_GGUF_INCLUIDO = _modelo_incluido()
if _GGUF_INCLUIDO:
    DEFAULTS["models_dir"] = str(_GGUF_INCLUIDO.parent)
    DEFAULTS["last_model"] = str(_GGUF_INCLUIDO)
    DEFAULTS["autoload_last_model"] = True
elif _PORTATIL:                     # portátil sin modelo incluido: lo que descargue también va a datos\
    DEFAULTS["models_dir"] = str(DATA_DIR / "modelos")

SECRET_KEYS = {"token", "hf_token", "web_api_key", "sync_key", "github_token", "cloud_password",
               "lock_pin_hash", "lock_pin_salt", "lock_webauthn",
               "replicate_api_key", "fal_api_key"}


def parse_quick_actions(items: list | None) -> list[dict]:
    """Normaliza la lista editable de «quick_actions» a [{label, prompt}]."""
    out = []
    for item in items or []:
        if isinstance(item, dict):
            label = str(item.get("label") or item.get("name") or "").strip()
            prompt = str(item.get("prompt") or item.get("instruction") or label).strip()
        else:
            text = str(item or "").strip()
            if not text:
                continue
            label, sep, prompt = text.partition("=")
            label, prompt = label.strip(), prompt.strip() if sep else text
            prompt = prompt or label
        if label and prompt:
            out.append({"label": label, "prompt": prompt})
    return out


def default_blocked() -> list[str]:
    """Secretos y datos personales que la IA nunca debería leer."""
    items = [
        "~/.ssh", "~/.gnupg", "~/.aws", "~/.azure", "~/.kube", "~/.docker", "~/.password-store",
        "~/.local/share/keyrings", "~/.mozilla", "~/.thunderbird", "~/.var/app/org.mozilla.Thunderbird", "~/.config/chromium",
        "~/.config/google-chrome", "~/.config/BraveSoftware", "~/.config/microsoft-edge",
        "~/.var/app/org.chromium.Chromium", "~/.var/app/com.google.Chrome", "~/.var/app/org.mozilla.firefox",
        "~/.var/app/com.brave.Browser", "~/.local/share/Steam/config", "~/.steam/steam/config",
        "~/.config/gh", "~/.local/share/g3g3ai/g3g3ai.db",
        str(CONFIG_DIR),
        ".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "*.kdbx", "id_rsa*", "id_ed25519*", "id_ecdsa*",
        ".netrc", ".git-credentials", ".pgpass", "credentials.json",
    ]
    if sys.platform == "win32":
        items += [
            "~/AppData/Local/Google/Chrome/User Data", "~/AppData/Local/Microsoft/Edge/User Data",
            "~/AppData/Roaming/Mozilla", "~/AppData/Roaming/Thunderbird", "~/AppData/Local/Thunderbird",
            "~/AppData/Roaming/Microsoft/Outlook", "~/AppData/Local/BraveSoftware", "~/AppData/Roaming/Microsoft/Credentials",
            "~/AppData/Local/Microsoft/Credentials", str(DATA_DIR / "g3g3ai.db"),
        ]
    if sys.platform == "darwin":
        items += ["~/Library/Thunderbird", "~/Library/Keychains", "~/Library/Application Support/Google/Chrome",
                  "~/Library/Application Support/Firefox", "~/Library/Cookies"]
    return items


class Config:
    def __init__(self, path: Path = CONFIG_FILE):
        self.path = path
        self._stored_keys: set = set()
        self._lock = threading.Lock()
        self.data: dict = copy.deepcopy(DEFAULTS)
        self.warning = ""          # aviso para la interfaz (p. ej. config.json dañado y recuperado)
        self.load()

    def _corrupt(self, error: Exception) -> None:
        """Aparta un config.json que no se puede leer y cuenta lo ocurrido (sin borrar nada del usuario)."""
        stamp = time.strftime("%Y%m%d-%H%M%S")
        dest = self.path.with_name(f"{self.path.name}.corrupt-{stamp}")
        n = 1
        while dest.exists():
            dest = self.path.with_name(f"{self.path.name}.corrupt-{stamp}-{n}")
            n += 1
        try:
            self.path.replace(dest)
            apartado = f" (guardado en {dest.name})"
        except OSError:
            apartado = ""
        log.warning("config.json no se pudo leer: %s. Se aparta%s.", error, apartado)
        self.warning = (f"El archivo de ajustes estaba dañado y no se pudo leer{apartado}. "
                        "Se ha intentado recuperar la última copia buena.")

    def load(self) -> None:
        if self.path.exists():
            try:
                stored = json.loads(self.path.read_text("utf-8"))
                self.data.update(stored)
                self._stored_keys = set(stored)
            except (OSError, json.JSONDecodeError) as e:
                self._corrupt(e)
                bak = self.path.with_name(f"{self.path.name}.bak")
                try:
                    stored = json.loads(bak.read_text("utf-8")) if bak.exists() else None
                except (OSError, json.JSONDecodeError):
                    stored = None
                if stored:
                    self.data.update(stored)
                    self._stored_keys = set(stored)
                    self.warning = ("El archivo de ajustes estaba dañado; se ha recuperado la última copia buena "
                                    f"({bak.name}). Los cambios hechos después de esa copia no están.")
                    log.warning("config.json dañado: recuperado desde %s", bak.name)
                else:
                    self.warning = "El archivo de ajustes estaba dañado y no había copia buena: se empieza de cero."
                    log.error("config.json dañado y sin copia .bak válida: se usan los valores de fábrica")
        migrated_web = False
        if "web" in self._stored_keys and "web_mode" not in self._stored_keys:
            # Ajuste antiguo equivalente (interruptor «web»): se conserva como modo automático o desactivado.
            migrated_web = True
            self.data["web_mode"] = "auto" if self.data.pop("web", True) else "off"
        changed = self._migrate() or migrated_web
        if "settings_synced" not in self._stored_keys and self.path.exists():
            # Config anterior a esta clave: una instalación ya configurada (con alguna clave API guardada) NO es
            # «equipo nuevo»; si no, al recibir ajustes del otro equipo perdería los suyos. Instalación nueva: False.
            self.data["settings_synced"] = any(
                str(p.get("api_key") or "").strip()
                for p in (self.data.get("providers") or []) if isinstance(p, dict))
            changed = True
        # Una lista vacía GUARDADA se respeta (el usuario la quitó a propósito); sólo se rellena si la clave no existe.
        if "blocked_paths" not in self._stored_keys or self.data.get("blocked_paths") is None:
            self.data["blocked_paths"] = default_blocked()
            changed = True
        if not self.data.get("token"):
            self.data["token"] = secrets.token_urlsafe(9)
            changed = True
        if changed or not self.path.exists():
            self.save()

    def _migrate(self) -> bool:
        d = self.data
        if d.get("config_version", 1) >= CONFIG_VERSION:
            return False
        if d.get("config_version", 1) < 7 and d.get("blocked_paths"):  # v7: el correo (Thunderbird/Outlook) también queda protegido
            have = set(d["blocked_paths"])
            d["blocked_paths"] = list(d["blocked_paths"]) + [b for b in default_blocked() if b not in have
                                                             and ("Thunderbird" in b or "thunderbird" in b or "Outlook" in b)]
        if d.get("llama_ctx") == 8192:  # v6: el antiguo valor por defecto pasa a ser «automático»
            d["llama_ctx"] = 0
        if d.get("default_system_prompt") in OLD_DEFAULTS:  # v5: instrucciones por defecto mejoradas
            d["default_system_prompt"] = BASE_PROMPT
        if d.get("config_version", 1) < 4:  # v4: proveedor Ollama
            have = {p.get("id") for p in d.get("providers", [])}
            if "ollama" not in have:
                d.setdefault("providers", []).insert(0, copy.deepcopy(DEFAULTS["providers"][0]))
        if "write_roots" not in self._stored_keys and d.get("agent_workdir"):
            # v3: la carpeta de trabajo del agente pasa a ser la carpeta modificable inicial
            d["write_roots"] = [d["agent_workdir"]]
        if d.get("config_version", 1) >= 2:
            d["config_version"] = CONFIG_VERSION
            return True
        if "allow_ai_file_write" in d:
            d["ai_write"] = "auto" if d.pop("allow_ai_file_write") else "off"
        have = {p.get("id") for p in d.get("providers", [])}
        for p in DEFAULTS["providers"]:
            if p["id"] not in have:
                d.setdefault("providers", []).append(copy.deepcopy(p))
        d["config_version"] = CONFIG_VERSION
        return True

    def save(self) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # Copia de la última versión buena: si un apagón deja el JSON a medias, al arrancar se recupera.
            if self.path.exists():
                try:
                    text = self.path.read_text("utf-8")
                    json.loads(text)                      # sólo se copia si es JSON válido
                    bak = self.path.with_name(f"{self.path.name}.bak")
                    bak.write_text(text, "utf-8")
                except (OSError, json.JSONDecodeError):
                    pass
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), "utf-8")
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            tmp.replace(self.path)

    def __getitem__(self, key):
        return self.data.get(key, DEFAULTS.get(key))

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value) -> None:
        from .sync import SYNC_KEYS
        before = self.sync_snapshot() if key in SYNC_KEYS else None
        self.data[key] = value
        if before is not None:
            self.touch_sync(before)
        self.save()

    # --- Vista pública (sin secretos) -------------------------------------
    def public(self) -> dict:
        out = copy.deepcopy(self.data)
        for k in SECRET_KEYS:
            if out.get(k):
                out[k] = MASK
        for p in out.get("providers", []):
            if p.get("api_key"):
                p["api_key"] = MASK
        for k in ("settings_stamps", "settings_synced", "desktop_tray_hint_shown"):
            out.pop(k, None)
        return out

    # --- Ajustes comunes: marcas por clave para sincronizar sin perder nada -------
    def sync_snapshot(self) -> dict:
        """Estado de los ajustes que viajan, para comparar después con `touch_sync`."""
        from .sync import SYNC_KEYS
        return {k: copy.deepcopy(self.data.get(k)) for k in SYNC_KEYS}

    def touch_sync(self, before: dict) -> None:
        """Marca solo lo que cambió respecto a `before` (claves y proveedores por id).

        `settings_updated` se sigue actualizando (compatibilidad con versiones antiguas). No guarda:
        el llamador hace `save()` (o usa `set()`), igual que el resto de cambios.
        """
        from .sync import SYNC_KEYS
        now = time.time()
        stamps = dict(self.data.get("settings_stamps") or {})
        changed = False
        for k in SYNC_KEYS:
            if k == "providers":
                continue
            if self.data.get(k) != before.get(k):
                stamps[k] = now
                changed = True
        old = {p.get("id"): p for p in (before.get("providers") or []) if isinstance(p, dict)}
        for p in self.data.get("providers") or []:
            pid = p.get("id")
            if pid and old.get(pid) != p:
                stamps[f"providers:{pid}"] = now
                changed = True
        if changed:
            self.data["settings_stamps"] = stamps
            self.data["settings_updated"] = now

    def update_public(self, incoming: dict) -> None:
        """Aplica cambios llegados de la interfaz, conservando secretos enmascarados."""
        allowed = set(DEFAULTS) - {"last_model", "config_version", "device_id", "settings_updated",
                                   "settings_stamps", "settings_synced", "desktop_tray_hint_shown",
                                   "lock_enabled", "lock_pin_hash", "lock_pin_salt", "lock_webauthn"}   # sólo vía /api/lock
        before = self.sync_snapshot()
        for key, value in incoming.items():
            if key not in allowed:
                continue
            if key in SECRET_KEYS and value == MASK:
                continue
            if key == "sync_peers":
                old_peers = {p.get("url"): p for p in self.data.get("sync_peers", [])}
                value = [{**old_peers.get(p.get("url"), {}), **p} for p in value if p.get("url")]
            if key == "providers":
                old = {p["id"]: p for p in self.data.get("providers", [])}
                merged = []
                for p in value:
                    p = dict(p)
                    if p.get("api_key") == MASK and p.get("id") in old:
                        p["api_key"] = old[p["id"]].get("api_key", "")
                    merged.append(p)
                value = merged
            self.data[key] = value
        self.touch_sync(before)
        self.save()

    def provider(self, pid: str) -> dict | None:
        for p in self.data.get("providers", []):
            if p.get("id") == pid:
                return p
        return None
