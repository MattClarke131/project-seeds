"""Keeps the sync key out of anything returned to a client or written to a log."""

import logging

MASK = "***"


def redact(text: str, secret: str) -> str:
    return text.replace(secret, MASK) if secret else text


class RedactingFormatter(logging.Formatter):
    """Masks the secret in formatted records, tracebacks included."""

    def __init__(self, secret: str) -> None:
        super().__init__("%(levelname)s:%(name)s:%(message)s")
        self._secret = secret

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record), self._secret)
