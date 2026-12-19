"""The avatar in a playlist opens its saved channel and preserves Back."""

import pytest
from PySide6.QtCore import QObject, Qt
from PySide6.QtTest import QTest

from tests.qt_waits import until_settled
from tests.test_qt_click_reliability import center
from tests.test_qt_interaction_invariants import _close, _launch
from tests.test_qt_scene_port import polish_scene, saved, visual_item
from tests.test_qt_transcript import until
from yt_downloader.history import history_archive_owner
from yt_downloader.qt_quick import metadata_preview
from yt_downloader.qt_quick.scene_projection import library_scene, watch_scene


def playlist(tmp_path):
    return [
        dict(
            saved(tmp_path, title, "MP4"),
            webpage_url="https://www.youtube.com/watch?v=" + video,
            channel_id="creator-A",
            channel="Trails",
        )
        for title, video in (("Snow", "abcdefghijk"), ("Lake", "lmnopqrstuv"))
    ]


def test_playlist_avatar_requires_one_known_channel_even_when_filtered(tmp_path):
    records = playlist(tmp_path)
    group = library_scene(records, "playlists")["groups"][0]
    key = group["key"]
    records[1]["channel"] = "Trails renamed"
    expected = library_scene(records, "channels")["groups"][0]
    assert (
        library_scene(records, "group", key, "playlist")["playlistChannel"]["key"]
        == expected["key"]
    )
    records[1].update(channel="Trails", channel_id="creator-B")
    for query in ("", "Snow"):
        view = library_scene(records, "group", key, "playlist", query=query)
        assert view["media"] and not view["playlistChannel"]
    assert not watch_scene(records, "group", group_key=key, group_kind="playlist")[
        "playlistChannel"
    ]
    records[0].pop("channel")
    assert not library_scene(records[:1], "group", key, "playlist")["playlistChannel"]


def test_older_playlist_links_to_identified_copy_even_when_it_is_not_first(tmp_path):
    old, duplicate = playlist(tmp_path)
    for row in (old, duplicate):
        row.pop("channel_id")
        row["id"] = row["webpage_url"][-11:]
    recent = dict(
        duplicate,
        title="New copy",
        channel_id="UC" + "a" * 22,
        vodforge_output_path=str(tmp_path / "recent.mp4"),
    )
    records = [old, duplicate, recent]
    [playlist_group] = library_scene(records, "playlists")["groups"]
    [channel] = library_scene(records, "channels")["groups"]
    owner = history_archive_owner(recent)
    assert channel["owner"] == owner and channel["count"] == 3
    for query in ("", "Snow"):
        view = library_scene(
            records, "group", playlist_group["key"], "playlist", query=query
        )
        assert view["playlistChannel"]["key"] == channel["key"]
        assert view["playlistChannel"]["owner"] == owner
        channel_view = library_scene(
            records, "group", channel["key"], "channel", query=query
        )
        assert channel_view["channelProfile"] == view["playlistChannel"]
    watch = watch_scene(
        records, "group", group_kind="channel", group_key=channel["key"]
    )
    assert watch["groupFirstOwner"] == watch["channels"][0]["owner"] == owner
    assert "channel_id" not in old and "channel_id" not in duplicate

    # A name or video that points to two identified channels, or an ID on a
    # record whose link is a different video, cannot settle the older copies.
    for ambiguous in (
        [*records, dict(recent, channel_id="UC" + "b" * 22)],
        [old, duplicate, dict(recent, webpage_url=old["webpage_url"])],
    ):
        view = library_scene(ambiguous, "group", playlist_group["key"], "playlist")
        assert not view["playlistChannel"]
    other_site = dict(recent, webpage_url="https://example.com/watch")
    assert len(library_scene([old, duplicate, other_site], "channels")["groups"]) == 2


