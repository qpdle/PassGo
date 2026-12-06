import hashlib
import secrets

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings

from config.api import ApiError


def ticket_cipher(version):
    try:
        key = settings.TICKET_ENCRYPTION_KEYS[version]
        if not isinstance(version, str) or not 1 <= len(version) <= 32:
            raise ValueError
        return Fernet(key)
    except (KeyError, ValueError, TypeError):
        raise ApiError(
            "ticket_key_unavailable",
            "Билеты временно недоступны. Обратитесь к организатору.",
            503,
        )


def new_ticket_data():
    version = settings.TICKET_ACTIVE_KEY
    cipher = ticket_cipher(version)
    token = secrets.token_urlsafe(32)
    return {
        "token_digest": hashlib.sha256(token.encode()).hexdigest(),
        "token_ciphertext": cipher.encrypt(token.encode()).decode(),
        "token_key_version": version,
    }


def read_ticket_token(ticket):
    try:
        token = (
            ticket_cipher(ticket.token_key_version)
            .decrypt(ticket.token_ciphertext.encode())
            .decode()
        )
        if not secrets.compare_digest(
            hashlib.sha256(token.encode()).hexdigest(), ticket.token_digest
        ):
            raise InvalidToken
        return token
    except (InvalidToken, UnicodeError, AttributeError):
        raise ApiError(
            "ticket_key_unavailable",
            "Не удалось открыть билет. Обратитесь к организатору.",
            503,
        )
