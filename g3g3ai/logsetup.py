"""Registro persistente de G3G3AI: deja rastro de los fallos aunque la app se cierre.

Escribe en `DATA_DIR/g3g3ai.log` con rotación (2 MB × 3 copias) y recoge también las excepciones que
nadie captura: las del hilo principal (`sys.excepthook`) y las del bucle de asyncio.
"""
from __future__ import annotations

import asyncio
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_NAME = "g3g3ai.log"
MAX_BYTES = 2 * 1024 * 1024
BACKUPS = 3
FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"

_LOGGER = "g3g3ai"
_handler: RotatingFileHandler | None = None
_path: Path | None = None


def _remove_previous(logger: logging.Logger) -> None:
    """Quita los handlers que puso esta función (al cambiar de carpeta de datos)."""
    global _handler, _path
    for h in list(logger.handlers):
        if getattr(h, "_g3g3ai", False):
            logger.removeHandler(h)
            try:
                h.close()
            except Exception:  # noqa: BLE001  (cerrar un handler no debe impedir arrancar)
                pass
    _handler, _path = None, None


def _install_excepthook() -> None:
    def hook(exc_type, exc, tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):  # Ctrl+C no es un fallo
            sys.__excepthook__(exc_type, exc, tb)
            return
        logging.getLogger(_LOGGER).error("Excepción no capturada", exc_info=(exc_type, exc, tb))

    sys.excepthook = hook


def install_asyncio_exception_handler(loop=None) -> None:
    """Registra en el bucle las tareas que fallan sin que nadie las espere (uvicorn crea el bucle después)."""
    if loop is None:
        loop = asyncio.get_running_loop()

    def handler(_loop, context) -> None:
        exc = context.get("exception")
        message = context.get("message") or "Error no capturado en el bucle de asyncio"
        logging.getLogger(_LOGGER).error(message, exc_info=exc if isinstance(exc, BaseException) else None)

    loop.set_exception_handler(handler)


def setup_logging(data_dir: Path) -> Path:
    """Prepara el registro en `data_dir` y devuelve la ruta del archivo. Llamarla dos veces no duplica handlers."""
    global _handler, _path
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    target = data_dir / LOG_NAME

    logger = logging.getLogger(_LOGGER)
    logger.setLevel(logging.INFO)
    logger.propagate = False  # el registro propio no se mezcla con los handlers de terceros (uvicorn, pytest)
    if _handler is not None and _path == target and _handler in logger.handlers:
        return target  # ya estaba puesto: idempotente
    _remove_previous(logger)

    handler = RotatingFileHandler(target, maxBytes=MAX_BYTES, backupCount=BACKUPS, encoding="utf-8")
    handler.setFormatter(logging.Formatter(FORMAT))
    handler._g3g3ai = True  # marca para poder quitarlo si se vuelve a llamar con otra carpeta
    logger.addHandler(handler)
    _handler, _path = handler, target

    _install_excepthook()
    try:  # si ya hay bucle (pruebas, arranque dentro de asyncio), se instala ahora
        install_asyncio_exception_handler()
    except RuntimeError:
        pass  # uvicorn crea el bucle más tarde; el servidor lo instala al arrancar (ver lifespan)
    logger.info("Registro iniciado en %s", target)
    return target
