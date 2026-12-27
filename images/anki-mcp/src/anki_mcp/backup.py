"""The anki-backup job: save a dated package of the collection, without media."""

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


def counts(col: Collection) -> tuple[int, int]:
    return col.note_count(), col.card_count()


def back_up(sync: Callable[[Collection], None], directory: Path, keep: int, now: datetime) -> Path:
    """Save the server's collection, prove the package restores, then delete all but the newest `keep`."""
    if keep < 1:
        raise BackupFailed("ANKI_BACKUP_KEEP must be at least 1")
    incoming = directory / ".incoming.colpkg"
    try:
        with TemporaryDirectory() as tmp:
            col = Collection(str(Path(tmp) / "collection.anki2"))
            try:
                sync(col)
                expected = counts(col)
                if expected[0] == 0:
                    # Saving this daily would push every useful backup out.
                    raise BackupFailed("The collection has no notes, so the older backups were left alone.")
                col.export_collection_package(str(incoming), include_media=False, legacy=False)
            finally:
                col.close()

            restored_path = Path(tmp) / "restored.anki2"
            unpack(incoming, restored_path)
            restored = Collection(str(restored_path))
            try:
                if counts(restored) != expected:
                    raise BackupFailed(f"The package holds {counts(restored)} notes and cards, not {expected}.")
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
    try:
        package = back_up(SyncClient(settings.endpoint, settings.sync_key).sync, directory, keep, datetime.now(UTC))
    except (BackupFailed, SyncFailed) as e:
        sys.exit(f"Backup failed: {e}")
    print(f"Saved {package.name} ({package.stat().st_size:,} bytes)")
