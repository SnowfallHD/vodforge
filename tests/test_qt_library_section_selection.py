"""Section switching and bulk dispatch cannot retain hidden Library targets."""

import pytest
from PySide6.QtCore import QObject, QPointF, Qt, QUrl
from PySide6.QtGui import QAccessible, QAccessibleActionInterface
from PySide6.QtTest import QTest

from tests.qt_waits import until, until_settled
from tests.test_qt_interaction_invariants import _close
from tests.test_qt_scene_port import polish_scene, qt_app, saved, visual_item
from yt_downloader.qt_quick import main as qt_main


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    # A fresh profile shows the welcome screen, a modal popup that swallows
    # clicks; when it opens depends on startup timing, so dismiss it up front
    # as the other scene fixtures do.
    bridge._engagement.presented_welcome()
    bridge._settings["whats_new_seen"] = qt_main.SHOWCASE_ID
    bridge._runtime.history = [
        saved(tmp_path, "Clip", "MP4", category="Clips"),
        saved(tmp_path, "Nature", "MP4", category="Nature"),
        saved(tmp_path, "Sound", "MP3", category="Nature"),
    ]
    candidates = bridge.collectionCandidates
    assert bridge.createCollection("clips", [candidates[0]["owner"]])
    assert bridge.createCollection("nature", [row["owner"] for row in candidates[1:]])
    # Personal collections only, matching the reported Library arrangement.
    for row in bridge._runtime.history:
        row.pop("playlist_id", None)
        row.pop("playlist_title", None)
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    window.resize(1100, 900)
    bridge.select("Library")
    app.processEvents()
    until_settled(window)
    # Finish pending layout before any test measures or clicks: on slow
    # software rendering the collection cards could still share one position,
    # so a click landed on the wrong card.
    for _ in range(3):
        polish_scene(window.contentItem())
        app.processEvents()
    scene = window.findChild(QObject, "libraryBrowseScene")
    yield app, bridge, window, scene
    _close(bridge, engine, window)


def click(window, name, app):
    item = visual_item(window.contentItem(), name)
    assert item is not None and item.isVisible(), name
    item.activated.emit()
    app.processEvents()
    until_settled(window)


def values(scene, name):
    return scene.property(name).toVariant()


@pytest.mark.parametrize("width", [760, 1100, 2400])
def test_home_sections_have_separate_controls_and_switch_clears(
    library, width, tmp_path
):
    app, bridge, window, scene = library
    window.resize(width, 900)
    app.processEvents()
    click(window, "libraryCollectionsSelectButton", app)
    click(window, "libraryGroupSelectionCheckbox", app)
    assert scene.property("selectedEntityCount") == 1
    assert values(scene, "selectedOwners") == []
    assert visual_item(
        window.contentItem(), "libraryCollectionsSelectionActionsButton"
    ).isVisible()
    assert not visual_item(
        window.contentItem(), "librarySelectionActionsButton"
    ).isVisible()
    click(window, "librarySelectButton", app)
    assert scene.property("mediaSelectionMode")
    assert not visual_item(
        window.contentItem(), "libraryGroupSelectionCheckbox"
    ).isVisible()
    assert values(scene, "selectedGroups") == []
    assert scene.property("selectedEntityCount") == 0
    click(window, "librarySelectionBarSelectAll", app)
    assert set(values(scene, "selectedOwners")) == {
        row["owner"] for row in bridge.libraryScene["media"]
    }
    assert scene.property("selectedEntityCount") == 3
    click(window, "librarySelectionBarClear", app)
    assert scene.property("selectedEntityCount") == 0
    assert scene.property("selectionMode")
    click(window, "libraryCollectionsSelectButton", app)
    click(window, "libraryCollectionsSelectionBarSelectAll", app)
    assert scene.property("selectedEntityCount") == 2
    assert values(scene, "selectedOwners") == []
    root = tmp_path / "renders"
    root.mkdir(exist_ok=True)
    assert window.grabWindow().save(str(root / f"collections-{width}.png"))
    click(window, "libraryCollectionsSelectButton", app)
    assert not scene.property("selectionMode")


@pytest.mark.parametrize(
    "route,section",
    [
        ("channels", "groups"),
        ("playlists", "groups"),
        ("collections", "groups"),
        ("all", "media"),
        ("videos", "media"),
        ("audio", "media"),
    ],
)
def test_category_select_all_and_navigation_clear(library, route, section):
    app, bridge, window, scene = library
    bridge.navigateLibrary(route)
    app.processEvents()
    if route == "playlists":
        # The personal collection fixture starts without a source playlist.
        assert not window.findChild(QObject, "librarySelectButton").isVisible()
        bridge._runtime.history[0].update(playlist_id="PLlocal", playlist_title="Clips")
        bridge.historyChanged.emit()
        app.processEvents()
    assert bridge.libraryScene[section]
    click(window, "librarySelectButton", app)
    assert scene.property("selectionSection") == section
    click(window, "librarySelectionBarSelectAll", app)
    key = "selectedGroups" if section == "groups" else "selectedOwners"
    assert scene.property("selectedEntityCount") == len(values(scene, key))
    assert (
        values(scene, "selectedOwners" if section == "groups" else "selectedGroups")
        == []
    )
    click(window, "librarySelectionBarClear", app)
    assert scene.property("selectedEntityCount") == 0
    bridge.navigateLibrary("home")
    app.processEvents()
    assert not scene.property("selectionMode")
    assert values(scene, "selectedOwners") == values(scene, "selectedGroups") == []