def test_channel_appears_once_when_only_newer_copies_have_an_id(tmp_path):
    def row(video, name="Depry january", **extra):
        return dict(
            saved(tmp_path, f"{video} {len(extra)}", "MP4"),
            id=video,
            webpage_url="https://www.youtube.com/watch?v=" + video,
            channel=name,
            playlist_id="",
            **extra,
        )

    first, second = "UC" + "a" * 22, "UC" + "b" * 22
    # The same video saved twice, outside any playlist.
    records = [row("abcdefghijk", channel_id=first), row("abcdefghijk")]
    [channel] = library_scene(records, "channels")["groups"]
    assert channel["count"] == 2
    assert library_scene(records, "home")["counts"]["channels"] == 1
    assert len(watch_scene(records, "channels")["channels"]) == 1

    # An older, different video from the only identified channel of that name.
    records.append(row("lmnopqrstuv"))
    assert len(library_scene(records, "channels")["groups"]) == 1
    # The same video still settles it after the channel was renamed.
    assert (
        len(
            library_scene([*records, row("abcdefghijk", "Old name")], "channels")[
                "groups"
            ]
        )
        == 1
    )
    # Two identified creators can share a name. Keep both, and leave the
    # older copy that could belong to either on its own.
    records.append(row("wxyzabcdefg", channel_id=second))
    counts = [g["count"] for g in library_scene(records, "channels")["groups"]]
    assert sorted(counts) == [1, 1, 2]


def test_channel_lists_only_its_own_named_playlists(tmp_path):
    records = playlist(tmp_path)
    loose = dict(saved(tmp_path, "Loose", "MP4"), playlist_id="", playlist_title="")
    loose.update(
        channel="Trails",
        channel_id="creator-A",
        webpage_url="https://www.youtube.com/watch?v=loosevid001",
    )
    mixed = [
        dict(
            row,
            title="Mix " + creator,
            playlist_id="mix",
            playlist_title="Mixed",
            channel_id=creator,
            channel=creator,
        )
        for row, creator in zip(records, ("creator-A", "creator-B"), strict=True)
    ]
    records += [loose, *mixed]
    key = next(
        g["key"]
        for g in library_scene(records, "channels")["groups"]
        if g["title"] == "Trails"
    )
    view = library_scene(records, "group", key, "channel")
    assert [g["title"] for g in view["groups"]] == ["One playlist"]
    assert len(view["media"]) == 4 and view["mediaHeading"] == "All Videos"
    assert not library_scene(records, "group", key, "channel", query="Loose")["groups"]
    assert library_scene(records, "group", key, "channel", query="one play")["groups"]
    assert not library_scene(records, "group", key, "channel", media_type="Audio")[
        "groups"
    ]
    opened = library_scene(records, "group", view["groups"][0]["key"], "playlist")
    assert opened["groupTitle"] == "One playlist" and not opened["groups"]
    watch = watch_scene(records, "group", group_kind="channel", group_key=key)
    assert [g["title"] for g in watch["groupPlaylists"]] == ["One playlist"]
    assert watch["groupCountLabel"].endswith("1 playlist")


