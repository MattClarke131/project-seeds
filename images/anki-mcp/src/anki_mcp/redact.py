"""Keeps secrets out of anything returned to a client or written to a log."""

import logging

MASK = "***"


def redact(text: str, secret: str) -> str:
    return text.replace(secret, MASK) if secret else text


class RedactingFormatter(logging.Formatter):
    """Masks the secrets in formatted records, tracebacks included."""

    def __init__(self, *secrets: str) -> None:
        super().__init__("%(levelname)s:%(name)s:%(message)s")
        self._secrets = secrets

    def format(self, record: logging.LogRecord) -> str:
        text = super().format(record)
        for secret in self._secrets:
            text = redact(text, secret)
        return text
