import logging

from app.core.config import settings

logger = logging.getLogger(__name__)


def generate_key() -> str:
    from cryptography.fernet import Fernet

    return Fernet.generate_key().decode()


class Crypto:
    def __init__(self, key: str = ""):
        self._fernet = None
        if not key:
            logger.warning("no encryption key configured, reversible mappings will be stored in plaintext")
            return
        try:
            from cryptography.fernet import Fernet

            self._fernet = Fernet(key.encode())
        except Exception as exc:
            logger.warning("cryptography unavailable, reversible mappings will be stored in plaintext: %s", exc)

    @property
    def enabled(self) -> bool:
        return self._fernet is not None

    def encrypt(self, plaintext: str) -> bytes:
        if self._fernet is None:
            raise RuntimeError("encryption disabled: set PSEUDO_ENCRYPTION_KEY")
        return self._fernet.encrypt(plaintext.encode())

    def decrypt(self, token: bytes) -> str:
        if self._fernet is None:
            return token.decode()
        try:
            return self._fernet.decrypt(token).decode()
        except Exception:
            return token.decode()


crypto = Crypto(settings.encryption_key)
