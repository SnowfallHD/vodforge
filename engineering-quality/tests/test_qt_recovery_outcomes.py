"""A failed run's own button leads to a saved file, using real downloads."""

from __future__ import annotations

import errno
import json
import shutil
import subprocess
from dataclasses import replace

import pytest
from PySide6.QtCore import QMetaObject, QObject, QPointF, Qt, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickWindow
from PySide6.QtTest import QSignalSpy, QTest
from quality_harness.fault_server import FixtureHTTPServer
from quality_harness.fixtures import generate_fixtures

from tests.qt_waits import until, until_settled, watch
from tests.test_qt_interaction_invariants import _close, _launch
from yt_downloader import download_service as service
from yt_downloader.export_inputs import mp3_has_cover_art, with_mp3_cover_art
from yt_downloader.history import history_output_path
from yt_downloader.models import Mp3ExportSettings
from yt_downloader.qt_quick.runtime import DownloadPreferences
from yt_downloader.thumbnail_network import ThumbnailUrlPolicy

# The narrow window shows the same panel in a popup.
SIZES = [(1180, 780), (820, 616)]


@pytest.fixture(scope="module")
def media(tmp_path_factory):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("Install ffmpeg and ffprobe for the real download test.")
    folder = tmp_path_factory.mktemp("recovery-media")
    generate_fixtures(folder)
    with FixtureHTTPServer(folder) as server:
        yield server


@pytest.fixture
def scene(tmp_path, monkeypatch, request):
    (tmp_path / "Downloads").mkdir()
    _app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    window.resize(*request.param)
    until_settled(window)
    try:
        yield bridge, window
    finally:
        _close(bridge, engine, window)


def reveal(window, item):
    """Scroll the panel, as a person would, until the control can be clicked."""
    panel = item.parentItem()
    while panel is not None and not panel.inherits("QQuickFlickable"):
        panel = panel.parentItem()
    assert panel is not None, "the control is not in a scrolling panel"

    def offset():
        top = item.mapToItem(panel, QPointF(0, 0)).y()
        return top if top < 0 else max(0, top + item.height() - panel.height())

    until_settled(window)
    if offset():
        panel.setProperty("contentY", panel.property("contentY") + offset())
    until(lambda: not offset(), "the control to scroll into view")


def in_front(window, point):
    """The front item that would take a left click here, or None."""
    modal = any(
        popup.property("visible") and popup.property("modal")
        for popup in window.findChildren(QObject)
        if popup.inherits("QQuickPopup")
    )

    def find(item):
        if not item.isVisible() or not item.isEnabled():
            return None
        inside = item.contains(item.mapFromScene(point))
        if item.clip() and not inside:
            return None
        children = sorted(item.childItems(), key=lambda child: child.z())
        for child in reversed([c for c in children if c.z() >= 0]):
            if hit := find(child):
                return hit
        # Qt's popup layer fills the window, but only a modal popup blocks it.
        passes = item.inherits("QQuickOverlay") and not modal
        if (
            inside
            and not passes
            and item.acceptedMouseButtons() & Qt.MouseButton.LeftButton
        ):
            return item
        for child in reversed([c for c in children if c.z() < 0]):
            if hit := find(child):
                return hit
        return None

    return find(window.contentItem())


def click(window, item):
    """Click what a person sees; fail if anything covers or clips it."""
    assert item is not None and item.isVisible() and item.isEnabled()
    until_settled(window)
    center = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
    front = owner = in_front(window, QPointF(center))
    while owner is not None and owner != item:
        owner = owner.parentItem()
    assert owner == item, f"{item.objectName()} is covered by {front}"
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=center)


def shown(window, name):
    """The control a person sees; the wide and narrow panels each have a copy."""
    pending = [window.contentItem()]
    while pending:
        item = pending.pop()
        if item.isVisible():
            if item.objectName() == name:
                return item
            pending.extend(item.childItems())
    return None


