"""Quick Options retains its liquid morph and shared manual settings bindings."""

import pytest
from PySide6.QtCore import QObject, QPointF, Qt
from PySide6.QtTest import QTest

from tests.qt_waits import until, until_settled, watch
from tests.test_qt_all_runs_hover_seam import run_scene  # noqa: F401


def wait_for_reveal(selector, target, property_name="reveal"):
    until(
        lambda: selector.property(property_name) == target,
        f"{property_name} to reach {target}",
    )
    assert selector.property(property_name) == target


def open_options(window, popup, custom):
    """Open Options and wait until its Custom column is fully shown or hidden."""
    popup.open()
    until(lambda: popup.property("opened"), "Options to open")
    wait_for_reveal(popup, 1 if custom else 0, "customReveal")
    until_settled(window)


def descendants(item):
    yield item
    for child in item.childItems():
        yield from descendants(child)


def test_custom_remains_in_shared_form_and_keeps_dialog_centered(run_scene):  # noqa: F811
    _app, bridge, window, _button, _popup = run_scene
    bridge.setExportMode("Everyday")
    popup = window.findChild(QObject, "optionsMenu")
    open_options(window, popup, custom=False)
    menu = popup
    custom = next(
        item
        for item in descendants(menu.property("contentItem"))
        if item.property("label") == "Custom"
    )
    point = custom.mapToScene(QPointF(custom.width() / 2, custom.height() / 2))
    QTest.mouseClick(window, Qt.LeftButton, pos=point.toPoint())
    until(lambda: bridge.exportMode == "Manual Override", "Custom to be chosen")
    wait_for_reveal(popup, 1, "customReveal")
    until_settled(window)
    assert popup.property("visible")
    assert bridge.exportMode == "Manual Override"
    assert (
        abs(popup.property("x") + popup.property("width") / 2 - window.width() / 2) < 1
    )
    manual = window.findChild(QObject, "composerManualMp4")
    assert manual.isVisible() and manual.width() > 200
    assert popup.property("height") <= window.height() - popup.property("y")


def test_reselecting_custom_shows_the_top_of_its_own_column(run_scene):  # noqa: F811
    _app, bridge, window, _button, _popup = run_scene
    window.resize(window.minimumWidth(), window.minimumHeight())
    bridge.setExportMode("Manual Override")
    popup = window.findChild(QObject, "optionsMenu")
    open_options(window, popup, custom=True)
    column = window.findChild(QObject, "composerManualMp4")
    column.findChild(QObject, "manualPresetButton").activated.emit()
    wait_for_reveal(column.findChild(QObject, "manualPresetSelector"), 1)
    manual = window.findChild(QObject, "composerManualScroll").property("contentItem")
    until(
        lambda: manual.property("contentHeight") > manual.height() > 0,
        "the Custom column to be taller than its view",
    )
    until_settled(window)
    manual.setProperty("contentY", manual.property("contentHeight") - manual.height())
    assert manual.property("contentY") > 0
    custom = next(
        item
        for item in descendants(popup.property("contentItem"))
        if item.property("label") == "Custom"
    )
    custom.activated.emit()
    assert manual.property("contentY") == manual.property("originY")
    assert popup.property("visible") and bridge.exportMode == "Manual Override"


@pytest.fixture
def motion_scene(monkeypatch, request):
    from yt_downloader.qt_quick import main

    reduced_motion = request.param
    monkeypatch.setattr(main, "_system_reduced_motion", lambda: reduced_motion)
    return request.getfixturevalue("run_scene"), reduced_motion


