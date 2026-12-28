"""Saving to a drive that has no hard links, such as exFAT or FAT32.

Another program is simulated by changing the final name at an exact point in the
commit, never by timing.
"""

from __future__ import annotations

import errno
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest.mock import Mock

import pytest

from yt_downloader import safe_output
from yt_downloader.download_service import (
    collect_staged_media_files,
    is_vodforge_transient_media_path,
    package_downloaded_media_from_staging,
)
from yt_downloader.history import HISTORY_MEDIA_MISSING, history_media_file_state
from yt_downloader.media_player import resolve_library_media_path

pytestmark = pytest.mark.skipif(os.name == "nt", reason="Windows renames instead")

OURS = b"our finished video"
THEIRS = b"another program's file"


class Stop(Exception):
    """Stands in for the worker's own cancellation exception."""


@pytest.fixture
def no_links(monkeypatch):
    def refuse(code=errno.ENOTSUP):
        def link(*_args, **_kwargs):
            raise OSError(code, os.strerror(code))

        monkeypatch.setattr(safe_output.os, "link", link)

    refuse()
    monkeypatch.setattr(safe_output, "_COPY_CHUNK_BYTES", 4)
    return refuse


@pytest.fixture
def staged(tmp_path):
    stage = safe_output.create_private_staging_directory(tmp_path / "out")
    source = stage / "media.mp4"
    source.write_bytes(OURS)
    return source


def publish(source, **options):
    root = source.parents[2]
    return safe_output.commit_file_beneath(
        source, root, root / "Video.mp4", replace_existing=False, **options
    )


def saved(source):
    root = source.parents[2]
    return {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()}


def save_theirs(source):
    """What another program does when it saves with a temporary file."""
    temporary = source.parents[2].parent / "theirs"
    temporary.write_bytes(THEIRS)
    os.replace(temporary, source.parents[2] / "Video.mp4")


def at_check(number, action):
    """Run ``action`` at one control check. Check 1 precedes the new file."""
    calls = 0

    def check():
        nonlocal calls
        calls += 1
        if calls == number:
            action()

    return check


