import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import VODForge.Models 1.0

Item {
    id: scene
    objectName: "libraryBrowseScene"
    property var appBridge
    signal annotationRequested(int index)
    signal annotationOwnerRequested(string owner)
    // point: where a right-click happened, in anchor coordinates (else null).
    signal actionsRequested(string owner, var anchor, var scrollViewport, var point)
    signal collectionRequested()
    signal playlistRequested(string source)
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
        selectedOwners = mediaSelectionMode ? selectedOwners.filter(owner => scene.media.some(item => item.owner === owner)) : []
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
    readonly property var media: projection.media || []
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

    LibraryDetail {
        anchors.fill: parent
        visible: scene.route === "detail"
        appBridge: scene.appBridge
        onActionsRequested: function(owner, anchor, scrollViewport) { scene.actionsRequested(owner, anchor, scrollViewport, null) }
        onAnnotationRequested: function(owner) { scene.annotationOwnerRequested(owner) }
    }

    LibraryFolders {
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
                    { route: "all", label: "All Media", icon: "folder", count: scene.counts.all || 0 },
                    { route: "channels", label: "Channels", icon: "channels", count: scene.counts.channels || 0 },
                    { route: "playlists", label: "Playlists", icon: "list", count: scene.counts.playlists || 0 },
                    { route: "videos", label: "Videos", icon: "videos", count: scene.counts.videos || 0 },
                    { route: "audio", label: "Audio", icon: "audio", count: scene.counts.audio || 0 }
                ]
                StoneButton {
                    id: categoryButton
                    required property var modelData
                    objectName: "librarySidebarButton_" + modelData.route
                    Layout.fillWidth: true
                    Layout.preferredHeight: 45
                    Layout.leftMargin: 8
                    Layout.rightMargin: 15
                    label: ""
                    accessibilityLabel: modelData.label + ", " + modelData.count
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
                        x: parent.width - 47
                        y: 7
                        width: 36
                        height: 31
                        label: String(categoryButton.modelData.count)
                        size: "inline"
                        interactive: false
                        transientMaterial: false
                        emphasized: categoryButton.selected
                    }
                }
            }
            Item { Layout.fillHeight: true }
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
                Layout.preferredHeight: 124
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
                    color: theme.text
                    font.pixelSize: 13
                    font.bold: true
                    elide: Text.ElideRight
                }
                Rectangle {
                    x: 15; y: 55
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
                    width: parent.width - 30
                    text: scene.appBridge.storageSummary.detail
                    color: theme.muted
                    font.pixelSize: 11
                    elide: Text.ElideRight
                }
                Text {
                    x: 15; y: 99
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
                Text {
                    text: "Library"
                    color: theme.text
                    font.pixelSize: 37
                    font.bold: true
                }
                Text {
                    text: "Your downloaded videos, audio, and collections."
                    color: theme.muted
                    font.pixelSize: 15
                    width: parent.width
                    wrapMode: Text.WordWrap
                }
                Item { width: 1; height: 12 }

                Flow {
                    id: categoryFlow
                    objectName: "libraryCategoryFlow"
                    width: parent.width
                    spacing: 14
                    readonly property real minimumCardWidth: 240
                    readonly property int columns: width >= minimumCardWidth * 4 + spacing * 3 ? 4 : 2
                    readonly property real cardWidth: (width - spacing * (columns - 1)) / columns
                    Repeater {
                        model: [
                            { route: "channels", label: "Channels", summary: "channel", subtitle: "Downloaded channel archives", empty: "No channel archives yet", count: scene.counts.channels || 0 },
                            { route: "playlists", label: "Playlists", summary: "playlist", subtitle: "Your curated collections", empty: "No playlists yet", count: scene.counts.playlists || 0 },
                            { route: "videos", label: "Videos", summary: "video", subtitle: "All downloaded videos", empty: "No downloaded videos", count: scene.counts.videos || 0 },
                            { route: "audio", label: "Audio", summary: "audio file", subtitle: "Music, podcasts & more", empty: "No audio files yet", count: scene.counts.audio || 0 }
                        ]
                        StoneButton {
                            id: categoryTile
                            required property var modelData
                            objectName: "libraryCategoryTile_" + modelData.route
                            width: categoryFlow.cardWidth
                            height: 106 * contentScale
                            label: ""
                            accessibilityLabel: modelData.label + ", " + modelData.count
                            onActivated: scene.appBridge.navigateLibrary(modelData.route)
                            readonly property real contentScale: Math.min(1, width / 240)
                            Item {
                                width: Math.max(240, categoryTile.width)
                                height: 106
                                scale: categoryTile.contentScale
                                transformOrigin: Item.TopLeft
                                readonly property int emblemWidth: width >= 255 ? 64 : 48
                                Rectangle {
                                    objectName: "libraryCategoryEmblem_" + categoryTile.modelData.route
                                    x: 16; y: 21
                                    width: parent.emblemWidth; height: 64
                                    radius: 9
                                    color: theme.accent_dark
                                    SceneIcon {
                                        name: categoryTile.modelData.route === "playlists" ? "list" : categoryTile.modelData.route
                                        tone: theme.icon
                                        width: 34; height: 34
                                        anchors.centerIn: parent
                                    }
                                }
                                Text {
                                    x: parent.emblemWidth + 36; y: 24
                                    width: parent.width - parent.emblemWidth - 67
                                    text: categoryTile.modelData.label
                                    color: theme.text
                                    font.pixelSize: 16; font.bold: true
                                    elide: Text.ElideRight
                                }
                                Text {
                                    x: parent.emblemWidth + 36; y: 51
                                    width: parent.width - parent.emblemWidth - 67
                                    text: categoryTile.modelData.count + " " + categoryTile.modelData.summary +
                                          (categoryTile.modelData.count === 1 ? "" : "s")
                                    color: theme.muted
                                    font.pixelSize: 13
                                    elide: Text.ElideRight
                                }
                                Text {
                                    x: parent.emblemWidth + 36; y: 73
                                    width: parent.width - parent.emblemWidth - 67
                                    text: categoryTile.modelData.count ? categoryTile.modelData.subtitle : categoryTile.modelData.empty
                                    color: theme.muted
                                    font.pixelSize: 10
                                    elide: Text.ElideRight
                                }
                                SceneIcon {
                                    name: "chevron"; tone: theme.muted
                                    x: parent.width - 29; y: 43
                                    width: 17; height: 17
                                }
                            }
                        }
                    }
                }
                Item { width: 1; height: 8 }

                RowLayout {
                    visible: scene.route === "home"
                    width: parent.width
                    height: visible ? 40 : 0
                    Text { text: "Collections"; color: theme.text; font.pixelSize: 23; font.bold: true; Layout.fillWidth: true }
                    StoneButton {
                        objectName: "libraryCollectionsSelectButton"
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
                        visible: scene.projection.recordCount > 0
                        label: "See All"
                        size: "inline"
                        width: 80
                        onActivated: scene.appBridge.navigateLibrary("collections")
                    }
                }
                Text {
                    visible: scene.route === "home"
                    text: "Your playlists and personal collections."
                    color: theme.muted
                    font.pixelSize: 14
                }
                LibrarySelectionBar {
                    objectName: "libraryCollectionsSelectionBar"
                    width: parent.width
                    ownerScene: scene
                    section: "groups"
                    sectionVisible: scene.route === "home"
                    actionsObjectName: "libraryCollectionsSelectionActionsButton"
                }
                Item {
                    id: homeGroupsSlot
                    objectName: "libraryHomeGroupsSlot"
                    width: parent.width
                    visible: scene.route === "home" && scene.groups.length > 0
                    height: visible ? groupFlow.height : 0
                Flow {
                    id: groupFlow
                    objectName: "libraryGroupFlow"
                    parent: scene.route === "home" ? homeGroupsSlot : routeGroupsSlot
                    visible: (scene.route === "home" && scene.media.length > 0) || scene.route === "channels" ||
                             scene.route === "playlists" || scene.route === "collections"
                    width: parent.width
                    height: !visible ? 0 : Math.max(0,
                        (scene.route === "home" ? Math.ceil((items.length + 1) / columns) : totalRows) * rowStride - spacing)
                    spacing: 14
                    readonly property int columns: scene.route === "channels" ? Math.max(1, Math.ceil((width + spacing) / 294)) :
                        Math.max(1, Math.min(5, Math.floor((width + spacing) / 200)))
                    readonly property real cardWidth: (width - spacing * (columns - 1)) / columns
                    readonly property var items: scene.route === "home" ? scene.groups.slice(0, columns) : scene.groups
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
                        StoneButton {
                            id: groupCard
                            required property var modelData
                            width: groupFlow.cardWidth
                            height: groupFlow.cardHeight
                            label: ""
                            accessibilityLabel: modelData.title + ", " + modelData.count + " item(s)"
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
                                anchors.fill: parent
                                acceptedButtons: Qt.RightButton
                                onPressed: function(mouse) { groupCard.openContextMenu(groupCard, Qt.point(mouse.x, mouse.y)) }
                            }
                            ArtworkImage {
                                objectName: "libraryGroupArtworkImage"
                                x: groupCard.modelData.kind === "channel" ? (parent.width - 96) / 2 : groupCard.artworkFaceInset
                                y: groupCard.modelData.kind === "channel" ? 14 + groupCard.artworkFaceInset - 7 : groupCard.artworkFaceInset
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
                            StoneButton {
                                objectName: "libraryGroupSelectionCheckbox"
                                visible: scene.groupSelectionMode
                                x: 7; y: 7
                                width: 30; height: 30
                                label: scene.groupSelected(groupCard.modelData) ? "✓" : ""
                                selected: scene.groupSelected(groupCard.modelData)
                                accessibilityLabel: "Select " + groupCard.modelData.kind + " " + groupCard.modelData.title
                                onActivated: scene.toggleGroup(groupCard.modelData)
                            }
                            Text {
                                x: 14; y: groupCard.height - 48
                                width: parent.width - 52
                                text: groupCard.modelData.title
                                color: theme.text
                                font.pixelSize: 14
                                font.bold: true
                                elide: Text.ElideRight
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
                LibraryEmptyPanel {
                    objectName: "libraryCollectionsEmptyPanel"
                    visible: scene.route === "home" && scene.media.length === 0
                    width: parent.width
                    collections: true
                    filtered: scene.appBridge.librarySearch.length > 0
                    onForgeRequested: scene.appBridge.select("Forge")
                    onImportRequested: scene.importRequested()
                    onClearRequested: {
                        scene.appBridge.setLibrarySearch("")
                        scene.appBridge.setLibraryCategory("All categories")
                        scene.appBridge.navigateLibrary("all")
                    }
                }

                RowLayout {
                    width: parent.width
                    height: 44
                    Text {
                        text: scene.route === "home" ? "Downloads" :
                              scene.route === "group" ? scene.projection.groupTitle :
                              scene.route === "all" ? "All Media" :
                              scene.route.charAt(0).toUpperCase() + scene.route.slice(1)
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        color: theme.text
                        font.pixelSize: 23
                        font.bold: true
                        Layout.fillWidth: true
                    }
                    StoneButton {
                        objectName: "libraryVerifyFiles"
                        visible: !scene.selectionMode && !scene.groupRoute && scene.media.length > 0
                        label: "Check files"
                        size: "compact"
                        onActivated: scene.selectionActionRequested("check", scene.media.map(item => item.owner))
                    }
                    StoneButton {
                        objectName: "checkSavedPlaylist"
                        visible: !!scene.projection.playlistSource
                        label: "Check playlist"
                        size: "compact"
                        emphasized: true
                        onActivated: scene.playlistRequested(scene.projection.playlistSource)
                    }
                    StoneButton {
                        visible: scene.route !== "home"
                        label: "← Back"
                        size: "inline"
                        Layout.preferredWidth: 72
                        onActivated: scene.appBridge.backLibrary()
                    }
                }
                Flow {
                    objectName: "libraryBrowseControls"
                    width: parent.width
                    height: childrenRect.height
                    spacing: 12
                    StoneButton {
                        objectName: "librarySortButton"
                        label: (scene.appBridge.librarySort === "playlist" ? "Playlist order" :
                                scene.appBridge.librarySort === "recent" ? "Newest first" : "Title A–Z") + "  ▾"
                        width: 172
                        height: 40
                        onActivated: { sortPopup.anchorItem = this; sortPopup.toggleFrom(this) }
                    }
                    StoneButton {
                        id: filterButton
                        objectName: "libraryFilterButton"
                        label: "Filter"
                        width: 96
                        height: 40
                        onActivated: {
                            filterPopup.anchorItem = this
                            filterPopup.toggleFrom(this)
                        }
                    }
                    StoneButton {
                        objectName: "librarySelectButton"
                        label: scene.selectionMode && scene.selectionSection === (scene.groupRoute ? "groups" : "media") ? "Done" : "Select"
                        width: 88
                        height: 40
                        onActivated: {
                            if (scene.selectionMode && scene.selectionSection === (scene.groupRoute ? "groups" : "media")) scene.finishSelection()
                            else scene.startSelection(scene.groupRoute ? "groups" : "media")
                        }
                    }
                    StoneButton {
                        label: "Import Media"
                        enabled: !scene.appBridge.importBusy
                        width: 135
                        height: 40
                        onActivated: scene.importRequested()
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
                    visible: scene.route !== "home" && scene.groups.length > 0
                    height: visible ? groupFlow.height : 0
                }
                LibraryEmptyPanel {
                    objectName: "libraryGroupEmptyPanel"
                    visible: ["channels", "playlists", "collections"].indexOf(scene.route) >= 0 && scene.groups.length === 0
                    width: parent.width
                    collections: true
                    collectionKind: scene.route === "channels" ? "channels" :
                        scene.route === "playlists" ? "playlists" : "collections"
                    filtered: scene.appBridge.librarySearch.length > 0
                    onForgeRequested: scene.appBridge.select("Forge")
                    onImportRequested: scene.importRequested()
                    onClearRequested: {
                        scene.appBridge.setLibrarySearch("")
                        scene.appBridge.setLibraryCategory("All categories")
                        scene.appBridge.navigateLibrary("all")
                    }
                }
                Flow {
                    id: mediaFlow
                    objectName: "libraryMediaFlow"
                    width: parent.width
                    height: Math.max(0, totalRows * rowStride - spacing)
                    spacing: 14
                    readonly property int columns: Math.max(1, Math.min(5, Math.floor((width + 14) / 200)))
                    readonly property real cardWidth: (width - 14 * (columns - 1)) / columns
                    readonly property real cardHeight: cardWidth * 9 / 16 + 118
                    readonly property real rowStride: cardHeight + spacing
                    readonly property int totalRows: Math.ceil(scene.media.length / columns)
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
                    // The grid starts below the home sections. Intersect its actual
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
                        StoneButton {
                            id: mediaCard
                            required property var modelData
                            width: mediaFlow.cardWidth
                            height: mediaFlow.cardHeight
                            label: ""
                            accessibilityLabel: "Details for " + modelData.title
                            onActivated: {
                                if (scene.mediaSelectionMode) scene.toggleSelection(modelData.owner)
                                else scene.appBridge.openLibraryDetails(modelData.owner)
                            }
                            // Right-click opens the same menu as More, at the pointer.
                            MouseArea {
                                objectName: "libraryMediaContextArea"
                                anchors.fill: parent
                                acceptedButtons: Qt.RightButton
                                enabled: !scene.mediaSelectionMode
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
                            StoneButton {
                                visible: scene.mediaSelectionMode
                                x: 7; y: 7
                                width: 30; height: 30
                                label: scene.selectedOwners.indexOf(modelData.owner) >= 0 ? "✓" : ""
                                accessibilityLabel: "Select " + modelData.title
                                selected: scene.selectedOwners.indexOf(modelData.owner) >= 0
                                onActivated: scene.toggleSelection(modelData.owner)
                            }
                            Column {
                                x: 10; y: parent.width * 9 / 16 + 10
                                width: parent.width - 20
                                spacing: 3
                                Text { text: modelData.title; color: theme.text; font.pixelSize: 14; font.bold: true; width: parent.width; elide: Text.ElideRight }
                                Text { text: modelData.creator; color: theme.muted; font.pixelSize: 12; width: parent.width; elide: Text.ElideRight }
                                Text { text: modelData.type; color: theme.muted; font.pixelSize: 12 }
                                Row {
                                    spacing: 5
                                    StoneButton { label: "Play"; size: "inline"; width: 78; onActivated: scene.appBridge.openLibraryOwner(modelData.owner) }
                                    StoneButton { label: "More"; size: "inline"; width: 72; onActivated: scene.actionsRequested(modelData.owner, this, viewport, null) }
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
                    filtered: scene.appBridge.librarySearch.length > 0 || scene.appBridge.libraryCategory !== "All categories" || scene.route === "group"
                    actions: scene.route !== "home" || scene.counts.all > 0 || filtered
                    onForgeRequested: scene.appBridge.select("Forge")
                    onImportRequested: scene.importRequested()
                    onClearRequested: {
                        scene.appBridge.setLibrarySearch("")
                        scene.appBridge.setLibraryCategory("All categories")
                        scene.appBridge.navigateLibrary("all")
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
                            { label: "Delete…", action: "delete" }
                        ]
                        StoneButton {
                            required property var modelData
                            width: parent.width; height: menuMetrics.row
                            size: "compact"
                            objectName: "librarySelectionAction_" + modelData.action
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
                        id: collectionsFilterButton
                        objectName: "libraryCollectionsFilterButton"
                        width: parent.width; height: menuMetrics.row
                        size: "compact"
                        label: "Collections  ›"
                        selected: scene.appBridge.libraryCategory !== "All categories"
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
                height: Math.min(280, rowsHeight(scene.categories.length))
                ListView {
                    objectName: "libraryCollectionsFilterList"
                    anchors.fill: parent
                    clip: true
                    spacing: menuMetrics.gap
                    model: scene.categories
                    delegate: StoneButton {
                        required property string modelData
                        width: ListView.view.width; height: menuMetrics.row
                        size: "compact"
                        label: modelData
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
        width: 200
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
                label: "Delete " + scene.groupMenuLabel + "…"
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
