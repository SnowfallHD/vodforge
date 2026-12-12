from __future__ import annotations

import copy
import json
from pathlib import Path
from threading import Event

import pytest

from yt_downloader.archive_paths import ArchivePath
from yt_downloader.archive_relink import (
    FileObservation,
    RelinkConflict,
    observe_destination,
    preview_relink,
    relocated_records,
    verify_relink,
)
from yt_downloader.history import (
    history_annotation_owner,
    history_archive_owner,
    load_history,
    save_history,
)
from yt_downloader.library_annotations import LibraryAnnotation
from yt_downloader.library_state import LibraryProjectionOwner


def record(path, *, identity="video", run=""):
    parsed = ArchivePath.parse(str(path))
    return {
        "id": identity,
        "title": "Private fixture",
        "vodforge_output_type": "MP4",
        "vodforge_output_dir": str(parsed.parent),
        "vodforge_output_path": str(parsed),
        "vodforge_output_variant": "MP4 Everyday [1234567890abcdef]",
        "vodforge_output_profile": "MP4 1080p Everyday",
        "vodforge_run_id": run,
        "vodforge_encoding_summary": {
            "source": {"Video codec": "h264", "Source private label": "unchanged"},
            "output": {"Output file path": str(parsed), "Video codec": "h264"},
        },
        "vodforge_retry_job": {
            "output_dir": str(parsed.parent),
            "settings": "untouched",
        },
    }


@pytest.mark.parametrize(
    ("source", "root", "relative"),
    [
        (r"C:\Downloads\Series\clip.mp4", r"c:\downloads", ("Series", "clip.mp4")),
        (r"C:\Downloads-old\clip.mp4", r"C:\Downloads", None),
        (r"\\NAS\Vault\Series\clip.mp4", r"\\nas\vault", ("Series", "clip.mp4")),
        (r"\\NAS\Vault2\clip.mp4", r"\\NAS\Vault", None),
        ("/Volumes/Archive/A/clip.mp4", "/Volumes/Archive", ("A", "clip.mp4")),
        ("/Volumes/archive/clip.mp4", "/Volumes/Archive", None),
        ("/archive-long/a.mp4", "/archive", None),
    ],
)
def test_component_mapping_does_not_cross_siblings_or_storage(source, root, relative):
    assert ArchivePath.parse(source).relative_to(ArchivePath.parse(root)) == relative


@pytest.mark.parametrize(
    "path",
    [
        r"C:relative\clip.mp4",
        r"\rooted\clip.mp4",
        "relative/file",
        "/old/../other/file",
        r"C:\old\..\other\file",
        r"\\?\C:\file",
        r"C:\test\CON.mp4",
        r"C:\test\name.",
        "/bad\0name",
    ],
)
def test_ambiguous_or_unsafe_paths_remain_unresolved(path):
    with pytest.raises(ValueError):
        ArchivePath.parse(path)


def test_ancestry_keeps_every_parent_and_innermost_export_folder():
    path = ArchivePath.parse(r"\\NAS\Vault\Show\Season 01\Export")
    assert [str(parent) for parent in path.ancestry] == [
        "\\\\NAS\\Vault\\",
        "\\\\NAS\\Vault\\Show",
        "\\\\NAS\\Vault\\Show\\Season 01",
        "\\\\NAS\\Vault\\Show\\Season 01\\Export",
    ]
    assert path.storage == ("network", path.ancestry[0])


def test_exact_file_preview_has_no_filesystem_effects_and_preserves_variant_names(
    monkeypatch,
):
    def forbidden(*args, **kwargs):
        pytest.fail("Preview touched the filesystem")

    monkeypatch.setattr(Path, "stat", forbidden)
    rows = [record(r"C:\Archive\Show\MP4 Everyday [1234567890abcdef]\clip.mp4")]
    before = copy.deepcopy(rows)
    destination = r"\\NAS\Vault\Show\MP4 Everyday [1234567890abcdef]\clip.mp4"
    proposal = preview_relink(rows, exact_files={0: destination})
    assert str(proposal.entries[0].destination) == destination
    assert rows == before and proposal.counts == {"pending": 1}


def test_collisions_with_selected_or_unselected_history_never_displace_items():
    rows = [record("/old/a.mp4"), record("/dest/a.mp4", identity="other")]
    result = preview_relink(rows, selected=[0], exact_files={0: "/dest/a.mp4"})
    assert result.counts == {"collision": 1}
    rows = [record("/one/a.mp4"), record("/two/a.mp4", identity="other")]
    result = preview_relink(rows, exact_files={0: "/dest/a.mp4", 1: "/dest/a.mp4"})
    assert result.counts == {"collision": 2}