@pytest.mark.parametrize("motion_scene", [False, True], indirect=True)
def test_custom_dropdown_morphs_and_summary_tracks_rate_control(motion_scene):
    scene, reduced_motion = motion_scene
    _app, bridge, window, _button, _popup = scene
    bridge.setExportMode("Manual Override")
    popup = window.findChild(QObject, "optionsMenu")
    open_options(window, popup, custom=True)
    manual = window.findChild(QObject, "composerManualMp4")
    selector = manual.findChild(QObject, "manualRateControlSelector")
    # Record each transition value: a sample taken after a wait can land
    # after the animation has ended.
    reveal_values = []

    def record_reveal():
        reveal_values.append(selector.property("reveal"))

    selector.revealChanged.connect(record_reveal)
    try:
        selector.setProperty("expanded", True)
        wait_for_reveal(selector, 1)
    finally:
        selector.revealChanged.disconnect(record_reveal)
    if reduced_motion:
        assert reveal_values == [1.0]
    else:
        assert any(0 < value < 1 for value in reveal_values), reveal_values
    bridge.setManualValue("manual_rate_control", "CBR")
    bridge.setManualValue("manual_video_bitrate", "8000")
    until(
        lambda: bridge.manualValues["manual_video_bitrate"] == "8000",
        "the bitrate to be stored",
    )
    assert bridge.manualValues["manual_video_bitrate"] == "8000"
    assert popup.property("visible")
    selector.setProperty("expanded", False)
    wait_for_reveal(selector, 0)


def test_custom_single_column_scrolls_with_expanded_choices(run_scene):  # noqa: F811
    _app, bridge, window, _button, _popup = run_scene
    bridge.setExportMode("Manual Override")
    popup = window.findChild(QObject, "optionsMenu")
    popup.open()
    manual = window.findChild(QObject, "composerManualMp4")
    scroll = window.findChild(QObject, "composerManualScroll")
    rate = manual.findChild(QObject, "manualRateControlSelector")
    audio = manual.findChild(QObject, "manualAudioCodecSelector")
    preset = manual.findChild(QObject, "manualPresetSelector")
    for width, height in ((1400, 900), (820, 560)):
        window.resize(width, height)
        rate.setProperty("expanded", True)
        wait_for_reveal(rate, 1)
        until_settled(window)
        assert manual.property("gridColumns") in {1, 2}
        assert popup.property("height") <= window.height() - popup.property("y")
        viewport = scroll.property("contentItem")
        maximum = max(0, viewport.property("contentHeight") - viewport.height())
        viewport.setProperty(
            "contentY",
            min(
                maximum,
                max(
                    0,
                    preset.mapToItem(viewport, 0, 0).y()
                    + viewport.property("contentY")
                    - viewport.height() / 2,
                ),
            ),
        )
        until_settled(window)
        bottom = preset.mapToScene(QPointF(0, preset.height())).y()
        assert bottom <= scroll.mapToScene(QPointF(0, scroll.height())).y() + 1
        assert viewport.property("contentWidth") <= viewport.width() + 1
        for control in (rate, audio, preset):
            assert (
                control.mapToItem(manual, QPointF(control.width(), 0)).x()
                <= manual.width() + 1
            )


def test_rate_control_hides_unused_field_and_preserves_values(run_scene):  # noqa: F811
    _app, bridge, window, _button, _popup = run_scene
    bridge.setExportMode("Manual Override")
    popup = window.findChild(QObject, "optionsMenu")
    popup.open()
    wait_for_reveal(popup, 1, "customReveal")
    manual = window.findChild(QObject, "composerManualMp4")
    crf = manual.findChild(QObject, "manualCrfGroup")
    cbr = manual.findChild(QObject, "manualCbrGroup")
    bridge.setManualValue("manual_crf", "23")
    bridge.setManualValue("manual_video_bitrate", "8000")
    for mode in ("CBR", "Quality", "CBR"):
        bridge.setManualValue("manual_rate_control", mode)
        until(
            lambda mode=mode: (
                crf.isVisible() == (mode == "Quality")
                and cbr.isVisible() == (mode == "CBR")
            ),
            f"the {mode} field to be the one shown",
        )
        assert crf.isVisible() == (mode == "Quality")
        assert cbr.isVisible() == (mode == "CBR")
        assert str(bridge.manualValues["manual_crf"]) == "23"
        assert str(bridge.manualValues["manual_video_bitrate"]) == "8000"