@pytest.mark.parametrize("page", ["Library", "Watch"])
@pytest.mark.parametrize("width", [820, 1280])
def test_channel_page_opens_a_playlist_and_returns(tmp_path, monkeypatch, page, width):
    records = [
        dict(
            row,
            title=f"{row['title']} {n}",
            playlist_id=f"list{n}",
            playlist_title=f"Walks {n}",
            vodforge_output_path=str(tmp_path / f"{row['title']} {n}.mp4"),
        )
        for n in range(6)
        for row in playlist(tmp_path)
    ]
    _app, bridge, engine, window = _launch(tmp_path, monkeypatch, records)
    try:
        window.resize(width, 700)
        bridge.select(page)
        library = page == "Library"
        navigate = bridge.navigateLibraryGroup if library else bridge.navigateWatchGroup
        key = library_scene(records, "channels")["groups"][0]["key"]
        navigate("channel", key)
        name = "libraryGroupFlow" if library else "watchChannelPlaylists"
        media = "libraryMediaFlow" if library else "watchMediaFlow"
        root = window.contentItem()
        flow, below = visual_item(root, name), visual_item(root, media)
        toggle = visual_item(
            root, ("library" if library else "watch") + "ChannelPlaylistsToggle"
        )

        def top(item, y=0.0):
            return item.mapToItem(root, 0, y).y()

        def settled():
            polish_scene(root)
            return (
                flow.isVisible()
                and flow.width() > 500
                and flow.height() > 150
                and toggle.isVisible()
                and top(flow, flow.height()) < top(below)
            )

        until(settled)
        collapsed = flow.height()
        assert toggle.property("label") == "See all 6"
        QTest.mouseClick(window, Qt.LeftButton, pos=center(toggle))
        until(lambda: settled() and flow.height() > collapsed)
        QTest.mouseClick(window, Qt.LeftButton, pos=center(toggle))
        until(lambda: settled() and flow.height() == collapsed)
        until(lambda: any(i.width() > 100 for i in flow.childItems()))
        card = next(i for i in flow.childItems() if i.isVisible() and i.width() > 100)
        QTest.mouseClick(window, Qt.LeftButton, pos=center(card))

        def view():
            return bridge.libraryScene if library else bridge.watchScene

        until(lambda: view()["groupTitle"].startswith("Walks"))
        (bridge.backLibrary if library else bridge.backWatch)()
        until(lambda: view()["groupTitle"] == "Trails" and flow.isVisible())
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("page", ["Library", "Watch"])
def test_round_playlist_shortcut_opens_channel_and_back(tmp_path, monkeypatch, page):
    records = playlist(tmp_path)
    _app, bridge, engine, window = _launch(tmp_path, monkeypatch, records)
    try:
        window.resize(820, 560)
        bridge.select(page)
        library = page == "Library"

        def view():
            return bridge.libraryScene if library else bridge.watchScene

        navigate = bridge.navigateLibraryGroup if library else bridge.navigateWatchGroup
        back = bridge.backLibrary if library else bridge.backWatch
        key = library_scene(records, "playlists")["groups"][0]["key"]
        navigate("playlist", key)
        shortcut = window.findChild(QObject, page.lower() + "PlaylistChannel")
        until(shortcut.isVisible)
        assert shortcut.width() == shortcut.height() >= 40
        assert shortcut.property("accessibilityLabel") == "Open channel Trails"
        if library:
            title = window.findChild(QObject, "librarySectionTitle")
            until(lambda: title.width() > 80 and shortcut.width() > 0)
            assert (
                center(shortcut).x() + shortcut.width() / 2
                < center(title).x() - title.width() / 2
            )
            QTest.mouseClick(window, Qt.LeftButton, pos=center(shortcut))
        else:
            shortcut.forceActiveFocus()
            QTest.keyClick(window, Qt.Key_Space)
        until(lambda: view()["groupTitle"] == "Trails")
        assert not shortcut.isVisible()
        if library:
            portrait = window.findChild(QObject, "libraryChannelPortrait")
            until(lambda: portrait.isVisible() and title.width() > 80)
            assert portrait.width() == portrait.height() >= 40
            assert (
                center(portrait).x() + portrait.width() / 2
                < center(title).x() - title.width() / 2
            )
        back()
        until(shortcut.isVisible)
        assert view()["groupTitle"] == "One playlist"
    finally:
        _close(bridge, engine, window)


CHANNEL = "UC" + "a" * 22
UPLOADS = "UU" + CHANNEL[2:]
BASE = "https://www.youtube.com/"
UPLOADS_URL = BASE + "playlist?list=" + UPLOADS
PLAYLISTS_URL = BASE + "channel/" + CHANNEL + "/playlists"
FRESH = "newvideo001"


def channel_history(tmp_path):
    rows = playlist(tmp_path)
    for row in rows:
        row.update(id=row["webpage_url"][-11:], channel_id=CHANNEL)
    return rows