def start(bridge, url, folder, kind, artwork, thumbnail=False):
    preferences = DownloadPreferences(
        single_video_only=True,
        use_nvenc=False,
        embed_thumbnail=artwork and kind == "MP4",
        write_thumbnail=thumbnail,
        embed_metadata=False,
        write_info_json=False,
        include_captions=False,
    )
    return bridge._runtime.start(
        url,
        folder,
        kind,
        "Everyday",
        "360p",
        preferences,
        mp3_settings=Mp3ExportSettings(embed_cover_art=artwork)
        if kind == "MP3"
        else None,
    )


def failed(bridge, window, hint):
    def settled():
        return (
            bridge._runtime.active_job is None
            and bridge.forgeSelection.get("recoveryHint") == hint
        )

    until(settled, f"the run to fail with the {hint} recovery", timeout=60)
    until_settled(window)
    assert bridge._runtime.history == []


def saved(bridge, folder):
    # A refused retry says why at once, so do not wait for a file it never starts.
    until(
        lambda: bridge._runtime.active_job or bridge._runtime.history,
        f"the retry to start (the app says: {bridge.status})",
    )
    until(
        lambda: bridge._runtime.active_job is None,
        "the retry to finish",
        timeout=90,
    )
    assert bridge._runtime.history, [
        (job.terminal_status, job.terminal_message, job.retry_hint)
        for job in bridge._runtime.recovered
    ]
    (row,) = bridge._runtime.history
    path = history_output_path(row)
    assert path.is_relative_to(folder) and path.stat().st_size > 0
    report = json.loads(
        subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)]
        )
    )
    assert [
        (job.terminal_status, job.terminal_message, job.run_id, job.origin_run_id)
        for job in bridge._runtime.recovered
    ] == []
    return report["streams"]


@pytest.mark.parametrize("scene", SIZES, indirect=True)
@pytest.mark.parametrize("kind", ["MP3", "MP4"])
@pytest.mark.parametrize("route", ["forge", "panel", "setting"])
def test_refused_artwork_is_skipped_by_the_offered_retry(
    scene, media, tmp_path, monkeypatch, kind, route
):
    bridge, window = scene
    # As for a site that serves its artwork from another host.
    monkeypatch.setattr(
        ThumbnailUrlPolicy, "for_source", classmethod(lambda cls, _url=None: cls())
    )
    folder = tmp_path / "Downloads"
    # The person also asked for a separate thumbnail file from the same address.
    job = start(
        bridge, media.url("/page/normal"), folder, kind, artwork=True, thumbnail=True
    )
    failed(bridge, window, "artwork")
    # Before choosing, they are told that they get neither picture.
    advice = str(bridge._runtime.recovered[0].terminal_message)
    assert "without a cover image or a separate thumbnail file" in advice
    assert "Choose Retry without artwork" in bridge.forgeSelection["detail"] + str(
        bridge._runtime.recovered[0].terminal_message
    )

    if route == "forge":
        button = shown(window, "forgeFailedIssues")
        assert button.property("label") == "Retry without artwork"
        click(window, button)
    else:
        assert bridge.openRunRetrySettings(job.run_id)
        until(
            lambda: shown(window, "libraryIssueRetryWithoutArtwork"),
            "the artwork retry in the panel",
        )
        until_settled(window)
        # The person reads why before choosing.
        reason = shown(window, "libraryIssueReason")
        assert "separate thumbnail file" in reason.property("text")
        if route == "panel":
            click(window, shown(window, "libraryIssueRetryWithoutArtwork"))
        else:
            key = "cover_art" if kind == "MP3" else "embed_thumbnail"
            other = "embed_thumbnail" if kind == "MP3" else "cover_art"
            toggle = shown(window, "libraryIssueOptions")
            reveal(window, toggle)
            click(window, toggle)
            until(
                lambda: shown(window, "libraryIssueOption_" + key),
                "the artwork switch for this format",
            )
            switch = shown(window, "libraryIssueOption_" + key)
            assert "✓" in switch.property("label")
            assert shown(window, "libraryIssueOption_" + other) is None
            both = kind == "MP4"
            assert (
                shown(window, "libraryIssueOption_write_thumbnail") is not None
            ) is both
            for name in (key, "write_thumbnail") if both else (key,):
                switch = shown(window, "libraryIssueOption_" + name)
                assert "✓" in switch.property("label")
                reveal(window, switch)
                click(window, switch)
                until(
                    lambda name=name: (
                        "✓"
                        not in shown(window, "libraryIssueOption_" + name).property(
                            "label"
                        )
                    ),
                    "the switch to turn off",
                )
            click(window, shown(window, "libraryIssueDownload"))

    streams = saved(bridge, folder)
    assert list(folder.rglob("*.jp*g")) == []
    assert not any(s["disposition"]["attached_pic"] for s in streams)
    assert any(s["codec_type"] == "audio" for s in streams)
    assert any(s["codec_type"] == "video" for s in streams) is (kind == "MP4")


