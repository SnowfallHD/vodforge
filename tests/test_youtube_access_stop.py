"""Failures a signed-in YouTube account can fix lead to YouTube access."""

from __future__ import annotations

import urllib.error
from pathlib import Path

import pytest

import yt_downloader.download_error_presentation as presentation
import yt_downloader.download_service as app_module
from tests.test_metadata_helpers import _worker_test_app, _worker_test_job
from yt_downloader.download_error_presentation import (
    YouTubeAccessMessage,
    download_error_message,
    known_youtube_cause_message,
    recovery_hint,
    youtube_access_need,
    youtube_access_worth_offering,
)
from yt_downloader.failure_diagnostics import SourceSelectionError, capture_failure
from yt_downloader.models import DownloadOutcome

WATCH = "https://www.youtube.com/watch?v=video000001"
# What yt-dlp says for each video a particular account could play.
ACCOUNT_ERRORS = {
    "age_restricted": "Sign in to confirm your age. This video may be inappropriate "
    "for some users. Use --cookies-from-browser or --cookies for the authentication.",
    "members_only": "Join this channel to get access to members-only content like this "
    "video, and other exclusive perks.",
    "premium_only": "This video is only available to Music Premium members",
    "private_video": "Private video. Sign in if you've been granted access to this "
    "video. Use --cookies-from-browser or --cookies for the authentication.",
}


def refused():
    error = RuntimeError("unable to download video data: HTTP Error 403: Forbidden")
    error.__cause__ = urllib.error.HTTPError(WATCH, 403, "Forbidden", None, None)
    return error


def unavailable(job, failure):
    job.failure_stage = "analysis"
    if failure != "empty":
        job.extractor_warnings.add("po_token_required")
    stream = "audio" if failure == "audio" else "video"
    message = f"No usable {stream} source was available."
    error = SourceSelectionError(message, [])
    error.observe_extractor_info({"formats": [{}] if failure == "filtered" else []})
    raise error


def _playlist_app(monkeypatch, failures):
    """Run a playlist whose items fail as listed: "bot", "403", an account code
    or "other". "ok" is a video that was already saved."""
    monkeypatch.setattr(app_module, "load_yt_dlp", lambda: object())
    monkeypatch.setattr(app_module, "write_diagnostic", lambda _message: None)
    monkeypatch.setattr(
        app_module, "append_batch_failure_report", lambda *_args, **_kwargs: None
    )
    app = _worker_test_app()
    entries = [
        {
            "id": f"v{index}",
            "title": f"Video {index}",
            "webpage_url": f"https://www.youtube.com/watch?v=video{index:06d}",
        }
        for index in range(1, len(failures) + 1)
    ]
    app._expand_download_source = lambda *_args, **_kwargs: (
        app_module._ExpandedDownloadSource(
            playlist_info={"id": "playlist", "title": "Playlist"}, entries=entries
        )
    )
    analyzed = []

    def analyze_item(job, _ytdlp, _network, item, *_args, **_kwargs):
        analyzed.append(item.index)
        # The real logger records yt-dlp's warning; analysis then finds no formats.
        job.extractor_warnings.clear()
        failure = failures[item.index - 1]
        if failure in {"formats", "empty", "filtered", "audio"}:
            unavailable(job, failure)
        if failure == "bot":
            job.extractor_warnings.add("bot_challenge")
            raise RuntimeError("No usable video source was available.")
        if failure == "403":
            raise refused()
        if failure in ACCOUNT_ERRORS:
            raise RuntimeError(f"ERROR: [youtube] x: {ACCOUNT_ERRORS[failure]}")
        raise RuntimeError("provider failure")

    app._analyze_download_item = analyze_item
    coordinate = app._coordinate_download_item

    def coordinate_or_reuse(job, source, item, result):
        if failures[item.index - 1] != "ok":
            return coordinate(job, source, item, result)
        analyzed.append(item.index)
        return app_module.replace(
            result,
            outcome=result.outcome.combined_with(DownloadOutcome(success_count=1)),
        )

    app._coordinate_download_item = coordinate_or_reuse
    return app, analyzed


@pytest.fixture(autouse=True)
def readable_browsers(monkeypatch):
    """Word the steps as on a Mac; one test below covers Windows."""
    monkeypatch.setattr(
        presentation, "available_cookie_browsers", lambda: ["Safari", "Firefox"]
    )


