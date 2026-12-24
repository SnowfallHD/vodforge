"""A playlist or URL list stops when the connection fails video after video."""

from __future__ import annotations

import pytest

import yt_downloader.download_service as app_module
from tests.test_metadata_helpers import _worker_test_app, _worker_test_job
from tests.test_youtube_access_stop import _playlist_app, _terminals
from yt_downloader.models import DownloadOutcome


def _app(monkeypatch, plan):
    """Items time out ("net"), fail otherwise ("other") or are reused ("ok")."""
    app, analyzed = _playlist_app(monkeypatch, plan)
    provider_failure = app._analyze_download_item

    def analyze(job, ytdlp, network, item, *args, **kwargs):
        if plan[item.index - 1] == "net":
            analyzed.append(item.index)
            job.extractor_warnings.clear()
            raise TimeoutError("timed out")
        return provider_failure(job, ytdlp, network, item, *args, **kwargs)

    app._analyze_download_item = analyze
    coordinate = app._coordinate_download_item

    def coordinate_or_reuse(job, source, item, result):
        if plan[item.index - 1] != "ok":
            return coordinate(job, source, item, result)
        analyzed.append(item.index)
        return app_module.replace(
            result,
            outcome=result.outcome.combined_with(DownloadOutcome(success_count=1)),
        )

    app._coordinate_download_item = coordinate_or_reuse
    return app, analyzed


def test_three_connection_failures_in_a_row_stop_the_playlist(monkeypatch, tmp_path):
    app, analyzed = _app(monkeypatch, ["net"] * 46)
    job = _worker_test_job(tmp_path)

    outcome = app._download_worker_single(job)

    assert analyzed == [1, 2, 3]
    assert outcome == DownloadOutcome(failure_count=3)
    [(kind, message)] = _terminals(app)
    assert kind == "error"
    assert "3 videos in a row" in message and "choose Retry" in message
    assert job.failure_diagnostic.reason == "network"
    logs = [payload["line"] for kind, payload in app.events.queue if kind == "job_log"]
    assert any("stopped before the remaining 43 video(s)" in line for line in logs)


def test_finished_videos_are_kept_when_the_connection_fails(monkeypatch, tmp_path):
    app, analyzed = _app(monkeypatch, ["ok", "ok", "net", "net", "net", "ok"])

    app._download_worker_single(_worker_test_job(tmp_path))

    assert analyzed == [1, 2, 3, 4, 5]
    [(kind, message)] = _terminals(app)
    assert kind == "partial"
    assert message.startswith("2 finished videos were kept.")


@pytest.mark.parametrize("between", ["ok", "other"])
def test_intermittent_connection_failures_do_not_stop_the_playlist(
    monkeypatch, tmp_path, between
):
    plan = ["net", "net", between, "net", "net", between]
    app, analyzed = _app(monkeypatch, plan)

    app._download_worker_single(_worker_test_job(tmp_path))

    assert analyzed == [1, 2, 3, 4, 5, 6]


def test_url_list_stops_when_the_connection_fails(monkeypatch, tmp_path):
    monkeypatch.setattr(app_module, "write_diagnostic", lambda _message: None)
    monkeypatch.setattr(app_module, "load_yt_dlp", lambda: object())
    for name in ("append_batch_failure_report", "reset_batch_failure_report"):
        monkeypatch.setattr(app_module, name, lambda *_args, **_kwargs: None)
    app = _worker_test_app()
    started = []

    def expand(job, *_args, **_kwargs):
        started.append(job.url)
        raise TimeoutError("timed out")

    app._expand_download_source = expand
    job = _worker_test_job(tmp_path)
    job.urls = [f"https://www.youtube.com/watch?v=vftest{n:05d}" for n in range(10)]
    job.batch_mode = True

    app._download_worker(job)

    assert started == job.urls[:3]
    [(kind, message)] = _terminals(app)
    assert kind == "error" and "3 videos in a row" in message
    assert job.failure_diagnostic.reason == "network"
