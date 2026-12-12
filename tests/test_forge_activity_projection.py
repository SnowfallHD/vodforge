"""The Tk and Qt Forge panes use the same bounded run activity projection."""

from yt_downloader.forge_activity import (
    ForgeActivityProjection,
    friendly_saved_activity,
)


def test_forge_activity_keeps_each_run_friendly_and_technical_views_distinct():
    owner = ForgeActivityProjection()
    assert owner.observe("one", "Video 1 of 2 — downloading")
    assert not owner.observe("one", "Video 1 of 2 — downloading")
    assert owner.observe("two", "Video 1 of 1 — transcoding")
    raw = "selected format 270+251\n12:34:56 [warning] the source skipped a fragment"
    friendly = owner.friendly("one", raw)
    assert "Video 1 of 2 · Downloading media" in friendly
    assert "Converting media" not in friendly
    assert "selected format" not in friendly
    assert "warning was reported" in friendly
    assert owner.observe("one", "Failed", "The download needs attention.")
    assert "The download needs attention." in owner.friendly("one", raw)
    assert "The download needs attention." not in owner.friendly("two", "")


def test_forge_activity_bounds_session_projection_without_truncating_durable_log():
    owner = ForgeActivityProjection()
    for index in range(140):
        assert owner.observe(f"run-{index}", "Completed")
    assert len(owner._runs) == 128
    assert "saved activity" in owner.friendly("run-0", "")
    assert "Download complete" in owner.friendly("run-139", "")


def test_completed_saved_run_retains_only_steps_evidenced_by_its_activity():
    lines = [
        "Video 1 of 1: selected format 231+251",
        "Video 1 of 1: downloading",
        "Video 1 of 1: FFmpeg command started (1/1) using CPU libx264",
        "Video 1 of 1: packaged media file /private/output.mp4",
        "Video 1 of 1: validated output.mp4 before atomic commit",
    ]
    assert friendly_saved_activity("Completed", lines).splitlines() == [
        "Getting video information",
        "Downloading media",
        "Converting media",
        "Checking the output",
        "Finishing the download",
        "[success] Download complete",
    ]
    assert friendly_saved_activity("Completed", []) == "[success] Download complete"
    assert friendly_saved_activity("Stopped", lines[:2]).splitlines() == [
        "Getting video information",
        "Downloading media",
        "Download stopped",
    ]


def test_available_source_tier_is_a_fact_and_other_warnings_stay_visible():
    owner = ForgeActivityProjection()
    owner.observe("one", "Video 2 of 3 — downloading")
    lines = [
        "Video 1 of 3: selected 360p source under 1080p limit.",
        "12:01:04 Video 2 of 3: selected 720p source under 1080p limit.",
        "Video 3 of 3: selected 480p source under 1080p limit. /private/example",
        "WARNING: An unrelated warning",
    ]
    for text in [
        owner.friendly("one", "\n".join(lines)),
        friendly_saved_activity("Completed", lines),
    ]:
        assert "Video 2 of 3 · 720p source · Up to 1080p selected" in text
        assert "360p" not in text and "480p" not in text and "/private" not in text
        assert "warning was reported" in text
        assert "unrelated" not in text