def test_actual_destination_verification_detects_missing_empty_and_wrong_sidecar(
    tmp_path,
):
    old, new = tmp_path / "old", tmp_path / "new"
    new.mkdir()
    rows = [record(old / "clip.mp4")]
    preview = preview_relink(rows, exact_files={0: str(new / "clip.mp4")})
    assert verify_relink(preview, rows).counts == {"missing": 1}
    (new / "clip.mp4").write_bytes(b"")
    assert verify_relink(preview, rows).counts == {"missing": 1}
    (new / "clip.mp4").write_bytes(b"synthetic-media")
    (new / "metadata.json").write_text(json.dumps({"id": "wrong"}))
    assert verify_relink(preview, rows).counts == {"identity_mismatch": 1}
    (new / "metadata.json").write_text(json.dumps({"id": "video"}))
    (new / "thumbnail.jpg").write_bytes(b"synthetic-thumbnail")
    verified = verify_relink(preview, rows)
    assert verified.counts == {"ready": 1}
    assert verified.entries[0].companions == ("metadata.json", "thumbnail.jpg")


def test_foreign_platform_path_is_unavailable_without_trying_local_relative_path(
    tmp_path,
):
    import os

    destination = ArchivePath.parse(
        "/Volumes/Fake/clip.mp4" if os.name == "nt" else r"G:\Vault\clip.mp4"
    )
    assert observe_destination(destination, {}).state == "foreign_platform"


def test_actual_alias_collision_is_not_treated_as_two_exports(tmp_path):
    new = tmp_path / "new"
    new.mkdir()
    (new / "a.mp4").write_bytes(b"synthetic")
    (new / "b.mp4").hardlink_to(new / "a.mp4")
    rows = [
        record(tmp_path / "old" / name, identity=name) for name in ("a.mp4", "b.mp4")
    ]
    preview = preview_relink(
        rows, exact_files={0: str(new / "a.mp4"), 1: str(new / "b.mp4")}
    )
    assert verify_relink(preview, rows).counts == {"collision": 2}


@pytest.mark.parametrize("interruption", ["cancel", "deadline"])
def test_interruption_invalidates_earlier_success_in_same_batch(interruption):
    rows = [record(f"/old/{index}.mp4") for index in range(3)]
    preview = preview_relink(
        rows,
        exact_files={
            i: row["vodforge_output_path"].replace("/old/", "/new/", 1)
            for i, row in enumerate(rows)
        },
    )
    cancelled = Event()
    now = [0.0]
    calls = []

    def observe(*args, **kwargs):
        calls.append(1)
        if interruption == "cancel":
            cancelled.set()
        else:
            now[0] = 100.0
        return FileObservation("ready", (1, 2, 8, 123))

    result = verify_relink(
        preview, rows, cancelled=cancelled, observe=observe, clock=lambda: now[0]
    )
    assert len(calls) == 1
    assert result.counts == {
        ("cancelled" if interruption == "cancel" else "timed_out"): 3
    }
    with pytest.raises(RelinkConflict):
        relocated_records(result, rows, accepted=[0])


def test_stale_history_and_changed_metadata_do_not_apply_even_if_paths_match():
    rows = [record("/old/a.mp4")]
    preview = preview_relink(
        rows,
        exact_files={
            i: row["vodforge_output_path"].replace("/old/", "/new/", 1)
            for i, row in enumerate(rows)
        },
    )
    current = copy.deepcopy(rows)
    current[0]["title"] = "New title"
    result = verify_relink(
        preview, current, observe=lambda *a, **kw: pytest.fail("stale probe")
    )
    assert result.counts == {"stale": 1}
    with pytest.raises(RelinkConflict):
        relocated_records(result, current, accepted=[0])