def test_options_stay_open_until_done_with_shared_selectors(run_scene):  # noqa: F811
    _app, bridge, window, _button, _popup = run_scene
    popup = window.findChild(QObject, "optionsMenu")
    popup.open()
    until(lambda: popup.property("opened"), "Options to open")
    for mode in ("Streaming", "Manual Override", "Everyday"):
        bridge.setExportMode(mode)
        bridge.setQuality("1080p Full HD")
        watch(30, "Options stay open after a choice")
        assert popup.property("visible")
    assert bridge.exportMode == "Everyday" and bridge.quality == "1080p Full HD"
    close = window.findChild(QObject, "composerOptionsCloseButton")
    until_settled(window)
    QTest.mouseClick(
        window,
        Qt.LeftButton,
        pos=close.mapToScene(QPointF(close.width() / 2, close.height() / 2)).toPoint(),
    )
    until(lambda: not popup.property("visible"), "Options to close")
    assert not popup.property("visible")


def test_dropdown_expansion_reveals_bottom_without_scrolling_visible_choices(run_scene):  # noqa: F811
    _app, bridge, window, _button, _popup = run_scene
    window.resize(1000, 700)
    bridge.setExportMode("Manual Override")
    popup = window.findChild(QObject, "optionsMenu")
    open_options(window, popup, custom=True)
    manual = window.findChild(QObject, "composerManualMp4")
    scroll = window.findChild(QObject, "composerManualScroll")
    viewport = scroll.property("contentItem")
    rate = manual.findChild(QObject, "manualRateControlSelector")
    rate.setProperty("expanded", True)
    wait_for_reveal(rate, 1)
    until_settled(window)
    assert viewport.property("contentY") >= 0
    rate.setProperty("expanded", False)
    wait_for_reveal(rate, 0)
    until_settled(window)
    preset = manual.findChild(QObject, "manualPresetSelector")
    viewport.setProperty(
        "contentY", max(0, viewport.property("contentHeight") - viewport.height())
    )
    preset.setProperty("expanded", True)
    wait_for_reveal(preset, 1)
    until_settled(window)
    assert viewport.property("contentY") >= 0
    assert (
        viewport.property("contentY")
        <= max(0, viewport.property("contentHeight") - viewport.height()) + 1
    )
    bottom = preset.mapToScene(QPointF(0, preset.height())).y()
    assert bottom <= viewport.mapToScene(QPointF(0, viewport.height())).y() + 1
    assert popup.property("visible")


@pytest.mark.parametrize("motion_scene", [False, True], indirect=True)
def test_quick_custom_surface_morphs_without_opening_settings(motion_scene):
    scene, reduced_motion = motion_scene
    _app, bridge, window, _button, _popup = scene
    bridge.setExportMode("Everyday")
    popup = window.findChild(QObject, "optionsMenu")
    open_options(window, popup, custom=False)
    initial_width = popup.property("width")
    initial_height = popup.property("height")
    heights = []
    popup.heightChanged.connect(lambda: heights.append(popup.property("height")))
    values = []
    shadow = popup.findChild(QObject, "popupElevationShadow")
    shadow_sources = []
    shadow.sourceChanged.connect(
        lambda: shadow_sources.append(shadow.property("source"))
    )
    popup.customRevealChanged.connect(
        lambda: values.append(popup.property("customReveal"))
    )
    bridge.setExportMode("Manual Override")
    wait_for_reveal(popup, 1, "customReveal")
    assert popup.property("width") > initial_width
    assert not window.findChild(QObject, "downloadSettingsPopup").property("visible")
    final_height = popup.property("height")
    # The panel grows taller only when the Custom column outgrows the others;
    # with Windows font metrics the Settings column is already the tallest.
    assert final_height >= initial_height
    if reduced_motion:
        assert values == [1.0]
    else:
        assert any(0 < value < 1 for value in values)
        if final_height > initial_height:
            assert any(initial_height < height < final_height for height in heights)
    # One size per settled layout, never one per frame. Wider fonts can wrap a
    # line once the panel has its final width, which adds a third size.
    assert len(set(map(str, shadow_sources))) <= 3, shadow_sources
    bridge.setExportMode("Everyday")
    wait_for_reveal(popup, 0, "customReveal")
    assert popup.property("width") == pytest.approx(initial_width)