# One check before the file exists, one per chunk, then one before the last look.
FIRST_CHUNK = 2
FINAL_CHECK = 2 + -(-len(OURS) // 4)


@pytest.mark.parametrize(
    "code", sorted({errno.ENOTSUP, errno.EOPNOTSUPP, errno.EPERM, errno.ENOSYS})
)
def test_unsupported_links_fall_back_to_one_copy(no_links, staged, code):
    no_links(code)
    copies = []
    publish(staged, on_copy=lambda: copies.append(True))
    assert saved(staged) == {"Video.mp4": OURS}
    assert copies == [True]
    assert not staged.exists()


@pytest.mark.parametrize("code", [errno.EACCES, errno.ENOSPC, errno.EIO, errno.EROFS])
def test_other_link_failures_still_fail(no_links, staged, code):
    no_links(code)
    with pytest.raises(OSError) as caught:
        publish(staged)
    assert caught.value.errno == code
    assert saved(staged) == {}
    assert staged.read_bytes() == OURS


def test_a_drive_with_links_is_never_copied_to(staged):
    publish(staged, on_copy=lambda: pytest.fail("Copied although links work"))
    assert saved(staged) == {"Video.mp4": OURS}


@pytest.mark.parametrize("links", [True, False])
def test_an_existing_file_is_kept(request, staged, links):
    if not links:
        request.getfixturevalue("no_links")
    save_theirs(staged)
    with pytest.raises(FileExistsError):
        publish(staged)
    assert saved(staged) == {"Video.mp4": THEIRS}
    assert staged.read_bytes() == OURS


def test_a_link_waiting_at_the_final_name_is_refused(no_links, staged, tmp_path):
    outside = tmp_path / "outside.mp4"
    outside.write_bytes(THEIRS)
    (staged.parents[2] / "Video.mp4").symlink_to(outside)
    with pytest.raises(safe_output.UnsafeOutputPathError):
        publish(staged)
    assert outside.read_bytes() == THEIRS


def test_a_file_created_after_the_last_look_is_kept(no_links, staged, monkeypatch):
    monkeypatch.setattr(safe_output, "_leaf_exists_at", lambda *_args: False)
    save_theirs(staged)
    with pytest.raises(FileExistsError):
        publish(staged)
    assert saved(staged) == {"Video.mp4": THEIRS}


@pytest.mark.parametrize("moment", [FIRST_CHUNK, FINAL_CHECK])
def test_a_file_saved_over_our_copy_is_kept(no_links, staged, moment):
    with pytest.raises(FileExistsError):
        publish(staged, control_check=at_check(moment, lambda: save_theirs(staged)))
    assert saved(staged) == {"Video.mp4": THEIRS}
    assert staged.read_bytes() == OURS


def test_a_copy_another_program_wrote_to_is_left_alone(no_links, staged):
    def append():
        with (staged.parents[2] / "Video.mp4").open("ab") as theirs:
            theirs.write(b"!")

    with pytest.raises(FileExistsError):
        publish(staged, control_check=at_check(FINAL_CHECK, append))
    assert saved(staged) == {"Video.mp4": OURS + b"!"}
    assert staged.read_bytes() == OURS


def stop():
    raise Stop


def test_cancelling_removes_the_unfinished_copy(no_links, staged):
    with pytest.raises(Stop):
        publish(staged, control_check=at_check(FIRST_CHUNK + 1, stop))
    assert saved(staged) == {}
    assert staged.read_bytes() == OURS


def test_a_full_drive_removes_the_unfinished_copy(no_links, staged, monkeypatch):
    real_write = os.write
    written = []

    def write(descriptor, data):
        if len(written) == 2:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        written.append(True)
        return real_write(descriptor, data)

    monkeypatch.setattr(safe_output.os, "write", write)
    with pytest.raises(OSError) as caught:
        publish(staged)
    assert caught.value.errno == errno.ENOSPC
    assert saved(staged) == {}
    assert staged.read_bytes() == OURS


@pytest.mark.parametrize("taken_again", [False, True])
def test_cleanup_returns_a_file_saved_at_that_moment(
    no_links, staged, monkeypatch, taken_again
):
    real_rename = os.rename

    def rename(source, target, **options):
        save_theirs(staged)
        real_rename(source, target, **options)
        if taken_again:
            (staged.parents[2] / "Video.mp4").write_bytes(b"a third file")

    monkeypatch.setattr(safe_output.os, "rename", rename)
    with pytest.raises(Stop):
        publish(staged, control_check=at_check(FIRST_CHUNK + 1, stop))
    files = saved(staged)
    if taken_again:
        assert files.pop("Video.mp4") == b"a third file"
        ((name, content),) = files.items()
        assert name.startswith(".vodforge-unfinished-") and content == THEIRS
    else:
        assert files == {"Video.mp4": THEIRS}


def test_simultaneous_saves_have_one_winner(no_links, tmp_path):
    root = tmp_path / "out"
    sources = []
    for number in range(8):
        source = safe_output.create_private_staging_directory(root) / "media.mp4"
        source.write_bytes(bytes([65 + number]) * 400)
        sources.append(source)
    start = threading.Barrier(len(sources))
    won, refused = [], []

    def save(source):
        content = source.read_bytes()
        start.wait()
        try:
            publish(source)
            won.append(content)
        except FileExistsError:
            refused.append(source)

    threads = [threading.Thread(target=save, args=(source,)) for source in sources]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(won) == 1 and len(refused) == len(sources) - 1
    assert saved(sources[0]) == {"Video.mp4": won[0]}
    assert all(source.exists() for source in refused)


@pytest.mark.parametrize("links", [True, False])
def test_a_leftover_staged_file_does_not_cause_a_duplicate(
    request, tmp_path, monkeypatch, links
):
    if not links:
        request.getfixturevalue("no_links")
    real_unlink = Path.unlink

    def unlink(path, *args, **kwargs):
        if ".vfstage" in path.parts:
            raise OSError(errno.EIO, os.strerror(errno.EIO))
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", unlink)
    root = tmp_path / "out"
    stage = safe_output.create_private_staging_directory(root)
    source = stage / "abc123.mp4"
    source.write_bytes(OURS)
    info = {"id": "abc123", "title": "Video", "channel": "Creator"}
    (output,) = package_downloaded_media_from_staging(
        stage, root, info, expected_extension=".mp4", staged_media=[(info, source)]
    )
    assert output.read_bytes() == OURS
    monkeypatch.undo()
    assert safe_output.cleanup_private_staging_directory(stage)
    assert [p for p in root.rglob("*") if p.is_file()] == [output]


@pytest.fixture
def crashed(no_links, staged, monkeypatch):
    """A process that dies while copying cleans up nothing."""
    with monkeypatch.context() as dying:
        dying.setattr(safe_output, "_retire_unfinished_copy", lambda *_args: None)
        dying.setattr(Path, "unlink", lambda *_args, **_kwargs: None)
        with pytest.raises(Stop):
            publish(staged, control_check=at_check(FIRST_CHUNK + 2, stop))
    assert saved(staged) == {"Video.mp4": OURS[:8]}
    assert (staged.parent / "unfinished-copy.json").exists()
    return staged


def test_recovery_removes_the_broken_output_and_keeps_the_staged_file(crashed):
    assert safe_output.discard_unfinished_copy(crashed.parent)
    assert saved(crashed) == {}
    assert crashed.read_bytes() == OURS


def test_removing_the_run_also_removes_the_broken_output(crashed):
    safe_output.cleanup_abandoned_staging_transactions([crashed.parent])
    assert saved(crashed) == {}


@pytest.mark.parametrize("content", [OURS, THEIRS, b"our", b"our fiXX", OURS + b"!"])
def test_recovery_only_removes_an_exact_unfinished_copy(crashed, content):
    output = crashed.parents[2] / "Video.mp4"
    output.write_bytes(content)
    removed = safe_output.discard_unfinished_copy(crashed.parent)
    assert removed is (content == b"our")
    assert saved(crashed) == ({} if removed else {"Video.mp4": content})


def test_the_next_save_clears_a_copy_whose_drive_was_pulled(crashed):
    root = crashed.parents[2]
    safe_output.discard_abandoned_copies(root)
    assert saved(crashed) == {}
    assert not (root / ".vfstage").exists()


def test_an_abandoned_copy_with_another_file_in_its_place_is_kept(crashed):
    save_theirs(crashed)
    safe_output.discard_abandoned_copies(crashed.parents[2])
    assert saved(crashed) == {"Video.mp4": THEIRS}
    assert crashed.read_bytes() == OURS


def test_another_windows_copy_in_progress_is_never_cleared(no_links, staged):
    root = staged.parents[2]
    seen = []

    def other_window_starts():
        safe_output.discard_abandoned_copies(root)
        seen.append(saved(staged))

    publish(staged, control_check=at_check(FIRST_CHUNK + 1, other_window_starts))
    assert seen == [{"Video.mp4": OURS[:4]}]
    assert saved(staged) == {"Video.mp4": OURS}


def test_clearing_an_abandoned_copy_can_be_cancelled(crashed):
    with pytest.raises(Stop):
        safe_output.discard_abandoned_copies(crashed.parents[2], stop)
    assert saved(crashed) == {"Video.mp4": OURS[:8]}


def test_recovery_does_not_follow_a_link_at_the_final_name(crashed, tmp_path):
    outside = tmp_path / "outside.mp4"
    outside.write_bytes(OURS[:8])
    output = crashed.parents[2] / "Video.mp4"
    output.unlink()
    output.symlink_to(outside)
    assert not safe_output.discard_unfinished_copy(crashed.parent)
    assert outside.read_bytes() == OURS[:8] and output.is_symlink()


@pytest.mark.parametrize(
    "note",
    [
        "not json",
        "[]",
        "{}",
        '{"output": ["..", "outside.mp4"], "staged": ["media.mp4"]}',
        '{"output": ["../outside.mp4"], "staged": ["media.mp4"]}',
        '{"output": ["Video.mp4"], "staged": ["..", "media.mp4"]}',
        '{"output": [], "staged": ["media.mp4"]}',
    ],
)
def test_a_damaged_note_removes_nothing(crashed, tmp_path, note):
    outside = tmp_path / "outside.mp4"
    outside.write_bytes(OURS[:8])
    (crashed.parent / "unfinished-copy.json").write_text(note)
    assert not safe_output.discard_unfinished_copy(crashed.parent)
    assert saved(crashed) == {"Video.mp4": OURS[:8]}
    assert outside.read_bytes() == OURS[:8]


def test_a_finished_save_leaves_no_note(no_links, staged):
    publish(staged)
    assert not list(staged.parent.iterdir())


def companion(path, size=4096):
    """The hidden file macOS writes beside ``path``, newer than the media."""
    hidden = path.with_name("._" + path.name)
    hidden.write_bytes(b"\x00\x05\x16\x07" + bytes(size - 4))
    later = path.stat().st_mtime + 60 if path.exists() else None
    if later:
        os.utime(hidden, (later, later))
    return hidden


@pytest.mark.parametrize("name", ["abc123.mp4", "other name.mp4"])
def test_a_companion_file_is_never_taken_for_the_download(staged, name):
    media = staged.rename(staged.with_name(name))
    companion(media)
    info = {"id": "abc123", "title": "Video"}
    ((_, found),) = collect_staged_media_files(
        media.parent, info, expected_extension=".mp4"
    )
    assert found == media


def test_a_companion_file_is_not_a_reusable_copy(tmp_path):
    assert is_vodforge_transient_media_path(tmp_path / "._Video.mp4", "Video.mp4")
    assert not is_vodforge_transient_media_path(tmp_path / "Video.mp4", "Video.mp4")


def test_a_companion_file_does_not_stand_in_for_a_saved_video(tmp_path):
    media = tmp_path / "Video.mp4"
    media.write_bytes(OURS)
    companion(media)
    row = {
        "id": "abc123",
        "vodforge_output_dir": str(tmp_path),
        "vodforge_output_type": "MP4",
    }
    assert resolve_library_media_path(row) == media
    media.unlink()
    assert resolve_library_media_path(row) is None
    assert history_media_file_state(row) == HISTORY_MEDIA_MISSING


def _detach_test_drive(mount: Path, mounted_device: int) -> None:
    # Disk Arbitration may briefly return EBUSY after the last file closes.
    # Only retry this test's own volume. Never suppress a failed cleanup.
    for delay in (0.1, 0.3, 0.6, 1, 2, None):
        if (
            mount.is_symlink()
            or mount.stat().st_dev != mounted_device
            or mount.parent.stat().st_dev == mounted_device
        ):
            raise RuntimeError("Test volume changed before detach")
        args = ["hdiutil", "detach"]
        if delay is None:
            args.append("-force")
        result = subprocess.run(
            [*args, str(mount)], capture_output=True, text=True, timeout=30, check=False
        )
        if result.returncode == 0:
            return
        if result.returncode != errno.EBUSY or delay is None:
            raise RuntimeError(
                f"Test volume detach failed ({result.returncode}): {result.stderr.strip()}"
            )
        time.sleep(delay)


@pytest.mark.parametrize(
    ("codes", "error"),
    [
        ([errno.EBUSY, 0], None),
        ([errno.EACCES], "detach failed"),
        ([errno.EBUSY] * 6, "detach failed"),
        ([errno.EBUSY], "volume changed"),
    ],
)
def test_detach_retries_only_a_busy_owned_disk(monkeypatch, codes, error):
    mount = Mock(spec=Path)
    mount.is_symlink.return_value = False
    mount.stat.return_value.st_dev = 7
    mount.parent.stat.return_value.st_dev = 8
    calls = []

    def detach(args, **kwargs):
        code = codes[len(calls)]
        calls.append(args)
        if error == "volume changed":
            mount.stat.return_value.st_dev = 9
        return subprocess.CompletedProcess(args, code, stderr="fixture")

    monkeypatch.setattr(subprocess, "run", detach)
    monkeypatch.setattr(time, "sleep", lambda _: None)
    if error:
        with pytest.raises(RuntimeError, match=error):
            _detach_test_drive(mount, 7)
    else:
        _detach_test_drive(mount, 7)
    assert len(calls) == len(codes)
    assert all("-force" not in args for args in calls[:-1])
    assert ("-force" in calls[-1]) == (len(codes) == 6)


@pytest.mark.skipif(sys.platform != "darwin", reason="Needs a macOS disk image")
@pytest.mark.parametrize("filesystem", ["ExFAT", "MS-DOS FAT32"])
def test_real_drive_without_hard_links(tmp_path, filesystem):
    image, mount = tmp_path / "drive.dmg", tmp_path / "drive"
    mount.mkdir()

    def hdiutil(*arguments):
        subprocess.run(["hdiutil", *arguments], check=True, capture_output=True)

    hdiutil(
        "create", "-size", "64m", "-fs", filesystem, "-volname", "VFTEST", str(image)
    )
    hdiutil("attach", "-nobrowse", "-noautoopen", "-mountpoint", str(mount), str(image))
    mounted_device = mount.stat().st_dev
    try:
        root = mount / "out"
        info = {"id": "abc123", "title": "Video", "channel": "Creator"}
        outputs = []
        for number in range(2):
            stage = safe_output.create_private_staging_directory(root)
            source = stage / "abc123.mp4"
            source.write_bytes(OURS + bytes([number]))
            # A downloaded file's attributes make macOS add a real companion.
            subprocess.run(
                ["xattr", "-w", "com.vodforge.test", "1", str(source)], check=True
            )
            assert (stage / "._abc123.mp4").exists()
            ((_, found),) = collect_staged_media_files(
                stage, info, expected_extension=".mp4"
            )
            assert found == source
            if number == 0:
                with pytest.raises(OSError) as caught:
                    os.link(source, stage / "probe")
                assert caught.value.errno == errno.ENOTSUP
            outputs += package_downloaded_media_from_staging(
                stage,
                root,
                info,
                expected_extension=".mp4",
                staged_media=[(info, source)],
            )
            assert safe_output.cleanup_private_staging_directory(stage)
        assert [path.name for path in outputs] == ["Video.mp4", "Video (1).mp4"]
        assert [path.read_bytes()[-1] for path in outputs] == [0, 1]
        assert not (root / ".vfstage").exists()

        def cancelled():
            if (root / "Cancelled.mp4").exists():
                raise Stop

        stage = safe_output.create_private_staging_directory(root)
        source = stage / "media.mp4"
        source.write_bytes(OURS)
        with pytest.raises(Stop):
            safe_output.commit_file_beneath(
                source,
                root,
                root / "Cancelled.mp4",
                replace_existing=False,
                control_check=cancelled,
            )
        assert not (root / "Cancelled.mp4").exists()
        assert source.read_bytes() == OURS
    finally:
        _detach_test_drive(mount, mounted_device)