def _terminals(app):
    return [
        (kind, payload)
        for kind, payload in app.events.queue
        if kind in {"done", "partial", "stopped", "error"}
    ]


@pytest.mark.parametrize("use_cookies", [False, True])
def test_bot_check_on_three_videos_in_a_row_stops_the_playlist(
    monkeypatch, tmp_path: Path, use_cookies
):
    app, analyzed = _playlist_app(monkeypatch, ["bot"] * 10)
    job = _worker_test_job(tmp_path)
    job.use_cookies = use_cookies

    outcome = app._download_worker_single(job)

    assert analyzed == [1, 2, 3]
    assert outcome == DownloadOutcome(failure_count=3)
    [(kind, message)] = _terminals(app)
    assert kind == "error"
    assert isinstance(message, YouTubeAccessMessage)
    assert message.action == "open_youtube_access"
    assert "3 videos in a row" in message.summary
    assert any("choose Browser" in step for step in message.steps) is not use_cookies
    assert any("cookies.txt" in step for step in message.steps) is use_cookies
    assert "VPN" in message.tip and "VPN" in message
    logs = [payload["line"] for kind, payload in app.events.queue if kind == "job_log"]
    assert any("stopped before the remaining 7 video(s)" in line for line in logs)
    assert job.failure_diagnostic.reason == "authentication_required"


def test_unrelated_failures_break_the_streak_and_the_playlist_continues(
    monkeypatch, tmp_path: Path
):
    app, analyzed = _playlist_app(
        monkeypatch, ["bot", "bot", "other", "bot", "bot", "other"]
    )

    outcome = app._download_worker_single(_worker_test_job(tmp_path))

    assert analyzed == [1, 2, 3, 4, 5, 6]
    assert outcome == DownloadOutcome(failure_count=6)
    [(kind, message)] = _terminals(app)
    assert kind == "error"
    assert message.kind == "bot_challenge"
    assert message.summary == "YouTube blocked 4 videos in this list."


def test_bot_check_on_the_last_videos_finishes_without_an_early_stop(
    monkeypatch, tmp_path: Path
):
    app, analyzed = _playlist_app(monkeypatch, ["other", "bot", "bot", "bot"])

    app._download_worker_single(_worker_test_job(tmp_path))

    assert analyzed == [1, 2, 3, 4]
    [(kind, message)] = _terminals(app)
    assert kind == "error"
    assert message.summary == "YouTube blocked 3 videos in this list."
    assert "stopped" not in message


def test_single_video_bot_check_offers_youtube_access(monkeypatch, tmp_path: Path):
    app, analyzed = _playlist_app(monkeypatch, ["bot"])

    app._download_worker_single(
        _worker_test_job(tmp_path, url="https://www.youtube.com/watch?v=v1")
    )

    assert analyzed == [1]
    [(kind, message)] = _terminals(app)
    assert kind == "error"
    assert isinstance(message, YouTubeAccessMessage)
    assert "couldn't read this video" in message.summary


@pytest.mark.parametrize("use_cookies", [False, True])
@pytest.mark.parametrize("kind", ["bot_challenge", "http_forbidden", *ACCOUNT_ERRORS])
def test_windows_is_never_told_to_pick_a_browser_it_cannot_read(
    monkeypatch, kind, use_cookies
):
    def steps(browsers):
        monkeypatch.setattr(
            presentation, "available_cookie_browsers", lambda: list(browsers)
        )
        return " ".join(
            presentation.youtube_access_message(kind=kind, cookies_on=use_cookies).steps
        )

    windows = steps(["Firefox"])
    assert "cookies.txt" in windows
    assert "ick a browser" not in windows and "pick another browser" not in windows
    assert ("Firefox" in windows) is not use_cookies
    assert "Firefox" not in steps(["Safari", "Google Chrome", "Firefox"])


def test_provider_bot_text_offers_youtube_access():
    message = download_error_message(
        RuntimeError("ERROR: [youtube] v1: Sign in to confirm you're not a bot")
    )
    assert isinstance(message, YouTubeAccessMessage)
    assert message.action_label == "YouTube access"


