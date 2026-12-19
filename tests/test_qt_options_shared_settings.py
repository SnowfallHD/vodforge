"""Quick Options and Settings bind the same existing preference owner."""

import json
from copy import deepcopy

import pytest
from PySide6.QtCore import QMetaObject, QObject, QPointF, Qt
from PySide6.QtTest import QTest

from tests.qt_waits import until, until_settled
from tests.test_qt_interaction_invariants import _close, _launch
from tests.test_qt_scene_port import (
    polish_scene,
    select_settings_section,
    settle_popups,
    visual_item,
)
from yt_downloader.settings_store import load_settings


def _subtitle_anchor_geometry(button, viewport):
    point = button.mapToItem(viewport, QPointF(0, 0))
    return {
        "anchor": [point.x(), point.y(), button.width(), button.height()],
        "viewport": [viewport.width(), viewport.height()],
        "contentY": viewport.property("contentY"),
        "contentHeight": viewport.property("contentHeight"),
    }


@pytest.mark.parametrize("size", [(1440, 817), (820, 560)])
@pytest.mark.parametrize("keyboard", [False, True])
@pytest.mark.parametrize("reduced", [False, True])
def test_custom_choice_brings_manual_mp4_into_view(
    tmp_path, monkeypatch, size, keyboard, reduced
):
    from yt_downloader.qt_quick import main

    monkeypatch.setattr(main, "_system_reduced_motion", lambda: reduced)
    _, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        # Windows adds its title strip to the smallest size a user can reach.
        window.resize(size[0], max(size[1], window.minimumHeight()))
        window.requestActivate()
        bridge.setOutputFormat("MP4")
        bridge.setExportMode("Everyday")
        panel = window.findChild(QObject, "downloadSettingsPopup")
        panel.open()
        select_settings_section(window, "output")
        view = window.findChild(QObject, "settingsBodyViewport").property("contentItem")
        trigger = window.findChild(QObject, "settingsOutputModeButton")
        menu = window.findChild(QObject, "settingsOutputModeMenu")
        manual = window.findChild(QObject, "settingsManualMp4")

        def click(item):
            center = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
            QTest.mouseClick(window, Qt.LeftButton, pos=center.toPoint())

        for _ in range(2):  # The second visit explicitly reselects Custom.
            assert view.property("contentY") == view.property("originY")
            if keyboard:
                trigger.forceActiveFocus(Qt.TabFocusReason)
                QTest.keyClick(window, Qt.Key_Return)
            else:
                click(trigger)
            until(lambda: menu.property("opened"), "the output mode menu to open")
            until_settled(window)
            assert menu.property("visible")
            if keyboard:
                QTest.keyClick(window, Qt.Key_End)
                QTest.keyClick(window, Qt.Key_Return)
            else:
                index = next(
                    i
                    for i, row in enumerate(bridge.exportModeOptions)
                    if row["label"] == "Custom"
                )
                click(
                    visual_item(
                        menu.property("contentItem"),
                        f"settingsOutputModeMenu_choice_{index}",
                    )
                )

            def manual_in_view():
                top = manual.mapToItem(view, QPointF()).y()
                return (
                    not menu.property("visible")
                    and manual.isVisible()
                    and view.property("contentY") > view.property("originY")
                    and 0 <= top <= view.height() / 3
                    and top + manual.height() <= view.height() + 1
                )

            until(manual_in_view, "the page to scroll the manual settings into view")
            assert not menu.property("visible")
            assert manual.isVisible() and bridge.exportMode == "Manual Override"
            top = manual.mapToItem(view, QPointF()).y()
            assert view.property("contentY") > view.property("originY")
            assert 0 <= top <= view.height() / 3
            assert top + manual.height() <= view.height() + 1
            if size[0] == 1440:
                assert trigger.mapToItem(view, QPointF()).y() >= 0
            select_settings_section(window, "downloads")
            select_settings_section(window, "output")
        assert view.property("contentY") == view.property("originY")
    finally:
        _close(bridge, engine, window)