@pytest.mark.parametrize(
    "route,prefix,popup_name",
    [
        ("all", "libraryMedia", "librarySavedActionsPopup"),
        ("collections", "libraryGroup", "libraryGroupMenu"),
    ],
)
def test_selection_makes_the_whole_card_one_choice(library, route, prefix, popup_name):
    app, bridge, window, scene = library
    bridge.navigateLibrary(route)
    window.requestActivate()
    until_settled(window)
    root = window.contentItem()
    context = until(
        lambda: visual_item(root, prefix + "ContextArea"), "the first card to show"
    )
    card = context.parentItem()
    more = visual_item(card, prefix + "More")
    assert more.isVisible() and context.property("enabled")
    if route == "all":
        play = visual_item(card, "libraryMediaPlay")
        assert play.property("accessibilityLabel") == "Play Clip"
        assert not play.property("labelTruncated")
    click(window, "librarySelectButton", app)
    assert not more.isVisible() and not context.property("enabled")
    if route == "all":
        assert not play.isVisible()
    mark = visual_item(card, prefix + "SelectionCheckbox")
    assert mark.isVisible() and not mark.activeFocusOnTab()
    point = card.mapToScene(card.boundingRect().center()).toPoint()
    assert window.contentItem().boundingRect().contains(point)
    QTest.mouseClick(window, Qt.RightButton, Qt.NoModifier, point)
    app.processEvents()
    assert not window.findChild(QObject, popup_name).property("visible")
    assert scene.property("selectedEntityCount") == 0
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point)
    assert scene.property("selectedEntityCount") == 1
    assert card.property("selected") and mark.property("primary")
    interface = QAccessible.queryAccessibleInterface(card)
    assert interface.role() == QAccessible.Role.CheckBox
    assert interface.state().checkable and interface.state().checked
    card.forceActiveFocus()
    QTest.keyClick(window, Qt.Key_Space)
    assert scene.property("selectedEntityCount") == 0
    assert not interface.state().checked
    actions = interface.actionInterface()
    actions.doAction(QAccessibleActionInterface.toggleAction())
    assert scene.property("selectedEntityCount") == 1
    click(window, "librarySelectButton", app)
    assert context.property("enabled") and more.isVisible()
    assert not mark.isVisible() and not card.property("selected")
    assert QAccessible.queryAccessibleInterface(card).role() == QAccessible.Role.Button


def test_search_and_history_changes_prune_media_selection(library):
    app, bridge, window, scene = library
    bridge.navigateLibrary("all")
    app.processEvents()
    click(window, "librarySelectButton", app)
    click(window, "librarySelectionBarSelectAll", app)
    bridge.setLibrarySearch("Nature")
    app.processEvents()
    until(
        lambda: scene.property("selectedEntityCount") == 2,
        "the selection to keep only the two matches",
    )
    assert scene.property("selectedEntityCount") == 2
    assert values(scene, "selectedOwners") == [
        row["owner"] for row in bridge.libraryScene["media"]
    ]
    bridge._runtime.history = []
    bridge.historyChanged.emit()
    app.processEvents()
    assert scene.property("selectedEntityCount") == 0


def test_group_delete_dispatch_contains_only_selected_members(library, monkeypatch):
    app, bridge, window, scene = library
    requested = []
    monkeypatch.setattr(
        bridge._files,
        "begin",
        lambda action, owners, *args, **kwargs: (
            requested.append((action, list(owners))) or False
        ),
    )
    click(window, "libraryCollectionsSelectButton", app)
    click(window, "libraryGroupSelectionCheckbox", app)
    expected = bridge.resolveScopedLibrarySelection(
        "groups", values(scene, "selectedGroups")
    )
    assert expected and len(expected) < len(bridge.libraryScene["media"])
    click(window, "libraryCollectionsSelectionActionsButton", app)
    delete = visual_item(window.contentItem(), "librarySelectionAction_delete")
    assert delete.property("label") == f"Move media to {bridge.trashName}…"
    click(window, "librarySelectionAction_delete", app)
    assert requested == [("delete", expected)]
    click(window, "librarySelectButton", app)
    assert values(scene, "selectedGroups") == []


