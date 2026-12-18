from datetime import UTC, datetime, timedelta

import pytest
from anki.collection import Collection

from anki_mcp.backup import BackupFailed, back_up, unpack

NOW = datetime(2026, 12, 18, 5, tzinfo=UTC)


def with_one_note(col):
    note = col.new_note(col.models.by_name("Basic"))
    note["Front"] = "hola"
    col.add_note(note, col.decks.id("Spanish"))


def test_backup_restores_to_the_same_notes(tmp_path):
    package = back_up(with_one_note, tmp_path, keep=1, now=NOW)
    assert package.name == "collection-2026-12-18T050000Z.colpkg"
    unpack(package, tmp_path / "restored.anki2")
    col = Collection(str(tmp_path / "restored.anki2"))
    try:
        assert len(col.find_notes("deck:Spanish hola")) == 1
    finally:
        col.close()


def test_backup_keeps_only_the_newest(tmp_path):
    for day in range(4):
        back_up(with_one_note, tmp_path, keep=2, now=NOW + timedelta(days=day))
    assert sorted(p.name[11:21] for p in tmp_path.iterdir()) == ["2026-12-20", "2026-12-21"]


def test_empty_collection_leaves_older_backups_alone(tmp_path):
    back_up(with_one_note, tmp_path, keep=1, now=NOW)
    with pytest.raises(BackupFailed, match="no notes"):
        back_up(lambda col: None, tmp_path, keep=1, now=NOW + timedelta(days=1))
    assert [p.name[11:21] for p in tmp_path.iterdir()] == ["2026-12-18"]


def test_backup_must_keep_at_least_one(tmp_path):
    with pytest.raises(BackupFailed, match="at least 1"):
        back_up(with_one_note, tmp_path, keep=0, now=NOW)