def test_settings_sidebar_keyboard_scroll_and_invalid_tags(tmp_path, monkeypatch):
    _, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        window.resize(window.minimumWidth(), window.minimumHeight())
        window.requestActivate()
        bridge.setOutputFormat("MP4")
        bridge.setExportMode("Manual Override")
        panel = window.findChild(QObject, "downloadSettingsPopup")
        panel.open()
        tab = select_settings_section(window, "output")
        tab.forceActiveFocus(Qt.TabFocusReason)
        body = window.findChild(QObject, "settingsBodyViewport").property("contentItem")
        assert body.property("contentHeight") > body.height()
        body.setProperty("contentY", body.property("contentHeight") - body.height())
        for key, section in (
            (Qt.Key_Down, "metadata"),
            (Qt.Key_End, "privacy"),
            (Qt.Key_Up, "appearance"),
            (Qt.Key_Home, "downloads"),
        ):
            QTest.keyClick(window, key)
            until(
                lambda section=section: (
                    panel.property("section") == section
                    and window.activeFocusItem() is not None
                    and window.activeFocusItem().objectName()
                    == "settingsSection_" + section
                ),
                f"the {section} section to be selected and focused",
            )
            assert panel.property("section") == section
            assert window.activeFocusItem().objectName() == "settingsSection_" + section
            assert body.property("contentY") == body.property("originY")

        select_settings_section(window, "metadata")
        tags = window.findChild(QObject, "extraTagsInput")
        tags.forceActiveFocus()
        tags.setProperty("text", "x" * 81)
        select_settings_section(window, "appearance")
        done = window.findChild(QObject, "settingsDoneButton")
        done.activated.emit()
        until(
            lambda: panel.property("invalidTags") and tags.hasActiveFocus(),
            "the invalid tags to be shown and focused",
        )
        assert panel.property("visible") and panel.property("invalidTags")
        assert panel.property("section") == "metadata"
        assert tags.hasActiveFocus() and not bridge.extraTags
        tags.setProperty("text", "Alpine, Flowers")
        done.activated.emit()
        until(lambda: not panel.property("visible"), "Settings to close")
        assert not panel.property("visible")
        assert bridge.extraTags == "Alpine, Flowers"
    finally:
        _close(bridge, engine, window)


def test_settings_tab_order_keeps_the_focused_control_in_the_scroll_area(
    tmp_path, monkeypatch
):
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        window.resize(window.minimumWidth(), window.minimumHeight())
        window.requestActivate()
        popup = window.findChild(QObject, "downloadSettingsPopup")
        bridge.setOutputFormat("MP4")
        bridge.setExportMode("Manual Override")
        popup.open()
        until(lambda: popup.property("opened"), "Settings to open")
        select_settings_section(window, "output")
        view = window.findChild(QObject, "settingsBodyViewport")
        flick = view.property("contentItem")
        assert flick.property("contentHeight") > flick.height()
        first = visual_item(view, "settingsFormat_MP4")
        last = window.findChild(QObject, "settingsManualMp4").findChild(
            QObject, "manualPresetButton"
        )
        first.forceActiveFocus(Qt.TabFocusReason)
        for stop, modifier in [(last, Qt.NoModifier), (first, Qt.ShiftModifier)]:
            for _ in range(40):
                QTest.keyClick(window, Qt.Key_Tab, modifier)
                app.processEvents()
                current = window.activeFocusItem()
                top = current.mapToItem(flick, QPointF()).y()
                assert top >= -1 and top + current.height() <= flick.height() + 1, (
                    current.objectName(),
                    top,
                    current.height(),
                    flick.height(),
                )
                if current is stop:
                    break
            assert current is stop
            if stop is last:
                # The manual fields reflow during resize. Keep the focused
                # control in view throughout the change in scroll range.
                for size in [
                    (1280, 900),
                    (window.minimumWidth(), window.minimumHeight()),
                ]:
                    window.resize(*size)
                    for _ in range(4):
                        polish_scene(window.contentItem())
                        app.processEvents()
                    until_settled(window)
                    until(
                        lambda: (
                            -1
                            <= last.mapToItem(flick, QPointF()).y()
                            <= flick.height() - last.height() + 1
                        ),
                        "the focused control to be back in view after the resize",
                    )
                    assert window.activeFocusItem() is last
                    top = last.mapToItem(flick, QPointF()).y()
                    assert -1 <= top <= flick.height() - last.height() + 1
        assert popup.property("visible")
        assert view.property("persistentScrollBar")
        assert flick.property("contentY") < first.height()
    finally:
        _close(bridge, engine, window)


