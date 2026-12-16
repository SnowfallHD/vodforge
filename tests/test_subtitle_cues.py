"""Saved stream provenance, bounded parsing, exact clocks and read-only extraction."""

import shutil
import subprocess
import threading

import pytest

from yt_downloader.history import sanitize_history_record
from yt_downloader.subtitle_cues import (
    MAX_BYTES,
    Cue,
    CueTimeline,
    Transcript,
    bounded_capture,
    extract_saved_cues,
    file_identity,
    parse_srt,
    probe_saved_subtitles,
    sanitize_caption_summary,
    saved_subtitle_catalog,
)


def stream(index, language="eng", title="", codec="mov_text"):
    return {
        "index": index,
        "codec_type": "subtitle",
        "codec_name": codec,
        "tags": {"language": language, "handler_name": title},
    }


def test_catalog_uses_actual_stream_index_and_known_original_not_order():
    data = {
        "streams": [
            stream(7, "spa"),
            stream(3, "eng", "Original captions (manual)"),
            stream(9, "und"),
        ]
    }
    catalog = saved_subtitle_catalog(data)
    assert catalog["original"]["index"] == 3
    assert catalog["translations"] == [
        {"index": 7, "language": "es", "label": "ES · Track 8"}
    ]


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [stream(0)],
        [stream(0, "und", "Original captions (manual)")],
        [
            stream(0, title="Original captions (manual)"),
            stream(2, title="Original captions (automatic)"),
        ],
        [stream(0, title="Original captions (manual)", codec="hdmv_pgs_subtitle")],
    ],
)
def test_no_guessed_original_or_translation_for_ambiguous_saved_streams(rows):
    result = saved_subtitle_catalog(
        {"streams": rows},
        {"language": "en", "source_kind": "manual", "role": "original"},
    )
    assert result == {"original": None, "translations": []}


def test_summary_is_closed_and_corroborates_but_cannot_invent_stream():
    summary = {
        "language": "ru",
        "source_kind": "automatic",
        "role": "original",
        "url": "SECRET",
        "cookies": "SECRET",
    }
    assert sanitize_caption_summary(summary) == {
        "language": "ru",
        "source_kind": "automatic",
        "role": "original",
    }
    result = saved_subtitle_catalog(
        {"streams": [stream(1, title="Original captions (manual)")]}, summary
    )
    assert result["original"] is None
    record = sanitize_history_record(
        {"vodforge_caption_summary": summary}, "/tmp/fictional"
    )
    assert record["vodforge_caption_summary"] == sanitize_caption_summary(summary)
    assert "SECRET" not in str(record)


@pytest.mark.parametrize(
    "bad",
    [
        {"language": "en", "role": "translated", "source_kind": "manual"},
        {"language": "und", "role": "original", "source_kind": "manual"},
        None,
    ],
)
def test_bad_provenance_rejected(bad):
    assert sanitize_caption_summary(bad) is None


def test_plaintext_parser_overlap_seek_pause_and_end_exclusive():
    cues = parse_srt(
        "1\n00:00:01,000 --> 00:00:03,000\n<i>A &amp; B</i>\n\n2\n00:00:02,000 --> 00:00:04,000\n{\\an8}Second\n"
    )
    timeline = CueTimeline(cues)
    assert timeline.text_at(2500) == "A & B\nSecond"
    assert timeline.text_at(1000) == "A & B"
    assert timeline.text_at(3000) == "Second"
    assert timeline.text_at(4000) == ""
    assert timeline.text_at(2500) == "A & B\nSecond"
    assert timeline.text_at(0) == ""


