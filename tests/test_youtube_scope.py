"""Share-link identity must agree across admission, lookup, execution and recovery."""

from __future__ import annotations

from dataclasses import replace

import pytest

from tests.test_run_identity import make_job
from yt_downloader import download_service as service
from yt_downloader.history import sanitize_durable_url
from yt_downloader.playlist_selection import picker_playlist_id
from yt_downloader.run_identity import matching_attempt
from yt_downloader.run_state import deserialize_download_job, serialize_download_job

VIDEO = "firstvid001"
LIST = "PLfixture"
WATCH = f"https://www.youtube.com/watch?v={VIDEO}&list={LIST}"


@pytest.mark.parametrize(
    "source",
    [
        f"https://www.youtube.com/watch?v={VIDEO}&list={LIST}",
        f"https://music.youtube.com/watch?v={VIDEO}&list={LIST}",
        f"https://youtu.be/{VIDEO}?list={LIST}",
        f"https://m.youtube.com/shorts/{VIDEO}?list={LIST}",
        f"https://www.youtube.com/live/{VIDEO}?list={LIST}",
        f"https://www.youtube.com/embed/{VIDEO}?list={LIST}",
    ],
)
def test_all_video_entry_points_keep_one_identity_after_cold_restart(tmp_path, source):
    url = source + "&si=private&index=42#private"
    assert picker_playlist_id(url) == LIST
    assert service.download_link_error(url) is None
    assert service.prepare_batch_item_url(url) == (url, True)
    assert service.youtube_url_video_id(url) == VIDEO
    assert service.youtube_url_playlist_id(url) == LIST
    assert service.canonical_youtube_url({}, url) == WATCH
    assert "list=" not in service.clean_single_video_url(url)
    assert sanitize_durable_url(url, preserve_youtube_context=True) == WATCH
    ordinary = replace(
        make_job(tmp_path), url=WATCH, urls=[WATCH], single_video_only=True
    )
    original = replace(ordinary, url=url, urls=[url])
    restored = deserialize_download_job(serialize_download_job(original))
    assert restored.url == WATCH and restored.urls == [WATCH]
    assert restored.single_video_only
    assert matching_attempt(original, [ordinary]) is ordinary


@pytest.mark.parametrize(
    "url",
    [
        WATCH + "&v=othervid002",
        WATCH + "&list=PLother",
        WATCH + "&list=",
        f"https://www.youtube.com/shorts/{VIDEO}?v=othervid002&list={LIST}",
        f"https://youtu.be/{VIDEO}?list={LIST}&v=othervid002",
        f"https://www.youtube.com/playlist?list={LIST}&v={VIDEO}",
    ],
)
def test_ambiguous_input_cannot_change_scope_on_restart(url):
    assert not picker_playlist_id(url)
    assert not service.youtube_url_video_id(url)
    assert not sanitize_durable_url(url, preserve_youtube_context=True)
    with pytest.raises(ValueError, match="link"):
        service.prepare_batch_item_url(url)


def test_other_hosts_do_not_acquire_youtube_identity():
    url = WATCH.replace("youtube.com", "youtube.com.example.org")
    assert not picker_playlist_id(url)
    assert not service.youtube_url_video_id(url)
    assert not service.youtube_url_playlist_id(url)
    assert not service.canonical_youtube_url({}, url)
    assert service.prepare_batch_item_url(url) == (url, False)


def test_single_mix_video_skips_playlist_lookup(tmp_path):
    url = f"https://www.youtube.com/watch?v={VIDEO}&list=RD{VIDEO}"
    job = replace(make_job(tmp_path), url=url, urls=[url], single_video_only=True)
    source = service.DownloadWorkerCore()._expand_download_source(
        job,
        None,
        service.ProviderNetworkCoordinator(),
        control_check=lambda: None,
        blocking_step_cancelled=lambda: False,
    )
    assert source.playlist_info["playlist_id"] == "RD" + VIDEO
    assert source.entries == [
        {"id": VIDEO, "webpage_url": f"https://www.youtube.com/watch?v={VIDEO}"}
    ]
