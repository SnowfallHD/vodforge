from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from tests.test_playlist_review import fixture_job, save_file
from yt_downloader.library_verification import verify_files


def verify(records):
    return verify_files(records, lambda: None, lambda _index, _total: None)


def test_report_preserves_selection_order_without_personal_data_or_absolute_paths(
    tmp_path,
):
    job = fixture_job(tmp_path)
    records = [save_file(job, index) for index in (3, 2, 4, 1, 5)]
    for row in records:
        row["vodforge_user_note"] = "my personal note"
        row["vodforge_user_tags"] = "personal tag"
        row["original_url"] = "https://example.com/start?token=secret"
        row["vodforge_retry_job"] = {"cookie_file": "/private/access.txt"}
        row["vodforge_encoding_summary"] = {
            "source": {"Audio language": "en-US", "Source": "personal"},
            "output": {
                "Output resolution": "1920x1080",
                "Output audio codec": "aac",
                "Output video codec": "/private/path",
            },
        }
    records[1].pop("vodforge_output_integrity")
    Path(records[2]["vodforge_output_path"]).unlink()
    Path(records[3]["vodforge_output_path"]).write_bytes(b"edited!")
    records[4].pop("vodforge_output_path")
    before = json.dumps(records, sort_keys=True)
    report = verify(records)
    assert [f.state for f in report.files] == [
        "verified",
        "measured",
        "missing",
        "changed",
        "unverified",
    ]
    assert json.dumps(records, sort_keys=True) == before
    assert report.playlist_folder == tmp_path / "Series"
    dump = tmp_path / "files.json"
    report.save(dump, "json", lambda: None)
    raw = dump.read_text(encoding="utf-8")
    assert all(
        word not in raw
        for word in [
            str(tmp_path),
            "secret",
            "private",
            "personal",
            "cookie",
            "https:",
            "owner",
        ]
    )
    files = json.loads(raw)["files"]
    assert [f["position"] for f in files] == [3, 2, 4, 1, 5]
    assert [f["order"] for f in files] == list(range(1, 6))
    assert [f["resolution"] for f in files] == ["1920x1080"] * 5
    assert all(f["audioLanguage"] == "en-US" for f in files)
    assert files[0]["sha256"] == records[0]["vodforge_output_integrity"]["sha256"]
    assert (
        "sha256" in files[1] and "sha256" not in files[2] and "sha256" not in files[3]
    )
    target = tmp_path / "session.m3u8"
    report.save(target, "m3u8", lambda: None)
    assert target.read_text(encoding="utf-8").splitlines() == [
        "#EXTM3U",
        "./Series/rec00000003.mp4",
        "./Series/rec00000002.mp4",
    ]
    assert not list(tmp_path.glob(".vfstage/*"))


@pytest.mark.parametrize(
    "name",
    ["track\nhttps_anything.mp4", "video%0d.mp4", "live#t.mp4", "url:unsafe.mp4"],
)
def test_m3u8_refuses_directives_and_ambiguous_filenames(tmp_path, name):
    row = save_file(fixture_job(tmp_path), 1)
    old = Path(row["vodforge_output_path"])
    path = old.parent / name
    try:
        old.rename(path)
    except OSError:
        pytest.skip("Filename unavailable on this platform")
    row["vodforge_output_path"] = str(path)
    target = tmp_path / "unsafe.m3u8"
    with pytest.raises(ValueError):
        verify([row]).save(target, "m3u8", lambda: None)
    assert not target.exists()


def test_save_preserves_existing_file_and_checks_stale_media(tmp_path):
    row = save_file(fixture_job(tmp_path), 1)
    report = verify([row])
    old = tmp_path / "session.json"
    old.write_bytes(b"user data")
    with pytest.raises((FileExistsError, RuntimeError)):
        report.save(old, "json", lambda: None)
    assert old.read_bytes() == b"user data"
    with pytest.raises(ValueError, match="containing"):
        report.save(tmp_path / "other" / "session.m3u8", "m3u8", lambda: None)
    Path(row["vodforge_output_path"]).write_bytes(b"new edit")
    with pytest.raises(ValueError, match="changed"):
        report.save(tmp_path / "session.m3u8", "m3u8", lambda: None)
    with pytest.raises(ValueError, match="extension"):
        report.save(tmp_path / "session.mp4", "json", lambda: None)
    assert not (tmp_path / "session.m3u8").exists()


def test_cancelled_report_publishes_nothing(tmp_path):
    row = save_file(fixture_job(tmp_path), 1)
    checks = []

    def stop():
        checks.append(1)
        if len(checks) >= 2:
            raise InterruptedError

    with pytest.raises(InterruptedError):
        verify_files([row], stop, lambda *_args: None)
    checks.clear()
    with pytest.raises(InterruptedError):
        verify([row]).save(tmp_path / "session.json", "json", stop)
    assert not (tmp_path / "session.json").exists()


@pytest.mark.parametrize("rewritten", [False, True])
def test_a_file_tagged_by_another_program_is_still_verified(
    tmp_path, monkeypatch, rewritten
):
    from yt_downloader import library_verification as owner

    row = save_file(fixture_job(tmp_path), 1)
    path = Path(row["vodforge_output_path"])
    inspect = owner.saved_file_state

    def then_touch(*args, **kwargs):
        state = inspect(*args, **kwargs)
        if rewritten:
            path.write_bytes(path.read_bytes()[::-1])
            times = path.stat()
            os.utime(path, ns=(times.st_atime_ns, times.st_mtime_ns + 10**9))
        else:
            times = path.stat()
            time.sleep(0.02)
            os.utime(path, ns=(times.st_atime_ns, times.st_mtime_ns))
            assert os.name == "nt" or path.stat().st_ctime_ns != times.st_ctime_ns
        return state

    monkeypatch.setattr(owner, "saved_file_state", then_touch)
    [checked] = verify([row]).files
    assert checked.state == ("changed" if rewritten else "verified")