@pytest.mark.parametrize("scene", SIZES, indirect=True)
@pytest.mark.parametrize("route", ["forge", "issues"])
def test_lost_folder_leads_to_a_chooser_and_a_saved_file(
    scene, media, tmp_path, monkeypatch, route
):
    bridge, window = scene
    lost, reachable = tmp_path / "Drive" / "Videos", tmp_path / "Reachable"
    reachable.mkdir()
    create = service.create_staging_dir

    def disconnected(folder):
        if folder == lost:
            shutil.rmtree(lost.parent, ignore_errors=True)
            raise FileNotFoundError(errno.ENOENT, "No such file", str(folder))
        return create(folder)

    monkeypatch.setattr(service, "create_staging_dir", disconnected)
    job = start(bridge, media.url("/page/normal"), lost, "MP4", artwork=False)
    failed(bridge, window, "folder")

    button = shown(window, "forgeFailedIssues")
    assert button.property("label") == "Choose folder"
    if route == "forge":
        click(window, button)
    else:
        assert bridge.openRunIssues(job.run_id)
        until(
            lambda: shown(window, "libraryIssueChooseFolder"),
            "the folder choice in the panel",
        )
        until_settled(window)
        click(window, shown(window, "libraryIssueChooseFolder"))

    def opened():
        return [
            dialog
            for dialog in window.findChildren(QObject, "libraryIssueFolderDialog")
            if dialog.property("visible")
        ]

    until(opened, "the folder chooser to open")
    until_settled(window)
    # Blank, because the app does not offer a folder that is gone.
    before = bridge.libraryFolderInspector["settings"]
    assert before["output_dir"] == ""
    # Cancelling changes nothing and leaves the same choice available.
    # Qt's own chooser, used in tests, opens in a window of its own.
    (chooser,) = [
        other
        for other in QGuiApplication.topLevelWindows()
        if isinstance(other, QQuickWindow) and other != window and other.isVisible()
    ]
    pending = [chooser.contentItem()]
    cancel = None
    while pending and cancel is None:
        item = pending.pop()
        if item.inherits("QQuickAbstractButton") and item.property("text") == "Cancel":
            cancel = item
        pending.extend(item.childItems())
    assert cancel is not None, "the folder chooser has no Cancel button"
    (dialog,) = opened()
    pressed, rejected = QSignalSpy(cancel.clicked), QSignalSpy(dialog.rejected)
    accepted = QSignalSpy(dialog.accepted)
    click(chooser, cancel)
    until(lambda: not opened(), "the folder chooser to close")
    # Closed by the Cancel button itself, not by some other route.
    assert (pressed.count(), rejected.count(), accepted.count()) == (1, 1, 0)
    until_settled(window)
    assert bridge.libraryFolderInspector["settings"] == before
    assert shown(window, "libraryIssueFolderNextStep") is None
    assert bridge._runtime.active_job is None
    assert [j.run_id for j in bridge._runtime.recovered] == [job.run_id]
    again = shown(window, "libraryIssueChooseFolder")
    assert again.property("label") == "Choose folder"
    click(window, again)
    until(opened, "the folder chooser to open again")
    (dialog,) = opened()
    dialog.setProperty("selectedFolder", QUrl.fromLocalFile(str(reachable)))
    assert QMetaObject.invokeMethod(dialog, "accept")
    until(
        lambda: shown(window, "libraryIssueFolderNextStep"), "the next step to appear"
    )
    until_settled(window)
    step = shown(window, "libraryIssueFolderNextStep")
    assert str(reachable) in step.property("text")
    assert "Select Download to try again." in step.property("text")
    assert shown(window, "libraryIssueDownload").property("label") == "Download"
    click(window, shown(window, "libraryIssueDownload"))

    streams = saved(bridge, reachable)
    assert {s["codec_type"] for s in streams} == {"audio", "video"}
    assert not lost.parent.exists()


