"""The avatar in a playlist opens its saved channel and preserves Back."""

import pytest
from PySide6.QtCore import QObject, Qt
from PySide6.QtTest import QTest

from tests.test_qt_click_reliability import center
from tests.test_qt_interaction_invariants import _close, _launch
from tests.test_qt_scene_port import saved
from tests.test_qt_transcript import until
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
        back()
        until(shortcut.isVisible)
        assert view()["groupTitle"] == "One playlist"
    finally:
        _close(bridge, engine, window)
