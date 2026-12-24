"""A Library list damaged by a power cut is repaired instead of stopping the app."""

import json
import os

import pytest

from tests.worker_fixtures import _worker_test_job
from yt_downloader import history, private_files
from yt_downloader.history import HistoryError, load_history, save_history
from yt_downloader.library_history import LibraryHistory
from yt_downloader.qt_quick import runtime as runtime_module


def records(tmp_path, count=5):
    return [
        {
            "id": f"video{index:06d}",
            "title": f'Résumé {index} {{ [ \\ " 日本',
            "webpage_url": f"https://www.youtube.com/watch?v=video{index:06d}",
            "vodforge_output_dir": str(tmp_path / f"folder {index}"),
            "vodforge_recorded_at": "2026-12-20T00:00:00+00:00",
            "chapters": [{"title": "One", "start_time": 0, "end_time": 5}],
        }
        for index in range(count)
    ]


@pytest.fixture
def library(tmp_path):
    path = tmp_path / "history.json"
    save_history(path, records(tmp_path))
    assert len(load_history(path)) == 5
    return path


def ids(items):
    return [item["id"] for item in items]


def kept_copies(path):
    return sorted(path.parent.glob("history.damaged-*.json"))


def cut_short(raw):
    # Inside the fourth item.
    return raw[: raw.index(b"video000003") + 40]


def scrambled_middle(raw):
    at = raw.index(b"video000001")
    return raw[: at - 5] + b"\0" * 60 + raw[at + 55 :]


@pytest.mark.parametrize(
    "damage,expected",
    [
        (cut_short, [0, 1, 2]),
        (scrambled_middle, [0, 2, 3, 4]),
        (lambda raw: b"\0" * len(raw), []),
        (lambda _raw: b"", []),
        (lambda _raw: b'{"PRIVATE":', []),
        (lambda raw: raw[:-3], [0, 1, 2, 3, 4]),
    ],
)
def test_readable_items_return_and_the_damaged_file_is_kept(library, damage, expected):
    damaged = damage(library.read_bytes())
    library.write_bytes(damaged)
    owner = LibraryHistory(library)

    assert owner.load()

    assert ids(owner.download_history) == [f"video{n:06d}" for n in expected]
    assert not owner.blocked and not owner.notice
    [kept] = kept_copies(library)
    assert kept.read_bytes() == damaged
    assert kept.name in owner.repair_notice
    assert (
        f" {len(expected)} readable item" if expected else "None of it could be read"
    ) in owner.repair_notice
    assert "PRIVATE" not in owner.repair_notice
    again = LibraryHistory(library)
    assert again.load()
    assert ids(again.download_history) == ids(owner.download_history)
    assert not again.repair_notice
    assert kept_copies(library) == [kept]


@pytest.mark.parametrize(
    "raw",
    [
        b'{"schema_version": 999, "items": [',
        b'{"schema_version": 999, "items": []}',
        b'{"schema_version": 1, "items": 4}',
        b"[]",
    ],
)
def test_a_file_this_version_cannot_judge_is_left_alone(library, raw):
    library.write_bytes(raw)
    owner = LibraryHistory(library)
    assert not owner.load()
    assert owner.blocked and owner.unreadable
    assert library.read_bytes() == raw
    assert not kept_copies(library)


def test_repair_waits_for_an_unfinished_file_move(library, monkeypatch):
    raw = cut_short(library.read_bytes())
    library.write_bytes(raw)
    monkeypatch.setattr(history, "file_operations_pending", lambda _path: True)
    monkeypatch.setattr(
        "yt_downloader.library_history.file_operations_pending", lambda _path: True
    )
    owner = LibraryHistory(library)
    assert not owner.load()
    assert owner.blocked and not owner.unreadable
    assert library.read_bytes() == raw
    assert not kept_copies(library)


def test_a_failed_copy_leaves_the_damaged_file_in_place(library, monkeypatch):
    raw = cut_short(library.read_bytes())
    library.write_bytes(raw)

    def full_disk(_path, _payload):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(history, "write_private_bytes", full_disk)
    owner = LibraryHistory(library)
    assert not owner.load()
    assert owner.blocked
    assert library.read_bytes() == raw


def test_a_reader_that_cannot_tell_the_user_never_repairs(library):
    raw = cut_short(library.read_bytes())
    library.write_bytes(raw)
    with pytest.raises(HistoryError):
        load_history(library)
    assert library.read_bytes() == raw


def test_the_app_accepts_new_downloads_after_a_repair(library, monkeypatch, tmp_path):
    library.write_bytes(cut_short(library.read_bytes()))
    monkeypatch.setattr(runtime_module, "history_file_path", lambda: library)
    monkeypatch.setattr(
        runtime_module, "run_state_file_path", lambda: tmp_path / "active.json"
    )
    runtime = runtime_module.DownloadRuntime()
    started = []
    monkeypatch.setattr(runtime, "_launch", started.append)
    try:
        assert runtime.recovery_notice is None
        assert not runtime.history_recovery_required
        assert "damaged" in runtime.history_repair_notice
        assert ids(runtime.history) == ["video000000", "video000001", "video000002"]
        job = runtime.start_job(_worker_test_job(tmp_path))
        assert started == [job]
    finally:
        runtime.close()


def test_the_list_reaches_the_disk_before_it_replaces_the_old_one(
    library, monkeypatch, tmp_path
):
    order = []
    flush, replace = os.fsync, private_files.replace_file

    def flushed(descriptor):
        if os.fstat(descriptor).st_size and "replace" not in order:
            order.append("flush")
        return flush(descriptor)

    def replaced(source, destination):
        assert json.loads(source.read_text(encoding="utf-8"))["items"]
        order.append("replace")
        return replace(source, destination)

    monkeypatch.setattr(private_files.os, "fsync", flushed)
    monkeypatch.setattr(private_files, "replace_file", replaced)
    save_history(library, records(tmp_path, 2))
    assert order[:2] == ["flush", "replace"]
