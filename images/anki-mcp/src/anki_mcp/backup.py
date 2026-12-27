"""The anki-backup job: save a dated package of the collection, with or without media."""

import hashlib
import os
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from anki._backend import RustBackend
from anki.collection import Collection

from anki_mcp.collection import SyncClient, SyncFailed
from anki_mcp.config import Settings


class BackupFailed(Exception):
    pass


def unpack(package: Path, collection: Path) -> None:
    """Restore a package to a collection file, the way Anki's own import does."""
    RustBackend().import_collection_package(
        col_path=str(collection),
        backup_path=str(package),
        media_folder=str(collection.with_suffix(".media")),
        media_db=str(collection.with_suffix(".media.db2")),
    )


def media_digests(folder: Path) -> dict[str, str]:
    """Each media file's name and SHA-256."""
    digests = {}
    for path in folder.iterdir():
        with path.open("rb") as file:
            digests[path.name] = hashlib.file_digest(file, "sha256").hexdigest()
    return digests


def counts(col: Collection) -> tuple[int, int]:
    return col.note_count(), col.card_count()


def back_up(
    sync: Callable[[Collection], None],
    directory: Path,
    keep: int,
    now: datetime,
    download_media: Callable[[Collection], None] | None = None,
) -> Path:
    """Save the server's collection, prove the package restores, then delete all but the newest `keep`.

    Images and audio are included only if `download_media` is given.
    """
    if keep < 1:
        raise BackupFailed("ANKI_BACKUP_KEEP must be at least 1")
    incoming = directory / ".incoming.colpkg"
    try:
        directory.mkdir(exist_ok=True)
        with TemporaryDirectory() as tmp:
            media: dict[str, str] = {}
            col = Collection(str(Path(tmp) / "collection.anki2"))
            try:
                sync(col)
                expected = counts(col)
                if expected[0] == 0:
                    # Saving this daily would push every useful backup out.
                    raise BackupFailed("The collection has no notes, so the older backups were left alone.")
                if download_media:
                    download_media(col)
                    media = media_digests(Path(col.media.dir()))
                    if not media:
                        raise BackupFailed("The collection has no media, so the older backups were left alone.")
                col.export_collection_package(str(incoming), include_media=bool(media), legacy=False)
            finally:
                col.close()

            restored_path = Path(tmp) / "restored.anki2"
            unpack(incoming, restored_path)
            restored = Collection(str(restored_path))
            try:
                if counts(restored) != expected:
                    raise BackupFailed(f"The package holds {counts(restored)} notes and cards, not {expected}.")
                if media and media_digests(Path(restored.media.dir())) != media:
                    raise BackupFailed("The package's media does not match the downloaded files.")
            finally:
                restored.close()

        package = incoming.rename(directory / f"collection-{now:%Y-%m-%dT%H%M%SZ}.colpkg")
    finally:
        # Left behind only when something failed.
        incoming.unlink(missing_ok=True)
    for old in sorted(directory.glob("collection-*.colpkg"))[:-keep]:
        old.unlink()
    return package


def main() -> None:
    settings = Settings.from_env()
    directory = Path(os.environ.get("ANKI_BACKUP_DIR", "/backup"))
    keep = int(os.environ.get("ANKI_BACKUP_KEEP", "60"))
    client = SyncClient(settings.endpoint, settings.sync_key)
    download_media = client.download_media if os.environ.get("ANKI_BACKUP_MEDIA") == "true" else None
    try:
        package = back_up(client.sync, directory, keep, datetime.now(UTC), download_media)
    except (BackupFailed, SyncFailed) as e:
        sys.exit(f"Backup failed: {e}")
    print(f"Saved {package.name} ({package.stat().st_size:,} bytes)")