def test_kept_videos_keep_the_structured_message():
    message = app_module.youtube_access_message(stopped_after=3).with_kept(1)
    assert isinstance(message, YouTubeAccessMessage)
    assert message.kept == "1 finished video was kept."
    assert message.steps and message.tip
    assert str(message).startswith("1 finished video was kept.")
    assert message.presentation()["kept"] == message.kept
    assert message.title() == str(message).title()  # str.title() is not shadowed


def _diagnostic(error, *warnings):
    return capture_failure(error, stage="download", extractor_warnings=set(warnings))


@pytest.mark.parametrize("code", ACCOUNT_ERRORS)
@pytest.mark.parametrize("use_cookies", [False, True])
def test_videos_for_certain_accounts_offer_youtube_access(
    monkeypatch, tmp_path: Path, code, use_cookies
):
    app, _analyzed = _playlist_app(monkeypatch, [code])
    job = _worker_test_job(tmp_path, url=WATCH)
    job.use_cookies = use_cookies

    app._download_worker_single(job)

    [(kind, message)] = _terminals(app)
    assert (kind, message.kind) == ("error", code)
    assert job.retry_hint == "access"
    assert job.failure_diagnostic.failure_code == code
    # A VPN does not change which account you have.
    assert message.tip == "" and "VPN" not in message
    assert any("choose Browser" in step for step in message.steps) is not use_cookies


def test_one_refused_video_suggests_retrying_and_keeps_the_access_button(
    monkeypatch, tmp_path: Path
):
    app, _analyzed = _playlist_app(monkeypatch, ["403"])
    job = _worker_test_job(tmp_path, url=WATCH)

    app._download_worker_single(job)

    [(_kind, message)] = _terminals(app)
    assert not isinstance(message, YouTubeAccessMessage)
    assert "often temporary" in message and "retry" in message
    assert job.retry_hint == "access"


@pytest.mark.parametrize("between", [None, "ok", "other"])
def test_a_second_refused_run_in_a_row_explains_youtube_access(
    monkeypatch, tmp_path: Path, between
):
    tally = {"runs": 0}
    seen = []
    for failure in filter(None, ["403", between, "403"]):
        app, _analyzed = _playlist_app(monkeypatch, [failure])
        app.refusals = tally  # the app shares one tally with every worker
        app._download_worker_single(_worker_test_job(tmp_path, url=WATCH))
        seen.append(_terminals(app)[-1][1])

    offered = isinstance(seen[-1], YouTubeAccessMessage)
    assert offered is (between is None)
    assert not isinstance(seen[0], YouTubeAccessMessage)
    if offered:
        assert seen[-1].kind == "http_forbidden"
        assert seen[-1].steps[0].startswith("Wait a few minutes, then retry.")


@pytest.mark.parametrize("use_cookies", [False, True])
def test_three_refused_videos_in_a_row_stop_the_playlist(
    monkeypatch, tmp_path: Path, use_cookies
):
    app, analyzed = _playlist_app(monkeypatch, ["ok", "403", "403", "403", "403"])
    job = _worker_test_job(tmp_path)
    job.use_cookies = use_cookies

    app._download_worker_single(job)

    assert analyzed == [1, 2, 3, 4]
    [(kind, message)] = _terminals(app)
    assert (kind, message.kind) == ("partial", "http_forbidden")
    assert message.kept == "1 finished video was kept."
    assert "refused 3 videos in a row" in message.summary
    assert message.summary in message and message.heading not in message
    assert "Wait a few minutes, then retry" in message
    assert "Settings → YouTube access" in message
    # Someone already signed in is not told to sign in.
    assert any("choose Browser" in step for step in message.steps) is not use_cookies
    assert any("another browser" in step for step in message.steps) is use_cookies
    logs = [payload["line"] for kind, payload in app.events.queue if kind == "job_log"]
    assert any(
        "YouTube refused 3 videos in a row" in line and "remaining 1 video(s)" in line
        for line in logs
    )


def test_a_stop_with_nothing_saved_keeps_the_refusal_as_its_cause(
    monkeypatch, tmp_path: Path
):
    app, _analyzed = _playlist_app(monkeypatch, ["403"] * 5)
    job = _worker_test_job(tmp_path)

    app._download_worker_single(job)

    [(kind, message)] = _terminals(app)
    assert (kind, message.kind) == ("error", "http_forbidden")
    assert job.failure_diagnostic.failure_code == "http_forbidden"
    assert job.retry_hint == "access"