@pytest.mark.parametrize("run", ["", "original-run"])
def test_relink_restart_preserves_identity_annotations_settings_and_companion_bytes(
    tmp_path, run
):
    old = tmp_path / "old"
    new = tmp_path / "new"
    new.mkdir()
    media = new / "clip.mp4"
    media.write_bytes(b"synthetic media bytes")
    thumbnail = new / "thumbnail.jpg"
    thumbnail.write_bytes(b"synthetic image bytes")
    rows = [record(old / "clip.mp4", run=run)]
    before = copy.deepcopy(rows)
    previous_owner = history_annotation_owner(rows[0])
    annotations = {
        previous_owner: LibraryAnnotation(
            note="Keep note", tags=("tag",), category="Collection"
        )
    }
    verified = verify_relink(
        preview_relink(rows, exact_files={0: str(new / "clip.mp4")}), rows
    )
    updated = relocated_records(verified, rows, accepted=[0])
    assert rows == before
    assert updated[0]["vodforge_retry_job"] == before[0]["vodforge_retry_job"]
    assert updated[0]["vodforge_output_variant"] == before[0]["vodforge_output_variant"]
    assert (
        updated[0]["vodforge_encoding_summary"]["source"]
        == before[0]["vodforge_encoding_summary"]["source"]
    )
    ledger = tmp_path / "history.json"
    save_history(ledger, updated)
    reloaded = load_history(ledger)
    assert history_archive_owner(reloaded[0]) == history_archive_owner(updated[0])
    assert history_annotation_owner(reloaded[0]) == previous_owner
    projected = LibraryProjectionOwner().reconcile(
        history_items=reloaded,
        active_job=None,
        queued_jobs=(),
        terminal_jobs=(),
        annotations=annotations,
    )
    assert projected.rows[0]["vodforge_user_note"] == "Keep note"
    assert projected.rows[0]["vodforge_user_category"] == "Collection"
    assert media.read_bytes() == b"synthetic media bytes"
    assert thumbnail.read_bytes() == b"synthetic image bytes"
    assert not old.exists()


def test_partial_verification_applies_only_explicitly_accepted_ready_items():
    rows = [record(f"/old/{index}.mp4") for index in range(3)]
    proposal = preview_relink(
        rows,
        exact_files={
            i: row["vodforge_output_path"].replace("/old/", "/new/", 1)
            for i, row in enumerate(rows)
        },
    )
    responses = iter(
        [
            FileObservation("ready", (1, 2, 3, 4)),
            FileObservation("unavailable"),
            FileObservation("missing"),
        ]
    )
    verified = verify_relink(proposal, rows, observe=lambda *a, **kw: next(responses))
    updated = relocated_records(verified, rows, accepted=[0])
    assert len(updated) == 3 and updated[1:] == rows[1:]
    assert rows[0]["vodforge_output_path"] == "/old/0.mp4"


def test_diagnostics_do_not_expose_paths_titles_identifiers_or_tokens():
    rows = [record("/PRIVATE_USERNAME/SECRET_TITLE/clip.mp4", identity="PRIVATE_ID")]
    result = preview_relink(rows, exact_files={0: "/PRIVATE_NAS/SECRET_TITLE/clip.mp4"})
    encoded = json.dumps(result.diagnostic("preview"))
    for private in ("PRIVATE", "SECRET", ".mp4", result.snapshot[0]):
        assert private not in encoded


def test_large_archive_preview_is_bounded_without_scanning():
    rows = [
        record(f"/old/group-{index // 100}/clip-{index}.mp4", identity=str(index))
        for index in range(5000)
    ]
    result = preview_relink(
        rows,
        exact_files={
            i: row["vodforge_output_path"].replace("/old/", "/new/", 1)
            for i, row in enumerate(rows)
        },
    )
    assert len(result.entries) == 5000 and result.counts == {"pending": 5000}
    with pytest.raises(ValueError):
        preview_relink(rows + rows[:1], exact_files={0: "/new/clip.mp4"})


def test_unselected_hardlink_peer_prevents_identity_merger(tmp_path):
    new = tmp_path / "new"
    peer = tmp_path / "peer"
    new.mkdir()
    peer.mkdir()
    target = new / "clip.mp4"
    target.write_bytes(b"synthetic")
    (peer / "existing.mp4").hardlink_to(target)
    rows = [
        record(tmp_path / "old" / "clip.mp4"),
        record(peer / "existing.mp4", identity="other"),
    ]
    proposal = preview_relink(
        rows, selected=[0], exact_files={0: str(new / "clip.mp4")}
    )
    assert verify_relink(proposal, rows).counts == {"collision": 1}


