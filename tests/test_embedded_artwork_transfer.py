"""yt-dlp is only ever handed artwork addresses that VODForge allows."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from urllib.error import HTTPError

import pytest

from tests.test_transfer_refresh import prepared
from tests.worker_fixtures import (
    _worker_test_app,
    _worker_test_export_plan,
    _worker_test_job,
)
from yt_downloader import download_service as service
from yt_downloader.export_planning import build_mp3_export_plan
from yt_downloader.models import OutputType
from yt_downloader.thumbnail_network import UntrustedArtworkError

URL = "https://www.youtube.com/watch?v=abcdefghijk"
TRUSTED = "https://i.ytimg.com/vi/abcdefghijk/maxresdefault.jpg"
UNTRUSTED = (
    "https://yt3.googleusercontent.com/album=w544-h544",
    "http://169.254.169.254/latest/meta-data",
)
MIXED = [UNTRUSTED[0], TRUSTED, UNTRUSTED[1]]


def with_artwork(info, urls):
    return {
        **deepcopy(info),
        "thumbnail": urls[-1],
        "thumbnails": [{"url": url} for url in urls],
    }


def artwork(info):
    return [info["thumbnail"], *(item["url"] for item in info["thumbnails"])]


class Transfers:
    """A stand-in yt-dlp that records what it is asked to fetch."""

    def __init__(self, path, rejected):
        self.path, self.rejected = path, rejected
        self.received, self.options = [], []

    def YoutubeDL(self, options):
        owner = self

        class Downloader:
            cookiejar = ()
            params = options

            def __enter__(self):
                return self

            def __exit__(self, *_error):
                return False

            def process_ie_result(self, info, download):
                assert download
                owner.received.append(info)
                owner.options.append(options)
                if len(owner.received) == 1 and owner.rejected:
                    if owner.rejected == "audio":
                        for hook in options["progress_hooks"]:
                            hook(
                                {
                                    "status": "finished",
                                    "filename": str(owner.path),
                                    "info_dict": {"format_id": "137"},
                                }
                            )
                    url = info["formats"][-1]["url"]
                    raise HTTPError(url, 403, "Forbidden", None, None)
                return info

        return Downloader()


def run(tmp_path, monkeypatch, kind, rejected, first, refreshed, *, embed=True):
    worker = _worker_test_app()
    worker._find_ffmpeg = lambda: "synthetic-ffmpeg"
    worker._find_deno = lambda: None
    monkeypatch.setattr(service, "write_diagnostic", lambda *_args: None)
    monkeypatch.setattr(service, "ytdlp_ffmpeg_location", lambda value: value)
    info, fresh, path, _guard = prepared(tmp_path)
    for value in (info, fresh):
        value["formats"][0]["format_id"] = "137"
        value["formats"][1]["format_id"] = "140"
        if kind == "MP3":
            value["formats"] = value["formats"][1:]
        elif rejected == "link":
            value["formats"] = value["formats"][:1]
    if kind == "MP4" and rejected == "link":
        fresh["formats"][0]["url"] = "https://example.invalid/video-fresh"
    info, fresh = with_artwork(info, first), with_artwork(fresh, refreshed)
    job = _worker_test_job(tmp_path, url=URL)
    if kind == "MP3":
        job = replace(
            job,
            output_type=OutputType.MP3,
            mp3_settings=replace(job.mp3_settings, embed_cover_art=embed),
        )
        plan = build_mp3_export_plan(info, job.mp3_settings)
    else:
        job = replace(job, embed_thumbnail=embed, include_captions=False)
        plan = _worker_test_export_plan()
        if rejected == "link":
            plan = replace(plan, format_selector="137")
    analyses = []

    def analyze(*_args, **_kwargs):
        analyses.append(True)
        return fresh, ()

    monkeypatch.setattr(service, "_analyze_source_formats_step", analyze)
    monkeypatch.setattr(
        service, "run_cancellable_blocking_step", lambda step, *_a, **_kw: step()
    )
    transfers = Transfers(path, rejected)
    try:
        worker._download_item_to_staging(
            job,
            transfers,
            service.ProviderNetworkCoordinator(),
            service._DownloadItemContext(info, 1, 1, URL, "Synthetic item"),
            {},
            service._AnalyzedDownloadItem(info, info, plan, (), False),
            tmp_path,
            control_check=lambda: None,
            progress_callback=lambda _value: None,
        )
        error = None
    except Exception as exc:  # noqa: BLE001 - returned for the caller to check
        error = exc
    return transfers, analyses, error


# A single rejected link, and an audio link rejected after the video finished,
# refresh through separate code.
PATHS = [
    ("MP3", None),
    ("MP3", "link"),
    ("MP4", None),
    ("MP4", "link"),
    ("MP4", "audio"),
]


@pytest.mark.parametrize(("kind", "rejected"), PATHS)
def test_mixed_artwork_reaches_ytdlp_without_untrusted_hosts(
    tmp_path, monkeypatch, kind, rejected
):
    transfers, analyses, error = run(
        tmp_path, monkeypatch, kind, rejected, MIXED, MIXED
    )
    assert error is None
    assert len(transfers.received) == (2 if rejected else 1)
    assert len(analyses) == (1 if rejected else 0)
    for info, options in zip(transfers.received, transfers.options, strict=True):
        assert options["writethumbnail"] is True
        assert artwork(info) == [TRUSTED, TRUSTED]


@pytest.mark.parametrize("kind", ["MP3", "MP4"])
def test_only_untrusted_artwork_stops_before_any_transfer(tmp_path, monkeypatch, kind):
    transfers, _analyses, error = run(
        tmp_path, monkeypatch, kind, None, UNTRUSTED, UNTRUSTED
    )
    assert isinstance(error, UntrustedArtworkError)
    assert transfers.received == []


@pytest.mark.parametrize(
    ("kind", "rejected"), [path for path in PATHS if path[1] is not None]
)
def test_only_untrusted_artwork_after_a_refresh_is_never_fetched(
    tmp_path, monkeypatch, kind, rejected
):
    transfers, analyses, error = run(
        tmp_path, monkeypatch, kind, rejected, [TRUSTED], UNTRUSTED
    )
    assert isinstance(error, UntrustedArtworkError)
    assert len(transfers.received) == 1 and len(analyses) == 1
    assert artwork(transfers.received[0]) == [TRUSTED, TRUSTED]


@pytest.mark.parametrize("kind", ["MP3", "MP4"])
def test_untrusted_artwork_does_not_matter_when_none_is_embedded(
    tmp_path, monkeypatch, kind
):
    transfers, _analyses, error = run(
        tmp_path, monkeypatch, kind, None, UNTRUSTED, UNTRUSTED, embed=False
    )
    assert error is None
    assert len(transfers.received) == 1
    assert transfers.options[0]["writethumbnail"] is False
