"""Every encoding menu opens without changing the saved choice."""

import pytest
from PySide6.QtCore import QObject, QPointF, Qt
from PySide6.QtTest import QTest

from tests.test_qt_interaction_invariants import _close, _launch
from tests.test_qt_options_shared_settings import _scroll_button_into_view
from tests.test_qt_scene_port import select_settings_section, settle_popups, visual_item


def click(window, item):
    center = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
    assert 0 <= center.x() < window.width()
    assert 0 <= center.y() < window.height()
    QTest.mouseClick(window, Qt.LeftButton, pos=center)
    settle_popups(window)


@pytest.mark.parametrize(
    "prefix,popup_name",
    [("composer", "optionsMenu"), ("settings", "downloadSettingsPopup")],
)
def test_mp3_choice_preserves_prior_selection_until_commit(
    tmp_path, monkeypatch, prefix, popup_name
):
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        window.resize(820, 584)
        bridge.setOutputFormat("MP3")
        host = window.findChild(QObject, popup_name)
        host.open()
        settle_popups(window)
        if prefix == "settings":
            select_settings_section(window, "output")
        for key, choices in (
            ("mp3_quality", bridge.mp3QualityOptions),
            ("mp3_sample_rate", bridge.mp3SampleRateOptions),
            ("mp3_channels", bridge.mp3ChannelOptions),
            ("mp3_cover_art_mode", bridge.mp3CoverOptions),
        ):
            field = visual_item(
                host.property("contentItem"), prefix + "Mp3Option_" + key
            )
            body = window.findChild(
                QObject,
                "settingsBodyViewport"
                if prefix == "settings"
                else "composerOptionsScroll",
            )
            _scroll_button_into_view(
                app, host.property("contentItem"), field, body.property("contentItem")
            )
            assert not visual_item(field, "stoneButtonCaption").property("truncated")
            before = bridge.mp3Values
            click(window, field)
            menu = window.findChild(QObject, "mp3ChoiceMenu")
            assert menu.property("opened")
            assert bridge.mp3Values == before
            rows = [
                visual_item(menu.property("contentItem"), f"mp3ChoiceMenu_choice_{i}")
                for i in range(len(choices))
            ]
            assert [r.property("label") for r in rows] == choices
            assert [r.property("label") for r in rows if r.property("selected")] == [
                before[key]
            ]
            assert not any(
                visual_item(r, "stoneButtonCaption").property("truncated") for r in rows
            )
            assert rows[choices.index(before[key])].hasActiveFocus()
            index = (choices.index(before[key]) + 1) % len(choices)
            assert choices[index] != "Custom art"
            if key == "mp3_quality":
                QTest.keyClick(window, Qt.Key_Down)
                assert rows[index].hasActiveFocus()
                assert bridge.mp3Values == before
                QTest.keyClick(window, Qt.Key_Return)
                settle_popups(window)
            else:
                click(window, rows[index])
            assert not menu.property("visible")
            assert host.property("visible")
            assert bridge.mp3Values == {**before, key: choices[index]}
            assert field.property("label").startswith(choices[index])
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("quality", ["Best available up to 4K", "2160p / 4K"])
def test_equivalent_ceilings_select_one_visible_row_without_rewriting_preferences(
    tmp_path, monkeypatch, quality
):
    _app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        bridge.setQuality(quality)
        popup = window.findChild(QObject, "optionsMenu")
        popup.open()
        settle_popups(window)
        column = window.findChild(QObject, "composerQualities")
        rows = [r for r in column.childItems() if r.property("label")]
        assert [r.property("label") for r in rows if r.property("selected")] == [
            "2160p / 4K"
        ]
        assert all(r.property("label") != "Best available up to 4K" for r in rows)
        assert bridge.quality == quality
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("kind", ["mode", "switch"])
def test_checkable_option_honors_accessibility_toggle_once(tmp_path, monkeypatch, kind):
    from PySide6.QtGui import QAccessible, QAccessibleActionInterface
    from PySide6.QtTest import QSignalSpy

    _app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        bridge.setOutputFormat("MP4")
        window.findChild(QObject, "optionsMenu").open()
        settle_popups(window)
        if kind == "mode":
            column = window.findChild(QObject, "composerOutputModes")
            item = next(
                c for c in column.childItems() if c.property("label") == "Source copy"
            )
        else:
            item = window.findChild(QObject, "composerDownloadOption_single_video_only")
        interface = QAccessible.queryAccessibleInterface(item)
        assert interface is not None and interface.state().checkable
        previous = item.property("selected")
        actions = interface.actionInterface()
        toggle = QAccessibleActionInterface.toggleAction()
        assert toggle in actions.actionNames()
        fired = QSignalSpy(item.activated)
        actions.doAction(toggle)
        settle_popups(window)
        assert fired.count() == 1
        assert item.property("selected") != previous
        assert bool(interface.state().checked) == item.property("selected")
        if kind == "mode":
            assert bridge.exportMode == "Source copy"
        else:
            assert bridge.downloadOptions["single_video_only"] != previous
        item.setEnabled(False)
        actions.doAction(toggle)
        assert fired.count() == 1
    finally:
        _close(bridge, engine, window)