def test_blank_first_caption_line_keeps_its_own_clock():
    cues = parse_srt(
        "\ufeff1\r\n00:00:03,960 --> 00:00:06,590\r\n\r\n<i>First light</i>\r\n\r\n"
        "2\r\n00:00:06,590 --> 00:00:06,600\r\nFirst light\r\n\r\n"
        "3\r\n00:00:06,600 --> 00:00:08,000\r\nFirst light\r\nOn the bay\r\n\r\n"
        "4\r\n00:00:09,000 --> 00:00:12,000\r\n \t\r\n2026\r\n\r\n"
        "5\r\n00:00:15,000 --> 00:00:18,000\r\n\r\nOnly appearance"
    )
    assert cues == (
        Cue(3960, 6590, "First light"),
        Cue(6590, 6600, "First light"),
        Cue(6600, 8000, "First light\nOn the bay"),
        Cue(9000, 12000, "2026"),
        Cue(15000, 18000, "Only appearance"),
    )
    timeline = CueTimeline(cues)
    assert timeline.text_at(3959) == ""
    assert timeline.text_at(3960) == "First light"
    assert timeline.text_at(6600) == "First light\nOn the bay"
    assert timeline.text_at(18000) == ""


@pytest.mark.parametrize("index", ["2\n", ""])
def test_empty_caption_cannot_borrow_the_next_header_or_its_text(index):
    cues = parse_srt(
        "1\n00:00:01,000 --> 00:00:02,000\n\n\n"
        f"{index}00:00:02,000 --> 00:00:03,000\n\nSecond\n\n"
        "3\n00:00:03,000 --> 00:00:04,000\n\n\n"
        "4\n00:00:04,000 --> 00:00:05,000\nFourth\n\n"
        "5\n00:00:05,000 --> 00:00:06,000\n\n"
    )
    assert cues == (Cue(2000, 3000, "Second"), Cue(4000, 5000, "Fourth"))


def test_search_follows_the_first_appearance_of_each_rolling_line():
    cues = (
        Cue(12500, 13960, "[music]"),
        Cue(13960, 16590, "[music]\nI see the shore,"),
        Cue(16590, 16600, "I see the shore,"),
        Cue(16600, 19230, "I see the shore,\nand I'm home"),
        Cue(19230, 19240, "and I'm home"),
        Cue(19240, 21500, "and I'm home\nfor a while"),
    )
    stop = threading.Event()
    assert Transcript.search(cues, "see the shore", stop).matches == ((1, 1),)
    assert Transcript.search(cues, "I'm home", stop).matches == ((3, 3),)
    assert not Transcript.search(cues, "shore, I see", stop).matches
    sentence = "I see the shore, and I'm home"
    for query in (sentence, "the shore, and I’m home", "i see the shore and im home"):
        result = Transcript.search(cues, query, stop)
        assert result.matches == ((1, 3),)
        assert result.page(0, 1) == [{"number": 0, "startMs": 13960, "text": sentence}]
    assert Transcript.search(cues, "I'm home for a while", stop).matches == ((3, 5),)
    assert Transcript.search(cues, "", stop).page(2, 1)[0]["startMs"] == 16590
    assert CueTimeline(cues).text_at(16600) == cues[3].text


def test_search_distinguishes_a_roll_transition_from_a_repeated_line():
    cues = (
        Cue(0, 1650, "Again"),
        Cue(1650, 1660, "Again"),
        Cue(1660, 3000, "Again\nAgain"),
        Cue(3000, 3010, "Again"),
        Cue(3010, 4100, "Again\nOn the water"),
        Cue(4100, 5500, "On the water\nAgain"),
        Cue(6000, 7000, "Again"),
        Cue(7000, 8000, "Again"),
        Cue(26000, 28000, "Once more\nAgain"),
    )
    transcript = Transcript.search(cues, "again", threading.Event())
    assert [r["startMs"] for r in transcript.page(0, 40)] == [
        0,
        1660,
        4100,
        6000,
        7000,
        26000,
    ]
    assert transcript.page(1, 1)[0]["text"] == "Again"