def _scroll_button_into_view(app, root, button, viewport):
    polish_scene(root)
    app.processEvents()
    point = button.mapToItem(viewport, QPointF(0, button.height() / 2))
    maximum = max(0, viewport.property("contentHeight") - viewport.height())
    viewport.setProperty(
        "contentY",
        min(
            maximum,
            max(0, viewport.property("contentY") + point.y() - viewport.height() / 2),
        ),
    )
    polish_scene(root)
    app.processEvents()
    geometry = _subtitle_anchor_geometry(button, viewport)
    x, y, width, height = geometry["anchor"]
    assert width > 0 and height > 0 and button.isVisible() and button.isEnabled(), (
        geometry
    )
    assert 0 <= x + width / 2 < viewport.width(), geometry
    assert 0 <= y and y + height <= viewport.height(), geometry
    return geometry


@pytest.mark.parametrize("size", [(1100, 740), (820, 560)])
@pytest.mark.parametrize("custom", [False, True])
@pytest.mark.parametrize("reduced_motion", [False, True])
def test_options_subtitle_menu_remains_open_in_its_scroll_owner(
    tmp_path, monkeypatch, size, custom, reduced_motion
):
    from tests.test_qt_composer_custom_options import wait_for_reveal
    from yt_downloader.qt_quick import main

    monkeypatch.setattr(main, "_system_reduced_motion", lambda: reduced_motion)
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    geometry = {}
    try:
        window.resize(*size)
        if custom:
            bridge.setExportMode("Manual Override")
        popup = window.findChild(QObject, "optionsMenu")
        popup.open()
        wait_for_reveal(popup, 1 if custom else 0, "customReveal")
        body = window.findChild(
            QObject,
            "composerExtrasScroll"
            if popup.property("sideBySideExtras")
            else "composerOptionsScroll",
        )
        viewport = body.property("contentItem")
        polish_scene(popup.property("contentItem"))
        app.processEvents()
        viewport.setProperty(
            "contentY", max(0, viewport.property("contentHeight") - viewport.height())
        )
        app.processEvents()
        button = window.findChild(QObject, "composerTranslatedSubtitleButton")
        geometry["bottom_before_targeting"] = _subtitle_anchor_geometry(
            button, viewport
        )
        geometry["trigger"] = _scroll_button_into_view(
            app, popup.property("contentItem"), button, viewport
        )
        QTest.mouseClick(
            window,
            Qt.LeftButton,
            pos=button.mapToScene(
                QPointF(button.width() / 2, button.height() / 2)
            ).toPoint(),
        )
        menu = until(
            lambda: window.findChild(QObject, "translatedSubtitleMenu"),
            "the subtitle menu to exist",
        )
        until(lambda: menu.property("opened"), "the subtitle menu to open")
        until_settled(window)
        assert menu.property("visible")
        assert menu.property("scrollViewport") == body
        assert not window.findChild(QObject, "downloadSettingsPopup").property(
            "visible"
        )
        choice = visual_item(
            menu.property("contentItem"), "translatedSubtitleChoice_el"
        )
        choice_viewport = choice.parentItem()
        while choice_viewport.property("contentY") is None:
            choice_viewport = choice_viewport.parentItem()
            assert choice_viewport is not None
        geometry["choice"] = _scroll_button_into_view(
            app, menu.property("contentItem"), choice, choice_viewport
        )
        QTest.mouseClick(
            window,
            Qt.LeftButton,
            pos=choice.mapToScene(
                QPointF(choice.width() / 2, choice.height() / 2)
            ).toPoint(),
        )
        app.processEvents()
        assert bridge.translatedSubtitleLanguage == "el"
        assert "Greek" in button.property("label")
        settle_popups(window)
        assert not menu.property("visible")
        geometry["reopen_trigger"] = _scroll_button_into_view(
            app, popup.property("contentItem"), button, viewport
        )
        QTest.mouseClick(
            window,
            Qt.LeftButton,
            pos=button.mapToScene(
                QPointF(button.width() / 2, button.height() / 2)
            ).toPoint(),
        )
        until(lambda: menu.property("opened"), "the subtitle menu to reopen")
        assert menu.property("visible")
        menu.close()
        popup.close()
        print(
            "SUBTITLE_GEOMETRY "
            + json.dumps({"size": size, "custom": custom, **geometry})
        )
    except Exception:
        (tmp_path / "subtitle-menu-geometry.json").write_text(
            json.dumps(geometry, indent=2)
        )
        print("SUBTITLE_FAILURE_GEOMETRY " + json.dumps(geometry))
        raise
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("size", [(1400, 900), (1100, 740), (820, 560)])
def test_options_retains_quick_surface_and_reaches_shared_controls(
    tmp_path, monkeypatch, size
):
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        window.resize(*size)
        popup = window.findChild(QObject, "optionsMenu")
        settings = window.findChild(QObject, "downloadSettingsPopup")
        body = window.findChild(QObject, "composerExtrasScroll")
        tags = window.findChild(QObject, "composerExtraTagsInput")
        popup.open()
        until(lambda: popup.property("opened"), "Options to open")
        assert popup.property("visible")
        settle_popups(window)
        assert not settings.property("visible")
        assert body.isVisible() and tags.isVisible()
        assert not window.findChild(QObject, "settingsBodyViewport").isVisible()
        assert popup.property("customReveal") == 0
        assert popup.property("width") == pytest.approx(
            min(3 * 250 + 2 * 16 + 16, size[0] - 40)
        )
        assert popup.property("topPadding") == 8
        assert popup.property("height") <= size[1] - popup.property("y")
        for name in (
            "composerYouTubeAccessButton",
            "composerDownloadOption_embed_thumbnail",
            "composerDownloadOption_write_thumbnail",
            "composerDownloadOption_embed_metadata",
            "composerDownloadOption_write_info_json",
            "composerDownloadOption_use_nvenc",
        ):
            assert visual_item(window.contentItem(), name) is not None
        viewport = body.property("contentItem")
        assert viewport.property("contentWidth") <= viewport.width() + 1
        maximum = max(0, viewport.property("contentHeight") - viewport.height())
        viewport.setProperty("contentY", maximum)
        app.processEvents()
        assert viewport.property("contentY") == pytest.approx(maximum, abs=1)
        popup.close()
        settings.open()
        until(
            lambda: settings.property("opened") and not body.isVisible(),
            "Settings to replace Options",
        )
        assert not body.isVisible() and not tags.isVisible()
        assert window.findChild(QObject, "settingsBodyViewport").isVisible()
        assert window.findChild(QObject, "settingsTitle").property("text") == "Settings"
        assert len(window.findChildren(QObject, "extraTagsInput")) == 1
    finally:
        _close(bridge, engine, window)