def channel_listing(url):
    from yt_downloader.playlist_selection import youtube_link

    if url == PLAYLISTS_URL:
        return {
            "id": CHANNEL,
            "channel_id": CHANNEL,
            "channel": "Trails",
            "entries": [
                {
                    "id": key,
                    "ie_key": "YoutubeTab",
                    "url": BASE + "playlist?list=" + key,
                    "title": title,
                }
                for key, title in [
                    ("one-playlist", "Saved walks"),
                    ("PLsecond", "Coastal walks"),
                ]
            ],
        }
    key = youtube_link(url).playlist
    assert key in {UPLOADS, "PLsecond"}
    return {
        "id": key,
        "channel": "Trails",
        "channel_id": CHANNEL,
        "title": "Trails uploads" if key == UPLOADS else "Coastal walks",
        "entries": [
            {
                "id": vid,
                "url": BASE + "watch?v=" + vid,
                "ie_key": "Youtube",
                "title": title,
            }
            for vid, title in (
                [("abcdefghijk", "Snow"), (FRESH, "Cove")]
                if key == UPLOADS
                else [(FRESH, "Cove")]
            )
        ],
    }


@pytest.mark.parametrize("route", ["channels", "playlists"])
def test_group_grid_sits_below_visible_actions_after_a_wrap(
    tmp_path, monkeypatch, route
):
    _app, bridge, engine, window = _launch(
        tmp_path, monkeypatch, channel_history(tmp_path)
    )

    def item(name):
        return window.findChild(QObject, name)

    try:
        window.resize(820, 584)
        bridge.select("Library")
        bridge.navigateLibrary("videos")
        toolbar = item("libraryBrowseControls")
        until(lambda: toolbar.isVisible() and toolbar.width() > 0)
        # Make the visible actions wrap before the filter becomes hidden.
        item("librarySortButton").setWidth(toolbar.width())
        until(lambda: item("libraryFilterButton").y() > 0)
        bridge.navigateLibrary(route)
        window.resize(1280, 720)
        grid = item("libraryGroupFlow")
        until(lambda: grid.isVisible() and toolbar.width() > 700)
        polish_scene(window.contentItem())
        assert not item("libraryFilterButton").isVisible()
        assert toolbar.height() == item("librarySelectButton").height()
        assert grid.mapToItem(toolbar, 0, 0).y() == toolbar.height() + 13
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("legacy", [True, False])
def test_channel_checks_on_request_and_only_submits_chosen_videos(
    tmp_path, monkeypatch, legacy
):
    from yt_downloader.qt_quick import main as qt_main

    monkeypatch.setattr(qt_main, "MAX_PICKER_ITEMS", 1)
    records = channel_history(tmp_path)
    if legacy:
        for record in records:
            record.pop("channel_id")
    calls, jobs = [], []

    def fetch(url, *args, **kwargs):
        calls.append(url)
        assert kwargs["flat_playlist"]
        if "watch?" in url:
            return {"id": url[-11:], "channel_id": CHANNEL}
        return channel_listing(url)

    monkeypatch.setattr(metadata_preview, "fetch_metadata_preview", fetch)
    _app, bridge, engine, window = _launch(tmp_path, monkeypatch, records)
    monkeypatch.setattr(
        bridge._runtime, "start_job", lambda job: jobs.append(job) or job
    )

    def ui(name):
        return window.findChild(QObject, name)

    def click(name):
        polish_scene(window.contentItem())
        item = ui(name)
        assert item.isEnabled() and item.isVisible(), name
        QTest.mouseClick(window, Qt.LeftButton, pos=center(item))
        until_settled(window)

    try:
        window.resize(820, 584)
        draft = BASE + "watch?v=firstvid001"
        ui("forgeUrlInput").setProperty("text", draft)
        bridge.select("Library")
        bridge.navigateLibrary("channels")
        [group] = bridge.libraryScene["groups"]
        bridge.navigateLibraryGroup("channel", group["key"])
        action = ui("findChannelUpdates")
        until(lambda: action and action.isVisible() and action.width() > 0)
        until_settled(window)
        assert not action.property("labelTruncated")
        assert ui("librarySectionTitle").width() >= 80
        assert not calls and not jobs
        click("findChannelUpdates")
        until(lambda: bridge._pump() or bool(bridge.playlistChoices["rows"]))
        assert calls[-2:] == [UPLOADS_URL, PLAYLISTS_URL]
        assert len(calls) == 2 + int(legacy)
        assert bridge.playlistChoices["source"] == UPLOADS_URL
        assert [r["state"] for r in bridge.playlistChoices["rows"]] == ["saved", "new"]
        assert not ui("playlistOpenReport").isVisible()
        assert not ui("submitPlaylistChoices").isEnabled()
        assert "1 new" in ui("channelVideosTab").property("label")
        assert "1 new" in ui("channelPlaylistsTab").property("label")
        ui("playlistPicker").setProperty("selectedPositions", [1, 2])
        assert ui("playlistPicker").property("overLimit")
        assert not ui("submitPlaylistChoices").isEnabled()
        click("playlistNewOnly")
        assert ui("submitPlaylistChoices").isEnabled()
        click("channelPlaylistsTab")
        assert not ui("submitPlaylistChoices").isVisible()
        until(lambda: visual_item(window.contentItem(), "channelPlaylist_0"))
        first = visual_item(window.contentItem(), "channelPlaylist_0")
        assert "Coastal walks" in first.property("accessibilityLabel")
        QTest.mouseClick(window, Qt.LeftButton, pos=center(first))
        until(
            lambda: bridge._pump() or bridge.playlistChoices["title"] == "Coastal walks"
        )
        assert calls[-1] == BASE + "playlist?list=PLsecond"
        assert not ui("submitPlaylistChoices").isEnabled()
        assert not bridge.submitPlaylistChoices(UPLOADS_URL, bridge.outputFormat, [1])
        assert "current playlist" in bridge.playlistChoices["message"]
        assert not jobs and ui("playlistOpenReport").isVisible()
        click("backToChannel")
        assert bridge.playlistChoices["source"] == UPLOADS_URL
        assert not ui("fileReviewDialog").property("visible")
        assert ui("channelPlaylistsTab").property("selected")
        click("channelVideosTab")
        assert len(calls) == 3 + int(legacy)
        assert ui("playlistPicker").property("selectedPositions").toVariant() == [2]
        click("submitPlaylistChoices")
        [job] = jobs
        assert job.playlist_selection.items == ((2, FRESH),)
        assert job.url == UPLOADS_URL and not job.single_video_only
        assert ui("forgeUrlInput").property("text") == draft
    finally:
        _close(bridge, engine, window)


