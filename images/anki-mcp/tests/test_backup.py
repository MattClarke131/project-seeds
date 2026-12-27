from datetime import UTC, datetime, timedelta

import pytest
from anki.collection import (
    Collection,
    ExportAnkiPackageOptions,
    ImportAnkiPackageOptions,
    ImportAnkiPackageRequest,
    NoteIdsLimit,
)
from anki.import_export_pb2 import ImportAnkiPackageUpdateCondition as UpdateNotes

from anki_mcp import backup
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


def test_failed_check_leaves_only_the_older_backups(tmp_path, monkeypatch):
    back_up(with_one_note, tmp_path, keep=1, now=NOW)

    def fail(package, collection):
        raise RuntimeError("bad package")

    monkeypatch.setattr(backup, "unpack", fail)
    with pytest.raises(RuntimeError, match="bad package"):
        back_up(with_one_note, tmp_path, keep=1, now=NOW + timedelta(days=1))
    assert [p.name[11:21] for p in tmp_path.iterdir()] == ["2026-12-18"]


def with_media(files):
    def download(col):
        for name, data in files.items():
            col.media.write_data(name, data)

    return download


def test_media_is_saved_when_asked(tmp_path):
    package = back_up(with_one_note, tmp_path / "monthly", keep=1, now=NOW, download_media=with_media({"a.jpg": b"img"}))
    unpack(package, tmp_path / "restored.anki2")
    assert (tmp_path / "restored.media" / "a.jpg").read_bytes() == b"img"


def test_missing_media_leaves_older_backups_alone(tmp_path):
    back_up(with_one_note, tmp_path, keep=1, now=NOW, download_media=with_media({"a.jpg": b"img"}))
    with pytest.raises(BackupFailed, match="no media"):
        back_up(with_one_note, tmp_path, keep=1, now=NOW + timedelta(days=1), download_media=with_media({}))
    assert [p.name[11:21] for p in tmp_path.iterdir()] == ["2026-12-18"]


def test_damaged_media_fails_the_check(tmp_path, monkeypatch):
    def unpack_damaged(package, collection):
        unpack(package, collection)
        (collection.with_suffix(".media") / "a.jpg").write_bytes(b"bad")

    monkeypatch.setattr(backup, "unpack", unpack_damaged)
    with pytest.raises(BackupFailed, match="media does not match"):
        back_up(with_one_note, tmp_path, keep=1, now=NOW, download_media=with_media({"a.jpg": b"img"}))
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("damage", ["edited", "deleted"])
def test_restoring_some_notes_as_the_readme_describes(tmp_path, damage):
    normal = Collection(str(tmp_path / "normal.anki2"))
    with_one_note(normal)
    [note_id] = normal.find_notes("")
    normal.sched.set_due_date(normal.find_cards(""), "5")
    saved = tmp_path / "saved.colpkg"
    normal.export_collection_package(str(saved), include_media=False, legacy=False)
    normal.reopen()
    if damage == "edited":
        # Note times are in whole seconds, and the backup must be the older copy.
        normal.db.execute("update notes set mod = mod - 60")
        normal.export_collection_package(str(saved), include_media=False, legacy=False)
        normal.reopen()
        note = normal.get_note(note_id)
        note["Front"] = "overwritten"
        normal.update_note(note)
    else:
        normal.remove_notes([note_id])

    unpack(saved, tmp_path / "new.anki2")
    new = Collection(str(tmp_path / "new.anki2"))
    some = tmp_path / "some.apkg"
    try:
        new.export_anki_package(
            out_path=str(some), options=ExportAnkiPackageOptions(with_scheduling=True), limit=NoteIdsLimit([note_id])
        )
    finally:
        new.close()

    try:
        options = ImportAnkiPackageOptions(
            with_scheduling=True, update_notes=UpdateNotes.IMPORT_ANKI_PACKAGE_UPDATE_CONDITION_ALWAYS
        )
        normal.import_anki_package(ImportAnkiPackageRequest(package_path=str(some), options=options))
        [restored] = normal.find_notes("")
        assert normal.get_note(restored)["Front"] == "hola"
        assert [card.ivl for card in normal.get_note(restored).cards()] == [5]
    finally:
        normal.close()
