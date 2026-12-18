"""Settings read from the environment."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Login:
    username: str
    password: str = field(repr=False)


def parse_login(value: str) -> Login:
    """Parse `name:password`, the format of the sync server's SYNC_USER1."""
    username, sep, password = value.partition(":")
    if not sep or not username or not password:
        raise ConfigError("ANKI_SYNC_USER must be name:password")
    return Login(username, password)


def parse_endpoint(value: str) -> str:
    url = urlparse(value)
    if url.scheme not in ("http", "https") or not url.hostname:
        raise ConfigError("ANKI_SYNC_ENDPOINT must be an http or https URL")
    return value if value.endswith("/") else value + "/"


@dataclass(frozen=True)
class Settings:
    endpoint: str
    login: Login
    collection_dir: Path
    port: int

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "Settings":
        missing = [k for k in ("ANKI_SYNC_ENDPOINT", "ANKI_SYNC_USER") if not env.get(k)]
        if missing:
            raise ConfigError(f"Missing environment variables: {', '.join(missing)}")
        return cls(
            endpoint=parse_endpoint(env["ANKI_SYNC_ENDPOINT"]),
            login=parse_login(env["ANKI_SYNC_USER"]),
            collection_dir=Path(env.get("ANKI_COLLECTION_DIR", "/data")),
            port=int(env.get("PORT", "8080")),
        )