@pytest.mark.parametrize(
    "fault", ["cancel", "metadata_change", "file_change", "write_failure"]
)
def test_commit_rechecks_and_failed_commit_preserves_durable_history(
    tmp_path, monkeypatch, fault
):
    from yt_downloader.archive_relink import commit_relink
    from yt_downloader.history import HistoryError

    new = tmp_path / "new"
    new.mkdir()
    target = new / "clip.mp4"
    target.write_bytes(b"synthetic media")
    rows = [record(tmp_path / "old" / "clip.mp4")]
    ledger = tmp_path / "history.json"
    save_history(ledger, rows)
    before = ledger.read_bytes()
    preview = verify_relink(
        preview_relink(rows, exact_files={0: str(new / "clip.mp4")}), rows
    )
    cancelled = Event()
    if fault == "cancel":
        cancelled.set()
    elif fault == "metadata_change":
        rows[0]["title"] = "new metadata after review"
    elif fault == "file_change":
        target.write_bytes(b"replaced media changed its size")
    else:
        import os

        original_replace = os.replace

        def fail_replace(source, destination):
            if Path(destination) == ledger:
                raise OSError(28, "No space left on device")
            return original_replace(source, destination)

        monkeypatch.setattr(os, "replace", fail_replace)
    with pytest.raises((RelinkConflict, HistoryError)):
        commit_relink(preview, rows, ledger, accepted=[0], cancelled=cancelled)
    assert ledger.read_bytes() == before
    assert not ledger.with_name(".history.json.tmp").exists()
    assert len(load_history(ledger)) == 1
    assert not (tmp_path / "old").exists()


@pytest.mark.parametrize("interruption", ["cancel", "deadline"])
def test_peer_alias_discovery_cannot_overwrite_terminal_interruption(interruption):
    rows = [record("/old/a.mp4"), record("/peer/a.mp4", identity="peer")]
    proposal = preview_relink(rows, selected=[0], exact_files={0: "/new/a.mp4"})
    cancelled = Event()
    now = [0.0]

    def peer_identity(_path):
        if interruption == "cancel":
            cancelled.set()
        else:
            now[0] = 100.0
        return (1, 2)

    result = verify_relink(
        proposal,
        rows,
        cancelled=cancelled,
        clock=lambda: now[0],
        observe=lambda *a, **kw: FileObservation("ready", (1, 2, 3, 4)),
        peer_identity=peer_identity,
    )
    assert result.counts == {
        ("cancelled" if interruption == "cancel" else "timed_out"): 1
    }
    with pytest.raises(RelinkConflict):
        relocated_records(result, rows, accepted=[0])


@pytest.mark.parametrize("output_type", ["MP4", "MP3"])
@pytest.mark.parametrize("canonical", [False, True])
@pytest.mark.parametrize("candidate_kind", ["matching", "opposite", "text"])
def test_relink_format_evidence_survives_history_reload(
    tmp_path, output_type, canonical, candidate_kind
):
    from yt_downloader.archive_relink import commit_relink
    from yt_downloader.history import sanitize_history_record
    from yt_downloader.media_player import resolve_library_media_path

    old = tmp_path / "old"
    suffix = (
        output_type.lower()
        if candidate_kind == "matching"
        else ("mp3" if output_type == "MP4" else "mp4")
        if candidate_kind == "opposite"
        else "txt"
    )
    chosen = tmp_path / "selected" / f"chosen.{suffix}"
    chosen.parent.mkdir()
    chosen.write_bytes(b"synthetic bytes; no decoding claim")
    info = {
        "id": "selected",
        "title": "Saved item",
        "vodforge_output_type": output_type,
    }
    if canonical:
        info["vodforge_output_path"] = str(old / f"original.{output_type.lower()}")
    rows = [
        sanitize_history_record(info, old),
        sanitize_history_record(
            {"id": "sibling", "title": "Sibling", "vodforge_output_type": output_type},
            tmp_path / "sibling",
        ),
    ]
    ledger = tmp_path / "history.json"
    save_history(ledger, rows)
    rows = load_history(ledger)
    before = ledger.read_bytes()
    verified = verify_relink(
        preview_relink(rows, selected=[0], exact_files={0: str(chosen)}), rows
    )
    assert verified.entries[0].companions == ()  # Companions remain optional.
    if candidate_kind == "matching":
        assert verified.counts == {"ready": 1}
        commit_relink(verified, rows, ledger, accepted=[0])
        reloaded = load_history(ledger)
        assert reloaded[0]["vodforge_output_type"] == output_type
        assert resolve_library_media_path(reloaded[0]) == chosen
        assert reloaded[1] == rows[1]
    else:
        assert verified.counts == {"identity_mismatch": 1}
        with pytest.raises(RelinkConflict):
            commit_relink(verified, rows, ledger, accepted=[0])
        assert ledger.read_bytes() == before
    assert chosen.read_bytes() == b"synthetic bytes; no decoding claim"
    assert not old.exists()