def test_videos_for_certain_accounts_never_stop_a_playlist(monkeypatch, tmp_path: Path):
    plan = ["age_restricted"] * 4 + ["members_only", "ok"]
    app, analyzed = _playlist_app(monkeypatch, plan)

    app._download_worker_single(_worker_test_job(tmp_path))

    assert analyzed == [1, 2, 3, 4, 5, 6]
    [(kind, message)] = _terminals(app)
    assert (kind, message.kind) == ("partial", "age_restricted")
    assert message.heading == "Some videos need a signed-in account"
    assert message.summary.startswith("5 videos are limited to certain accounts")


@pytest.mark.parametrize(
    "blocks, offered",
    [
        ({}, ""),
        ({"http_forbidden": 1}, ""),
        ({"http_forbidden": 2}, "http_forbidden"),
        ({"private_video": 9}, ""),
        ({"private_video": 9, "members_only": 1}, "members_only"),
        ({"age_restricted": 3, "bot_challenge": 1}, "bot_challenge"),
        ({"age_restricted": 1, "http_forbidden": 1}, "age_restricted"),
    ],
)
def test_a_finished_list_only_interrupts_when_signing_in_could_help(blocks, offered):
    assert youtube_access_worth_offering(blocks) == offered


def _url_list(monkeypatch, tmp_path, plan, *, use_cookies=False):
    monkeypatch.setattr(app_module, "reset_batch_failure_report", lambda: None)
    app, _analyzed = _playlist_app(monkeypatch, ["other"])
    urls = [
        f"https://www.youtube.com/watch?v=video{index:06d}"
        for index in range(len(plan))
    ]
    started = []

    def run(job, _ytdlp, _network, _item, *_args, **_kwargs):
        failure = plan[urls.index(job.url)]
        started.append(failure)
        job.extractor_warnings.clear()
        if failure in {"formats", "empty", "filtered", "audio"}:
            unavailable(job, failure)
        if failure == "bot":
            job.extractor_warnings.add("bot_challenge")
            raise RuntimeError("No usable video source was available.")
        if failure == "403":
            raise refused()
        if failure in ACCOUNT_ERRORS:
            raise RuntimeError(ACCOUNT_ERRORS[failure])
        raise RuntimeError("provider failure")

    app._analyze_download_item = run
    app._expand_download_source = lambda job, *_args, **_kwargs: (
        app_module._ExpandedDownloadSource(
            playlist_info={},
            entries=[{"id": "x", "title": "X", "webpage_url": job.url}],
        )
    )
    coordinate = type(app)._coordinate_download_item

    def coordinate_or_reuse(job, source, item, result):
        if plan[urls.index(job.url)] != "ok":
            return coordinate(app, job, source, item, result)
        started.append("ok")
        return app_module.replace(
            result,
            outcome=result.outcome.combined_with(DownloadOutcome(success_count=1)),
        )

    app._coordinate_download_item = coordinate_or_reuse
    job = _worker_test_job(tmp_path, url=urls[0])
    job.urls = urls
    job.batch_mode = True
    job.use_cookies = use_cookies
    app._download_worker(job)
    return app, job, started


@pytest.mark.parametrize(
    "failure, code", [("bot", "bot_challenge"), ("403", "http_forbidden")]
)
def test_a_url_list_stops_after_three_blocked_links(
    monkeypatch, tmp_path, failure, code
):
    app, _job, started = _url_list(monkeypatch, tmp_path, ["ok"] + [failure] * 9)

    assert started == ["ok", failure, failure, failure]
    [(kind, message)] = _terminals(app)
    assert (kind, message.kind) == ("partial", code)
    assert message.kept == "1 finished video was kept."
    assert "3 videos in a row" in message.summary


def test_a_url_list_with_nothing_saved_offers_youtube_access(monkeypatch, tmp_path):
    app, job, started = _url_list(monkeypatch, tmp_path, ["bot"] * 9)

    assert len(started) == 3
    [(kind, message)] = _terminals(app)
    assert (kind, message.kind) == ("error", "bot_challenge")
    assert job.retry_hint == "access"
    assert job.failure_diagnostic.extractor_warning == "bot_challenge"