def test_switching_cover_art_keeps_the_other_mp3_choices(tmp_path):
    plain = Mp3ExportSettings(bitrate_kbps=192, channels="1", embed_cover_art=False)
    art = replace(plain, embed_cover_art=True)
    custom = replace(plain, custom_cover_art_path=tmp_path / "cover.jpg")
    assert with_mp3_cover_art(art, False) == plain
    assert with_mp3_cover_art(custom, False) == plain
    assert with_mp3_cover_art(custom, True) is custom
    assert with_mp3_cover_art(plain, True) == art
    assert [mp3_has_cover_art(v) for v in (plain, art, custom)] == [False, True, True]


@pytest.mark.parametrize("scene", SIZES, indirect=True)
def test_a_refused_requested_thumbnail_can_be_given_up(
    scene, media, tmp_path, monkeypatch
):
    """The video is saved, the missing file is explained, and one choice ends it."""
    bridge, window = scene
    monkeypatch.setattr(
        ThumbnailUrlPolicy, "for_source", classmethod(lambda cls, _url=None: cls())
    )
    folder = tmp_path / "Downloads"
    job = start(
        bridge, media.url("/page/normal"), folder, "MP4", artwork=False, thumbnail=True
    )
    until(
        lambda: bridge._runtime.active_job is None and bridge._runtime.recovered,
        "the thumbnail to be reported",
        timeout=90,
    )
    (row,) = bridge._runtime.history
    path = history_output_path(row)
    original = path.read_bytes()
    assert bridge.openRunIssues(job.run_id)
    until(lambda: shown(window, "libraryIssueReason"), "the reason in the panel")
    reason = shown(window, "libraryIssueReason").property("text")
    assert reason == (
        "Your video is saved. Thumbnail missing. "
        "Choose Retry artwork or Keep video without thumbnail."
    )
    retry = shown(window, "libraryIssueDownload")
    assert retry.property("label") == "Retry artwork"
    click(window, retry)
    until(
        lambda: "retrying won't help" in bridge.issueOperationStatus,
        "the repair to explain the refusal",
    )
    until_settled(window)
    keep = shown(window, "libraryIssueDismissOptional")
    assert keep.property("label") == "Keep video without thumbnail"
    assert keep.property("label") in bridge.issueOperationStatus
    reveal(window, keep)
    click(window, keep)
    until(lambda: not bridge._runtime.recovered, "the issue to clear")
    assert path.read_bytes() == original
    assert list(folder.rglob("*.jp*g")) == []


def refused_artwork(monkeypatch):
    monkeypatch.setattr(
        ThumbnailUrlPolicy, "for_source", classmethod(lambda cls, _url=None: cls())
    )