@pytest.mark.parametrize("output_type", ["Original audio", "", "Unknown format"])
@pytest.mark.parametrize("suffix", [".m4a", ".opus"])
def test_legacy_audio_or_unknown_format_does_not_invent_single_suffix(
    tmp_path, output_type, suffix
):
    chosen = tmp_path / ("selected" + suffix)
    chosen.write_bytes(b"synthetic media")
    row = {
        "vodforge_output_type": output_type,
        "vodforge_output_dir": str(tmp_path / "old"),
    }
    preview = preview_relink([row], exact_files={0: str(chosen)})
    assert str(preview.entries[0].destination) == str(chosen)
    assert verify_relink(preview, [row]).counts == {"ready": 1}
    # An actual canonical filename supplies stronger evidence for any format.
    row["vodforge_output_path"] = str(tmp_path / "old" / "canonical.flac")
    assert verify_relink(
        preview_relink([row], exact_files={0: str(chosen)}), [row]
    ).counts == {"identity_mismatch": 1}


def test_legacy_format_rejection_cannot_be_overridden_by_matching_optional_sidecar(
    tmp_path,
):
    chosen = tmp_path / "chosen.mp3"
    chosen.write_bytes(b"synthetic")
    (tmp_path / "metadata.json").write_text(
        json.dumps({"id": "video", "vodforge_output_type": "MP4"})
    )
    row = {
        "id": "video",
        "vodforge_output_type": "MP4",
        "vodforge_output_dir": str(tmp_path / "old"),
    }
    assert verify_relink(
        preview_relink([row], exact_files={0: str(chosen)}), [row]
    ).counts == {"identity_mismatch": 1}


def test_preview_reuses_validated_sources_only_within_one_snapshot(monkeypatch):
    import yt_downloader.archive_relink as owner

    rows = [record("/old/a.mp4"), record("/dest/a.mp4", identity="other")]
    calls = []
    original = owner.recorded_artifact

    def observed(row):
        calls.append(row["id"])
        return original(row)

    monkeypatch.setattr(owner, "recorded_artifact", observed)
    # The unresolved selected source still protects its occupied destination.
    result = preview_relink(rows, selected=[0, 1], exact_files={0: "/dest/a.mp4"})
    assert result.counts == {"collision": 1, "choose_file": 1}
    assert calls == ["video", "other"]
    calls.clear()
    rows[1]["vodforge_output_dir"] = "/wrong-folder"
    result = preview_relink(rows, selected=[0, 1], exact_files={0: "/dest/a.mp4"})
    assert result.counts == {"pending": 1, "invalid_record": 1}
    assert calls == ["video", "other"]


@pytest.mark.parametrize("interruption", ["slow", "stalled", "cancel"])
def test_relink_checksum_extends_only_a_progressing_read(
    tmp_path, monkeypatch, interruption
):
    from pathlib import Path
    from threading import Event

    from tests.test_playlist_review import fixture_job, save_file
    from yt_downloader import archive_relink as owner

    row = save_file(fixture_job(tmp_path / "old"), 1, body=b"\x01" * 4_000_000)
    source = Path(row["vodforge_output_path"])
    candidate = tmp_path / source.name
    source.rename(candidate)
    preview = owner.preview_relink([row], exact_files={0: str(candidate)})
    ticks = [0.0]
    beat = []
    cancelled = Event()
    original = owner.matches_saved_output

    def slow(path, expected, *, check):
        def tick():
            ticks[0] += 6
            if ticks[0] == 12:
                if interruption == "cancel":
                    cancelled.set()
                if interruption == "stalled":
                    ticks[0] += 22
            check()

        return original(path, expected, check=tick)

    monkeypatch.setattr(owner, "matches_saved_output", slow)
    result = owner.verify_relink(
        preview,
        [row],
        cancelled=cancelled,
        clock=lambda: ticks[0],
        heartbeat=lambda: beat.append(ticks[0]),
    )
    desired = {"slow": "ready", "stalled": "timed_out", "cancel": "cancelled"}[
        interruption
    ]
    assert result.counts == {desired: 1}
    assert result.entries[0].checksum_matched == (interruption == "slow")
    if interruption == "slow":
        assert result.elapsed_ms > 20_000 and len(beat) >= 4
    else:
        assert beat == [6]
