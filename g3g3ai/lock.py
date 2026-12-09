"""Bloqueo de la app: PIN con scrypt, espera creciente y WebAuthn (Windows Hello) en el propio equipo.

El PIN NUNCA se guarda en claro: sólo su hash scrypt y la sal. La credencial WebAuthn se guarda como
identificador + clave pública (nunca la clave privada, que se queda en el autenticador del sistema).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import struct
import time
from pathlib import Path

SCRYPT_N = 2 ** 14
SCRYPT_R = 8
SCRYPT_P = 1
MAX_FAILS = 5
LOCKOUT_SECONDS = 300


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    pad = "=" * (-len(str(text)) % 4)
    return base64.urlsafe_b64decode(str(text) + pad)


def valid_pin(pin: str) -> bool:
    return isinstance(pin, str) and len(pin) in range(4, 9) and pin.isdigit()


def hash_pin(pin: str, salt: bytes | None = None) -> tuple[str, str]:
    """Devuelve (hash_hex, sal_hex). scrypt con sal aleatoria de 16 bytes."""
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.scrypt(pin.encode("utf-8"), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=32)
    return dk.hex(), salt.hex()


def verify_pin(pin: str, digest: str, salt_hex: str) -> bool:
    try:
        salt = bytes.fromhex(salt_hex)
        calc, _ = hash_pin(pin, salt)
        return hmac.compare_digest(calc, digest)
    except (ValueError, TypeError):
        return False


class LockManager:
    """Estado en memoria del bloqueo; la configuración (hash del PIN, minutos) vive en Config."""

    def __init__(self, cfg, on_notify=None):
        self.cfg = cfg
        self.on_notify = on_notify
        self.fails = 0
        self.block_until = 0.0
        self.last_active = time.time()
        self.locked = bool(self.enabled)     # al iniciar, si está activado, arranca bloqueado
        self._challenges: dict[str, float] = {}

    # --- Estado ---------------------------------------------------------------------
    @property
    def enabled(self) -> bool:
        return bool(self.cfg["lock_enabled"] and self.cfg["lock_pin_hash"] and self.cfg["lock_pin_salt"])

    @property
    def webauthn(self) -> bool:
        return bool(self.cfg["lock_webauthn"])

    def state(self) -> dict:
        return {"enabled": self.enabled, "locked": self.locked, "pin_set": bool(self.cfg["lock_pin_hash"]),
                "after_minutes": int(self.cfg["lock_after_minutes"] or 0),
                "webauthn": self.webauthn, "retry_after": max(0, int(self.block_until - time.time()))}

    def lock(self) -> None:
        if self.enabled:
            self.locked = True
            self.last_active = time.time()

    def touch(self) -> None:
        self.last_active = time.time()

    def maybe_auto_lock(self) -> None:
        minutes = int(self.cfg["lock_after_minutes"] or 0)
        if self.enabled and not self.locked and minutes > 0 and time.time() - self.last_active > minutes * 60:
            self.locked = True

    # --- PIN ------------------------------------------------------------------------
    def _wait(self) -> int:
        return max(0, int(self.block_until - time.time()))

    def unlock(self, pin: str) -> dict:
        """Comprueba el PIN. Devuelve {ok, error, retry_after}. Tras 5 fallos, la espera crece."""
        wait = self._wait()
        if wait:
            return {"ok": False, "retry_after": wait,
                    "error": f"Demasiados intentos. Espera {wait} s antes de volver a probar."}
        if not valid_pin(pin or ""):
            return {"ok": False, "error": "El PIN tiene de 4 a 8 dígitos."}
        if not verify_pin(pin, self.cfg["lock_pin_hash"], self.cfg["lock_pin_salt"]):
            self.fails += 1
            if self.fails >= MAX_FAILS:
                extra = self.fails - MAX_FAILS
                delay = min(3600, 10 * (2 ** extra))
                self.block_until = time.time() + delay
                return {"ok": False, "retry_after": int(delay),
                        "error": f"PIN incorrecto. Has fallado {self.fails} veces; espera {int(delay)} s."}
            return {"ok": False, "error": "PIN incorrecto.", "left": MAX_FAILS - self.fails}
        self.fails = 0
        self.block_until = 0.0
        self.locked = False
        self.touch()
        return {"ok": True}

    def set_pin(self, pin: str, after_minutes: int = 0) -> None:
        if not valid_pin(pin):
            raise ValueError("El PIN debe tener de 4 a 8 dígitos.")
        digest, salt = hash_pin(pin)
        self.cfg.data.update({"lock_enabled": True, "lock_pin_hash": digest, "lock_pin_salt": salt,
                              "lock_after_minutes": max(0, int(after_minutes or 0))})
        self.cfg.save()
        self.locked = False
        self.fails = 0
        self.block_until = 0.0
        self.touch()

    def disable(self, pin: str = "") -> bool:
        if self.enabled and pin and not verify_pin(pin, self.cfg["lock_pin_hash"], self.cfg["lock_pin_salt"]):
            return False
        self.cfg.data.update({"lock_enabled": False, "lock_pin_hash": "", "lock_pin_salt": "",
                              "lock_webauthn": ""})
        self.cfg.save()
        self.locked = False
        return True

    def reset(self) -> None:
        """Quita el bloqueo desde el propio equipo (`python -m g3g3ai --reset-lock`)."""
        self.cfg.data.update({"lock_enabled": False, "lock_pin_hash": "", "lock_pin_salt": "",
                              "lock_webauthn": "", "lock_after_minutes": 0})
        self.cfg.save()
        self.locked = False
        self.fails = 0
        self.block_until = 0.0

    # --- WebAuthn (Windows Hello / autenticador de plataforma) ----------------------
    def new_challenge(self) -> str:
        now = time.time()
        for k, t in list(self._challenges.items()):
            if t < now:
                self._challenges.pop(k, None)
        ch = _b64(secrets.token_bytes(32))
        self._challenges[ch] = now + 120
        return ch

    def consume_challenge(self, challenge: str) -> bool:
        t = self._challenges.pop(challenge, None)
        return bool(t and t >= time.time())

    def webauthn_register(self, data: dict, rp_id: str, origin: str) -> dict:
        """Guarda la credencial creada por navigator.credentials.create (attestation «none»/«packed»)."""
        try:
            resp = data["response"]
            client_data = json.loads(_unb64(resp["clientDataJSON"]).decode("utf-8"))
            if client_data.get("type") != "webauthn.create":
                return {"ok": False, "error": "Credencial no válida (tipo incorrecto)."}
            if not self.consume_challenge(client_data.get("challenge", "")):
                return {"ok": False, "error": "El reto caducó; inténtalo otra vez."}
            if _origin_host(client_data.get("origin", "")) != _origin_host(origin):
                return {"ok": False, "error": "El origen no coincide."}
            att = _cbor_decode(_unb64(resp["attestationObject"]))
            auth = _parse_auth_data(att["authData"])
            if not auth.get("credential_id") or not auth.get("cose"):
                return {"ok": False, "error": "El autenticador no devolvió una credencial."}
            if not hmac.compare_digest(auth["rp_id_hash"], hashlib.sha256(rp_id.encode()).digest()):
                return {"ok": False, "error": "El dominio del autenticador no coincide."}
            cred = {"credential_id": _b64(auth["credential_id"]), "public_key": _b64(auth["cose_raw"]),
                    "alg": auth["cose"].get(3), "created": time.time()}
            self.cfg.data["lock_webauthn"] = json.dumps(cred)
            self.cfg.save()
            return {"ok": True}
        except Exception as e:  # noqa: BLE001  (un autenticador raro no debe tumbar el servidor)
            return {"ok": False, "error": f"No se pudo guardar Windows Hello: {e}"}

    def webauthn_assert(self, data: dict, rp_id: str, origin: str) -> dict:
        """Verifica una aserción de navigator.credentials.get y desbloquea si es válida."""
        try:
            stored = json.loads(self.cfg["lock_webauthn"] or "{}")
            resp = data["response"]
            if _b64(_unb64(data.get("rawId") or data.get("id") or "")) != stored.get("credential_id"):
                return {"ok": False, "error": "Credencial desconocida."}
            client_data = json.loads(_unb64(resp["clientDataJSON"]).decode("utf-8"))
            if client_data.get("type") != "webauthn.get":
                return {"ok": False, "error": "Credencial no válida (tipo incorrecto)."}
            if not self.consume_challenge(client_data.get("challenge", "")):
                return {"ok": False, "error": "El reto caducó; inténtalo otra vez."}
            if _origin_host(client_data.get("origin", "")) != _origin_host(origin):
                return {"ok": False, "error": "El origen no coincide."}
            auth_raw = _unb64(resp["authenticatorData"])
            auth = _parse_auth_data(auth_raw)
            if not hmac.compare_digest(auth["rp_id_hash"], hashlib.sha256(rp_id.encode()).digest()):
                return {"ok": False, "error": "El dominio del autenticador no coincide."}
            if not (auth["flags"] & 0x01):
                return {"ok": False, "error": "Windows Hello no confirmó tu presencia."}
            sig = _unb64(resp["signature"])
            signed = auth_raw + hashlib.sha256(_unb64(resp["clientDataJSON"])).digest()
            if not _verify_signature(_unb64(stored["public_key"]), stored.get("alg"), signed, sig):
                return {"ok": False, "error": "La firma de Windows Hello no es válida."}
            self.locked = False
            self.fails = 0
            self.block_until = 0.0
            self.touch()
            return {"ok": True}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"No se pudo comprobar Windows Hello: {e}"}


# --- CBOR mínimo (sólo lo que usa WebAuthn) -----------------------------------------
def _cbor_decode(data: bytes):
    def dec(i: int):
        first = data[i]
        major, add = first >> 5, first & 0x1F
        i += 1
        if add < 24:
            n = add
        elif add == 24:
            n, i = data[i], i + 1
        elif add == 25:
            n, i = struct.unpack(">H", data[i:i + 2])[0], i + 2
        elif add == 26:
            n, i = struct.unpack(">I", data[i:i + 4])[0], i + 4
        elif add == 27:
            n, i = struct.unpack(">Q", data[i:i + 8])[0], i + 8
        else:
            raise ValueError("CBOR no soportado")
        if major == 0:
            return n, i
        if major == 1:
            return -1 - n, i
        if major == 2:
            return data[i:i + n], i + n
        if major == 3:
            return data[i:i + n].decode("utf-8"), i + n
        if major == 4:
            out = []
            for _ in range(n):
                v, i = dec(i)
                out.append(v)
            return out, i
        if major == 5:
            out = {}
            for _ in range(n):
                k, i = dec(i)
                v, i = dec(i)
                out[k] = v
            return out, i
        if major == 6:       # etiqueta: se ignora
            return dec(i)
        raise ValueError("CBOR no soportado")

    value, _ = dec(0)
    return value


def _parse_auth_data(raw: bytes) -> dict:
    flags = raw[32]
    out = {"rp_id_hash": raw[:32], "flags": flags, "counter": struct.unpack(">I", raw[33:37])[0]}
    rest = raw[37:]
    if flags & 0x40 and len(rest) >= 18:
        cred_len = struct.unpack(">H", rest[16:18])[0]
        out["credential_id"] = rest[18:18 + cred_len]
        cose_raw = rest[18 + cred_len:]
        out["cose_raw"] = cose_raw
        try:
            out["cose"] = _cbor_decode(cose_raw)
        except ValueError:
            out["cose"] = {}
    return out


def _origin_host(origin: str) -> str:
    return str(origin or "").split("://", 1)[-1].split("/", 1)[0].split(":")[0].lower()


def _verify_signature(cose_raw: bytes, alg, data: bytes, signature: bytes) -> bool:
    try:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
        cose = _cbor_decode(cose_raw)
        kty = cose.get(1)
        if kty == 2:      # EC2
            x, y = cose[-2], cose[-3]
            key = ec.EllipticCurvePublicNumbers(int.from_bytes(x, "big"), int.from_bytes(y, "big"),
                                                ec.SECP256R1()).public_key()
            key.verify(signature, data, ec.ECDSA(hashes.SHA256()))
            return True
        if kty == 3:      # RSA
            n, e = cose[-1], cose[-2]
            key = rsa.RSAPublicNumbers(int.from_bytes(e, "big"), int.from_bytes(n, "big")).public_key()
            key.verify(signature, data, padding.PKCS1v15(), hashes.SHA256())
            return True
    except Exception:  # noqa: BLE001
        return False
    return False