@pytest.mark.parametrize("scene", SIZES[:1], indirect=True)
def test_the_report_offer_waits_until_recovery_is_left(
    scene, media, tmp_path, monkeypatch
):
    """Opened on its own, it covered Download and most of the retry options."""
    bridge, window = scene
    refused_artwork(monkeypatch)
    offers = QSignalSpy(bridge.failureReportRequested)
    popup = window.findChild(QObject, "failureReportPopup")
    # As while a notice is showing, so the offer is still waiting afterwards.
    bridge._notice_open = True
    job = start(
        bridge, media.url("/page/normal"), tmp_path / "Downloads", "MP3", artwork=True
    )
    failed(bridge, window, "artwork")
    assert bridge._pending_failure_report is not None and offers.count() == 0
    assert bridge.openRunRetrySettings(job.run_id)
    until(lambda: shown(window, "libraryIssueDownload"), "the recovery panel")
    bridge._notice_open = False

    # Long enough for the app's own timer to have made the offer twice.
    watch(1600, "the report offer to stay away during recovery")
    bridge.checkEditorial(True)
    assert offers.count() == 0 and not popup.property("visible")
    assert bridge._pending_failure_report is not None

    click(window, shown(window, "navigationButton_Forge"))
    until(lambda: popup.property("opened"), "the report offer after leaving")
    assert offers.count() == 1


def tab_to(window, item):
    """Press Tab, as a keyboard user would, until this control has focus."""
    visited = []
    while not item.hasActiveFocus():
        focus = window.activeFocusItem()
        visited.append(focus.objectName() if focus else "nothing")
        assert len(visited) < 150, f"Tab never reached {item.objectName()}: {visited}"
        QTest.keyClick(window, Qt.Key.Key_Tab)
        until_settled(window)


@pytest.mark.parametrize("scene", SIZES[:1], indirect=True)
@pytest.mark.parametrize("by", ["pointer", "keyboard"])
def test_an_open_report_offer_does_not_follow_into_recovery(
    scene, media, tmp_path, monkeypatch, by
):
    bridge, window = scene
    refused_artwork(monkeypatch)
    offers = QSignalSpy(bridge.failureReportRequested)
    popup = window.findChild(QObject, "failureReportPopup")
    if by == "keyboard":
        # The offer leaves focus in the link field, so Tab starts from there.
        click(window, shown(window, "forgeUrlInput"))
        assert shown(window, "forgeUrlInput").hasActiveFocus()
    job = start(
        bridge, media.url("/page/normal"), tmp_path / "Downloads", "MP3", artwork=True
    )
    failed(bridge, window, "artwork")
    until(lambda: popup.property("opened"), "the report offer on Forge")

    def use(name):
        item = until(lambda: shown(window, name), name)
        if by == "pointer":
            click(window, item)
            return
        until_settled(window)
        tab_to(window, item)
        QTest.keyClick(window, Qt.Key.Key_Return)

    use("navigationButton_Library")
    use("libraryIssues")
    (row,) = until(
        lambda: bridge._folder_browser.components, "the failed download to be listed"
    )
    use("libraryFolderComponent_" + row.key)
    until(lambda: bridge._issue_run_id == job.run_id, "the failed download to open")
    until(lambda: not popup.property("visible"), "the report offer to close")
    # Retry settings start closed for a download opened from the list.
    for name in ("libraryIssueRetrySettingsHeading", "libraryIssueOptions"):
        control = until(lambda name=name: shown(window, name), name)
        if by == "pointer":
            reveal(window, control)
        use(name)
    until(lambda: shown(window, "libraryIssueOption_cover_art"), "the switches")
    watch(1600, "the report offer to stay closed")
    assert offers.count() == 1 and not popup.property("visible")

    # Nobody answered it, so it is offered once more after recovery.
    use("navigationButton_Forge")
    until(lambda: popup.property("opened"), "the report offer to return")
    assert offers.count() == 2
    assert bridge._pending_failure_report[0] == job.run_id
    if by == "keyboard":
        use("failureReportOpen")
        until(lambda: bridge.supportKind == "feedback", "the report form to open")
        return
    use("failureReportDismiss")
    until(lambda: not popup.property("visible"), "the report offer to close")
    assert bridge._pending_failure_report is None
    # That was an answer: visiting recovery again must not bring it back.
    assert bridge.openRunIssues(job.run_id)
    until_settled(window)
    bridge.select("Forge")
    watch(1600, "a dismissed offer to stay away")
    assert offers.count() == 2 and not popup.property("visible")


