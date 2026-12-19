"""Release orientation eligibility and reopening through the existing Help menu."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QMetaObject, QObject, QPoint, QSize, Qt
from PySide6.QtTest import QSignalSpy, QTest

from tests.qt_waits import until, until_settled, watch
from tests.test_qt_scene_port import (
    qt_app,
    settle_popups,
    visual_item,
    wait_for_scene_frame,
)
from yt_downloader.qt_quick import main as qt_main
from yt_downloader.settings_store import load_settings


def page_reserved(item):
    """Height the showcase keeps for its header, copy and footer."""
    return item("showcaseContent").parentItem().property("reservedHeight")


def settle(milliseconds=20):
    """Let every shown scene draw and come to rest. The time is not used."""
    until_settled()


def until_closed(popup):
    """A slow machine can still be drawing the fade; a stuck dialog must fail."""
    until(lambda: not popup.property("visible"), "the dialog to close")
    assert not popup.property("visible")


def until_focused(popup):
    """Escape reaches the dialog only once it is open and holds keyboard focus."""
    until(
        lambda: popup.property("opened") and popup.property("activeFocus"),
        "the dialog to be open with keyboard focus",
    )


def until_slide(window, popup, slide):
    """Wait until the dialog shows ``slide`` and its layout is drawn."""
    until(
        lambda: (
            (title := visual_item(window.contentItem(), "releaseSlideTitle"))
            and title.property("text") == slide["title"]
        ),
        f"the slide {slide['title']!r} to be shown",
    )
    until_settled(window)


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    owner = qt_main.Bridge(None)
    owner._engagement.presented_welcome()
    owner._settings["whats_new_seen"] = "output-settings-presets-v2"
    try:
        yield owner
    finally:
        owner.close()


def test_release_editorial_choice_reaches_an_idle_existing_install(bridge):
    from yt_downloader.whats_new import SHOWCASE_MODE

    assert SHOWCASE_MODE == "whats-new"
    requested = QSignalSpy(bridge.editorialRequested)
    bridge._settings["whats_new_seen"] = ""
    bridge.checkEditorial(True)
    assert bridge.editorialSlides
    assert requested.count() == 1


def test_new_editorial_id_is_eligible_once_and_waits_for_idle_ready_ui(
    bridge, monkeypatch
):
    requested = QSignalSpy(bridge.editorialRequested)
    bridge.checkEditorial(False)
    assert not bridge.editorialSlides
    with monkeypatch.context() as patch:
        patch.setattr(type(bridge._runtime), "busy", property(lambda _self: True))
        bridge.checkEditorial(True)
        assert not bridge.editorialSlides
    bridge.checkEditorial(True)
    assert bridge.editorialHeading == "What’s new"
    assert bridge.editorialFinishLabel == "Done"
    assert [s["key"] for s in bridge.editorialSlides] == [
        s.key for s in qt_main.HIGHLIGHTS
    ]
    bridge.checkEditorial(True)
    assert requested.count() == 1
    bridge.dismissEditorial(False)
    bridge._save_preferences()
    assert load_settings(bridge._settings_path)["whats_new_seen"] == qt_main.SHOWCASE_ID
    bridge.checkEditorial(True)
    assert not bridge.editorialSlides
    assert requested.count() == 1


@pytest.mark.parametrize(
    "mode,highlights", [("none", None), ("did-you-know", None), ("whats-new", ())]
)
def test_disabled_or_empty_release_cannot_open_whats_new(
    bridge, monkeypatch, mode, highlights
):
    monkeypatch.setattr(qt_main, "SHOWCASE_MODE", mode)
    if highlights is not None:
        monkeypatch.setattr(qt_main, "HIGHLIGHTS", highlights)
    assert not bridge.whatsNewAvailable
    assert not bridge.openWhatsNew()
    if mode != "did-you-know":
        bridge.checkEditorial(True)
        assert not bridge.editorialSlides


def test_manual_reopen_keeps_seen_receipt_and_never_duplicates_a_modal(bridge):
    bridge._settings["whats_new_seen"] = qt_main.SHOWCASE_ID
    requested = QSignalSpy(bridge.editorialRequested)
    bridge.checkEditorial(True)
    assert not bridge.editorialSlides
    assert bridge.openWhatsNew()
    assert not bridge.openWhatsNew()
    assert not bridge.openWelcomeTour()
    assert requested.count() == 1
    assert bridge._settings["whats_new_seen"] == qt_main.SHOWCASE_ID
    bridge.dismissEditorial(False)
    assert bridge.openWhatsNew()
    assert requested.count() == 2


def test_manual_orientation_waits_for_consent_and_support_modal(bridge):
    analytics = bridge._analytics
    try:
        bridge._analytics = SimpleNamespace(settled=False, telemetry=None)
        assert not bridge.openWhatsNew()
    finally:
        bridge._analytics = analytics
    bridge._support.kind = "feedback"
    assert not bridge.openWhatsNew()
    bridge._support.kind = ""
    assert bridge.openWhatsNew()


def test_shutdown_without_acknowledgement_leaves_orientation_eligible(bridge):
    bridge.checkEditorial(True)
    assert bridge.editorialSlides
    bridge._save_preferences()
    assert (
        load_settings(bridge._settings_path)["whats_new_seen"]
        == "output-settings-presets-v2"
    )


def test_seen_orientation_survives_actual_settings_reload(bridge):
    bridge.checkEditorial(True)
    bridge.dismissEditorial(False)
    bridge._save_preferences()
    restarted = qt_main.Bridge(None)
    try:
        restarted.checkEditorial(True)
        assert not restarted.editorialSlides
        assert restarted._settings["whats_new_seen"] == qt_main.SHOWCASE_ID
        assert restarted.openWhatsNew()
    finally:
        restarted.close()


def test_help_menu_pointer_opens_shared_popup_and_each_slide_fits(bridge, tmp_path):
    bridge._settings["whats_new_seen"] = qt_main.SHOWCASE_ID
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        menu = window.findChild(QObject, "helpMenu")
        assert QMetaObject.invokeMethod(menu, "open")
        until(lambda: menu.property("opened"), "the Help menu to open")
        until_settled(window)
        button = window.findChild(QObject, "helpWhatsNew")
        assert button is not None and button.isVisible()
        point = button.mapToItem(None, button.width() / 2, button.height() / 2)
        QTest.mouseClick(
            window,
            Qt.LeftButton,
            Qt.NoModifier,
            QPoint(round(point.x()), round(point.y())),
        )
        popup = window.findChild(QObject, "editorialPopup")
        until(lambda: popup.property("visible"), "What's new to appear")
        assert popup.property("visible")
        assert bridge.editorialHeading == "What’s new"
        settle_popups(window)
        assert not menu.property("visible")
        media = Path(__file__).parents[1] / "assets/whats-new"
        if sys.platform == "win32":
            media /= "windows"
        for index, slide in enumerate(bridge.editorialSlides):
            popup.setProperty("index", index)
            until_slide(window, popup, slide)
            title = window.findChild(QObject, "releaseSlideTitle")
            description = window.findChild(QObject, "releaseSlideDescription")
            assert title.property("text") == slide["title"]
            assert description.property("text") == slide["description"]
            if slide["recording"]:
                film = window.findChild(QObject, "recordedFeaturePreview")
                assert film.isVisible()
                for key in ("recording", "poster", "still"):
                    source = film.property(f"{key}Source")
                    assert source.isLocalFile()
                    path = Path(source.toLocalFile())
                    assert path == media / slide[key] and path.is_file()
            for item in (title, description):
                assert item.isVisible()
                position = item.mapToItem(popup.property("contentItem"), 0, 0)
                assert position.y() >= 0
                assert (
                    position.y() + item.height()
                    <= popup.property("contentItem").height()
                )
            assert window.grabWindow().save(str(tmp_path / f"orientation-{index}.png"))
        popup.close()
        until_closed(popup)
    finally:
        window.close()
        engine.deleteLater()
        settle()


def test_showcase_buttons_and_reduced_motion_work_with_pointer_and_keyboard(bridge):
    bridge._settings["whats_new_seen"] = qt_main.SHOWCASE_ID
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    popup = window.findChild(QObject, "editorialPopup")
    assert bridge.openWhatsNew()
    wait_for_scene_frame(window)
    settle_popups(window)

    def shown(name):
        pending = [window.contentItem()]
        while pending:
            item = pending.pop()
            if item.objectName() == name and item.isVisible():
                return item
            pending.extend(item.childItems())
        return None

    def visible_item(name):
        return until(lambda: shown(name), f"{name} to be shown")

    def click(name):
        until_settled(window)
        item = visible_item(name)
        p = item.mapToItem(None, item.width() / 2, item.height() / 2)
        QTest.mouseClick(
            window, Qt.LeftButton, Qt.NoModifier, QPoint(round(p.x()), round(p.y()))
        )

    def until_index(index):
        until(lambda: popup.property("index") == index, f"slide {index + 1} to open")

    try:
        assert bridge.showcaseVersion == "0.4.0"
        popup.setProperty("reducedMotion", False)
        film = visible_item("recordedFeaturePreview")
        assert film.property("loadRecording")
        assert window.findChild(QObject, "showcasePlayRecording") is None
        first = film.property("mediaPlayer")
        assert first is not None
        click("recordedFeaturePreview")
        watch(35, "a click on the recording keeps its player and slide")
        assert film.property("mediaPlayer") is first
        assert popup.property("index") == 0
        click("showcaseDot1")
        until_index(1)
        until(
            lambda: (
                (player := film.property("mediaPlayer")) is not None
                and player is not first
                and player.source().fileName() == "playlist-updates.mp4"
            ),
            "the second slide to load its own recording",
        )
        assert film.property("mediaPlayer") is not first
        assert (
            film.property("mediaPlayer").source().fileName() == "playlist-updates.mp4"
        )
        popup.setProperty("reducedMotion", True)
        click("showcaseDot0")
        until_index(0)
        click("showcaseDot1")
        until_index(1)
        until(
            lambda: film.property("mediaPlayer") is None,
            "reduced motion to drop the recording",
        )
        click("recordedFeaturePreview")
        watch(35, "a click on the still picture starts no recording")
        assert film.property("mediaPlayer") is None
        poster = visible_item("recordedPreviewPoster")
        until(
            lambda: (
                poster.property("source").fileName() == "playlist-updates-still.jpg"
            ),
            "the still picture of the second slide",
        )
        assert poster.property("source").fileName() == "playlist-updates-still.jpg"
        until(
            lambda: (
                visible_item("showcaseMark1").width() == 16
                and visible_item("showcaseMark0").width() == 6
            ),
            "the page marks to show the second slide",
        )
        assert visible_item("showcaseMark1").width() == 16
        assert visible_item("showcaseMark0").width() == 6
        click("showcaseNext")
        until_index(2)
        assert popup.property("index") == 2
        click("showcasePrevious")
        until_index(1)
        assert popup.property("index") == 1
        until_focused(popup)
        QTest.keyClick(window, Qt.Key_Right)
        assert popup.property("index") == 2
        visible_item("showcaseDot0").forceActiveFocus()
        QTest.keyClick(window, Qt.Key_Space)
        assert popup.property("index") == 0
        visible_item("showcaseDot4").forceActiveFocus()
        QTest.keyClick(window, Qt.Key_Return)
        assert popup.property("index") == 4
        visible_item("showcaseNext").forceActiveFocus()
        QTest.keyClick(window, Qt.Key_Return)
        until_closed(popup)
    finally:
        window.close()
        engine.deleteLater()
        settle()


@pytest.mark.parametrize("tour", [False, True], ids=["release", "welcome"])
@pytest.mark.parametrize("width,height", [(1440, 817), (820, 560), (370, 550)])
def test_showcase_keeps_the_footer_in_place_and_scrolls_long_copy(
    bridge, width, height, tour, monkeypatch
):
    if tour and width == 370:
        touch = SimpleNamespace(
            type=lambda: qt_main.QInputDevice.DeviceType.TouchScreen
        )
        monkeypatch.setattr(qt_main.QInputDevice, "devices", lambda: [touch])

    bridge._settings["whats_new_seen"] = qt_main.SHOWCASE_ID
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        # Exercise the compact popup independently of the main window minimum.
        window.setMinimumSize(QSize(330, 400))
        window.resize(width, height)
        assert bridge.openWelcomeTour() if tour else bridge.openWhatsNew()
        popup = window.findChild(QObject, "editorialPopup")
        popup.setProperty("reducedMotion", False)
        wait_for_scene_frame(window)
        settle_popups(window)

        def item(name):
            return visual_item(window.contentItem(), name)

        footer = item("showcaseFooter")
        origin = footer.mapToItem(None, 0, 0)
        mark = item("showcaseDot0").mapToItem(None, 0, 0)
        body = item("showcaseContent")
        for index, slide in enumerate(bridge.editorialSlides):
            popup.setProperty("index", index)
            until_slide(window, popup, slide)
            assert item("releaseSlideTitle").property("text") == slide["title"]
            if not (tour and width == 370):
                assert body.property("contentHeight") <= body.height() + 1
            if tour:
                assert item("showcaseContext").property("text") == f"· {index + 1} of 6"
                assert item("showcaseDot0").width() == (
                    44 if bridge.touchScreenAvailable else 25
                )
                dots = item("showcasePagination")
                for action in ("showcaseNext", "showcasePrevious"):
                    button = item(action)
                    pos = button.mapToItem(dots, 0, 0)
                    assert (
                        pos.x() >= dots.width()
                        or pos.x() + button.width() <= 0
                        or pos.y() >= dots.height()
                    )
            assert footer.mapToItem(None, 0, 0) == origin
            assert item("showcaseDot0").mapToItem(None, 0, 0) == mark
            art = item("showcaseArt")
            picture = item("recordedFeaturePreview")
            if tour:
                for role in ("recording", "poster", "still"):
                    folder = Path(__file__).parents[1] / "assets" / slide["mediaFolder"]
                    if sys.platform == "win32":
                        folder /= "windows"
                    url = picture.property(f"{role}Source")
                    assert (
                        url.isLocalFile()
                        and Path(url.toLocalFile()) == folder / slide[role]
                    )
                    assert (folder / slide[role]).is_file()
                assert item("featurePreview") is None
            inset = picture.mapToItem(art, 0, 0)
            assert 0 <= inset.x() and 0 <= inset.y()
            assert inset.y() + picture.height() <= art.height() + 1
            assert inset.x() + picture.width() <= art.width() + 1
            assert picture.width() >= art.width() - 12
            assert abs(picture.width() / picture.height() - 16 / 9) < 0.01
            if width == 1440:
                room = (popup.property("heightLimit") - page_reserved(item)) * 16 / 9
                native = max(704, int(1280 / window.devicePixelRatio()))
                assert picture.width() in (native, int(room))

        slides = bridge.editorialSlides
        slides[-1]["description"] *= 30
        popup.setProperty("slides", slides)
        until(
            lambda: body.property("contentHeight") > body.height(),
            "the long copy to need scrolling",
        )
        until_settled(window)
        assert body.property("contentHeight") > body.height()
        body.setProperty("contentY", body.property("contentHeight") - body.height())
        until(
            lambda: (
                not picture.property("loadRecording")
                and picture.property("mediaPlayer") is None
            ),
            "the recording scrolled out of view to be released",
        )
        until_settled(window)
        assert not picture.property("loadRecording")
        assert picture.property("mediaPlayer") is None
        assert footer.mapToItem(None, 0, 0) == origin
        popup.setProperty("index", 0)
        until(
            lambda: (
                body.property("contentY") == 0
                and item("recordedFeaturePreview").property("mediaPlayer") is not None
            ),
            "the first slide to return to the top with its recording",
        )
        assert body.property("contentY") == 0
        assert item("recordedFeaturePreview").property("mediaPlayer") is not None
        until_focused(popup)
        QTest.keyClick(window, Qt.Key_Escape)
        until_closed(popup)
    finally:
        window.close()
        engine.deleteLater()
        settle()


@pytest.mark.parametrize(("width", "height"), [(820, 584), (1100, 740), (1440, 900)])
@pytest.mark.parametrize("keyboard", [False, True])
def test_welcome_leads_to_a_focused_source_without_an_invitation(
    bridge, monkeypatch, width, height, keyboard
):
    opened = []
    monkeypatch.setattr(
        qt_main.QDesktopServices, "openUrl", lambda url: opened.append(url.toString())
    )
    bridge._settings["social_invitation_dismissed"] = False  # previous install
    bridge.select("Library")
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        window.resize(width, max(window.minimumHeight(), height))
        window.requestActivate()
        assert bridge.openWelcome()
        popup = window.findChild(QObject, "editorialPopup")
        until(lambda: popup.property("opened"), "the welcome to open")
        until_settled(window)
        assert popup.property("compactWelcome") and popup.property("visible")
        assert not window.findChild(QObject, "welcomeSocialFollow")
        button = window.findChild(QObject, "welcomeGetStarted")
        assert button.isVisible() and button.property("primary")
        for name in ("welcomeGetStarted", "welcomeHeadline"):
            element = window.findChild(QObject, name)
            left = element.mapToScene(qt_main.QPointF())
            assert 0 <= left.y() < left.y() + element.height() <= window.height()
            assert 0 <= left.x() < left.x() + element.width() <= window.width()
        assert not window.findChild(QObject, "welcomeHeadline").property("truncated")
        if keyboard:
            until(lambda: button.hasActiveFocus(), "Get started to hold focus")
            assert button.hasActiveFocus()
            QTest.keyClick(window, Qt.Key_Return)
        else:
            point = button.mapToScene(
                qt_main.QPointF(button.width() / 2, button.height() / 2)
            )
            QTest.mouseClick(window, Qt.LeftButton, pos=point.toPoint())
        until_closed(popup)
        assert bridge.selection == "Forge"
        until(
            lambda: window.findChild(QObject, "forgeUrlInput").hasActiveFocus(),
            "the link field to take focus",
        )
        assert window.findChild(QObject, "forgeUrlInput").hasActiveFocus()
        assert not bridge._engagement.welcome_pending
        bridge._notice_idle_since = qt_main.time.monotonic() - 20
        bridge.checkEditorial(True)
        assert not window.findChild(QObject, "socialInvitationPopup")
        assert not opened
    finally:
        window.close()
        engine.deleteLater()
        settle()


def test_actual_fresh_profile_uses_one_welcome_and_no_upgrade_invitation(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    owner = qt_main.Bridge(None)
    try:
        assert owner._engagement.welcome_pending
        requested = QSignalSpy(owner.editorialRequested)
        owner.checkEditorial(True)
        assert owner.compactWelcome
        assert len(owner.editorialSlides) == 1
        assert owner.editorialFinishLabel == "Get started"
        owner.dismissEditorial(False)
        owner._save_preferences()
        owner._notice_idle_since = qt_main.time.monotonic() - 9
        owner.checkEditorial(True)
        assert requested.count() == 1 and not owner._engagement.welcome_pending
    finally:
        owner.close()


@pytest.mark.parametrize(
    "previous",
    [
        "",
        "output-settings-presets-v2",
        "workspace-orientation-v1",
        "release-0.2.5-design-v1",
        "release-0.3.1-parallel-downloads",
    ],
)
def test_release_catalog_reaches_upgraders_and_keeps_the_reviewed_demos(
    bridge, previous
):
    bridge._settings["whats_new_seen"] = previous
    bridge.checkEditorial(True)
    slides = bridge.editorialSlides
    assert [s["key"] for s in slides] == [
        "caption-search",
        "playlist-updates",
        "collections",
        "playlist-review",
        "appearance",
    ]
    assert "Library → Playlists" in slides[1]["description"]
    assert "Find new videos" in slides[1]["description"]
    assert "pick what to download" in slides[1]["description"]
    assert {s["recording"] for s in slides if s.get("recording")} == {
        "caption-search.mp4",
        "playlist-updates.mp4",
        "playlist-review.mp4",
        "collections.mp4",
        "appearance.mp4",
    }
    bridge.dismissEditorial(False)
    assert bridge._settings["whats_new_seen"] == qt_main.SHOWCASE_ID
    bridge.checkEditorial(True)
    assert not bridge.editorialSlides


def test_general_tour_completion_does_not_invent_a_settings_action(bridge, monkeypatch):
    events = []
    monkeypatch.setattr(
        bridge,
        "_record_update_feature",
        lambda feature, action: events.append((feature, action)),
    )
    assert bridge.openWhatsNew()
    assert bridge.editorialFinishLabel == "Done"
    bridge.dismissEditorial(False)
    assert events == [("announcement", "shown")]
    assert not bridge.editorialSlides


def test_settings_tip_records_only_its_explicit_try_it_action(bridge, monkeypatch):
    events = []
    monkeypatch.setattr(
        bridge,
        "_record_update_feature",
        lambda feature, action: events.append((feature, action)),
    )
    bridge._editorial_kind = "did-you-know"
    bridge._editorial_slides = qt_main.DID_YOU_KNOW_HIGHLIGHTS
    assert bridge.editorialFinishLabel == "Try it"
    bridge.dismissEditorial(True)
    bridge.dismissEditorial(True)
    assert events == [("announcement", "try_it")]
    assert not bridge.editorialSlides
    bridge._editorial_kind = "did-you-know"
    bridge._editorial_slides = qt_main.DID_YOU_KNOW_HIGHLIGHTS
    bridge.dismissEditorial(False)
    assert events == [("announcement", "try_it")]
    qml = (qt_main.Path(qt_main.__file__).parent / "Main.qml").read_text(
        encoding="utf-8"
    )
    assert "if (tryIt) settingsPopup.open()" in qml


def test_social_link_is_only_opened_and_counted_by_explicit_action(bridge, monkeypatch):
    events = []
    monkeypatch.setattr(
        bridge,
        "_record_update_feature",
        lambda feature, action, dimensions=None: events.append((feature, action)),
    )
    opened = []
    monkeypatch.setattr(
        qt_main.QDesktopServices, "openUrl", lambda url: opened.append(url.toString())
    )
    bridge._settings["whats_new_seen"] = qt_main.SHOWCASE_ID
    bridge._notice_idle_since = qt_main.time.monotonic() - 30
    bridge.checkEditorial(True)
    assert not opened and not events
    bridge.openSocialAccount()
    assert opened == ["https://x.com/VODForge"]
    assert events == [("social", "header_opened")]
    qml = (qt_main.Path(qt_main.__file__).parent / "Main.qml").read_text(
        encoding="utf-8"
    )
    # In-window and native toolbar share a single action.
    assert qml.count("bridge.openSocialAccount()") == 2


@pytest.mark.parametrize("keyboard", [False, True])
def test_optional_tour_stays_in_the_one_welcome_and_finishes_in_forge(bridge, keyboard):
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    requested = QSignalSpy(bridge.editorialRequested)
    popup = window.findChild(QObject, "editorialPopup")
    acknowledged = QSignalSpy(popup.acknowledged)
    try:
        window.resize(820, 584)
        window.requestActivate()
        assert bridge.openWelcome()
        wait_for_scene_frame(window)
        settle_popups(window)
        assert window.findChild(QObject, "recordedFeaturePreview") is None
        tour = window.findChild(QObject, "welcomeTakeTour")
        assert tour.isVisible()
        if keyboard:
            until_focused(popup)
            QTest.keyClick(window, Qt.Key_Left)
            assert tour.hasActiveFocus()
            QTest.keyClick(window, Qt.Key_Return)
        else:
            point = tour.mapToItem(None, tour.width() / 2, tour.height() / 2)
            QTest.mouseClick(window, Qt.LeftButton, pos=point.toPoint())
        until(
            lambda: (
                bridge.welcomeTour
                and (step := visual_item(window.contentItem(), "showcaseNext"))
                and step.hasActiveFocus()
            ),
            "the tour to start with Next focused",
        )
        until_settled(window)
        assert requested.count() == 1 and acknowledged.count() == 0
        assert popup.property("visible") and popup.property("startedAtWelcome")
        assert bridge.welcomeTour and not bridge.compactWelcome
        assert not bridge.openWhatsNew() and not bridge.openWelcomeTour()
        assert popup.property("index") == 0
        assert visual_item(window.contentItem(), "showcaseNext").hasActiveFocus()
        for index in range(1, 6):
            QTest.keyClick(window, Qt.Key_Right)
            assert popup.property("index") == index
        QTest.keyClick(window, Qt.Key_Left)
        assert popup.property("index") == 4
        QTest.keyClick(window, Qt.Key_Return)
        assert popup.property("index") == 5
        assert (
            visual_item(window.contentItem(), "showcaseNext").property("label")
            == "Done"
        )
        QTest.keyClick(window, Qt.Key_Return)
        until_closed(popup)
        until(
            lambda: window.findChild(QObject, "forgeUrlInput").hasActiveFocus(),
            "the link field to take focus",
        )
        assert acknowledged.count() == requested.count() == 1
        assert not popup.property("visible") and not bridge.editorialSlides
        assert bridge.selection == "Forge"
        assert window.findChild(QObject, "forgeUrlInput").hasActiveFocus()
        assert bridge._settings["whats_new_seen"] == qt_main.SHOWCASE_ID
    finally:
        window.close()
        engine.deleteLater()
        settle()


def test_help_tour_replays_at_the_start_without_consuming_release_or_changing_tabs(
    bridge,
):
    bridge.select("Library")
    pending = bridge._settings["whats_new_seen"]
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    popup = window.findChild(QObject, "editorialPopup")
    try:
        wait_for_scene_frame(window)
        menu = window.findChild(QObject, "helpMenu")
        assert QMetaObject.invokeMethod(menu, "open")
        settle_popups(window)
        button = window.findChild(QObject, "helpWelcomeTour")
        point = button.mapToItem(None, button.width() / 2, button.height() / 2)
        QTest.mouseClick(window, Qt.LeftButton, pos=point.toPoint())
        settle_popups(window)
        assert bridge.welcomeTour and not popup.property("startedAtWelcome")
        popup.setProperty("reducedMotion", True)
        popup.setProperty("index", 4)
        until(
            lambda: (
                (film := visual_item(window.contentItem(), "recordedFeaturePreview"))
                and film.property("mediaPlayer") is None
                and (
                    still := visual_item(window.contentItem(), "recordedPreviewPoster")
                )
                and still.property("source").fileName() == "collections-still.jpg"
            ),
            "the fifth slide to show its still picture",
        )
        film = visual_item(window.contentItem(), "recordedFeaturePreview")
        assert film.property("mediaPlayer") is None
        poster = visual_item(window.contentItem(), "recordedPreviewPoster")
        assert poster.property("source").fileName() == "collections-still.jpg"
        # Escape goes to the item with focus in the active window. Sent before
        # the dialog holds that focus, it reaches nothing and the dialog stays.
        window.requestActivate()
        until(lambda: window.isActive(), "the window to be active")
        until_focused(popup)
        from PySide6.QtGui import QGuiApplication

        def dump(tag):
            afi = window.activeFocusItem()
            chain = []
            it = afi
            while it is not None:
                chain.append((it.metaObject().className(), it.objectName()))
                it = it.parentItem()
            print(
                "DBG",
                tag,
                "focusWindow is window:",
                QGuiApplication.focusWindow() is window,
                "active",
                window.isActive(),
                "opened",
                popup.property("opened"),
                "visible",
                popup.property("visible"),
                "activeFocus",
                popup.property("activeFocus"),
                "exit",
                popup.property("exitInProgress"),
                "completed",
                popup.property("completed"),
                "menuvis",
                menu.property("visible"),
                "chain",
                chain,
                "esc",
                window.findChild(QObject, "mainFullscreenEscape").property("enabled"),
                "modal vis",
                [
                    (o.objectName(), o.property("opened"))
                    for o in window.findChildren(QObject)
                    if o.inherits("QQuickPopup") and o.property("visible")
                ],
                flush=True,
            )

        dump("before")
        QTest.keyClick(window, Qt.Key_Escape)
        dump("after")
        try:
            until_closed(popup)
        except AssertionError:
            dump("timeout")
            raise
        assert bridge._settings["whats_new_seen"] == pending
        assert bridge.openWelcomeTour()
        settle_popups(window)
        assert popup.property("index") == 0
        assert not popup.property("startedAtWelcome")
        popup.setProperty("index", 5)
        visual_item(window.contentItem(), "showcaseNext").activated.emit()
        until_closed(popup)
        assert bridge.selection == "Library"
        assert bridge._settings["whats_new_seen"] == pending
        bridge.checkEditorial(True)
        assert bridge.releaseShowcase
        bridge.startWelcomeTour()
        assert bridge.releaseShowcase and not bridge.welcomeTour
    finally:
        window.close()
        engine.deleteLater()
        settle()


@pytest.mark.parametrize("size", [(1920, 1032), (3440, 1392), (3441, 1393)])
def test_large_windows_show_recordings_at_full_size_on_whole_pixels(bridge, size):
    """Scaled video and half-pixel dialogs looked blurry at standard density."""
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        window.resize(*size)
        window.show()
        assert QTest.qWaitForWindowExposed(window, 5000)
        until(
            lambda: (window.width(), window.height()) == size,
            "the window to take its new size",
        )
        until_settled(window)
        assert bridge.openWhatsNew()

        def item(name):
            return window.findChild(QObject, name)

        until(lambda: item("editorialPopup").property("opened"), "What's new to open")
        until_settled(window)

        scale = window.devicePixelRatio()
        picture = item("recordedFeaturePreview")
        assert picture.width() == max(704, int(1280 / scale))
        if scale == 1:
            assert (picture.width(), picture.height()) == (1280, 720)
        for index, slide in enumerate(bridge.editorialSlides):
            item("editorialPopup").setProperty("index", index)
            until_slide(window, item("editorialPopup"), slide)
            body = item("showcaseContent")
            assert body.property("contentHeight") <= body.height() + 1, index
        for name in ("showcaseArt", "showcaseClose", "recordedFeaturePreview"):
            origin = item(name).mapToItem(None, 0, 0)
            assert origin.x() == round(origin.x()), (name, origin)
            assert origin.y() == round(origin.y()), (name, origin)
    finally:
        window.close()