def test_search_only_carries_whole_lines_at_a_continuous_boundary():
    cues = (
        Cue(0, 1000, "Start\nMorning\nLight"),
        Cue(1000, 2500, "Morning\nLight\nReturns"),
        Cue(2500, 3500, "Returns again"),
        Cue(3500, 4500, "Returns again"),
        Cue(4500, 6500, "Returns again\nat dawn"),
        Cue(7000, 8000, "at dawn\nOnce more"),
    )
    stop = threading.Event()
    found = Transcript.search(cues, "morning light returns", stop)
    assert found.matches == ((0, 1),)
    assert found.page(0, 1)[0]["text"] == "Start Morning Light Returns"
    assert Transcript.search(cues, "returns", stop).matches == ((1, 1), (2, 2), (3, 3))
    assert Transcript.search(cues, "at dawn", stop).matches == ((4, 4), (5, 5))


def test_read_limits_and_invalid_timing():
    with pytest.raises(ValueError, match="read limit"):
        parse_srt("x" * (MAX_BYTES + 1))
    assert not parse_srt("1\n00:99:00,000 --> 00:99:01,000\nBad\n")
    assert not parse_srt("1\n00:00:02,000 --> 00:00:01,000\nBackwards\n")


def test_indexed_timeline_handles_many_expired_cues():
    timeline = CueTimeline(
        tuple(Cue(n * 1000, n * 1000 + 500, str(n)) for n in range(50000))
    )
    assert timeline.text_at(49000000) == "49000"
    assert timeline.text_at(49000500) == ""


def test_bounded_child_cancelled_and_reaped():
    import sys

    cancelled = threading.Event()
    cancelled.set()
    with pytest.raises(ValueError):
        bounded_capture(
            [sys.executable, "-c", "import time; time.sleep(20)"], cancelled
        )


def test_actual_two_saved_tracks_extract_readonly(tmp_path):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("Existing FFmpeg unavailable")
    original = tmp_path / "original.srt"
    translated = tmp_path / "translated.srt"
    original.write_text("1\n00:00:00,000 --> 00:00:01,500\nOriginal\n")
    translated.write_text("1\n00:00:00,000 --> 00:00:01,500\nTraducido\n")
    media = tmp_path / "fictional.mp4"
    subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=s=32x32:d=2",
            "-i",
            str(original),
            "-i",
            str(translated),
            "-map",
            "0:v",
            "-map",
            "1:s",
            "-map",
            "2:s",
            "-c:v",
            "libx264",
            "-c:s",
            "mov_text",
            "-metadata:s:s:0",
            "language=eng",
            "-metadata:s:s:0",
            "handler_name=Original captions (manual)",
            "-metadata:s:s:1",
            "language=spa",
            str(media),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    identity = file_identity(media)
    cancel = threading.Event()
    catalog = probe_saved_subtitles(ffmpeg, media, cancel, None)
    assert catalog["original"]["index"] == 1
    assert catalog["translations"][0]["index"] == 2
    assert (
        CueTimeline(extract_saved_cues(ffmpeg, media, 1, cancel)).text_at(500)
        == "Original"
    )
    assert (
        CueTimeline(extract_saved_cues(ffmpeg, media, 2, cancel)).text_at(500)
        == "Traducido"
    )
    assert file_identity(media) == identity


def test_subtitle_track_summary_closed_backcompatible_and_no_secrets():
    from yt_downloader.subtitle_cues import sanitize_subtitle_tracks

    rows = [
        {
            "language": "rus",
            "role": "original",
            "source_kind": "manual",
            "url": "SECRET",
        },
        {
            "language": "eng",
            "role": "translated",
            "source_kind": "automatic_translation",
            "provider": "SECRET",
        },
    ]
    clean = sanitize_subtitle_tracks(rows)
    assert clean == [
        {"language": "ru", "role": "original", "source_kind": "manual"},
        {
            "language": "en",
            "role": "translated",
            "source_kind": "automatic_translation",
        },
    ]
    assert (
        sanitize_history_record({"vodforge_subtitle_tracks": rows}, "/tmp/fictional")[
            "vodforge_subtitle_tracks"
        ]
        == clean
    )
    assert not sanitize_subtitle_tracks(rows * 2)
    assert not sanitize_subtitle_tracks([rows[0], rows[0]])
    assert not sanitize_subtitle_tracks(
        [{**rows[0], "source_kind": "automatic_translation"}]
    )