@pytest.mark.parametrize("scene", SIZES[:1], indirect=True)
def test_a_successful_retry_cancels_a_set_aside_report_offer(
    scene, media, tmp_path, monkeypatch
):
    bridge, window = scene
    refused_artwork(monkeypatch)
    offers = QSignalSpy(bridge.failureReportRequested)
    popup = window.findChild(QObject, "failureReportPopup")
    folder = tmp_path / "Downloads"
    job = start(bridge, media.url("/page/normal"), folder, "MP3", artwork=True)
    failed(bridge, window, "artwork")
    until(lambda: popup.property("opened"), "the report offer on Forge")
    assert bridge.openRunRetrySettings(job.run_id)
    until(lambda: not popup.property("visible"), "the report offer to close")
    assert bridge._pending_failure_report[0] == job.run_id
    retry = until(
        lambda: shown(window, "libraryIssueRetryWithoutArtwork"), "the artwork retry"
    )
    click(window, retry)
    saved(bridge, folder)
    bridge.select("Forge")
    watch(1600, "the offer to stay away after a good retry")
    assert offers.count() == 1 and bridge._pending_failure_report is None


@pytest.mark.parametrize("scene", SIZES[:1], indirect=True)
@pytest.mark.parametrize("closed_by", ["escape", "outside"])
def test_an_offer_closed_elsewhere_returns_only_for_its_own_recovery(
    scene, media, tmp_path, monkeypatch, closed_by
):
    bridge, window = scene
    refused_artwork(monkeypatch)
    offers = QSignalSpy(bridge.failureReportRequested)
    popup = window.findChild(QObject, "failureReportPopup")
    bridge._notice_open = True  # Two failures before the first offer.
    runs = []
    for number in (1, 2):
        job = start(
            bridge,
            media.url("/page/normal"),
            tmp_path / "Downloads",
            "MP3",
            artwork=True,
        )
        until(
            lambda number=number: (
                bridge._runtime.active_job is None
                and len(bridge._runtime.recovered) == number
            ),
            "the download to fail",
            timeout=60,
        )
        runs.append(job.run_id)
    other, reported = runs
    assert bridge._pending_failure_report[0] == reported
    bridge._notice_open = False
    until(lambda: popup.property("opened"), "the report offer")
    until_settled(window)

    if closed_by == "escape":
        QTest.keyClick(window, Qt.Key.Key_Escape)
    else:
        click(window, shown(window, "navigationButton_Activity"))
    until(lambda: not popup.property("visible"), "the report offer to close")
    kept = closed_by == "outside"
    assert bridge._pending_failure_report is None
    assert (bridge._set_aside_report is not None) is kept

    def visit(run_id=None):
        if run_id:
            assert bridge.openRunIssues(run_id)
            until_settled(window)
        bridge.select("Forge")

    # Never opening recovery, or opening another download, does not bring it back.
    for run_id in (None, other):
        visit(run_id)
        watch(1600, "the offer to stay away")
        assert offers.count() == 1 and not popup.property("visible")
    # The failure is still there for Contact Support.
    assert bridge._latest_failure is not None

    visit(reported)
    if kept:
        until(lambda: popup.property("opened"), "the offer to return once")
        assert offers.count() == 2
        click(window, shown(window, "navigationButton_Activity"))
        until(lambda: not popup.property("visible"), "the offer to close again")
        visit(reported)
    watch(1600, "no further offer")
    assert offers.count() == (2 if kept else 1) and not popup.property("visible")