def test_options_toggles_shared_preferences_without_changing_active_job(
    tmp_path, monkeypatch
):
    from tests.test_run_identity import make_job

    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        active = make_job(tmp_path)
        bridge._runtime.active_job = active
        before = active.embed_thumbnail, active.write_thumbnail, active.embed_metadata
        popup = window.findChild(QObject, "optionsMenu")
        popup.open()
        until(lambda: popup.property("opened"), "Options to open")
        expected = {}
        for key in (
            "embed_thumbnail",
            "write_thumbnail",
            "embed_metadata",
            "write_info_json",
        ):
            expected[key] = not bridge.downloadOptions[key]
            assert QMetaObject.invokeMethod(
                visual_item(window.contentItem(), "composerDownloadOption_" + key),
                "activated",
            )
            app.processEvents()
            assert bridge.downloadOptions[key] == expected[key]
        bridge._save_preferences()
        assert all(
            load_settings(bridge._settings_path)[key] == value
            for key, value in expected.items()
        )
        assert (
            active.embed_thumbnail,
            active.write_thumbnail,
            active.embed_metadata,
        ) == before
        assert popup.property("visible")
    finally:
        _close(bridge, engine, window)


def test_youtube_access_returns_to_options_without_reading_browser_store(
    tmp_path, monkeypatch
):
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        popup = window.findChild(QObject, "optionsMenu")
        popup.open()
        until(lambda: popup.property("opened"), "Options to open")
        assert QMetaObject.invokeMethod(
            window.findChild(QObject, "composerYouTubeAccessButton"), "activated"
        )
        app.processEvents()
        access = window.findChild(QObject, "youtubeAccessPopup")
        assert access.property("visible") and not popup.property("visible")
        bridge.setCookieSource("Browser")
        bridge.setCookieBrowser("Firefox")
        bridge.setCookieSource("cookies.txt")
        assert bridge.cookieSource == "cookies.txt"
        access.close()
        until(lambda: popup.property("opened"), "Options to return")
        assert popup.property("visible")
        assert (
            window.findChild(QObject, "composerYouTubeAccessButton")
            .property("label")
            .endswith("cookies.txt")
        )
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("size", [(900, 560), (1100, 740), (1400, 900)])
@pytest.mark.parametrize("custom", [False, True])
def test_options_places_groups_by_available_width(tmp_path, monkeypatch, size, custom):
    from tests.test_qt_composer_custom_options import wait_for_reveal

    _app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        window.resize(*size)
        popup = window.findChild(QObject, "optionsMenu")
        popup.open()
        bridge.setExportMode("Manual Override" if custom else "Everyday")
        wait_for_reveal(popup, int(custom), "customReveal")
        until_settled(window)
        mode = visual_item(window.contentItem(), "composerOutputModes")
        quality = visual_item(window.contentItem(), "composerQualities")
        extras = visual_item(window.contentItem(), "composerQuickExtras")
        manual = visual_item(window.contentItem(), "customOptionsColumn")

        def point(item, x=0, y=0):
            return item.mapToScene(QPointF(x, y))

        assert popup.property("topPadding") == 8
        assert point(mode).y() - popup.property("y") <= 10
        assert point(quality).x() >= point(mode, mode.width()).x() + 15
        # Custom's four columns may narrow to expandedColumnMinimum before
        # Settings restacks (restacking mid-motion jumped a whole column).
        enough = (
            size[0] - 40
            >= 4 * popup.property("expandedColumnMinimum")
            + 3 * popup.property("columnGap")
            + 16
        )
        side_by_side = not custom or enough
        assert popup.property("sideBySideExtras") == side_by_side
        if side_by_side:
            assert point(extras).x() >= point(quality, quality.width()).x() + 15
            assert abs(point(extras).y() - point(mode).y()) < 1
            assert window.findChild(QObject, "composerExtrasScroll").isVisible()
            heading = window.findChild(QObject, "composerSettingsHeading")
            access = window.findChild(QObject, "composerYouTubeAccessButton")
            first_mode = next(
                item
                for item in mode.childItems()
                if item.property("label") == "Everyday"
            )
            assert heading.property("text") == "SETTINGS"
            mode_heading = next(
                item
                for item in mode.childItems()
                if item.property("text") == "OUTPUT MODE"
            )
            assert heading.property("color") == mode_heading.property("color")
            assert abs(point(access).y() - point(first_mode).y()) < 1
        else:
            right = window.findChild(QObject, "composerOptionsScroll")
            assert manual.width() == pytest.approx(right.width(), abs=1)
            assert point(extras).x() == pytest.approx(point(mode).x(), abs=1)
            assert point(extras).y() > point(mode).y() + 339
            assert not window.findChild(QObject, "composerExtrasScroll").isVisible()
        if custom:
            assert manual.isVisible()
            assert point(mode).x() >= point(manual, manual.width()).x() + 15
        for item in (mode, quality, extras):
            assert item.width() > 100
            assert (
                point(item, item.width()).x()
                <= popup.property("x") + popup.property("width") - 7
            )
        assert not window.findChild(QObject, "downloadSettingsPopup").property(
            "visible"
        )
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("touchpad", [False, True])
def test_custom_resize_relocates_extras_and_keeps_scroll_owners_independent(
    tmp_path, monkeypatch, touchpad
):
    from tests.test_qt_composer_custom_options import wait_for_reveal
    from tests.test_qt_watch_scroll_extent import gesture

    _app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        popup = window.findChild(QObject, "optionsMenu")
        bridge.setExportMode("Manual Override")
        window.resize(1400, 900)
        popup.open()
        wait_for_reveal(popup, 1, "customReveal")
        until_settled(window)
        extras = visual_item(window.contentItem(), "composerQuickExtras")
        wide_parent = extras.parentItem()
        assert popup.property("sideBySideExtras")
        window.resize(900, 560)
        until(
            lambda: (
                not popup.property("sideBySideExtras")
                and extras.parentItem() is not wide_parent
            ),
            "the extras to move under the options column",
        )
        assert not popup.property("sideBySideExtras")
        assert extras.parentItem() is not wide_parent
        left = window.findChild(QObject, "composerManualScroll").property("contentItem")
        right = window.findChild(QObject, "composerOptionsScroll").property(
            "contentItem"
        )
        preset = window.findChild(QObject, "composerManualMp4").findChild(
            QObject, "manualPresetSelector"
        )
        preset.setProperty("expanded", True)
        wait_for_reveal(preset, 1)
        # Ensure real overflow on every platform's font metrics, rather than
        # assuming the preset choices alone exceed this viewport's height.
        rate = window.findChild(QObject, "composerManualMp4").findChild(
            QObject, "manualRateControlSelector"
        )
        rate.setProperty("expanded", True)
        wait_for_reveal(rate, 1)
        # Content height settles after the expansion animations.
        until(
            lambda: (
                left.property("contentHeight") > left.height()
                and right.property("contentHeight") > right.height()
            ),
            "both columns to overflow",
        )
        assert left.property("contentHeight") > left.height()
        assert right.property("contentHeight") > right.height()
        left.setProperty("contentY", 0)
        right.setProperty("contentY", 0)
        gesture(
            window, left.mapToScene(QPointF(4, left.height() / 2)), touchpad=touchpad
        )
        assert left.property("contentY") > 0
        assert right.property("contentY") == 0
        left_before = left.property("contentY")
        gesture(
            window, right.mapToScene(QPointF(4, right.height() / 2)), touchpad=touchpad
        )
        assert right.property("contentY") > 0
        assert left.property("contentY") == pytest.approx(left_before)
        right.setProperty("contentY", right.property("contentHeight") - right.height())
        tags = visual_item(window.contentItem(), "composerExtraTagsInput")
        until(
            lambda: (
                0
                <= tags.mapToItem(right, QPointF(0, tags.height())).y()
                <= right.height() + 1
            ),
            "the tags field to be drawn at the end of the right column",
        )
        bottom = tags.mapToItem(right, QPointF(0, tags.height())).y()
        assert 0 <= bottom <= right.height() + 1
        window.resize(1400, 900)
        until(
            lambda: (
                popup.property("sideBySideExtras")
                and extras.parentItem() is wide_parent
            ),
            "the extras to return beside the options",
        )
        assert popup.property("sideBySideExtras")
        assert extras.parentItem() is wide_parent
        for viewport in (left, right):
            assert (
                0
                <= viewport.property("contentY")
                <= max(0, viewport.property("contentHeight") - viewport.height()) + 1
            )
        assert len(window.findChildren(QObject, "composerExtraTagsInput")) == 1
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("output_format", ["MP4", "MP3", "Original audio"])
@pytest.mark.parametrize("size", [(1100, 740), (820, 560)])
def test_options_playlist_choice_and_full_settings_are_reachable(
    tmp_path, monkeypatch, output_format, size
):
    """A quick form must not strand format-independent download preferences."""
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        window.resize(*size)
        bridge.setOutputFormat(output_format)
        popup = window.findChild(QObject, "optionsMenu")
        popup.open()
        until(lambda: popup.property("opened"), "Options to open")
        until_settled(window)
        control = window.findChild(QObject, "composerDownloadOption_single_video_only")
        assert control is not None, "Single video preference missing from quick Options"
        body = window.findChild(
            QObject,
            "composerExtrasScroll"
            if popup.property("sideBySideExtras")
            else "composerOptionsScroll",
        )
        viewport = body.property("contentItem")
        _scroll_button_into_view(app, popup.property("contentItem"), control, viewport)
        expected = not bridge.downloadOptions["single_video_only"]
        QTest.mouseClick(
            window,
            Qt.LeftButton,
            pos=control.mapToScene(
                QPointF(control.width() / 2, control.height() / 2)
            ).toPoint(),
        )
        app.processEvents()
        assert bridge.downloadOptions["single_video_only"] == expected
        assert control.property("selected") == expected
        all_settings = window.findChild(QObject, "composerAllSettingsButton")
        assert all_settings is not None, "Canonical controls need a route from Options"
        viewport = window.findChild(QObject, "composerExtrasScroll").property(
            "contentItem"
        )
        _scroll_button_into_view(
            app, popup.property("contentItem"), all_settings, viewport
        )
        QTest.mouseClick(
            window,
            Qt.LeftButton,
            pos=all_settings.mapToScene(
                QPointF(all_settings.width() / 2, all_settings.height() / 2)
            ).toPoint(),
        )
        app.processEvents()
        settle_popups(window)
        assert not popup.property("visible")
        assert window.findChild(QObject, "downloadSettingsPopup").property("visible")
        canonical_body = window.findChild(QObject, "settingsBodyViewport")
        assert canonical_body.isVisible()
        for section, name in (
            ("downloads", "settingsOutputBrowse"),
            ("downloads", "settingsLoadUrlList"),
            ("downloads", "settingsDownloadOption_single_video_only"),
            ("downloads", "settingsYouTubeAccessButton"),
            ("output", "settingsFormat_" + output_format),
            ("metadata", "extraTagsInput"),
            ("appearance", "settingsAppearanceThemeButton"),
            ("appearance", "settingsArtworkButton"),
            ("appearance", "settingsAccentButton"),
            ("appearance", "chooseArtworkButton"),
            ("privacy", "settingsAutomaticUpdatesToggle"),
            ("privacy", "settingsAnalyticsToggle"),
        ):
            select_settings_section(window, section)
            item = visual_item(canonical_body, name)
            assert item is not None and item.isVisible(), name
            # Inspect reachability without activating OS dialogs or consent.
            # Analytics may deliberately be disabled in this isolated fixture.
            flick = canonical_body.property("contentItem")
            point = item.mapToItem(flick, QPointF(0, item.height() / 2))
            flick.setProperty(
                "contentY",
                min(
                    max(0, flick.property("contentHeight") - flick.height()),
                    max(0, flick.property("contentY") + point.y() - flick.height() / 2),
                ),
            )
            polish_scene(canonical_body)
            app.processEvents()
            point = item.mapToItem(flick, QPointF(item.width() / 2, item.height() / 2))
            assert 0 <= point.x() < flick.width() and 0 <= point.y() < flick.height(), (
                name,
                point,
            )
    finally:
        _close(bridge, engine, window)


