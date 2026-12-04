from pathlib import Path

import pytest

from yt_downloader import history
from yt_downloader.history import (
    HistoryError,
    load_history,
    save_history,
    upsert_history,
)


@pytest.mark.parametrize(
    "damaged",
    [
        b"broken json",
        b'{"schema_version":999,"items":[]}',
        b'{"schema_version":1,"items":{}}',
        b"\xff",
    ],
)
def test_corruption_after_successful_load_blocks_later_history_write(tmp_path, damaged):
    path = tmp_path / "download-history.json"
    save_history(path, [])
    cached = load_history(path)
    path.write_bytes(damaged)
    with pytest.raises(HistoryError):
        save_history(path, cached)
    assert path.read_bytes() == damaged
    assert not path.with_name(f".{path.name}.tmp").exists()


def test_unreadable_existing_history_blocks_write(tmp_path, monkeypatch):
    path = tmp_path / "download-history.json"
    save_history(path, [])
    original = path.read_bytes()
    read = Path.read_text

    def denied(target, *args, **kwargs):
        if target == path:
            raise PermissionError("fictional inaccessible ledger")
        return read(target, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", denied)
    with pytest.raises(HistoryError):
        save_history(path, [])
    assert path.read_bytes() == original


def test_absent_and_valid_existing_history_allow_normal_writes(tmp_path):
    path = tmp_path / "download-history.json"
    save_history(path, [])
    save_history(path, [])
    assert load_history(path) == []


def test_full_history_accepts_updates_and_refuses_another_item(tmp_path, monkeypatch):
    path = tmp_path / "history.json"
    monkeypatch.setattr(history, "MAX_HISTORY_ITEMS", 2)
    rows = upsert_history([], {"id": "one", "title": "first"}, tmp_path)
    rows = upsert_history(rows, {"id": "two"}, tmp_path)
    save_history(path, rows)
    updated = upsert_history(rows, {"id": "one", "title": "revised"}, tmp_path)
    save_history(path, updated)
    before = path.read_bytes()
    with pytest.raises(HistoryError, match="hold 2 items"):
        upsert_history(updated, {"id": "three"}, tmp_path)
    with pytest.raises(HistoryError, match="hold 2 items"):
        save_history(path, [*updated, {"id": "three"}])
    assert path.read_bytes() == before
    assert load_history(path) == updated
    with monkeypatch.context() as small_reader:
        small_reader.setattr(history, "MAX_HISTORY_ITEMS", 1)
        with pytest.raises(HistoryError):
            save_history(path, [])
    assert path.read_bytes() == before


def test_history_admission_counts_exact_utf8_bytes(tmp_path, monkeypatch):
    path = tmp_path / "history.json"
    rows = upsert_history([], {"id": "one", "title": "映像"}, tmp_path)
    save_history(path, rows)
    original = path.read_bytes()
    monkeypatch.setattr(history, "MAX_HISTORY_FILE_BYTES", len(original))
    save_history(path, rows)
    assert load_history(path) == rows
    for changed in ("映像a", "映像録"):
        with pytest.raises(HistoryError) as failure:
            save_history(path, [{**rows[0], "title": changed}])
        assert failure.value.cause == "limit_exceeded"
        assert path.read_bytes() == original


def test_stale_library_sessions_commit_only_their_own_updates(tmp_path):
    path = tmp_path / "history.json"
    seed = upsert_history([], {"id": "seed", "title": "original"}, tmp_path)
    save_history(path, seed)
    first = upsert_history(seed, {"id": "first"}, tmp_path)
    second = upsert_history(seed, {"id": "second"}, tmp_path)
    save_history(path, first, seed)
    actual = save_history(path, second, seed)
    assert [row["id"] for row in actual] == ["second", "first", "seed"]
    assert load_history(path) == actual

    changed = upsert_history(
        actual, {"id": "seed", "title": "from first window"}, tmp_path
    )
    save_history(path, changed, actual)
    before = path.read_bytes()
    with pytest.raises(HistoryError, match="another window"):
        save_history(
            path,
            upsert_history(actual, {"id": "seed", "title": "conflict"}, tmp_path),
            actual,
        )
    assert path.read_bytes() == before
    remaining = [row for row in changed if row["id"] != "seed"]
    save_history(path, remaining, changed)
    with pytest.raises(HistoryError):
        save_history(
            path,
            upsert_history(changed, {"id": "seed", "title": "late"}, tmp_path),
            changed,
        )
    assert load_history(path) == remaining
