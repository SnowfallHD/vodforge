import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

StonePopup {
    id: picker
    objectName: "playlistPicker"
    required property string sourceLink
    required property string outputFormat
    signal reportRequested(string source)
    property var selectedPositions: []
    property bool initiallySelectSuggested: false
    property bool fromLibrary: false
    property bool showPlaylists: false
    property var channelProfile: ({})
    property bool reviewingChannel: false
    readonly property bool channelHeader: reviewingChannel && !!channelProfile.key && !listing.insideChannel
    property var channelSelection: []
    property string channelSearch: ""
    property real channelScroll: 0
    property string loadingPage: ""
    property string pendingPlaylist: ""
    readonly property var listing: bridge.playlistChoices
    readonly property var channel: listing.channel || ({})
    readonly property bool isChannel: !!channel.playlists
    readonly property bool browsingLists: isChannel && showPlaylists
    readonly property bool hasVideos: !browsingLists && listing.rows.length > 0
    readonly property bool overLimit: selectedPositions.length > listing.selectionLimit
    readonly property bool searching: !!search.text.trim()
    readonly property var summary: listing.summary
    readonly property var available: listing.rows.filter(row => row.id)
    function suggestedPositions(rows, newOnly = false) {
        return rows.filter(row => row.id && row.suggested && (!newOnly || row.state === "new"))
                   .map(row => row.position)
    }
    readonly property var suggested: suggestedPositions(listing.rows)
    readonly property var newPositions: suggestedPositions(listing.rows, true)
    readonly property int gaps: listing.rows.length - available.length
    readonly property var selected: {
        const items = {}
        for (const position of selectedPositions) items[position] = true
        return items
    }
    readonly property var filtered: {
        const query = search.text.toLowerCase().trim()
        if (!query) return listing.rows
        const range = query.match(/^#?(\d+)\s*(?:[-–]\s*(\d+))?$/)
        if (range) {
            const first = Number(range[1])
            const last = Number(range[2] || first)
            return listing.rows.filter(row => row.position >= first && row.position <= last)
        }
        return listing.rows.filter(row => row.title.toLowerCase().includes(query) ||
                                     stateName(row).toLowerCase().includes(query))
    }

    // Append only new positions. Replacing a large JS array model would
    // recreate the visible delegates and move the scrollbar back to the top.
    ListModel { id: uploads }
    ListModel { id: playlists }
    function appendRows(model, rows) {
        for (let i = model.count; i < rows.length; ++i)
            model.append({modelData: rows[i]})
    }
    function loadPage(kind) {
        if (!visible || !enabled || loadingPage || !channel[kind + "More"]) return
        if (bridge.loadMoreChannelItems(kind)) loadingPage = kind
    }
    function nearEnd(view, kind) {
        if (!isChannel || !view.visible || (kind === "videos" && searching)) return
        const top = view.contentY - view.originY
        if (top > 0 && view.contentHeight - top - view.height < 280) loadPage(kind)
    }
    function review(preselect, source, profile) {
        if (!bridge.openPlaylistChoices(source || sourceLink, !!source)) return
        // A playlist opened from a channel review keeps that channel's picture.
        if (!listing.insideChannel) {
            channelProfile = profile || ({})
            reviewingChannel = false
        }
        fromLibrary = !!source
        initiallySelectSuggested = preselect
        if (!listing.insideChannel) showPlaylists = false
        search.text = ""
        selectedPositions = []
        if (!visible) open()
    }
    function reviewChannel(owner, profile) {
        if (!bridge.openChannelChoices(owner)) return
        channelProfile = profile || ({})
        reviewingChannel = true
        fromLibrary = true
        initiallySelectSuggested = false
        showPlaylists = false
        search.text = ""
        selectedPositions = []
        open()
    }
    function reviewChild(url) {
        if (loadingPage) {
            pendingPlaylist = url
            return
        }
        channelSelection = selectedPositions
        channelSearch = search.text
        channelScroll = playlistList.contentY
        // An unseen playlist may have thousands of videos. Start with no
        // selection there. A saved playlist still suggests only its new entries.
        review(channel.playlists.some(row => row.source === url && row.saved), url)
    }
    function backToChannel(restoreFocus) {
        initiallySelectSuggested = false
        if (!bridge.backToChannelChoices()) return
        showPlaylists = true
        search.text = channelSearch
        selectedPositions = channelSelection
        Qt.callLater(function() {
            if (!picker.visible || !picker.browsingLists) return
            playlistList.contentY = channelScroll
            if (restoreFocus) channelTabs.focusPlaylists()
        })
    }
    function channelSummary() {
        if (browsingLists) {
            if (!channel.playlists.length) return ""
            const count = channel.playlists.length + (channel.playlists.length === 1 ? " playlist" : " playlists") +
                          (channel.playlistsMore ? " loaded" : "")
            return count + "  ·  Open a playlist to choose videos to download."
        }
        if (!hasVideos) return ""
        const count = listing.rows.length + (listing.rows.length === 1 ? " upload" : " uploads") +
                      (channel.videosMore ? " loaded" : "")
        return count + "  ·  New videos aren’t in your Library."
    }
    function describe() {
        const s = summary
        const parts = [(s.isMix ? "Mix snapshot  ·  " : "") + listing.rows.length + " listed"]
        if (s.verified) parts.push(s.verified + " verified")
        if (s.new) parts.push(s.new + " new")
        if (s.missing) parts.push(s.missing + " missing")
        if (s.changed) parts.push(s.changed + " changed")
        if (s.offline) parts.push(s.offline + " inaccessible")
        if (s.unverified) parts.push(s.unverified + " unverified")
        if (gaps) parts.push(gaps + " unavailable")
        if (s.reordered) parts.push(s.reordered + " moved")
        if (s.notListed) parts.push(s.notListed + " saved but absent here")
        return parts.join("  ·  ")
    }
    function stateName(item) {
        switch (item.state) {
        case "saved": return "In Library"
        case "verified": return item.otherFormat ? "Verified  ·  " + item.otherFormat : "Verified"
        case "missing": return "Missing"
        case "offline": return "Inaccessible"
        case "unverified": return "Unverified"
        case "changed": return "Changed"
        case "new": return "New"
        default: return "Unavailable"
        }
    }
    MediaTime { id: mediaTime }
    parent: Overlay.overlay
    anchors.centerIn: parent
    width: Math.min(750, parent.width - 40)
    topMargin: modalTopMargin(20)
    bottomMargin: 20
    height: Math.min(640, parent.height - topMargin - bottomMargin)
    padding: 22
    modal: true
    closePolicy: listing.insideChannel ? Popup.NoAutoClose : Popup.CloseOnEscape
    Shortcut {
        sequence: "Escape"
        enabled: picker.visible && picker.enabled && !!picker.listing.insideChannel
        onActivated: picker.backToChannel(true)
    }
    onClosed: {
        channelProfile = ({})
        reviewingChannel = false
        channelSelection = []
        channelSearch = ""
        pendingPlaylist = loadingPage = ""
        uploads.clear()
        playlists.clear()
        bridge.dismissPlaylistChoices()
    }
    onListingChanged: {
        if (listing.channel && listing.channel.playlists) {
            appendRows(uploads, listing.rows)
            appendRows(playlists, listing.channel.playlists)
            if (!listing.loadingMore) loadingPage = ""
            if (pendingPlaylist && !loadingPage) {
                const target = pendingPlaylist
                pendingPlaylist = ""
                Qt.callLater(function() {
                    if (picker.visible && picker.browsingLists) picker.reviewChild(target)
                })
            }
        }
        if (visible && !listing.source) close()
        else if (visible && initiallySelectSuggested && listing.rows.length && !listing.channel.playlists) {
            initiallySelectSuggested = false
            // The dependent suggested binding can still refer to the previous list.
            selectedPositions = suggestedPositions(listing.rows, fromLibrary)
        }
    }

    component PageEnd: Item {
        required property string kind
        readonly property string problem: picker.channel[kind + "Error"] || ""
        width: ListView.view.width
        height: picker.channel[kind + "More"] || (problem && ListView.view.count) ? 48 : 0
        visible: height > 0
        StoneButton {
            objectName: "loadMore_" + kind
            anchors.centerIn: parent
            visible: !parent.problem
            label: picker.loadingPage === kind ? "Loading…" : "Load more " + kind
            enabled: !picker.loadingPage
            size: "compact"
            onActivated: picker.loadPage(kind)
        }
        Text {
            anchors.centerIn: parent
            visible: !!parent.problem
            text: parent.problem
            color: theme.muted
            font.pixelSize: 13
        }
    }

    component StatusMark: Rectangle {
        id: mark
        required property string caption
        required property bool fresh
        property color ink: fresh ? theme.action : theme.muted
        color: fresh ? theme.accent_surface : "transparent"
        implicitWidth: statusText.implicitWidth + (fresh ? 18 : 0)
        implicitHeight: 22
        radius: height / 2
        Text {
            id: statusText
            anchors.centerIn: parent
            text: mark.caption
            textFormat: Text.PlainText
            color: mark.ink
            font.weight: mark.fresh ? Font.DemiBold : Font.Medium
            font.pixelSize: mark.fresh ? 12 : 13
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 10
        RowLayout {
            Layout.fillWidth: true
            StoneButton {
                objectName: "backToChannel"
                visible: !!picker.listing.insideChannel
                label: "← Channel"
                size: "compact"
                onActivated: picker.backToChannel(activeFocus)
            }
            ChannelShortcut {
                objectName: "playlistPickerPortrait"
                appBridge: bridge
                channel: picker.channelProfile
                interactive: false
                hintsEnabled: false
                Layout.rightMargin: 6
            }
            CardCaption {
                hintsEnabled: picker.enabled && picker.visible
                text: picker.channelHeader ? (picker.channel.name || picker.channelProfile.title || "Channel") :
                      picker.listing.title || "Review playlist"
                textFormat: Text.PlainText
                color: theme.text
                font.pixelSize: 23
                font.bold: true
                elide: Text.ElideRight
                Layout.fillWidth: true
                Layout.minimumWidth: 0
            }
            StoneButton {
                objectName: "playlistOpenReport"
                visible: picker.hasVideos && !picker.isChannel
                label: "Playlist report…"
                size: "compact"
                onActivated: picker.reportRequested(picker.listing.source)
                LiquidToolTip {
                    objectName: "playlistReportHint"
                    visible: picker.enabled && parent.hovered
                    text: "Review all positions or export verified files in playlist order."
                }
            }
        }
        ChannelTabs {
            id: channelTabs
            visible: picker.isChannel
            Layout.fillWidth: true
            playlists: picker.showPlaylists
            reducedMotion: bridge.reducedMotion
            newVideos: picker.channel.videosError ? -1 : picker.newPositions.length
            newPlaylists: picker.channel.playlistsError ? -1 :
                          (picker.channel.playlists || []).filter(row => !row.saved).length
            onSwitched: function(toPlaylists) {
                if (!toPlaylists) picker.pendingPlaylist = ""
                picker.showPlaylists = toPlaylists
            }
        }
        Text {
            objectName: "playlistReviewSummary"
            visible: picker.isChannel ? !!text : picker.hasVideos
            text: picker.isChannel ? picker.channelSummary() : picker.describe()
            color: theme.muted
            font.pixelSize: 14
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 7
            visible: picker.hasVideos
            TextField {
                id: search
                objectName: "playlistSearch"
                Accessible.name: "Find videos by title, position, range or status"
                placeholderText: width < 220 ? "Search" : picker.isChannel ?
                    (picker.channel.videosMore ? "Search loaded videos" : "Search videos") :
                    "Filter by title or range"
                Layout.fillWidth: true
                Layout.minimumWidth: 110
                Layout.preferredHeight: 38
                color: theme.text
                placeholderTextColor: theme.muted
                selectionColor: theme.accent_surface
                selectedTextColor: theme.text
                leftPadding: 36
                rightPadding: clearFilter.visible ? 38 : 12
                font.pixelSize: 14
                selectByMouse: true
                maximumLength: 200
                background: StoneField { focused: search.activeFocus }
                SceneIcon {
                    anchors.left: parent.left
                    anchors.leftMargin: 11
                    anchors.verticalCenter: parent.verticalCenter
                    width: 16; height: 16
                    name: "search"
                    tone: search.activeFocus ? theme.action : theme.muted
                }
                StoneButton {
                    id: clearFilter
                    objectName: "playlistClearSearch"
                    anchors.right: parent.right
                    anchors.rightMargin: 4
                    anchors.verticalCenter: parent.verticalCenter
                    visible: search.text.length > 0
                    width: 30; height: 30
                    size: "compact"
                    sceneIcon: "close"
                    flat: true
                    accessibilityLabel: "Clear search"
                    onActivated: { search.clear(); search.forceActiveFocus() }
                }
            }
            StoneButton {
                objectName: "playlistNewOnly"
                label: "Select new"
                size: "compact"
                visible: picker.fromLibrary && !picker.searching
                emphasized: true
                enabled: picker.newPositions.length > 0
                onActivated: picker.selectedPositions = picker.newPositions
            }
            StoneButton {
                objectName: "playlistOnlyNeeded"
                visible: !picker.isChannel && !picker.searching && (!picker.fromLibrary || !!picker.summary.missing)
                label: "New & missing"
                size: "compact"
                emphasized: !picker.fromLibrary
                enabled: picker.suggested.length > 0
                onActivated: picker.selectedPositions = picker.suggested
            }
            StoneButton {
                label: picker.searching ? "Add shown" : "Select all"
                size: "compact"
                objectName: "playlistSelectAll"
                enabled: picker.filtered.some(row => !!row.id)
                onActivated: {
                    const additions = picker.filtered.filter(row => row.id && !picker.selected[row.position])
                    picker.selectedPositions = picker.selectedPositions.concat(additions.map(row => row.position))
                }
            }
            StoneButton {
                label: "Clear selection"
                size: "compact"
                objectName: "playlistClear"
                enabled: picker.selectedPositions.length > 0
                onActivated: picker.selectedPositions = []
            }
        }
        ListView {
            id: videoList
            visible: !picker.browsingLists
            VerticalScrollChain { scrolledItem: videoList }
            objectName: "playlistChoicesList"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            model: picker.isChannel && !picker.searching ? uploads : picker.filtered
            onContentYChanged: picker.nearEnd(videoList, "videos")
            footer: PageEnd { kind: "videos" }
            ScrollBar.vertical: ScrollBar {}
            delegate: Item {
                id: entry
                required property var modelData
                width: videoList.width - (videoList.contentHeight > videoList.height ? 14 : 0)
                height: picker.fromLibrary ? 46 : 42
                StoneCheckBox {
                    id: choice
                    objectName: "playlistChoice" + entry.modelData.position
                    singleLine: true
                    anchors.fill: parent
                    anchors.margins: 1
                    hoverEnabled: true
                    leftPadding: picker.fromLibrary ? 10 : 0
                    indicator.x: leftPadding
                    rightPadding: facts.width + 24
                    background: Rectangle {
                        radius: 7
                        color: choice.down ? theme.accent_surface :
                               choice.hovered ? theme.surface_2 :
                               choice.checked && picker.fromLibrary ? theme.focus_surface : "transparent"
                        border.width: choice.activeFocus ? 2 : 0
                        border.color: theme.focus
                    }
                    text: entry.modelData.position + ".   " + entry.modelData.title
                    enabled: !!entry.modelData.id
                    checked: enabled && !!picker.selected[entry.modelData.position]
                    Accessible.name: text + ", " + picker.stateName(entry.modelData)
                    LiquidToolTip {
                        visible: picker.enabled && choice.hovered && !videoList.moving && choice.contentItem.truncated
                        text: entry.modelData.title
                    }
                    onToggled: {
                        if (checked) picker.selectedPositions = picker.selectedPositions.concat([entry.modelData.position])
                        else picker.selectedPositions = picker.selectedPositions.filter(value => value !== entry.modelData.position)
                    }
                }
                Row {
                    id: facts
                    anchors.right: parent.right
                    anchors.rightMargin: picker.fromLibrary ? 12 : 0
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 14
                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: entry.modelData.duration > 0 ? mediaTime.stamp(entry.modelData.duration) : ""
                        color: theme.muted
                        font.pixelSize: 13
                    }
                    Item {
                        width: Math.max(picker.fromLibrary ? 74 : 0, stateMark.implicitWidth)
                        height: stateMark.implicitHeight
                        StatusMark {
                            id: stateMark
                            anchors.right: parent.right
                            fresh: picker.fromLibrary && entry.modelData.state === "new" && !entry.modelData.repeated
                            caption: (entry.modelData.repeated ? "Repeat  ·  " :
                                      entry.modelData.previous ? "Was " + entry.modelData.previous + "  ·  " : "") +
                                     picker.stateName(entry.modelData)
                            ink: entry.modelData.state === "verified" ? theme.success :
                                 entry.modelData.state === "new" ? theme.action :
                                 entry.modelData.suggested || entry.modelData.state === "changed" ? theme.warning : theme.muted
                        }
                    }
                }
            }
            Text {
                anchors.centerIn: parent
                width: parent.width - 32
                text: picker.listing.message || picker.channel.videosError ||
                      (picker.isChannel && !picker.listing.rows.length ? "No uploads were listed for this channel." :
                       "No matching positions")
                visible: !videoList.count
                textFormat: Text.PlainText
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.Wrap
                maximumLineCount: 5
                elide: Text.ElideRight
                color: theme.muted
                font.pixelSize: 16
                BusyIndicator {
                    width: 32; height: 32
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.bottom: parent.top
                    anchors.bottomMargin: 12
                    running: parent.visible && picker.listing.busy && !bridge.reducedMotion
                    visible: running
                }
            }
        }
        ListView {
            id: playlistList
            objectName: "channelPlaylistsList"
            visible: picker.browsingLists
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 4
            model: playlists
            onContentYChanged: picker.nearEnd(playlistList, "playlists")
            footer: PageEnd { kind: "playlists" }
            ScrollBar.vertical: ScrollBar {}
            VerticalScrollChain { scrolledItem: playlistList }
            delegate: MediaCard {
                id: playlist
                required property int index
                required property var modelData
                objectName: "channelPlaylist_" + index
                width: playlistList.width - (playlistList.contentHeight > playlistList.height ? 14 : 0)
                height: 58
                flat: true
                readonly property string statusLabel: modelData.saved ? "In Library" : "New"
                accessibilityLabel: modelData.title + ", " + statusLabel + ", review videos"
                onActivated: picker.reviewChild(modelData.source)
                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 16
                    anchors.rightMargin: 16
                    spacing: 14
                    Rectangle {
                        implicitWidth: 34
                        implicitHeight: 34
                        radius: 8
                        color: theme.surface_2
                        SceneIcon { anchors.centerIn: parent; width: 19; height: 19; name: "list" }
                    }
                    CardCaption {
                        hintsEnabled: picker.enabled && !playlistList.moving && !playlist.pressed
                        text: playlist.modelData.title
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        Layout.minimumWidth: 0
                        Layout.fillWidth: true
                        color: theme.text
                        font.pixelSize: 15
                        font.weight: Font.Medium
                    }
                    StatusMark { caption: playlist.statusLabel; fresh: !playlist.modelData.saved }
                    SceneIcon {
                        name: "chevron"
                        width: 15; height: 15
                        tone: playlist.hovered || playlist.activeFocus ? theme.action : theme.muted
                    }
                }
            }
            Text {
                anchors.centerIn: parent
                width: parent.width - 32
                visible: !playlistList.count
                text: picker.channel.playlistsError || "No playlists were listed for this channel."
                color: theme.muted
                font.pixelSize: 16
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
            }
        }
        Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: theme.muted; opacity: 0.22 }
        Text {
            Layout.fillWidth: true
            text: picker.pendingPlaylist ? "Opening playlist…" :
                picker.browsingLists ? "New means you haven’t saved a video from that playlist yet." :
                picker.overLimit ? "Select up to " + picker.listing.selectionLimit + " videos at a time." :
                picker.listing.message || (picker.summary.changed || picker.summary.offline ?
                "Changed or inaccessible files are left unchecked. You can review them in Library." :
                picker.summary.isMix ? "This Mix may change. Only the positions shown here will be used." :
                picker.summary.remaining < picker.selectedPositions.length ?
                    picker.summary.remaining + " free Library slots. Existing entries may be reused." :
                picker.isChannel ? (picker.channel.videosMore ?
                    "Scroll for more videos. Selection applies to loaded videos only." : "Only checked videos will download.") :
                picker.fromLibrary ? (picker.newPositions.length ?
                    "New videos haven’t been saved from this playlist. Only checked videos will download." :
                    "No new videos found. You can still select individual videos to download again.") :
                "Verified files match their original checksum. The settings below apply to new downloads.")
            visible: picker.browsingLists ? playlistList.count > 0 :
                     picker.hasVideos && !!(picker.fromLibrary || picker.listing.message || picker.summary.verified ||
                     picker.summary.changed || picker.summary.offline || picker.summary.isMix ||
                     picker.summary.remaining < picker.selectedPositions.length)
            textFormat: Text.PlainText
            maximumLineCount: 2
            elide: Text.ElideRight
            wrapMode: Text.Wrap
            color: !picker.browsingLists && (picker.overLimit || picker.listing.message) ? theme.warning : theme.muted
            font.pixelSize: 13
        }
        RowLayout {
            visible: picker.hasVideos && !!picker.summary.profile
            Layout.fillWidth: true
            spacing: 7
            Text {
                text: picker.summary.profile || ""
                textFormat: Text.PlainText
                color: theme.text
                font.pixelSize: 14
            }
            SceneIcon {
                Layout.leftMargin: 6
                Layout.preferredWidth: 16
                Layout.preferredHeight: 16
                name: "folder"
                tone: theme.muted
            }
            Text {
                objectName: "playlistDestination"
                text: picker.summary.folder || picker.summary.destination || ""
                Accessible.name: picker.summary.destination || ""
                HoverHandler { id: destinationHover }
                LiquidToolTip {
                    visible: picker.enabled && destinationHover.hovered
                    text: picker.summary.destination || ""
                }
                textFormat: Text.PlainText
                elide: Text.ElideMiddle
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                color: theme.muted
                font.pixelSize: 13
            }
            Text { text: picker.summary.free || ""; font.pixelSize: 13; color: theme.muted }
        }
        RowLayout {
            Text {
                objectName: "playlistSelectionCount"
                visible: picker.hasVideos
                text: picker.selectedPositions.length + " of " + picker.available.length + " selected" +
                      (picker.gaps ? "  ·  " + picker.gaps + " unavailable" : "")
                wrapMode: Text.WordWrap
                color: theme.text
                font.pixelSize: 14
                Layout.fillWidth: true
            }
            Item { Layout.fillWidth: true; visible: !picker.hasVideos }
            StoneButton { label: picker.browsingLists ? "Done" : "Cancel"; onActivated: picker.close() }
            StoneButton {
                objectName: "submitPlaylistChoices"
                visible: !picker.browsingLists && (!picker.isChannel || picker.hasVideos)
                sceneIcon: picker.fromLibrary ? "download" : ""
                label: (bridge.running ? "Queue" : "Download") + (picker.selectedPositions.length ? " " + picker.selectedPositions.length : " selected")
                primary: true
                emphasized: true
                enabled: picker.selectedPositions.length > 0 && !picker.overLimit
                onActivated: {
                    if (bridge.submitPlaylistChoices(picker.listing.source, picker.outputFormat, picker.selectedPositions))
                        picker.close()
                }
            }
        }
    }
}