def test_channel_paging_keeps_positions_selection_and_scroll(tmp_path, monkeypatch):
    from threading import Event

    from yt_downloader import download_service as service
    from yt_downloader.channel_review import CHANNEL_WINDOW

    first_page = CHANNEL_WINDOW
    started = []
    closed = []
    yielded = []
    hold, release = Event(), Event()

    class Listing:
        def __init__(self, options):
            self.params = options

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            closed.append(self.url)

        def extract_info(self, url, *, download, process=True):
            self.url = url
            assert not download
            started.append(url)
            if url.endswith("list=PL098"):
                return dict(
                    channel_listing(BASE + "playlist?list=PLsecond"), id="PL098"
                )
            assert not process
            details = channel_listing(url)
            details["_type"] = "playlist"
            details["entries"] = self.entries(url)
            return details

        def entries(self, url):
            for n in range(1, first_page + 11):
                if n > first_page and url == PLAYLISTS_URL and not release.is_set():
                    hold.set()
                    assert release.wait(4)
                yielded.append((url, n))
                if url == UPLOADS_URL:
                    key = f"v{n:010d}"
                    yield {
                        "id": key,
                        "ie_key": "Youtube",
                        "url": BASE + "watch?v=" + key,
                        "title": f"Walk {n}",
                    }
                else:
                    key = f"PL{n:03d}"
                    yield {
                        "id": key,
                        "ie_key": "YoutubeTab",
                        "url": BASE + "playlist?list=" + key,
                        "title": f"Trail {n}",
                    }

    monkeypatch.setattr(
        service, "load_yt_dlp", lambda: type("Provider", (), {"YoutubeDL": Listing})
    )
    _app, bridge, engine, window = _launch(
        tmp_path, monkeypatch, channel_history(tmp_path)
    )

    def ui(name):
        return window.findChild(QObject, name)

    def wait_for(condition):
        def done():
            bridge._pump()
            return condition()

        until(done)
        polish_scene(window.contentItem())
        until_settled(window)

    try:
        window.resize(950, 710)
        bridge.select("Library")
        bridge.navigateLibrary("channels")
        [group] = bridge.libraryScene["groups"]
        bridge.navigateLibraryGroup("channel", group["key"])
        wait_for(lambda: ui("findChannelUpdates").isVisible())
        ui("findChannelUpdates").activated.emit()
        wait_for(lambda: len(bridge.playlistChoices["rows"]) == first_page)
        assert started == [UPLOADS_URL, PLAYLISTS_URL]
        assert len(yielded) == 2 * first_page
        ui("playlistNewOnly").activated.emit()
        videos = ui("playlistChoicesList")
        assert videos.property("count") == first_page
        y = videos.property("contentHeight") - videos.height() - 80
        videos.setProperty("contentY", y)
        wait_for(lambda: videos.property("count") == first_page + 10)
        assert abs(videos.property("contentY") - y) < 2
        assert not bridge.loadMoreChannelItems("videos")
        assert (
            len(ui("playlistPicker").property("selectedPositions").toVariant())
            == first_page
        )
        assert bridge._playlist_picker.selection(UPLOADS_URL, [100, 101]).items == (
            (100, "v0000000100"),
            (101, "v0000000101"),
        )
        assert started == [UPLOADS_URL, PLAYLISTS_URL]
        assert closed == [UPLOADS_URL]
        ui("channelPlaylistsTab").activated.emit()
        wait_for(lambda: ui("channelPlaylistsList").isVisible())
        playlists = ui("channelPlaylistsList")
        y2 = playlists.property("contentHeight") - playlists.height() - 60
        playlists.setProperty("contentY", y2)
        wait_for(hold.is_set)
        assert not bridge.loadMoreChannelItems("playlists")
        assert playlists.property("count") == first_page
        card = visual_item(playlists, "channelPlaylist_97")
        assert card and card.isVisible()
        QTest.mouseClick(window, Qt.LeftButton, pos=center(card))
        assert (
            ui("playlistPicker").property("pendingPlaylist")
            == BASE + "playlist?list=PL098"
        )
        release.set()
        wait_for(lambda: bridge.playlistChoices["insideChannel"])
        assert bridge.playlistChoices["source"] == BASE + "playlist?list=PL098"
        QTest.keyClick(window, Qt.Key_Escape)
        wait_for(
            lambda: (
                playlists.isVisible() and playlists.property("count") == first_page + 10
            )
        )
        assert abs(playlists.property("contentY") - y2) < 2
        assert started[:2] == [UPLOADS_URL, PLAYLISTS_URL]
        assert started.count(PLAYLISTS_URL) == started.count(UPLOADS_URL) == 1
        assert closed[:2] == [UPLOADS_URL, PLAYLISTS_URL]
        assert not bridge._runtime.active_job
    finally:
        release.set()
        _close(bridge, engine, window)