def test_collection_context_delete_uses_existing_guard_without_selection(
    library, monkeypatch
):
    app, bridge, window, scene = library
    requested = []
    monkeypatch.setattr(
        bridge._files,
        "begin",
        lambda action, owners, *args, **kwargs: (
            requested.append((action, list(owners))) or False
        ),
    )
    context = visual_item(window.contentItem(), "libraryGroupContextArea")
    assert context is not None
    position = context.mapToScene(QPointF(context.width() / 2, context.height() / 2))
    QTest.mouseClick(window, Qt.RightButton, Qt.NoModifier, position.toPoint())
    popup = window.findChild(QObject, "libraryGroupMenu")
    # Measure once the menu has opened, not after a fixed delay: on a loaded
    # runner 40 ms could pass before it opened, leaving its default position.
    until(lambda: popup.property("opened"), "the collection menu to open")
    until_settled(window)
    assert popup.property("opened")
    menu_position = scene.mapToScene(QPointF(popup.property("x"), popup.property("y")))
    card_position = context.mapToScene(QPointF(0, 0))
    assert menu_position.x() <= card_position.x() + context.width()
    assert menu_position.x() + popup.property("width") >= card_position.x()
    group = next(
        group
        for group in bridge.libraryScene["groups"]
        if group["key"] == scene.property("groupMenuKey")
    )
    for name, label in [
        ("Open", "Open collection"),
        ("Select", "Select collection"),
        ("Delete", f"Move media to {bridge.trashName}…"),
    ]:
        assert (
            window.findChild(QObject, "libraryGroup" + name + "Button").property(
                "label"
            )
            == label
        )
    assert not scene.property("selectionMode")
    click(window, "libraryGroupDeleteButton", app)
    assert requested == [("delete", group["owners"])]
    assert not scene.property("selectionMode")
    # The collection presentation must not rename genuine source-playlist actions.
    bridge._runtime.history[0].update(
        playlist_id="source-list", playlist_title="Source list"
    )
    bridge.historyChanged.emit()
    bridge.navigateLibrary("playlists")
    app.processEvents()
    click(window, "libraryGroupMore", app)
    assert (
        window.findChild(QObject, "libraryGroupOpenButton").property("label")
        == "Open playlist"
    )
    assert not window.findChild(QObject, "libraryGroupDeleteButton").property("visible")
    # Removed/stale popup targets must never dispatch a broader selection.
    bridge._runtime.history = []
    bridge.historyChanged.emit()
    window.findChild(QObject, "libraryGroupDeleteButton").activated.emit()
    app.processEvents()
    assert len(requested) == 1


def test_backend_rejects_mixed_malformed_duplicate_and_stale_targets(library):
    _app, bridge, _window, _scene = library
    group = bridge.libraryScene["groups"][0]
    target = {"kind": group["kind"], "key": group["key"]}
    owner = bridge.libraryScene["media"][0]["owner"]
    media = {"kind": "media", "owner": owner}
    assert bridge.resolveScopedLibrarySelection("groups", [target]) == group["owners"]
    assert bridge.resolveScopedLibrarySelection("media", [media]) == [owner]
    for section in ("groups", "media", "other"):
        assert bridge.resolveScopedLibrarySelection(section, [target, media]) == []
    for invalid in (
        [target, media],
        [media, media],
        [{"kind": []}],
        [{"kind": "media", "owner": "stale"}],
    ):
        assert bridge.resolveLibrarySelection(invalid) == []
    assert bridge.resolveScopedLibrarySelection("groups", [media]) == []
    assert bridge.resolveScopedLibrarySelection("media", [target]) == []
    bridge.navigateLibrary("videos")
    assert bridge.resolveScopedLibrarySelection("groups", [target]) == []
    bridge.navigateLibrary("collections")
    assert bridge.resolveScopedLibrarySelection("media", [media]) == []
    bridge._runtime.history = []
    bridge.historyChanged.emit()
    assert bridge.resolveScopedLibrarySelection("groups", [target]) == []
    assert not bridge.startFileActions("delete", [owner], QUrl())


def test_group_detail_owns_member_selection_and_stale_collection_prunes(library):
    app, bridge, window, scene = library
    group = bridge.libraryScene["groups"][0]
    bridge.navigateLibraryGroup(group["kind"], group["key"])
    app.processEvents()
    click(window, "librarySelectButton", app)
    click(window, "librarySelectionBarSelectAll", app)
    assert set(values(scene, "selectedOwners")) == set(group["owners"])
    assert values(scene, "selectedGroups") == []
    bridge.navigateLibrary("collections")
    app.processEvents()
    assert not scene.property("selectionMode")
    click(window, "librarySelectButton", app)
    click(window, "librarySelectionBarSelectAll", app)
    bridge._runtime.history = []
    bridge.historyChanged.emit()
    app.processEvents()
    until(
        lambda: scene.property("selectedEntityCount") == 0,
        "the selection to drop the removed collections",
    )
    assert values(scene, "selectedGroups") == []
    assert scene.property("selectedEntityCount") == 0
