import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import VODForge.Models 1.0

Item {
    id: scene
    objectName: "libraryBrowseScene"
    readonly property alias issueDialog: folders.issueDialog
    property bool hintsEnabled: true

    component LibraryCard: MediaCard {
        id: tile
        required property var modelData
        required property bool selecting
        required property string itemName
        required property string normalLabel
        required property string checkName
        accessibilityLabel: selecting ? itemName : normalLabel
        Accessible.role: selecting ? Accessible.CheckBox : Accessible.Button
        Accessible.checkable: selecting
        Accessible.checked: tile.selected
        Accessible.onToggleAction: if (selecting) Accessible.pressAction()

        // Keep one keyboard stop and one accessible choice for the whole
        // card. The larger mark also works as a direct pointer target.
        StoneButton {
            objectName: tile.checkName
            z: 1
            x: 8
            y: 8
            width: 36
            height: 36
            visible: tile.selecting
            selected: tile.selected
            primary: selected
            label: selected ? "✓" : ""
            accessibilityLabel: "Select " + tile.itemName
            activeFocusOnTab: false
            Accessible.ignored: true
            onActivated: tile.activated()
        }
    }

    component LibraryCaption: CardCaption {
        hintsEnabled: scene.hintsEnabled && !viewport.contentItem.moving && !groupMenu.visible &&
                !selectionActions.visible && !sortPopup.visible && !filterPopup.visible
    }
    property var appBridge
    signal annotationRequested(int index)
    signal annotationOwnerRequested(string owner)
    // point: where a right-click happened, in anchor coordinates (else null).
    signal actionsRequested(string owner, var anchor, var scrollViewport, var point)
    signal collectionRequested()
    signal playlistRequested(string source)
    signal channelRequested(string owner)
    signal importRequested()
    signal selectionActionRequested(string action, var owners)

    property bool selectionMode: false
    property var selectedOwners: []
    property var selectedGroups: []
    readonly property bool groupRoute: ["channels", "playlists", "collections"].indexOf(route) >= 0
    property string selectionSection: groupRoute ? "groups" : "media"
    readonly property bool groupSelectionMode: selectionMode && selectionSection === "groups"
    readonly property bool mediaSelectionMode: selectionMode && selectionSection === "media"
    readonly property int selectedEntityCount: groupSelectionMode ? selectedGroups.length :
        mediaSelectionMode ? selectedOwners.length : 0
    function startSelection(section) {
        finishSelection()
        if (section !== "groups" && section !== "media") return
        if (section === "groups" && route !== "home" && !groupRoute) return
        if (section === "media" && groupRoute) return
        selectionSection = section
        selectionMode = true
        appBridge.recordLibraryUsage("selection_started")
    }
    function selectAllSelection() {
        reconcileSelection()
        if (groupSelectionMode)
            selectedGroups = groupFlow.items.map(item => ({kind: item.kind, key: item.key}))
        else if (mediaSelectionMode)
            selectedOwners = scene.media.map(item => item.owner)
    }
    function clearSelection() { selectedOwners = []; selectedGroups = [] }
    function openSelectionActions(section, anchor) {
        if (!selectionMode || selectionSection !== section) return
        reconcileSelection()
        if (!selectedEntityCount) return
        selectionActions.anchorItem = anchor
        selectionActions.toggleFrom(anchor)
    }
    function groupSelected(group) {
        return selectedGroups.some(item => item.kind === group.kind && item.key === group.key)
    }
    function toggleGroup(group) {
        if (!groupSelectionMode || !group || !groupFlow.items.some(item => item.kind === group.kind && item.key === group.key)) return
        const existing = groupSelected(group)
        selectedGroups = existing ? selectedGroups.filter(item => item.kind !== group.kind || item.key !== group.key) :
            selectedGroups.concat([{kind: group.kind, key: group.key}])
    }
    function reconcileSelection() {
        if (mediaSelectionMode && selectedOwners.length) {
            const displayed = new Set(scene.media.map(item => item.owner))
            selectedOwners = selectedOwners.filter(owner => displayed.has(owner))
        } else selectedOwners = []
        selectedGroups = groupSelectionMode ? selectedGroups.filter(group => groupFlow.items.some(item => item.kind === group.kind && item.key === group.key)) : []
    }
    function selectionTargets() {
        reconcileSelection()
        return groupSelectionMode ? selectedGroups.slice() :
            mediaSelectionMode ? selectedOwners.map(owner => ({kind: "media", owner: owner})) : []
    }
    property string groupMenuKind: ""
    property string groupMenuKey: ""
    readonly property string groupMenuLabel: groupMenuKind === "channel" ? "channel" :
        (route === "home" || route === "collections" || groupMenuKind === "collection" ? "collection" : "playlist")
    property alias browseViewport: viewport
    function currentMenuGroup() {
        return scene.groups.find(function(group) {
            return group.kind === groupMenuKind && group.key === groupMenuKey
        })
    }
    function toggleSelection(owner) {
        if (!mediaSelectionMode || !owner || !scene.media.some(function(item) { return item.owner === owner })) return
        var next = selectedOwners.slice()
        var index = next.indexOf(owner)
        if (index >= 0) next.splice(index, 1)
        else next.push(owner)
        selectedOwners = next
    }
    function finishSelection() {
        const wasSelecting = selectionMode
        selectionActions.close(); clearSelection(); selectionMode = false
        if (wasSelecting && appBridge) appBridge.recordLibraryUsage("selection_finished")
    }
    function resetViewport() {
        if (viewport && viewport.contentItem) viewport.contentItem.contentY = 0
    }

    property var projection: ({route: "home", counts: ({}), groups: [], media: []})
    property bool projectionDirty: true
    function refreshProjection() {
        if (visible && appBridge && projectionDirty) {
            projection = appBridge.readLibraryScene()
            projectionDirty = false
            Qt.callLater(scene.reconcileSelection)
        }
    }
    Component.onCompleted: refreshProjection()
    onVisibleChanged: refreshProjection()
    Connections {
        target: scene.appBridge
        function onLibrarySceneChanged() {
            scene.projectionDirty = true
            scene.refreshProjection()
        }
    }
    readonly property string route: projection.route || "home"
    readonly property var counts: projection.counts || ({})
    readonly property var categories: appBridge.libraryCategories
    readonly property var groups: projection.groups || []
    readonly property string groupKey: projection.groupKey || ""
    // A channel page leads with its saved playlists, then all of its media.
    readonly property bool channelPlaylists: route === "group" && groups.length > 0 && !selectionMode
    property bool allChannelPlaylists: false
    onGroupKeyChanged: {
        allChannelPlaylists = false
        if (!groupKey) return
        finishSelection()
        resetViewport()
    }
    readonly property var media: projection.media || []
    readonly property var mediaFilters: [
        appBridge.libraryType !== "All" ? appBridge.libraryType : "",
        appBridge.libraryCategory !== "All categories" ? appBridge.libraryCategory : ""
    ].filter(Boolean)
    readonly property bool filtering: appBridge.librarySearch.length > 0 || mediaFilters.length > 0
    function clearMediaFilters() {
        appBridge.setLibraryType("All")
        appBridge.setLibraryCategory("All categories")
    }
    function clearResults() {
        appBridge.setLibrarySearch("")
        clearMediaFilters()
        appBridge.navigateLibrary("all")
    }
    readonly property bool showRecent: route === "home" && media.length > 0 &&
        !mediaSelectionMode && !filtering && appBridge.librarySort === "recent"
    readonly property bool showCollections: route === "home" && media.length > 0 && !filtering
    onShowCollectionsChanged: {
        if (!showCollections && route === "home" && groupSelectionMode) finishSelection()
    }
    property string previousRoute: "home"
    property real browseScrollY: 0
    onRouteChanged: {
        const returningFromDetail = previousRoute === "detail"
        if (route === "detail" && viewport && viewport.contentItem)
            browseScrollY = viewport.contentItem.contentY
        finishSelection()
        selectionSection = ["channels", "playlists", "collections"].indexOf(route) >= 0 ? "groups" : "media"
        if (route !== "detail" && !returningFromDetail) resetViewport()
        if (returningFromDetail) Qt.callLater(function() {
            if (viewport && viewport.contentItem && route !== "detail")
                viewport.contentItem.contentY = browseScrollY
        })
        previousRoute = route
    }
    Connections {
        target: scene.appBridge
        function onLibrarySearchChanged() { scene.resetViewport() }
        function onLibrarySortChanged() { scene.resetViewport() }
        function onLibraryCategoryChanged() { scene.resetViewport() }
        function onLibraryTypeChanged() { scene.resetViewport() }
    }

    function noteForEdit(owner, saved) { return detailPage.noteForEdit(owner, saved) }
    LibraryDetail {
        id: detailPage
        anchors.fill: parent
        visible: scene.route === "detail"
        appBridge: scene.appBridge
        onActionsRequested: function(owner, anchor, scrollViewport) { scene.actionsRequested(owner, anchor, scrollViewport, null) }
        onAnnotationRequested: function(owner) { scene.annotationOwnerRequested(owner) }
    }

    LibraryFolders {
        id: folders
        anchors.fill: parent
        visible: scene.route === "folders"
        appBridge: scene.appBridge
    }

    RowLayout {
        anchors.fill: parent
        visible: scene.route !== "detail" && scene.route !== "folders"
        spacing: 0

        ColumnLayout {
            objectName: "librarySidebar"
            Layout.preferredWidth: 226
            Layout.fillHeight: true
            spacing: 4
            Item {
                Layout.fillWidth: true
                Layout.preferredHeight: 50
                Text {
                    x: 14
                    y: 23
                    text: "ARCHIVE"
                    color: theme.muted
                    font.pixelSize: 11
                    font.bold: true
                }
            }
            Repeater {
                model: [
                    { route: "all", label: "All Media", icon: "folder" },
                    { route: "channels", label: "Channels", icon: "channels" },
                    { route: "playlists", label: "Playlists", icon: "list" },
                    { route: "videos", label: "Videos", icon: "videos" },
                    { route: "audio", label: "Audio", icon: "audio" }
                ]
                StoneButton {
                    id: categoryButton
                    required property var modelData
                    readonly property int itemCount: scene.counts[modelData.route] || 0
                    objectName: "librarySidebarButton_" + modelData.route
                    Layout.fillWidth: true
                    Layout.preferredHeight: 45
                    Layout.leftMargin: 8
                    Layout.rightMargin: 15
                    label: ""
                    flat: true
                    accessibilityLabel: modelData.label + ", " + itemCount
                    selected: scene.route === modelData.route ||
                              (scene.route === "home" && modelData.route === "all")
                    onActivated: scene.appBridge.navigateLibrary(modelData.route)
                    SceneIcon {
                        objectName: "librarySidebarIcon_" + categoryButton.modelData.route
                        name: categoryButton.modelData.icon
                        tone: categoryButton.selected ? theme.selection : theme.icon
                        x: 14
                        y: 12
                    }
                    Text {
                        x: 53
                        y: 12
                        width: parent.width - 107
                        text: categoryButton.modelData.label
                        color: theme.text
                        font.pixelSize: 15
                        elide: Text.ElideRight
                    }
                    StoneButton {
                        x: parent.width - width - 9
                        y: 7
                        width: Math.max(36, implicitWidth)
                        flat: true
                        height: 31
                        label: String(categoryButton.itemCount)
                        size: "inline"
                        interactive: false
                        transientMaterial: false
                        emphasized: categoryButton.selected
                    }
                }
            }
            Item { Layout.fillHeight: true }
            StoneButton {
                objectName: "libraryIssues"
                label: "Issues & Recovery"
                size: "compact"
                Layout.fillWidth: true
                Layout.preferredHeight: 36
                Layout.leftMargin: 8
                Layout.rightMargin: 15
                onActivated: scene.appBridge.navigateLibraryFolders("issues")
            }
            StoneButton {
                label: "My Files"
                Layout.fillWidth: true
                Layout.preferredHeight: 45
                Layout.leftMargin: 8
                Layout.rightMargin: 15
                onActivated: scene.appBridge.navigateLibrary("folders")
            }
            StoneField {
                Layout.fillWidth: true
                Layout.preferredHeight: scene.height < 590 ? 90 : 124
                Layout.leftMargin: 9
                Layout.rightMargin: 16
                Layout.bottomMargin: 17
                interactive: true
                accessibilityLabel: "Storage for " + scene.appBridge.storageSummary.label
                onActivated: scene.appBridge.openLibraryStorage()
                Text {
                    x: 15; y: 16
                    width: parent.width - 30
                    text: scene.appBridge.storageSummary.label
                    textFormat: Text.PlainText
                    color: theme.text
                    font.pixelSize: 13
                    font.bold: true
                    elide: Text.ElideRight
                }
                Rectangle {
                    x: 15; y: scene.height < 590 ? 41 : 55
                    width: parent.width - 30
                    height: 8
                    radius: 4
                    color: theme.border
                    Rectangle {
                        width: parent.width * scene.appBridge.storageSummary.fraction
                        height: parent.height
                        radius: parent.radius
                        color: theme.accent
                    }
                }
                Text {
                    x: 15; y: 76
                    visible: scene.height >= 590
                    width: parent.width - 30
                    text: scene.appBridge.storageSummary.detail
                    color: theme.muted
                    font.pixelSize: 11
                    elide: Text.ElideRight
                }
                Text {
                    x: 15; y: scene.height < 590 ? 59 : 99
                    width: parent.width - 30
                    text: scene.appBridge.storageSummary.free || ""
                    color: theme.muted
                    font.pixelSize: 11
                    elide: Text.ElideRight
                }
            }
        }

        Rectangle {
            objectName: "librarySidebarDivider"
            Layout.fillHeight: true
            Layout.preferredWidth: 1
            color: theme.border
        }

        PageScrollView {
            id: viewport
            objectName: "libraryViewport"
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.leftMargin: 20
            clip: true
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

            Column {
                id: content
                width: viewport.availableWidth
                spacing: 13
                Item { height: 4; width: 1 }
                RowLayout {
                    objectName: "librarySectionHeader"
                    width: parent.width
                    height: browseControls.hasDiscovery ? 54 : 46
                    spacing: 8
                    ChannelShortcut {
                        objectName: "libraryPlaylistChannel"
                        appBridge: scene.appBridge
                        channel: scene.projection.playlistChannel || ({})
                        hintsEnabled: scene.hintsEnabled && !viewport.contentItem.moving
                        Layout.rightMargin: 3
                        onActivated: scene.appBridge.navigateLibraryGroup("channel", channel.key)
                    }
                    ChannelShortcut {
                        objectName: "libraryChannelPortrait"
                        appBridge: scene.appBridge
                        channel: scene.projection.channelProfile || ({})
                        interactive: false
                        hintsEnabled: false
                        Layout.rightMargin: 3
                    }
                    ColumnLayout {
                        Layout.minimumWidth: 0
                        Layout.fillWidth: true
                        spacing: 1
                        LibraryCaption {
                            objectName: "librarySectionTitle"
                            text: scene.route === "home" ? (scene.showRecent ? "Recently saved" : "Library") :
                                  scene.route === "group" ? scene.projection.groupTitle :
                                  scene.route === "all" ? "All media" :
                                  scene.route.charAt(0).toUpperCase() + scene.route.slice(1)
                            color: theme.text
                            font.pixelSize: browseControls.hasDiscovery ? (scene.width >= 960 ? 27 : 22) :
                                            scene.width >= 960 ? 31 : 25
                            font.bold: true
                            Layout.minimumWidth: 0
                            Layout.fillWidth: true
                        }
                        LibraryCaption {
                            objectName: "librarySourceCaption"
                            visible: browseControls.hasDiscovery
                            Layout.minimumWidth: 0
                            Layout.fillWidth: true
                            text: {
                                const creator = (scene.projection.playlistChannel || {}).title
                                if (scene.projection.playlistSource)
                                    return "YouTube playlist" + (creator ? "  ·  " + creator : "")
                                return "YouTube channel" + (scene.filtering ? "" : "  ·  " + scene.media.length + " saved")
                            }
                            color: theme.muted
                            font.pixelSize: 13
                        }
                    }
                    Item {
                        id: checkSlot
                        visible: !browseControls.hasDiscovery && checkFiles.available
                        Layout.preferredWidth: checkFiles.implicitWidth
                        Layout.preferredHeight: checkFiles.implicitHeight
                    }
                    StoneButton {
                        objectName: "checkSavedPlaylist"
                        visible: !!scene.projection.playlistSource
                        label: "Find new videos"
                        sceneIcon: "search"
                        size: "compact"
                        primary: true
                        accessibilityLabel: "Find new videos in this YouTube playlist and choose which to download"
                        onActivated: scene.playlistRequested(scene.projection.playlistSource)
                        LiquidToolTip {
                            visible: scene.hintsEnabled && parent.hovered && !viewport.contentItem.moving
                            text: "See what you haven’t saved from this YouTube playlist and choose what to download."
                        }
                    }
                    StoneButton {
                        objectName: "findChannelUpdates"
                        visible: !!scene.projection.channelOwner
                        label: "Find new videos & playlists"
                        sceneIcon: "search"
                        size: "compact"
                        primary: true
                        accessibilityLabel: "Find new videos and playlists on this YouTube channel"
                        onActivated: scene.channelRequested(scene.projection.channelOwner)
                        LiquidToolTip {
                            visible: scene.hintsEnabled && parent.hovered && !viewport.contentItem.moving
                            text: "See recent uploads and playlists from this channel and choose what to download."
                        }
                    }
                    StoneButton {
                        objectName: "librarySeeAllMedia"
                        visible: scene.showRecent && scene.media.length > mediaFlow.columns
                        label: "See all " + scene.media.length
                        size: "compact"
                        emphasized: true
                        onActivated: scene.appBridge.navigateLibrary("all")
                    }
                    StoneButton {
                        visible: scene.route !== "home"
                        label: "← Back"
                        size: "compact"
                        Layout.preferredWidth: 82
                        onActivated: scene.appBridge.backLibrary()
                    }
                }
                RowLayout {
                    visible: scene.channelPlaylists
                    width: parent.width
                    height: 34
                    Text {
                        objectName: "libraryChannelPlaylistsHeading"
                        text: "Playlists"
                        color: theme.text
                        font.pixelSize: 19
                        font.bold: true
                        Layout.fillWidth: true
                    }
                    StoneButton {
                        objectName: "libraryChannelPlaylistsToggle"
                        visible: scene.groups.length > groupFlow.columns
                        label: scene.allChannelPlaylists ? "Show fewer" : "See all " + scene.groups.length
                        size: "compact"
                        onActivated: scene.allChannelPlaylists = !scene.allChannelPlaylists
                    }
                }
                Item {
                    id: channelPlaylistsSlot
                    objectName: "libraryChannelPlaylistsSlot"
                    width: parent.width
                    visible: scene.channelPlaylists
                    height: visible ? groupFlow.height : 0
                }
                Text {
                    objectName: "libraryChannelMediaHeading"
                    visible: scene.channelPlaylists
                    topPadding: 8
                    text: scene.projection.mediaHeading || ""
                    color: theme.text
                    font.pixelSize: 19
                    font.bold: true
                }
                Flow {
                    id: browseControls
                    objectName: "libraryBrowseControls"
                    readonly property bool hasDiscovery: !!scene.projection.channelOwner || !!scene.projection.playlistSource
                    readonly property bool compact: hasDiscovery && width < 660
                    visible: scene.media.length > 0 || scene.groups.length > 0 || scene.filtering || scene.selectionMode
                    width: parent.width
                    // Flow's implicit height excludes actions hidden on this route.
                    spacing: compact ? 5 : 12
                    StoneButton {
                        objectName: "librarySortButton"
                        visible: !scene.groupRoute
                        label: (scene.appBridge.librarySort === "playlist" ? "Playlist order" :
                                scene.appBridge.librarySort === "recent" ? "Newest first" : "Title A–Z") + "  ▾"
                        width: browseControls.compact ? 137 : 172
                        height: 40
                        onActivated: { sortPopup.anchorItem = this; sortPopup.toggleFrom(this) }
                    }
                    StoneButton {
                        id: filterButton
                        objectName: "libraryFilterButton"
                        visible: !scene.groupRoute
                        selected: scene.mediaFilters.length > 0
                        label: selected ? "Filter (" + scene.mediaFilters.length + ")" : "Filter"
                        accessibilityLabel: selected ? "Filter, " + scene.mediaFilters.join(", ") : label
                        LiquidToolTip {
                            visible: filterButton.selected && filterButton.hovered && !filterPopup.visible
                            text: scene.mediaFilters.join("  ·  ")
                        }
                        width: browseControls.compact && !selected ? 74 : 96
                        height: 40
                        onActivated: {
                            filterPopup.anchorItem = this
                            filterPopup.toggleFrom(this)
                        }
                    }
                    StoneButton {
                        objectName: "librarySelectButton"
                        visible: scene.selectionMode || (scene.groupRoute ? scene.groups.length > 0 : scene.media.length > 0)
                        label: scene.selectionMode && scene.selectionSection === (scene.groupRoute ? "groups" : "media") ? "Done" : "Select"
                        width: browseControls.compact ? 76 : 88
                        height: 40
                        onActivated: {
                            if (scene.selectionMode && scene.selectionSection === (scene.groupRoute ? "groups" : "media")) scene.finishSelection()
                            else scene.startSelection(scene.groupRoute ? "groups" : "media")
                        }
                    }
                    StoneButton {
                        label: "Import media"
                        enabled: !scene.appBridge.importBusy
                        width: browseControls.compact ? 127 : 135
                        height: 40
                        onActivated: scene.importRequested()
                    }
                    StoneButton {
                        id: checkFiles
                        objectName: "libraryVerifyFiles"
                        // Keep file health with local actions when a creator
                        // or playlist has an online discovery action.
                        parent: browseControls.hasDiscovery ? browseControls : checkSlot
                        readonly property bool available: !scene.selectionMode && !scene.groupRoute && scene.media.length > 0
                        visible: available
                        label: scene.showRecent && scene.media.length > mediaFlow.columns ? "Check all files" : "Check files"
                        accessibilityLabel: "Check " + scene.media.length + " files"
                        size: "compact"
                        onActivated: scene.selectionActionRequested("check", scene.media.map(item => item.owner))
                    }
                }
                LibrarySelectionBar {
                    objectName: "librarySelectionBar"
                    width: parent.width
                    ownerScene: scene
                    section: scene.groupRoute ? "groups" : "media"
                }
                Item {
                    id: routeGroupsSlot
                    objectName: "libraryRouteGroupsSlot"
                    width: parent.width
                    visible: scene.groupRoute && scene.groups.length > 0
                    height: visible ? groupFlow.height : 0
                }
                LibraryEmptyPanel {
                    objectName: "libraryGroupEmptyPanel"
                    visible: ["channels", "playlists", "collections"].indexOf(scene.route) >= 0 && scene.groups.length === 0
                    width: parent.width
                    collections: true
                    importing: scene.appBridge.importBusy
                    collectionKind: scene.route === "channels" ? "channels" :
                        scene.route === "playlists" ? "playlists" : "collections"
                    filtered: scene.appBridge.librarySearch.length > 0
                    onForgeRequested: scene.appBridge.select("Forge")
                    onImportRequested: scene.importRequested()
                    onClearRequested: scene.clearResults()
                }
                Flow {
                    id: mediaFlow
                    objectName: "libraryMediaFlow"
                    width: parent.width
                    height: Math.max(0, totalRows * rowStride - spacing)
                    spacing: 14
                    readonly property int columns: Math.max(1, Math.min(5, Math.floor((width + 14) / 200)))
                    // Flow wraps on even a fractional overrun. Keep whole-point
                    // widths so the drawn rows match the virtual window.
                    readonly property int cardWidth: Math.floor((width - spacing * (columns - 1)) / columns)
                    readonly property real cardHeight: cardWidth * 9 / 16 + (scene.selectionMode ? 86 : 118)
                    readonly property real rowStride: cardHeight + spacing
                    readonly property int totalRows: scene.showRecent ? 1 : Math.ceil(scene.media.length / columns)
                    readonly property real scrollTop: viewport.contentItem.contentY - y
                    // Keep the same owner through column reflow. Otherwise a fixed
                    // contentY admits a different, unpainted delegate window.
                    property int windowColumns: 0
                    property int resizeVisibleEnd: 0
                    property real windowStride: 0
                    property int resizeAnchorOwner: 0
                    property real resizeAnchorFraction: 0
                    property real resizeAnchorScroll: -1
                    function preserveResizeAnchor() {
                        const continuing = Math.abs(viewport.contentItem.contentY - resizeAnchorScroll) <= 0.5
                        if (visible && viewportBottom > 0 && windowStride > 0) {
                            // Keep already visible owners through a resize so widening
                            // the grid again does not need to reload their artwork.
                            const previousRows = Math.max(0, Math.ceil((scrollTop + viewport.height) / windowStride))
                            const previousEnd = previousRows * windowColumns
                            resizeVisibleEnd = continuing ? Math.max(resizeVisibleEnd, previousEnd) : previousEnd
                            if (scrollTop > 0) {
                                if (!continuing) {
                                    const oldRow = Math.floor(scrollTop / windowStride)
                                    resizeAnchorOwner = oldRow * windowColumns
                                    resizeAnchorFraction = scrollTop / windowStride - oldRow
                                }
                                const target = y + (Math.floor(resizeAnchorOwner / columns) + resizeAnchorFraction) * rowStride
                                viewport.contentItem.contentY = Math.max(0, Math.min(target,
                                    viewport.contentItem.contentHeight - viewport.contentItem.height))
                            }
                        } else {
                            resizeVisibleEnd = 0
                        }
                        windowColumns = columns
                        windowStride = rowStride
                        resizeAnchorScroll = viewport.contentItem.contentY
                    }
                    onRowStrideChanged: preserveResizeAnchor()
                    readonly property int firstRow: Math.max(0, Math.min(totalRows, Math.floor(scrollTop / rowStride) - 1))
                    // The grid may be below an active selection. Intersect its
                    // rows with the viewport before admitting thumbnails and controls.
                    readonly property real viewportBottom: scrollTop + viewport.height
                    readonly property int visibleRows: Math.ceil(viewport.height / rowStride)
                    readonly property int scrollEndRow: Math.min(Math.ceil(viewportBottom / rowStride) + (viewportBottom <= 0 ? 1 : 3),
                        firstRow + visibleRows + 3)
                    readonly property int resizeEndRow: viewportBottom > 0 && Math.abs(viewport.contentItem.contentY - resizeAnchorScroll) <= 0.5 ?
                        Math.min(Math.ceil(resizeVisibleEnd / columns), firstRow + visibleRows + 5) : 0
                    readonly property int lastRow: Math.max(firstRow, Math.min(totalRows, Math.max(scrollEndRow, resizeEndRow)))
                    readonly property var windowItems: scene.media.slice(firstRow * columns, lastRow * columns)
                    function updateWindow() { mediaWindow.replace(windowItems) }
                    onWindowItemsChanged: Qt.callLater(updateWindow)
                    OwnerWindowModel { id: mediaWindow }
                    Item {
                        visible: mediaFlow.firstRow > 0
                        width: mediaFlow.width
                        height: Math.max(0, mediaFlow.firstRow * mediaFlow.rowStride - mediaFlow.spacing)
                    }
                    Repeater {
                        objectName: "libraryMediaRepeater"
                        model: mediaWindow
                        LibraryCard {
                            id: mediaCard
                            selecting: scene.mediaSelectionMode
                            selected: selecting && scene.selectedOwners.indexOf(modelData.owner) >= 0
                            checkName: "libraryMediaSelectionCheckbox"
                            itemName: modelData.title
                            normalLabel: "Details for " + itemName
                            width: mediaFlow.cardWidth
                            height: mediaFlow.cardHeight
                            onActivated: {
                                if (scene.mediaSelectionMode) scene.toggleSelection(modelData.owner)
                                else scene.appBridge.openLibraryDetails(modelData.owner)
                            }
                            // Right-click opens the same menu as More, at the pointer.
                            MouseArea {
                                objectName: "libraryMediaContextArea"
                                anchors.fill: parent
                                acceptedButtons: Qt.RightButton
                                enabled: !scene.selectionMode
                                onPressed: function(mouse) {
                                    scene.actionsRequested(mediaCard.modelData.owner, mediaCard, viewport, Qt.point(mouse.x, mouse.y))
                                }
                            }
                            ArtworkImage {
                                objectName: "libraryMediaArtworkImage"
                                x: mediaCard.artworkFaceInset; y: mediaCard.artworkFaceInset
                                width: parent.width - mediaCard.artworkFaceInset * 2
                                height: parent.width * 9 / 16 - mediaCard.artworkFaceInset
                                cover: true
                                inset: 0
                                source: {
                                    const revision = scene.appBridge.artworkRevision
                                    return scene.appBridge.mediaArtwork(modelData.owner)
                                }
                                pending: source.toString().length === 0 && scene.appBridge.artworkRevision >= 0 &&
                                    scene.appBridge.mediaArtworkState(modelData.owner) === "pending"
                            }
                            Column {
                                x: 10; y: parent.width * 9 / 16 + 10
                                width: parent.width - 20
                                spacing: 3
                                LibraryCaption { text: modelData.title; color: mediaCard.selected ? theme.accent : theme.text; font.pixelSize: 14; font.bold: true; width: parent.width }
                                LibraryCaption { text: modelData.creator; color: theme.muted; font.pixelSize: 12; width: parent.width }
                                Text { text: modelData.type + (modelData.duration && modelData.duration !== "—" ? "  ·  " + modelData.duration : ""); textFormat: Text.PlainText; color: theme.muted; font.pixelSize: 12; width: parent.width; elide: Text.ElideRight }
                                Row {
                                    visible: !scene.selectionMode
                                    spacing: 5
                                    StoneButton {
                                        objectName: "libraryMediaPlay"
                                        label: "Play"
                                        accessibilityLabel: "Play " + modelData.title
                                        sceneIcon: "play"
                                        emphasized: true
                                        size: "inline"
                                        width: 86
                                        onActivated: scene.appBridge.openLibraryOwner(modelData.owner)
                                    }
                                    StoneButton {
                                        objectName: "libraryMediaMore"
                                        label: "More"
                                        emphasized: true
                                        labelTone: theme.text
                                        size: "inline"
                                        width: 72
                                        accessibilityLabel: "More actions for " + modelData.title
                                        onActivated: scene.actionsRequested(modelData.owner, this, viewport, null)
                                    }
                                }
                            }
                        }
                    }
                    Item {
                        visible: mediaFlow.lastRow < mediaFlow.totalRows
                        width: mediaFlow.width
                        height: Math.max(0, (mediaFlow.totalRows - mediaFlow.lastRow) * mediaFlow.rowStride - mediaFlow.spacing)
                    }
                }
                LibraryEmptyPanel {
                    objectName: "libraryMediaEmptyPanel"
                    visible: scene.media.length === 0 && ["channels", "playlists", "collections"].indexOf(scene.route) < 0
                    width: parent.width
                    filtered: scene.filtering || scene.route === "group"
                    importing: scene.appBridge.importBusy
                    onForgeRequested: scene.appBridge.select("Forge")
                    onImportRequested: scene.importRequested()
                    onClearRequested: scene.clearResults()
                }
                RowLayout {
                    visible: scene.showCollections
                    width: parent.width
                    height: visible ? 40 : 0
                    Text { text: "Collections"; color: theme.text; font.pixelSize: 23; font.bold: true; Layout.fillWidth: true }
                    StoneButton {
                        objectName: "libraryCollectionsSelectButton"
                        visible: scene.groups.length > 0
                        label: scene.groupSelectionMode ? "Done" : "Select"
                        size: "inline"
                        Layout.preferredWidth: 88
                        onActivated: {
                            if (scene.groupSelectionMode) scene.finishSelection()
                            else scene.startSelection("groups")
                        }
                    }
                    StoneButton {
                        objectName: "libraryCollectionsSeeAll"
                        visible: scene.groups.length > 0
                        label: "See all"
                        size: "inline"
                        width: 80
                        onActivated: scene.appBridge.navigateLibrary("collections")
                    }
                }
                LibrarySelectionBar {
                    objectName: "libraryCollectionsSelectionBar"
                    width: parent.width
                    ownerScene: scene
                    section: "groups"
                    sectionVisible: scene.showCollections
                    actionsObjectName: "libraryCollectionsSelectionActionsButton"
                }
                Item {
                    id: homeGroupsSlot
                    objectName: "libraryHomeGroupsSlot"
                    width: parent.width
                    visible: scene.showCollections
                    height: visible ? groupFlow.height : 0
                Flow {
                    id: groupFlow
                    objectName: "libraryGroupFlow"
                    parent: scene.route === "home" ? homeGroupsSlot :
                            scene.route === "group" ? channelPlaylistsSlot : routeGroupsSlot
                    visible: scene.showCollections || scene.channelPlaylists || scene.route === "channels" ||
                             scene.route === "playlists" || scene.route === "collections"
                    width: parent.width
                    height: !visible ? 0 : Math.max(0,
                        (scene.route === "home" ? Math.ceil((items.length + 1) / columns) : totalRows) * rowStride - spacing)
                    spacing: 14
                    readonly property int columns: scene.route === "channels" ? Math.max(1, Math.ceil((width + spacing) / 294)) :
                        Math.max(1, Math.min(5, Math.floor((width + spacing) / 200)))
                    readonly property int cardWidth: Math.floor((width - spacing * (columns - 1)) / columns)
                    readonly property var items: scene.route === "home" || (scene.route === "group" && !scene.allChannelPlaylists) ?
                        scene.groups.slice(0, columns) : scene.groups
                    onItemsChanged: Qt.callLater(scene.reconcileSelection)
                    readonly property real cardHeight: scene.route === "channels" ? 178 : Math.max(178, cardWidth * 9 / 16 + 53)
                    readonly property real rowStride: cardHeight + spacing
                    readonly property int totalRows: Math.ceil(items.length / columns)
                    readonly property real scrollTop: viewport.contentItem.contentY - groupFlow.mapToItem(content, 0, 0).y
                    readonly property int firstRow: scene.route === "home" ? 0 :
                        Math.max(0, Math.min(totalRows, Math.floor(scrollTop / rowStride) - 1))
                    readonly property int lastRow: scene.route === "home" ? totalRows :
                        Math.max(firstRow, Math.min(totalRows, Math.ceil((scrollTop + viewport.height) / rowStride) + 1))
                    readonly property var windowItems: items.slice(firstRow * columns, lastRow * columns)
                    function updateWindow() { groupWindow.replace(windowItems) }
                    onWindowItemsChanged: Qt.callLater(updateWindow)
                    OwnerWindowModel { id: groupWindow }
                    Item {
                        visible: groupFlow.firstRow > 0
                        width: groupFlow.width
                        height: Math.max(0, groupFlow.firstRow * groupFlow.rowStride - groupFlow.spacing)
                    }
                    Repeater {
                        objectName: "libraryGroupRepeater"
                        model: groupWindow
                        LibraryCard {
                            id: groupCard
                            selecting: scene.groupSelectionMode
                            selected: selecting && scene.groupSelected(modelData)
                            checkName: "libraryGroupSelectionCheckbox"
                            itemName: modelData.kind + " " + modelData.title
                            normalLabel: modelData.title + ", " + modelData.count + (modelData.count === 1 ? " item" : " items")
                            width: groupFlow.cardWidth
                            height: groupFlow.cardHeight
                            onActivated: {
                                if (scene.groupSelectionMode) {
                                    scene.toggleGroup(modelData)
                                } else scene.appBridge.navigateLibraryGroup(modelData.kind, modelData.key)
                            }
                            function openContextMenu(anchor, point) {
                                scene.groupMenuKind = modelData.kind
                                scene.groupMenuKey = modelData.key
                                groupMenu.anchorItem = anchor
                                groupMenu.anchorPoint = point || null
                                groupMenu.toggleFrom(anchor)
                            }
                            MouseArea {
                                objectName: "libraryGroupContextArea"
                                enabled: !scene.selectionMode
                                anchors.fill: parent
                                acceptedButtons: Qt.RightButton
                                onPressed: function(mouse) { groupCard.openContextMenu(groupCard, Qt.point(mouse.x, mouse.y)) }
                            }
                            ArtworkImage {
                                objectName: "libraryGroupArtworkImage"
                                x: groupCard.modelData.kind === "channel" ? (parent.width - 96) / 2 : groupCard.artworkFaceInset
                                y: groupCard.modelData.kind === "channel" ? 14 : groupCard.artworkFaceInset
                                width: groupCard.modelData.kind === "channel" ? 96 : parent.width - groupCard.artworkFaceInset * 2
                                height: groupCard.modelData.kind === "channel" ? 96 : width * 9 / 16
                                circular: groupCard.modelData.kind === "channel"
                                cover: false
                                inset: 0
                                source: {
                                    const revision = scene.appBridge.artworkRevision
                                    return scene.appBridge.libraryGroupArtwork(modelData.owner, modelData.kind)
                                }
                                pending: source.toString().length === 0 && scene.appBridge.artworkRevision >= 0 &&
                                    scene.appBridge.groupArtworkState(modelData.owner, modelData.kind) === "pending"
                            }
                            LibraryCaption {
                                x: 14; y: groupCard.height - 48
                                width: parent.width - (scene.selectionMode ? 28 : 52)
                                text: groupCard.modelData.title
                                color: groupCard.selected ? theme.accent : theme.text
                                font.pixelSize: 14
                                font.bold: true
                            }
                            Text {
                                x: 14; y: groupCard.height - 25
                                width: parent.width - 28
                                text: groupCard.modelData.summary
                                color: theme.muted
                                font.pixelSize: 11
                                elide: Text.ElideRight
                            }
                            StoneButton {
                                objectName: "libraryGroupMore"
                                visible: !scene.selectionMode
                                x: parent.width - 42
                                y: groupCard.height - 49
                                width: 36
                                height: 36
                                label: "⋮"
                                size: "inline"
                                accessibilityLabel: "More actions for " + groupCard.modelData.title
                                onActivated: {
                                    groupCard.openContextMenu(this)
                                }
                            }
                        }
                    }
                    StoneButton {
                        visible: scene.route === "home"
                        objectName: "addLibraryCollectionCard"
                        width: groupFlow.cardWidth
                        height: groupFlow.cardHeight
                        label: ""
                        accessibilityLabel: "Add Collection"
                        onActivated: scene.collectionRequested()
                        Column {
                            anchors.centerIn: parent
                            width: parent.width - 16
                            spacing: 9
                            Rectangle {
                                anchors.horizontalCenter: parent.horizontalCenter
                                width: 52; height: 52; radius: 26
                                color: theme.accent_surface
                                SceneIcon { anchors.centerIn: parent; name: "plus"; tone: theme.icon }
                            }
                            Text {
                                width: parent.width
                                text: "Add Collection"
                                horizontalAlignment: Text.AlignHCenter
                                color: theme.action
                                font.pixelSize: 17
                            }
                            Text {
                                width: parent.width
                                text: "Group downloads\nfrom any source."
                                horizontalAlignment: Text.AlignHCenter
                                color: theme.muted
                                font.pixelSize: 13
                                lineHeight: 1.5
                            }
                        }
                    }
                }
                }
                Item { width: 1; height: 20 }
            }
            AnchoredPopup {
                id: selectionActions
                objectName: "librarySelectionActionsPopup"
                parent: scene
                scrollViewport: viewport
                width: Math.min(260, scene.width - 24)
                Column {
                    width: parent.width
                    spacing: menuMetrics.gap
                    Repeater {
                        model: [
                            { label: "Add to Collection…", action: "collection" },
                            { label: "Check files…", action: "check" },
                            { label: "Move to…", action: "move" },
                            { label: "Move media to " + scene.appBridge.trashName + "…", action: "delete" }
                        ]
                        StoneButton {
                            required property var modelData
                            width: parent.width; height: menuMetrics.row
                            size: "compact"
                            objectName: "librarySelectionAction_" + modelData.action
                            destructive: modelData.action === "delete"
                            label: modelData.label
                            onActivated: {
                                var owners = scene.appBridge.resolveScopedLibrarySelection(scene.selectionSection, scene.selectionTargets())
                                selectionActions.close()
                                if (owners.length) scene.selectionActionRequested(modelData.action, owners)
                            }
                        }
                    }
                }
            }
            AnchoredPopup {
                id: sortPopup
                objectName: "librarySortPopup"
                parent: scene
                scrollViewport: viewport
                // A dropdown is exactly as wide as the button that opens it.
                width: fieldWidth(172)
                modal: false
                Column {
                    width: parent.width
                    spacing: menuMetrics.gap
                    // Same words as the button, and the current order is marked.
                    StoneButton { size: "compact"; label: "Playlist order"; visible: !!scene.projection.isPlaylist; selected: scene.appBridge.librarySort === "playlist"; width: parent.width; height: menuMetrics.row; onActivated: { scene.appBridge.setLibrarySort("playlist"); sortPopup.close() } }
                    StoneButton { size: "compact"; label: "Newest first"; selected: scene.appBridge.librarySort === "recent"; width: parent.width; height: menuMetrics.row; onActivated: { scene.appBridge.setLibrarySort("recent"); sortPopup.close() } }
                    StoneButton { size: "compact"; label: "Title A–Z"; selected: scene.appBridge.librarySort === "title"; width: parent.width; height: menuMetrics.row; onActivated: { scene.appBridge.setLibrarySort("title"); sortPopup.close() } }
                }
            }
            AnchoredPopup {
                id: filterPopup
                objectName: "libraryFilterPopup"
                parent: scene
                scrollViewport: viewport
                anchorItem: filterButton
                width: 206
                onClosed: collectionsSubmenu.close()
                onXChanged: collectionsSubmenu.reposition()
                onYChanged: collectionsSubmenu.reposition()
                Column {
                    width: parent.width
                    spacing: menuMetrics.gap
                    Repeater {
                        model: [
                            { label: "All media", type: "All" },
                            { label: "Videos", type: "Videos" },
                            { label: "Audio", type: "Audio" }
                        ]
                        StoneButton {
                            required property var modelData
                            width: parent.width; height: menuMetrics.row
                            size: "compact"
                            label: modelData.label
                            selected: scene.appBridge.libraryType === modelData.type
                            onActivated: {
                                scene.appBridge.setLibraryType(modelData.type)
                                filterPopup.close()
                            }
                        }
                    }
                    StoneButton {
                        objectName: "libraryResetMediaFilters"
                        visible: scene.mediaFilters.length > 0
                        width: parent.width; height: menuMetrics.row
                        size: "compact"
                        label: "Clear media filters"
                        onActivated: {
                            filterPopup.close()
                            scene.clearMediaFilters()
                        }
                    }
                    StoneButton {
                        id: collectionsFilterButton
                        objectName: "libraryCollectionsFilterButton"
                        width: parent.width; height: menuMetrics.row
                        size: "compact"
                        label: (selected ? scene.appBridge.libraryCategory : "Collections") + "  ›"
                        accessibilityLabel: selected ? "Collections, " + scene.appBridge.libraryCategory : "Collections"
                        selected: scene.appBridge.libraryCategory !== "All categories"
                        Keys.onRightPressed: if (!collectionsSubmenu.visible) activated()
                        onHoveredChanged: {
                            if (hovered) {
                                collectionsSubmenu.anchorItem = this
                                collectionsSubmenu.triggerItem = this
                                collectionsSubmenu.open()
                            }
                        }
                        onActivated: {
                            collectionsSubmenu.anchorItem = this
                            collectionsSubmenu.toggleFrom(this)
                        }
                    }
                }
            }
            AnchoredPopup {
                id: collectionsSubmenu
                objectName: "libraryCollectionsSubmenu"
                parent: scene
                openRight: true
                anchorItem: collectionsFilterButton
                width: 212
                height: rowsHeight(Math.min(6, scene.categories.length))
                onVisibleChanged: if (visible) {
                    categoryList.currentIndex = Math.max(0, scene.categories.indexOf(scene.appBridge.libraryCategory))
                    categoryList.positionViewAtIndex(categoryList.currentIndex, ListView.Contain)
                    categoryList.forceActiveFocus(Qt.PopupFocusReason)
                }
                ListView {
                    id: categoryList
                    objectName: "libraryCollectionsFilterList"
                    anchors.fill: parent
                    clip: true
                    spacing: menuMetrics.gap
                    model: scene.categories
                    keyNavigationWraps: true
                    highlightMoveDuration: 0
                    Keys.onLeftPressed: collectionsSubmenu.close()
                    Keys.onPressed: function(event) {
                        if (event.key !== Qt.Key_Home && event.key !== Qt.Key_End) return
                        currentIndex = event.key === Qt.Key_Home ? 0 : count - 1
                        event.accepted = true
                    }
                    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
                    delegate: StoneButton {
                        required property string modelData
                        required property int index
                        width: ListView.view.width; height: menuMetrics.row
                        size: "compact"
                        label: index === 0 ? "All collections" : modelData
                        selected: scene.appBridge.libraryCategory === modelData
                        onActivated: {
                            scene.appBridge.setLibraryCategory(modelData)
                            collectionsSubmenu.close()
                            filterPopup.close()
                        }
                    }
                }
            }
        }
    }
    AnchoredPopup {
        id: groupMenu
        onOpened: scene.appBridge.recordLibraryUsage("menu_opened")
        objectName: "libraryGroupMenu"
        parent: scene
        scrollViewport: viewport
        preferAbove: true
        alignRight: true
        width: scene.groupMenuLabel === "collection" ? 248 : 200
        Column {
            width: parent.width
            spacing: menuMetrics.gap
            StoneButton {
                objectName: "libraryGroupOpenButton"
                width: parent.width; height: menuMetrics.row
                size: "compact"
                label: "Open " + scene.groupMenuLabel
                onActivated: {
                    const group = scene.currentMenuGroup()
                    groupMenu.close()
                    if (group) scene.appBridge.navigateLibraryGroup(group.kind, group.key)
                }
            }
            StoneButton {
                objectName: "libraryGroupSelectButton"
                width: parent.width; height: menuMetrics.row
                size: "compact"
                label: "Select " + scene.groupMenuLabel
                onActivated: {
                    const group = scene.currentMenuGroup()
                    groupMenu.close()
                    if (group) {
                        scene.startSelection("groups")
                        scene.selectedGroups = [{kind: group.kind, key: group.key}]
                    }
                }
            }
            StoneButton {
                objectName: "libraryGroupDeleteButton"
                visible: scene.groupMenuLabel === "collection"
                width: parent.width; height: menuMetrics.row
                size: "compact"
                label: "Move media to " + scene.appBridge.trashName + "…"
                destructive: true
                onActivated: {
                    const group = scene.currentMenuGroup()
                    groupMenu.close()
                    if (!group) return
                    const owners = scene.appBridge.resolveScopedLibrarySelection("groups", [{kind: group.kind, key: group.key}])
                    if (owners.length) scene.selectionActionRequested("delete", owners)
                }
            }
        }
    }
}