def test_channel_sources_require_saved_youtube_identity_and_rebuild_public_links(
    tmp_path,
):
    from yt_downloader.channel_review import saved_channel_source

    row = channel_history(tmp_path)[0]
    assert saved_channel_source(row) == UPLOADS_URL
    legacy = dict(
        row, channel_id="", webpage_url=row["webpage_url"] + "&list=PLone&si=private"
    )
    assert saved_channel_source(legacy) == BASE + "watch?v=abcdefghijk"
    assert (
        saved_channel_source(dict(legacy, channel_url=BASE + "channel/" + CHANNEL))
        == UPLOADS_URL
    )
    for invalid in (
        dict(row, webpage_url="https://example.org/watch?v=abcdefghijk"),
        dict(
            row, webpage_url="https://www.youtube.com@example.org/watch?v=abcdefghijk"
        ),
        dict(row, webpage_url=BASE + "watch?v=abcdefghijk&v=secondname1"),
        dict(row, id="wrongvid001"),
        dict(row, vodforge_output_dir=""),
    ):
        assert not saved_channel_source(invalid)


def test_a_legacy_video_must_confirm_the_requested_video_and_real_channel():
    from unittest.mock import Mock

    from yt_downloader.channel_review import review_channel

    url = BASE + "watch?v=abcdefghijk"
    for response in [
        {"id": "lmnopqrstuv", "channel_id": CHANNEL},
        {"id": "abcdefghijk", "channel_id": "UC../../other"},
        {"id": "abcdefghijk", "entries": [], "channel_id": CHANNEL},
    ]:
        lookup = Mock(return_value=response)
        with pytest.raises(ValueError):
            review_channel(url, [], lookup)
        lookup.assert_called_once_with(url)
    with pytest.raises(ValueError):
        review_channel(
            "https://example.com/", [], lambda _: pytest.fail("untrusted source")
        )