def test_options_playlist_choice_matches_settings_and_durable_owner(
    tmp_path, monkeypatch
):
    from tests.test_run_identity import make_job

    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        active = make_job(tmp_path)
        bridge._runtime.active_job = active
        before = deepcopy(active)
        popup = window.findChild(QObject, "optionsMenu")
        popup.open()
        until(lambda: popup.property("opened"), "Options to open")
        quick = window.findChild(QObject, "composerDownloadOption_single_video_only")
        assert quick is not None, "Single video preference missing from quick Options"
        assert bridge.downloadOptions["single_video_only"] is True
        label = "Ignore playlists · Single videos only"
        assert quick.property("preferenceName") == label
        expected = not bridge.downloadOptions["single_video_only"]
        assert QMetaObject.invokeMethod(quick, "activated")
        app.processEvents()
        assert quick.property("selected") == expected
        bridge._save_preferences()
        assert load_settings(bridge._settings_path)["single_video_only"] == expected
        assert bridge._runtime.active_job is active and active == before
        assert QMetaObject.invokeMethod(
            window.findChild(QObject, "composerAllSettingsButton"), "activated"
        )
        app.processEvents()
        canonical = window.findChild(
            QObject, "settingsDownloadOption_single_video_only"
        )
        assert canonical.property("selected") == expected
        assert canonical.property("preferenceName") == label
        assert QMetaObject.invokeMethod(canonical, "activated")
        app.processEvents()
        assert bridge.downloadOptions["single_video_only"] == (not expected)
        window.findChild(QObject, "downloadSettingsPopup").close()
        popup.open()
        app.processEvents()
        assert quick.property("selected") == (not expected)
        bridge._save_preferences()
        assert load_settings(bridge._settings_path)["single_video_only"] == (
            not expected
        )
        assert bridge._runtime.active_job is active and active == before
    finally:
        _close(bridge, engine, window)
