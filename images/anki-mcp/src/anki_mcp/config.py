"""Settings read from the environment."""

import hashlib
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Login:
    """A sync account. Only test tooling holds one: the server runs on its derived key."""

    username: str
    password: str = field(repr=False)


def parse_login(value: str) -> Login:
    """Parse `name:password`, the format of the sync server's SYNC_USER1."""
    username, sep, password = value.partition(":")
    if not sep or not username or not password:
        raise ConfigError("ANKI_SYNC_USER must be name:password")
    return Login(username, password)


def derive_sync_key(login: Login) -> str:
    """The session key the sync server derives for an account: SHA-1 of `name:password`."""
    return hashlib.sha1(f"{login.username}:{login.password}".encode()).hexdigest()


def parse_sync_key(value: str) -> str:
    key = value.strip()
    if not re.fullmatch(r"[0-9a-f]{40}", key):
        raise ConfigError("ANKI_SYNC_HKEY must be 40 lowercase hex characters")
    return key


def read_mcp_token(env: Mapping[str, str] = os.environ) -> str:
    """The token MCP callers must send. Kept out of Settings because the backup job has no callers."""
    token = env.get("ANKI_MCP_TOKEN", "").strip()
    if not re.fullmatch(r"[!-~]{32,}", token):
        raise ConfigError("ANKI_MCP_TOKEN must be at least 32 printable ASCII characters, without spaces")
    return token


def parse_endpoint(value: str) -> str:
    url = urlparse(value)
    if url.scheme not in ("http", "https") or not url.hostname:
        raise ConfigError("ANKI_SYNC_ENDPOINT must be an http or https URL")
    # A login in the URL would be echoed by error messages and logs.
    if url.username or url.password:
        raise ConfigError("ANKI_SYNC_ENDPOINT must not contain a login")
    return value if value.endswith("/") else value + "/"


@dataclass(frozen=True)
class Settings:
    endpoint: str
    sync_key: str = field(repr=False)
    collection_dir: Path
    port: int
    metrics_port: int

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "Settings":
        missing = [k for k in ("ANKI_SYNC_ENDPOINT", "ANKI_SYNC_HKEY") if not env.get(k)]
        if missing:
            raise ConfigError(f"Missing environment variables: {', '.join(missing)}")
        return cls(
            endpoint=parse_endpoint(env["ANKI_SYNC_ENDPOINT"]),
            sync_key=parse_sync_key(env["ANKI_SYNC_HKEY"]),
            collection_dir=Path(env.get("ANKI_COLLECTION_DIR", "/data")),
            port=int(env.get("PORT", "8080")),
            metrics_port=int(env.get("METRICS_PORT", "9090")),
        )