def test_channel_provider_identity_and_partial_failures_do_not_offer_unrelated_media(
    tmp_path,
):
    from yt_downloader.channel_review import review_channel

    history = channel_history(tmp_path)
    other_site = dict(
        history[0],
        id=FRESH,
        webpage_url="https://video.example/watch?vid=" + FRESH,
        playlist_id="PLsecond",
    )

    def lookup(url):
        info = channel_listing(url)
        entries = info["entries"]
        if url == PLAYLISTS_URL:
            entries += [
                dict(entries[1], url=entries[1]["url"] + "&si=secret"),
                dict(entries[1], id="PLrenamed"),
                dict(entries[1], url="https://example.org/playlist?list=PLsecond"),
                dict(entries[1], ie_key="Youtube"),
                dict(
                    entries[1],
                    url=BASE + "playlist?list=PLforeign",
                    id="PLforeign",
                    channel_id="UCother",
                ),
                None,
            ]
        else:
            entries += [None, dict(entries[1], channel_id="UCother"), entries[1]]
        return info

    result = review_channel(UPLOADS_URL, [*history, other_site], lookup)
    assert [r["state"] for r in result["rows"]] == [
        "saved",
        "new",
        "unavailable",
        "unavailable",
        "new",
    ]
    assert [r["position"] for r in result["rows"] if r["suggested"]] == [2]
    assert [item["source"] for item in result["channel"]["playlists"]] == [
        BASE + "playlist?list=PLsecond",
        BASE + "playlist?list=one-playlist",
    ]
    for unavailable in (UPLOADS_URL, PLAYLISTS_URL):

        def failure(url, blocked=unavailable):
            return (
                dict(channel_listing(url), id="another")
                if url == blocked
                else channel_listing(url)
            )

        result = review_channel(UPLOADS_URL, history, failure)
        assert bool(result["rows"]) == (unavailable != UPLOADS_URL)
        assert bool(result["channel"]["playlists"]) == (unavailable != PLAYLISTS_URL)
        assert result["channel"][
            "videosError" if unavailable == UPLOADS_URL else "playlistsError"
        ]


