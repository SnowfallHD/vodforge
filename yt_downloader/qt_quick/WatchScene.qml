import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import VODForge.Models 1.0

Item {
    id: scene
    component ShelfButton: StoneButton {
        required property string sectionName
        size: "inline"
        label: "See all"
        emphasized: true
        accessibilityLabel: "See all " + sectionName
        Layout.leftMargin: 6
    }
    property var appBridge
    property bool hintsEnabled: true
    readonly property bool cardHintsEnabled: hintsEnabled && !morePopup.visible && !viewport.contentItem.moving
    signal importRequested()
    property var projection: ({route: "home", query: "", groupKind: "", groupTitle: "",
        groupSubtitle: "", groupDescription: "", groupCountLabel: "", groupFirstOwner: "",
        hero: ({}), videos: [], channels: [], playlists: [], collections: []})
    property bool projectionDirty: true
    property var heroProgress: ({})
    function refreshHeroProgress() {
        if (appBridge)
            heroProgress = appBridge.watchHeroProgress(projection.hero.owner || "")
    }
    onProjectionChanged: refreshHeroProgress()
    function refreshProjection() {
        if (visible && appBridge && projectionDirty) {
            projection = appBridge.readWatchScene()
            projectionDirty = false
        }
    }
    onVisibleChanged: {
        refreshProjection()
        if (visible) refreshHeroProgress()
    }
    Connections {
        target: scene.appBridge
        function onWatchSceneChanged() {
            scene.projectionDirty = true
            scene.refreshProjection()
        }
        function onWatchProgressChanged(owner) {
            if (owner === scene.projection.hero.owner) scene.refreshHeroProgress()
        }
    }
    readonly property string route: projection.route || "home"
    readonly property bool hasHero: route === "home" && !emptyHome && !!projection.hero.owner
    property real foregroundReveal: 1
    readonly property var videos: projection.videos || []
    readonly property bool emptyHome: route === "home" && videos.length === 0
    readonly property string viewKey: route + "|" + (projection.query || "") + "|" +
        (projection.groupKind || "") + "|" + (projection.groupTitle || "")
    property string previousViewKey: ""
    property var scrollPositions: ({})
    property bool restoreOnNextRoute: false
    property string moreOwner: ""
    Component.onCompleted: {
        refreshProjection()
        previousViewKey = viewKey
    }
    function back() {
        restoreOnNextRoute = true
        appBridge.backWatch()
    }
    onViewKeyChanged: {
        if (!viewport || !viewport.contentItem) return
        if (previousViewKey)
            scrollPositions[previousViewKey] = viewport.contentItem.contentY
        const destination = restoreOnNextRoute ? (scrollPositions[viewKey] || 0) : 0
        const targetKey = viewKey
        previousViewKey = viewKey
        restoreOnNextRoute = false
        Qt.callLater(function() {
            if (scene.viewKey === targetKey && viewport.contentItem)
                viewport.contentItem.contentY = destination
        })
    }
    function showLibraryDetails(owner) {
        scene.appBridge.openWatchDetails(owner)
    }
    function openMore(owner, anchor) {
        moreOwner = owner
        morePopup.anchorItem = anchor
        morePopup.toggleFrom(anchor)
    }

    AnchoredPopup {
        id: morePopup
        objectName: "watchHeroMorePopup"
        parent: scene
        scrollViewport: viewport
        preferAbove: true
        alignRight: true
        width: 270
        Column {
            width: parent.width
            spacing: menuMetrics.gap
            StoneButton {
                width: parent.width; height: menuMetrics.row
                size: "compact"
                label: "View in Library"
                onActivated: { morePopup.close(); scene.showLibraryDetails(scene.moreOwner) }
            }
            StoneButton {
                width: parent.width; height: menuMetrics.row
                size: "compact"
                label: "Browse collections"
                onActivated: { morePopup.close(); scene.appBridge.navigateWatch("collections") }
            }
        }
    }

    RowLayout {
        id: browseHeader
        visible: scene.route !== "home"
        width: parent.width
        height: visible ? 46 : 0
        spacing: 8
        StoneButton {
            objectName: "watchBackButton"
            label: "← Back"
            size: "inline"
            Layout.preferredWidth: 72
            onActivated: scene.back()
        }
    }

    PageScrollView {
        id: viewport
        objectName: "watchViewport"
        y: browseHeader.visible ? browseHeader.height + 12 : 0
        width: parent.width
        height: parent.height - y
        clip: true
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
        onWheelScrolled: { if (scene.visible) scene.appBridge.recordWatchScroll(false) }
        Connections {
            target: viewport.contentItem
            function onContentYChanged() {
                if (scene.visible && (target.dragging || target.flicking))
                    scene.appBridge.recordWatchScroll(false)
            }
        }

        Column {
            width: viewport.availableWidth
            spacing: 13

            RowLayout {
                visible: scene.route !== "home" && scene.route !== "group"
                width: parent.width
                height: 49
                Text {
                    text: scene.projection.query ? "Search results" : scene.route === "group" ? scene.projection.groupTitle :
                          scene.route.charAt(0).toUpperCase() + scene.route.slice(1)
                    color: theme.text
                    font.pixelSize: 34
                    font.bold: true
                    Layout.fillWidth: true
                    elide: Text.ElideRight
                }
            }
            WatchEmptyScene {
                visible: scene.emptyHome
                width: parent.width
                height: Math.max(400, viewport.height)
                appBridge: scene.appBridge
                onImportRequested: scene.importRequested()
            }
            Item {
                id: groupHeader
                visible: scene.route === "group" && scene.videos.length > 0
                width: parent.width
                readonly property bool channel: scene.projection.groupKind === "channel"
                readonly property int textLeft: channel ? width >= 1000 ? 214 : width >= 680 ? 174 : 32 :
                    shortcut.visible ? shortcut.width + 12 : 0
                ChannelShortcut {
                    id: shortcut
                    objectName: "watchPlaylistChannel"
                    appBridge: scene.appBridge
                    channel: scene.projection.playlistChannel || ({})
                    hintsEnabled: scene.cardHintsEnabled
                    y: 9
                    width: 52; height: 52
                    onActivated: scene.appBridge.navigateWatchGroup("channel", channel.key)
                }
                height: groupActions.y + groupActions.childrenRect.height + 16
                clip: true
                Image {
                    anchors.fill: parent
                    visible: groupHeader.channel && source.toString().length > 0
                    source: {
                        const revision = scene.appBridge.artworkRevision
                        return groupHeader.channel && scene.projection.groupFirstOwner ?
                            scene.appBridge.watchChannelBanner(scene.projection.groupFirstOwner) : ""
                    }
                    fillMode: Image.PreserveAspectCrop
                    smooth: true
                    opacity: 0.24
                }
                ArtworkImage {
                    objectName: "watchGroupAvatarImage"
                    x: 32
                    y: 42
                    width: groupHeader.width >= 1000 ? 150 : 112
                    height: width
                    source: {
                        const revision = scene.appBridge.artworkRevision
                        return groupHeader.channel && scene.projection.groupFirstOwner ?
                            scene.appBridge.watchChannelAvatar(scene.projection.groupFirstOwner) : ""
                    }
                    pending: groupHeader.channel && source.toString().length === 0 && scene.appBridge.artworkRevision >= 0 &&
                        scene.appBridge.groupArtworkState(scene.projection.groupFirstOwner, "channel") === "pending"
                    circular: true
                    visible: groupHeader.channel && hasArtwork
                }
                Text {
                    id: groupTitle
                    textFormat: Text.PlainText
                    x: groupHeader.textLeft
                    y: groupHeader.channel ? 38 : 6
                    width: parent.width - x - 32
                    text: scene.projection.groupTitle || ""
                    color: theme.text
                    font.pixelSize: groupHeader.channel ? 32 : 40
                    font.bold: true
                    wrapMode: Text.WordWrap
                    maximumLineCount: 2
                    elide: Text.ElideRight
                }
                Text {
                    id: groupDescription
                    objectName: "watchGroupDescription"
                    x: groupHeader.textLeft
                    y: groupTitle.y + groupTitle.implicitHeight + 14
                    width: Math.min(760, parent.width - x - 32)
                    text: groupHeader.channel ? (scene.projection.groupDescription || "Your saved media and playlists from " + scene.projection.groupTitle + ".") :
                          scene.projection.groupSubtitle
                    color: theme.muted
                    font.pixelSize: 16
                    wrapMode: Text.WordWrap
                    maximumLineCount: 2
                    elide: Text.ElideRight
                }
                Text {
                    id: groupCount
                    objectName: "watchGroupCountLabel"
                    visible: groupHeader.channel
                    x: groupHeader.textLeft
                    y: groupDescription.y + groupDescription.implicitHeight + 18
                    text: scene.projection.groupCountLabel
                    color: theme.muted
                    font.pixelSize: 15
                }
                Flow {
                    id: groupActions
                    x: groupHeader.textLeft
                    y: groupHeader.channel ? groupCount.y + groupCount.implicitHeight + 20 : groupDescription.y + groupDescription.implicitHeight + 26
                    width: parent.width - x - 16
                    spacing: 14
                    StoneButton {
                        visible: groupHeader.channel || scene.videos.length > 1
                        label: groupHeader.channel ? "Play Channel" : scene.projection.groupKind === "collection" ? "Play collection" : "Play playlist"
                        emphasized: true
                        width: groupHeader.channel ? 155 : 154
                        height: 40
                        onActivated: scene.appBridge.startWatchQueue(scene.projection.queueKeys, scene.projection.queueKind, false)
                    }
                    StoneButton {
                        visible: scene.videos.length > 1
                        label: "Shuffle"
                        width: 125
                        height: 40
                        onActivated: scene.appBridge.startWatchQueue(scene.projection.queueKeys, scene.projection.queueKind, true)
                    }
                    StoneButton {
                        visible: groupHeader.channel
                        label: "View in Library"
                        width: 180
                        height: 40
                        onActivated: scene.showLibraryDetails(scene.projection.groupFirstOwner)
                    }
                }
            }
            Item {
                visible: scene.hasHero
                width: parent.width
                id: hero
                readonly property color canvas: theme.bg
                readonly property bool compact: viewport.height < 580
                height: visible ? heroActions.y + heroActions.height + (compact ? 22 : 40) : 0
                clip: true
                Rectangle { anchors.fill: parent; color: hero.canvas }
                Image {
                    id: heroArtwork
                    objectName: "watchHeroArtwork"
                    // Avoid stretching a small saved image across the whole window.
                    anchors.right: parent.right
                    height: parent.height
                    width: Math.min(parent.width, Math.max(parent.width * 0.62, sourceSize.width))
                    clip: true
                    source: {
                        const revision = scene.appBridge.artworkRevision
                        return scene.projection.hero.owner ?
                            scene.appBridge.mediaArtwork(scene.projection.hero.owner) : ""
                    }
                    visible: source.toString().length > 0
                    fillMode: Image.PreserveAspectCrop
                    smooth: true
                    opacity: hero.lightPage ? 1 : 0.88
                }
                // A pale wash hides far more of a picture than a dark one. On light
                // pages keep it to the text and clear it soon after.
                readonly property bool lightPage: scene.appBridge.lightMode
                readonly property real artworkStart: 1 - heroArtwork.width / Math.max(1, width)
                readonly property real textEnd: Math.min(0.9, (heroTitle.x + heroTitle.width) / Math.max(1, width))
                function wash(strength) { return Qt.rgba(canvas.r, canvas.g, canvas.b, strength) }
                Rectangle {
                    anchors.fill: parent
                    visible: !hero.lightPage
                    gradient: Gradient {
                        orientation: Gradient.Horizontal
                        GradientStop { position: hero.artworkStart; color: hero.canvas }
                        GradientStop { position: 0.47; color: hero.wash(0.87) }
                        GradientStop { position: 0.61; color: hero.wash(0.64) }
                        GradientStop { position: 1; color: hero.wash(0.04) }
                    }
                }
                Rectangle {
                    anchors.fill: parent
                    id: lightWash
                    visible: hero.lightPage
                    readonly property real solidEnd: Math.max(hero.artworkStart, hero.textEnd * 0.86)
                    gradient: Gradient {
                        orientation: Gradient.Horizontal
                        GradientStop { position: hero.artworkStart; color: hero.canvas }
                        GradientStop { position: lightWash.solidEnd + 0.001; color: hero.wash(hero.textEnd > hero.artworkStart ? 0.90 : 1) }
                        GradientStop { position: Math.min(1, lightWash.solidEnd + 0.10); color: hero.wash(0.42) }
                        GradientStop { position: Math.min(1, lightWash.solidEnd + 0.22); color: hero.wash(0) }
                    }
                }
                Rectangle {
                    anchors.fill: parent
                    gradient: Gradient {
                        GradientStop { position: 0.48; color: hero.wash(0) }
                        GradientStop { position: 1.0; color: hero.wash(hero.lightPage ? 0.12 : 0.70) }
                    }
                }
                Item {
                    anchors.fill: parent
                    opacity: scene.foregroundReveal
                    Text {
                        x: 36; y: hero.compact ? 24 : 42
                        text: scene.heroProgress.resume ?
                              (scene.projection.hero.kind === "audio" ? "CONTINUE LISTENING" : "CONTINUE WATCHING") :
                              (scene.projection.hero.kind === "video" ? "READY TO WATCH" : "READY TO PLAY")
                        color: theme.accent; font.pixelSize: 12; font.bold: true; font.letterSpacing: 1.2
                    }
                    Text {
                        id: heroTitle
                        objectName: "watchHeroTitle"
                        x: 36; y: hero.compact ? 49 : 69
                        width: Math.min(parent.width - 72, Math.max(268, Math.min(620, parent.width * 0.55)))
                        text: scene.projection.hero.title || ""
                        textFormat: Text.PlainText
                        color: theme.text; font.pixelSize: parent.width >= 1000 ? 43 : 34; font.bold: true
                        wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight
                    }
                    Text {
                        id: heroChips
                        objectName: "watchHeroMetadata"
                        x: 36; y: heroTitle.y + heroTitle.height + 13
                        width: heroTitle.width
                        text: [scene.projection.hero.creator, scene.projection.hero.playlist,
                               scene.projection.hero.type, scene.projection.hero.duration]
                                .filter(value => !!value && value !== "—").join("   ·   ")
                        textFormat: Text.PlainText
                        color: theme.text; font.pixelSize: 14
                        wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight
                    }
                    Text {
                        id: heroDescription
                        x: 36; y: heroChips.y + heroChips.height + 17
                        width: heroTitle.width
                        text: scene.projection.hero.description || ""
                        textFormat: Text.PlainText
                        visible: text.length > 0
                        color: theme.muted; font.pixelSize: 15
                        lineHeight: 1.2
                        wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight
                    }
                    Rectangle {
                        id: heroProgressTrack
                        visible: !!scene.heroProgress.resume
                        x: 40; y: Math.max(hero.compact ? 162 : 210, heroDescription.y + (heroDescription.visible ? heroDescription.height : 0) + 20)
                        width: Math.min(400, heroTitle.width - 130)
                        height: 8; radius: 4; color: theme.border
                        Rectangle { width: parent.width * (scene.heroProgress.progress || 0); height: parent.height; radius: 4; color: theme.progress }
                    }
                    Text {
                        objectName: "watchHeroProgressLabel"
                        visible: heroProgressTrack.visible
                        x: heroProgressTrack.x + heroProgressTrack.width + 16
                        y: heroProgressTrack.y - 8
                        text: scene.heroProgress.progressLabel || ""
                        color: theme.text; font.pixelSize: 15
                    }
                    Row {
                        id: heroActions
                        x: 36
                        y: heroProgressTrack.y + (scene.heroProgress.resume ? 28 : 7)
                        spacing: 10
                        height: 48
                        StoneButton { objectName: "watchHeroPlay"; label: scene.heroProgress.resume ? "Resume" : "Play"; sceneIcon: "play"; primary: true; width: 146; height: 48; onActivated: scene.appBridge.playWatchHero(scene.projection.hero.owner) }
                        StoneButton { label: "View in Library"; icon: "image://vodforge/icon/folder.png/r" + scene.appBridge.themeRevision; width: 181; height: 48; onActivated: scene.showLibraryDetails(scene.projection.hero.owner) }
                        StoneButton { id: heroMoreButton; objectName: "watchHeroMoreButton"; label: "⋯"; accessibilityLabel: "More actions"; width: 54; height: 48; onActivated: scene.openMore(scene.projection.hero.owner, heroMoreButton) }
                    }
                }
            }

            Column {
                id: channelPlaylists
                readonly property var items: scene.projection.groupPlaylists || []
                readonly property int columns: Math.max(1, Math.min(4, Math.floor((width + 12) / 200)))
                property bool expanded: false
                visible: scene.route === "group" && items.length > 0
                width: parent.width
                spacing: 9
                Connections {
                    target: scene
                    function onViewKeyChanged() { channelPlaylists.expanded = false }
                }
                RowLayout {
                    width: parent.width
                    height: 39
                    Text { text: "Playlists"; color: theme.text; font.pixelSize: 23; font.bold: true; Layout.fillWidth: true }
                    StoneButton {
                        objectName: "watchChannelPlaylistsToggle"
                        visible: channelPlaylists.items.length > channelPlaylists.columns
                        label: channelPlaylists.expanded ? "Show fewer" : "See all " + channelPlaylists.items.length
                        size: "compact"
                        onActivated: channelPlaylists.expanded = !channelPlaylists.expanded
                    }
                }
                Flow {
                    objectName: "watchChannelPlaylists"
                    width: parent.width
                    spacing: 12
                    Repeater {
                        model: channelPlaylists.expanded ? channelPlaylists.items :
                               channelPlaylists.items.slice(0, channelPlaylists.columns)
                        WatchGroupCard {
                            objectName: "watchChannelPlaylist"
                            hintsEnabled: scene.cardHintsEnabled
                            required property var modelData
                            width: Math.floor((channelPlaylists.width - 12 * (channelPlaylists.columns - 1)) / channelPlaylists.columns)
                            group: modelData
                            appBridge: scene.appBridge
                            projection: scene.projection
                            onChosen: scene.appBridge.navigateWatchGroup(modelData.kind, modelData.key)
                        }
                    }
                }
            }

            RowLayout {
                opacity: scene.foregroundReveal
                visible: (scene.route === "home" && !scene.emptyHome) || scene.route === "group"
                width: parent.width
                height: 42
                Text { text: scene.route === "home" ? "Recently Added" : scene.route === "group" ? "Saved media" : "Videos"; color: theme.text; font.pixelSize: 23; font.bold: true }
                ShelfButton {
                    objectName: "watchHomeSeeAll_videos"
                    sectionName: "recently added videos"
                    visible: scene.route === "home"
                    enabled: scene.videos.length > 0
                    onActivated: scene.appBridge.navigateWatch("videos")
                }
                Item { Layout.fillWidth: true }
            }
            Flow {
                id: mediaFlow
                opacity: scene.foregroundReveal
                objectName: "watchMediaFlow"
                visible: (scene.route === "home" && !scene.emptyHome) || scene.route === "videos" || scene.route === "group"
                width: parent.width
                height: Math.max(0, totalRows * rowStride - spacing)
                spacing: 12
                readonly property int columns: Math.max(1, Math.min(4, Math.floor((width + spacing) / 200)))
                readonly property int cardWidth: Math.max(164, Math.floor((width - spacing * (columns - 1)) / columns))
                readonly property real artworkHeight: Math.min(450, cardWidth * 9 / 16)
                readonly property real cardHeight: artworkHeight + 49
                readonly property real rowStride: cardHeight + spacing
                readonly property int displayCount: scene.route === "home" ? Math.min(scene.videos.length, columns) : scene.videos.length
                readonly property int totalRows: Math.ceil(displayCount / columns)
                readonly property real scrollTop: viewport.contentItem.contentY - y
                readonly property int firstRow: scene.route === "home" ? 0 :
                    Math.max(0, Math.min(totalRows, Math.floor(scrollTop / rowStride) - 1))
                readonly property int lastRow: scene.route === "home" ? totalRows :
                    Math.min(totalRows, firstRow + Math.ceil(viewport.height / rowStride) + 3)
                readonly property var windowItems: scene.videos.slice(firstRow * columns, Math.min(displayCount, lastRow * columns))
                function updateWindow() { mediaWindow.replace(windowItems) }
                onWindowItemsChanged: Qt.callLater(updateWindow)
                OwnerWindowModel { id: mediaWindow }
                Item {
                    visible: mediaFlow.firstRow > 0
                    width: mediaFlow.width
                    height: Math.max(0, mediaFlow.firstRow * mediaFlow.rowStride - mediaFlow.spacing)
                }
                Repeater {
                    objectName: "watchMediaRepeater"
                    model: mediaWindow
                    MediaCard {
                        required property var modelData
                        width: mediaFlow.cardWidth
                        height: mediaFlow.cardHeight
                        label: ""
                        accessibilityLabel: "Play " + modelData.title
                        onActivated: scene.appBridge.openLibraryOwner(modelData.owner)
                        ArtworkImage {
                            objectName: "watchMediaArtworkImage"
                            x: parent.artworkFaceInset; y: parent.artworkFaceInset
                            width: parent.width - parent.artworkFaceInset * 2
                            height: mediaFlow.artworkHeight - parent.artworkFaceInset
                            cover: false
                            inset: 0
                            source: {
                                const revision = scene.appBridge.artworkRevision
                                return scene.appBridge.mediaArtwork(modelData.owner)
                            }
                            pending: source.toString().length === 0 && scene.appBridge.artworkRevision >= 0 &&
                                scene.appBridge.mediaArtworkState(modelData.owner) === "pending"
                        }
                        CardCaption {
                            hintsEnabled: scene.cardHintsEnabled
                            x: 11; y: mediaFlow.artworkHeight + 2
                            width: parent.width - 22
                            text: modelData.title
                            color: theme.text; font.pixelSize: 14; font.bold: true
                        }
                        CardCaption {
                            hintsEnabled: scene.cardHintsEnabled
                            x: 11; y: mediaFlow.artworkHeight + 26
                            width: parent.width - 22
                            text: modelData.creator
                            color: theme.muted; font.pixelSize: 12
                        }
                    }
                }
                Item {
                    visible: mediaFlow.lastRow < mediaFlow.totalRows
                    width: mediaFlow.width
                    height: Math.max(0, (mediaFlow.totalRows - mediaFlow.lastRow) * mediaFlow.rowStride - mediaFlow.spacing)
                }
            }

            Column {
                opacity: scene.foregroundReveal
                width: parent.width
                spacing: 18
            Repeater {
                objectName: "watchGroupRoutesRepeater"
                model: [
                    { route: "playlists", title: "Playlists" },
                    { route: "channels", title: "Channels" },
                    { route: "collections", title: "Collections" }
                ]
                Column {
                    id: section
                    required property var modelData
                    readonly property var items: scene.projection[modelData.route] || []
                    visible: (scene.route === "home" && section.items.length > 0 && !scene.emptyHome && modelData.route !== "collections") || scene.route === modelData.route
                    width: parent.width
                    spacing: 9
                    RowLayout {
                        visible: scene.route === "home"
                        width: parent.width
                        height: 39
                        Text { text: modelData.title; textFormat: Text.PlainText; color: theme.text; font.pixelSize: 23; font.bold: true }
                        ShelfButton {
                            objectName: "watchHomeSeeAll_" + modelData.route
                            sectionName: modelData.route
                            visible: scene.route === "home"
                            enabled: section.items.length > 0
                            onActivated: scene.appBridge.navigateWatch(modelData.route)
                        }
                        Item { Layout.fillWidth: true }
                    }
                    ScrollView {
                        id: homeRail
                        objectName: "watchHomeRail_" + modelData.route
                        visible: scene.route === "home" && modelData.route !== "collections"
                        width: parent.width
                        height: visible ? (modelData.route === "channels" ? 101 : 225 * 9 / 16 + 72) : 0
                        clip: true
                        ScrollBar.vertical.policy: ScrollBar.AlwaysOff
                        ScrollBar.horizontal.policy: ScrollBar.AsNeeded
                        RailWheelHandler {
                            onScrolled: function(horizontal) { scene.appBridge.recordWatchScroll(horizontal) }
                            horizontalView: homeRail
                            verticalView: viewport
                        }
                        readonly property real cardStride: section.modelData.route === "channels" ? 272 : 237
                        readonly property int firstCard: Math.max(0, Math.min(section.items.length,
                            Math.floor(contentItem.contentX / cardStride) - 1))
                        readonly property int lastCard: Math.min(section.items.length,
                            firstCard + Math.ceil(width / cardStride) + 3)
                        readonly property var windowItems: visible ? section.items.slice(firstCard, lastCard) : []
                        function updateWindow() { railWindow.replace(windowItems) }
                        onWindowItemsChanged: Qt.callLater(updateWindow)
                        OwnerWindowModel { id: railWindow }
                        Row {
                            spacing: 12
                            width: Math.max(0, section.items.length * homeRail.cardStride - spacing)
                            Item {
                                visible: homeRail.firstCard > 0
                                width: Math.max(0, homeRail.firstCard * homeRail.cardStride - 12)
                                height: 1
                            }
                            Repeater {
                                objectName: "watchHomeGroupRepeater"
                                model: railWindow
                                WatchGroupCard {
                                    hintsEnabled: scene.cardHintsEnabled && !homeRail.contentItem.moving
                                    required property var modelData
                                    readonly property var railGroup: modelData
                                    width: railGroup.kind === "channel" ? 260 : 225
                                    group: railGroup
                                    appBridge: scene.appBridge
                                    projection: scene.projection
                                    onChosen: scene.appBridge.navigateWatchGroup(railGroup.kind, railGroup.key)
                                }
                            }
                            Item {
                                visible: homeRail.lastCard < section.items.length
                                width: Math.max(0, (section.items.length - homeRail.lastCard) * homeRail.cardStride - 12)
                                height: 1
                            }
                        }
                    }
                    Flow {
                        id: groupFlow
                        objectName: "watchGroupFlow"
                        visible: scene.route !== "home"
                        width: parent.width
                        spacing: 12
                        readonly property var items: scene.route === modelData.route ? section.items : []
                        readonly property real cardWidth: Math.max(164, (width - 36) / 4)
                        readonly property real cardHeight: modelData.route === "channels" ? 82 * Math.max(1, Math.min(2, cardWidth / 260)) : Math.min(450, cardWidth * 9 / 16) + 53
                        readonly property int columns: Math.max(1, Math.floor((width + spacing) / (cardWidth + spacing)))
                        readonly property real rowStride: cardHeight + spacing
                        readonly property int totalRows: Math.ceil(items.length / columns)
                        readonly property real scrollTop: viewport.contentItem.contentY -
                            (groupFlow.y + groupFlow.parent.y + groupFlow.parent.parent.y)
                        readonly property int firstRow: Math.max(0, Math.min(totalRows, Math.floor(scrollTop / rowStride) - 1))
                        readonly property int lastRow: Math.min(totalRows, firstRow + Math.ceil(viewport.height / rowStride) + 3)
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
                            objectName: "watchGroupRepeater"
                            model: groupWindow
                            WatchGroupCard {
                                hintsEnabled: scene.cardHintsEnabled
                                required property var modelData
                                width: groupFlow.cardWidth
                                group: modelData
                                appBridge: scene.appBridge
                                projection: scene.projection
                                onChosen: scene.appBridge.navigateWatchGroup(modelData.kind, modelData.key)
                            }
                        }
                        Item {
                            visible: groupFlow.lastRow < groupFlow.totalRows
                            width: groupFlow.width
                            height: Math.max(0, (groupFlow.totalRows - groupFlow.lastRow) * groupFlow.rowStride - groupFlow.spacing)
                        }
                    }
                }
            }
            }

            Column {
                visible: scene.route === "home" && !scene.emptyHome && (scene.projection.collections || []).length > 0
                width: parent.width
                spacing: 9
                RowLayout {
                    width: parent.width
                    height: 39
                    Text { text: "Collections"; color: theme.text; font.pixelSize: 23; font.bold: true }
                    ShelfButton { objectName: "watchHomeSeeAll_collections"; sectionName: "collections"; onActivated: scene.appBridge.navigateWatch("collections") }
                    Item { Layout.fillWidth: true }
                }
                Flow {
                    width: parent.width
                    spacing: 12
                    Repeater {
                        model: (scene.projection.collections || []).slice(0, 4)
                        WatchGroupCard {
                            hintsEnabled: scene.cardHintsEnabled
                            required property var modelData
                            width: Math.max(164, (parent.width - 36) / 4)
                            group: modelData
                            appBridge: scene.appBridge
                            projection: scene.projection
                            onChosen: scene.appBridge.navigateWatchGroup(modelData.kind, modelData.key)
                        }
                    }
                }
            }

            Text {
                visible: scene.videos.length === 0 &&
                         (scene.route === "videos" || scene.route === "group")
                text: scene.projection.query ? "No matches. Try another title or creator." : "No saved media yet"
                color: theme.muted
                font.pixelSize: 16
            }
            Item { visible: !scene.emptyHome; width: 1; height: 18 }
        }
    }
}