def test_a_url_list_explains_scattered_blocks_once_at_the_end(monkeypatch, tmp_path):
    plan = ["bot", "ok", "bot", "other", "members_only", "ok"]
    app, job, started = _url_list(monkeypatch, tmp_path, plan)

    assert started == plan
    assert job.access_blocks == {"bot_challenge": 2, "members_only": 1}
    [(kind, message)] = _terminals(app)
    assert (kind, message.kind) == ("partial", "bot_challenge")
    assert message.summary == "YouTube blocked 2 videos in this list."


def test_a_url_list_of_ordinary_failures_does_not_mention_youtube_access(
    monkeypatch, tmp_path
):
    app, _job, _started = _url_list(monkeypatch, tmp_path, ["ok", "other", "403", "ok"])

    [(kind, message)] = _terminals(app)
    assert kind == "partial"
    assert not isinstance(message, YouTubeAccessMessage)


@pytest.mark.parametrize("code", [*ACCOUNT_ERRORS, "http_forbidden"])
def test_other_sites_are_not_sent_to_youtube_access(code):
    error = (
        refused() if code == "http_forbidden" else RuntimeError(ACCOUNT_ERRORS[code])
    )
    diagnostic = _diagnostic(error)
    assert diagnostic.failure_code == code
    assert youtube_access_need(diagnostic, youtube=True) == code
    assert youtube_access_need(diagnostic, youtube=False) == ""
    assert recovery_hint(error, diagnostic, youtube=True) == "access"
    assert recovery_hint(error, diagnostic) != "access"


def test_a_refusal_after_a_failed_player_check_suggests_an_update():
    # Signing in does not repair VODForge's own YouTube solver; an update does.
    error = refused()
    diagnostic = _diagnostic(error, "challenge_solving_failed")
    assert youtube_access_need(diagnostic, youtube=True) == ""
    assert recovery_hint(error, diagnostic, youtube=True) == "update"
    assert "Check for updates" in known_youtube_cause_message(diagnostic)


@pytest.mark.parametrize("batch", [False, True])
@pytest.mark.parametrize("prefix", [[], ["ok"], ["other", "ok"]])
def test_empty_youtube_video_formats_stop_early_with_specific_advice(
    tmp_path, monkeypatch, batch, prefix
):
    plan = prefix + ["formats"] * 13
    if batch:
        app, job, attempted = _url_list(monkeypatch, tmp_path, plan)
    else:
        app, attempted = _playlist_app(monkeypatch, plan)
        job = _worker_test_job(tmp_path)
        app._download_worker(job)
    assert len(attempted) == len(prefix) + 3
    [(kind, message)] = _terminals(app)
    assert kind == ("partial" if "ok" in prefix else "error")
    assert ("1 finished video was kept" in message) == ("ok" in prefix)
    assert "no video formats for 3 videos in a row" in message
    assert "Check for updates" in message and "Retry" in message
    assert not isinstance(message, YouTubeAccessMessage)
    assert "sign in" not in message.lower() and "token" not in message.lower()
    assert not job.access_blocks
    assert job.failure_diagnostic.failure_code == "no_video_stream"
    assert job.failure_diagnostic.extractor_warning == "po_token_required"
    assert job.retry_hint == "update"


@pytest.mark.parametrize("batch", [False, True])
@pytest.mark.parametrize("between", ["ok", "empty", "audio", "filtered", "403", "bot"])
def test_format_stop_requires_consecutive_matches(
    tmp_path, monkeypatch, batch, between
):
    plan = ["formats", "formats", between, "formats", "formats", "ok"]
    if batch:
        _app, _job, attempted = _url_list(monkeypatch, tmp_path, plan)
    else:
        app, attempted = _playlist_app(monkeypatch, plan)
        app._download_worker(_worker_test_job(tmp_path))
    assert len(attempted) == len(plan)


def test_no_format_warning_cannot_stop_an_unrelated_site(monkeypatch, tmp_path):
    app, attempted = _playlist_app(monkeypatch, ["formats"] * 4)
    expand = app._expand_download_source

    def other_site(*args, **kwargs):
        source = expand(*args, **kwargs)
        for row in source.entries:
            row["webpage_url"] = "https://example.org/" + row["id"]
        return source

    app._expand_download_source = other_site
    app._download_worker(_worker_test_job(tmp_path, url="https://example.org/list"))
    assert len(attempted) == 4