@pytest.mark.parametrize("scene", SIZES, indirect=True)
@pytest.mark.parametrize("kind", ["MP3", "MP4"])
def test_recovery_works_from_the_keyboard_alone(
    scene, media, tmp_path, monkeypatch, kind
):
    """Tab to every control and press it; no pointer and no forced focus."""
    bridge, window = scene
    refused_artwork(monkeypatch)
    bridge._notice_open = True  # The report offer has its own tests.
    folder = tmp_path / "Downloads"
    job = start(
        bridge, media.url("/page/normal"), folder, kind, artwork=True, thumbnail=True
    )
    failed(bridge, window, "artwork")

    def press(name, key=Qt.Key.Key_Return):
        item = until(lambda: shown(window, name), name)
        until_settled(window)
        tab_to(window, item)
        # Focus must also bring the control into view.
        until_settled(window)
        center = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
        owner = in_front(window, center)
        while owner is not None and owner != item:
            owner = owner.parentItem()
        assert owner == item, f"{name} has focus but is hidden or covered"
        QTest.keyClick(window, key)
        until_settled(window)

    press("navigationButton_Library")
    press("libraryIssues")
    (row,) = until(lambda: bridge._folder_browser.components, "the failed download")
    press("libraryFolderComponent_" + row.key)
    until(lambda: bridge._issue_run_id == job.run_id, "the failed download to open")
    if shown(window, "libraryIssueRetrySettingsHeading") is None:
        # A narrow window keeps the recovery panel behind this button.
        press("libraryFolderCompactDetails")
    press("libraryIssueRetrySettingsHeading")
    press("libraryIssueOptions")
    for key in (
        ("cover_art",) if kind == "MP3" else ("embed_thumbnail", "write_thumbnail")
    ):
        name = "libraryIssueOption_" + key
        assert "✓" in until(lambda name=name: shown(window, name), name).property(
            "label"
        )
        press(name, Qt.Key.Key_Space)
        assert "✓" not in shown(window, name).property("label")
    press("libraryIssueDownload")

    streams = saved(bridge, folder)
    assert not any(s["disposition"]["attached_pic"] for s in streams)
    assert list(folder.rglob("*.jp*g")) == []


@pytest.mark.parametrize("scene", SIZES[:1], indirect=True)
def test_an_offer_the_app_closed_returns_after_any_recovery_visit(
    scene, media, tmp_path, monkeypatch
):
    """Nobody answered it, so opening a different download must not lose it."""
    bridge, window = scene
    refused_artwork(monkeypatch)
    offers = QSignalSpy(bridge.failureReportRequested)
    popup = window.findChild(QObject, "failureReportPopup")
    bridge._notice_open = True
    runs = []
    for number in (1, 2):
        job = start(
            bridge,
            media.url("/page/normal"),
            tmp_path / "Downloads",
            "MP3",
            artwork=True,
        )
        until(
            lambda number=number: (
                bridge._runtime.active_job is None
                and len(bridge._runtime.recovered) == number
            ),
            "the download to fail",
            timeout=60,
        )
        runs.append(job.run_id)
    other, reported = runs
    report = bridge._pending_failure_report
    assert report[0] == reported
    bridge._notice_open = False
    until(lambda: popup.property("opened"), "the report offer")

    # As from the keyboard: recovery opens while the offer is still showing.
    for visit, expected in ((1, 2), (2, 2)):
        assert bridge.openRunIssues(other)
        until(lambda: not popup.property("visible"), "the offer to make way")
        watch(1600, "the offer to stay away during recovery")
        assert offers.count() == visit
        bridge.select("Forge")
        if visit == 1:
            until(lambda: popup.property("opened"), "the offer to return")
            # Still about the original failure, not the one just opened.
            assert bridge._pending_failure_report == report
        else:
            watch(1600, "no third offer")
        assert offers.count() == expected
    assert not popup.property("visible")