def test_later_channel_failure_preserves_whats_already_selected(tmp_path):
    from yt_downloader.channel_review import review_channel

    history = channel_history(tmp_path)
    first = review_channel(
        UPLOADS_URL, history, lambda url: dict(channel_listing(url), more=True)
    )

    def failure(url):
        assert url == UPLOADS_URL
        raise OSError("private local detail")

    after = review_channel(UPLOADS_URL, history, failure, previous=first, more="videos")
    assert (
        after["rows"] == first["rows"]
        and after["channel"]["playlists"] == first["channel"]["playlists"]
    )
    assert first["channel"]["videosMore"] and not after["channel"]["videosMore"]
    assert "private local detail" not in after["channel"]["videosError"]
    assert after["channel"]["playlistsMore"]


def test_closing_a_channel_releases_the_idle_tab_and_retires_the_active_page():
    from threading import Event, Thread

    from yt_downloader.channel_review import CHANNEL_WINDOW, ChannelPages

    pages = ChannelPages()
    entered, resume = Event(), Event()
    closed = []

    class Client:
        def __init__(self, options):
            self.params = dict(options)

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            assert not self.params.get("cookiefile")
            closed.append(self.url)

        def extract_info(self, url, **_kwargs):
            self.url = url
            if "watch?" in url:
                return {"id": url[-11:], "channel_id": CHANNEL}
            return {"_type": "playlist", "entries": self.items()}

        def items(self):
            yield from range(CHANNEL_WINDOW)
            entered.set()
            assert resume.wait(4)
            yield from range(CHANNEL_WINDOW)

    video = BASE + "watch?v=" + FRESH
    assert pages.read(video, Client, {"cookiefile": "read only"}, more=False) == {
        "id": FRESH,
        "channel_id": CHANNEL,
    }
    assert closed.pop() == video
    for url in (UPLOADS_URL, PLAYLISTS_URL):
        pages.read(url, Client, {"cookiefile": "an existing file"}, more=False)
    worker = Thread(
        target=pages.read, args=(UPLOADS_URL, Client, {}), kwargs={"more": True}
    )
    worker.start()
    try:
        assert entered.wait(2)
        pages.close()
        assert closed == [PLAYLISTS_URL]
    finally:
        resume.set()
        worker.join(4)
    assert not worker.is_alive()
    assert closed == [PLAYLISTS_URL, UPLOADS_URL]
    with pytest.raises(InterruptedError):
        pages.read(PLAYLISTS_URL, Client, {}, more=True)


def test_playlist_review_shows_its_channel_picture(tmp_path, monkeypatch):
    records = channel_history(tmp_path)

    def fetch(url, *args, **kwargs):
        return {
            "id": "one-playlist",
            "title": "One playlist",
            "entries": [{"id": row["id"], "title": row["title"]} for row in records],
        }

    monkeypatch.setattr(metadata_preview, "fetch_metadata_preview", fetch)
    _app, bridge, engine, window = _launch(tmp_path, monkeypatch, records)

    def ui(name):
        return window.findChild(QObject, name)

    try:
        bridge.select("Library")
        key = library_scene(records, "playlists")["groups"][0]["key"]
        bridge.navigateLibraryGroup("playlist", key)
        find = ui("checkSavedPlaylist")

        def ready():
            polish_scene(window.contentItem())
            return find.width() > 80 and 0 < center(find).x() < window.width()

        until(ready)
        expected = bridge.libraryScene["playlistChannel"]
        assert expected["owner"]
        QTest.mouseClick(window, Qt.LeftButton, pos=center(find))
        picker, portrait = ui("playlistPicker"), ui("playlistPickerPortrait")
        until(lambda: picker.property("visible") and portrait.isVisible())
        profile = picker.property("channelProfile")
        profile = profile.toVariant() if hasattr(profile, "toVariant") else profile
        assert profile["owner"] == expected["owner"]
        assert portrait.implicitWidth() == portrait.implicitHeight() >= 40
        # The dialog is still about the playlist, not its channel.
        assert not picker.property("channelHeader")
        picker.close()
        until(lambda: not picker.property("visible") and not portrait.isVisible())
        bridge.select("Forge")
    finally:
        _close(bridge, engine, window)
