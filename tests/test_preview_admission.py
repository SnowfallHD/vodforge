"""Preview ownership across real admission, persistence and projection boundaries."""

from yt_downloader.library_state import LibraryProjectionOwner


def test_repeated_playlist_media_requires_canonical_subject_identity():
    owner = LibraryProjectionOwner()
    source = {"id": "repeat", "vodforge_output_type": "MP4"}
    owner.record_preview("batch", [source, source])
    assert owner.preview_subject({**source, "vodforge_preview_run_id": "batch"}) is None
    rows = owner.reconcile(
        history_items=[], active_job=None, queued_jobs=[], terminal_jobs=[]
    ).rows
    assert owner.preview_subject(rows[0]) == "preview:batch:0"
    assert owner.consume_preview_subject("preview:batch:0")
    assert owner.preview_subject(rows[1]) == "preview:batch:1"
    assert owner.consume_preview_subject("preview:batch:1")
    assert not owner.consume_preview_subject("preview:batch:1")
