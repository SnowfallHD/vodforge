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
    readonly property var listing: bridge.playlistChoices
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

    function review(preselect, source) {
        if (!bridge.openPlaylistChoices(source || sourceLink, !!source)) return
        fromLibrary = !!source
        initiallySelectSuggested = preselect
        search.text = ""
        selectedPositions = []
        open()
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
    closePolicy: Popup.CloseOnEscape
    onClosed: bridge.dismissPlaylistChoices()
    onListingChanged: {
        if (visible && !listing.source) close()
        else if (visible && initiallySelectSuggested && listing.rows.length) {
            initiallySelectSuggested = false
            // The dependent suggested binding can still refer to the previous list.
            selectedPositions = suggestedPositions(listing.rows, fromLibrary)
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 10
        RowLayout {
            Layout.fillWidth: true
            Text {
                text: picker.listing.title || "Review playlist"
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
                visible: picker.listing.rows.length > 0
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
        Text {
            objectName: "playlistReviewSummary"
            visible: picker.listing.rows.length > 0
            text: picker.describe()
            color: theme.muted
            font.pixelSize: 14
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 7
            visible: picker.listing.rows.length > 0
            TextField {
                id: search
                objectName: "playlistSearch"
                Accessible.name: "Find videos by title, position, range or status"
                placeholderText: "Filter or enter 1–20"
                Layout.fillWidth: true
                Layout.minimumWidth: 110
                Layout.preferredHeight: 38
                color: theme.text
                placeholderTextColor: theme.muted
                selectionColor: theme.accent_surface
                selectedTextColor: theme.text
                leftPadding: 12
                font.pixelSize: 14
                selectByMouse: true
                maximumLength: 200
                background: StoneField { focused: search.activeFocus }
            }
            StoneButton {
                objectName: "playlistNewOnly"
                label: "New only"
                size: "compact"
                visible: picker.fromLibrary
                emphasized: true
                enabled: picker.newPositions.length > 0
                onActivated: picker.selectedPositions = picker.newPositions
            }
            StoneButton {
                objectName: "playlistOnlyNeeded"
                label: "New & missing"
                size: "compact"
                emphasized: !picker.fromLibrary
                enabled: picker.suggested.length > 0
                onActivated: picker.selectedPositions = picker.suggested
            }
            StoneButton {
                label: search.text.trim() ? "Add shown" : "Select all"
                size: "compact"
                objectName: "playlistSelectAll"
                enabled: picker.filtered.some(row => !!row.id)
                onActivated: {
                    const additions = picker.filtered.filter(row => row.id && !picker.selected[row.position])
                    picker.selectedPositions = picker.selectedPositions.concat(additions.map(row => row.position))
                }
            }
            StoneButton {
                label: "Clear"
                size: "compact"
                objectName: "playlistClear"
                enabled: picker.selectedPositions.length > 0
                onActivated: picker.selectedPositions = []
            }
        }
        ListView {
            id: videoList
            VerticalScrollChain { scrolledItem: videoList }
            objectName: "playlistChoicesList"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            model: picker.filtered
            ScrollBar.vertical: ScrollBar {}
            delegate: RowLayout {
                id: entry
                required property var modelData
                width: videoList.width - 14
                height: 42
                spacing: 12
                StoneCheckBox {
                    id: choice
                    objectName: "playlistChoice" + entry.modelData.position
                    singleLine: true
                    Layout.fillWidth: true
                    Layout.minimumWidth: 40
                    Layout.preferredHeight: 40
                    text: entry.modelData.position + ".   " + entry.modelData.title
                    enabled: !!entry.modelData.id
                    checked: enabled && !!picker.selected[entry.modelData.position]
                    Accessible.name: text + ", " + picker.stateName(entry.modelData)
                    onToggled: {
                        if (checked) picker.selectedPositions = picker.selectedPositions.concat([entry.modelData.position])
                        else picker.selectedPositions = picker.selectedPositions.filter(value => value !== entry.modelData.position)
                    }
                }
                Text {
                    text: entry.modelData.duration > 0 ? mediaTime.stamp(entry.modelData.duration) : ""
                    color: theme.muted
                    font.pixelSize: 13
                }
                Text {
                    text: (entry.modelData.repeated ? "Repeat  ·  " :
                           entry.modelData.previous ? "Was " + entry.modelData.previous + "  ·  " : "") +
                          picker.stateName(entry.modelData)
                    color: entry.modelData.state === "verified" ? theme.success :
                           entry.modelData.state === "new" ? theme.action :
                           entry.modelData.suggested || entry.modelData.state === "changed" ? theme.warning : theme.muted
                    font.pixelSize: 14
                    font.weight: Font.Medium
                }
            }
            Text {
                anchors.centerIn: parent
                width: parent.width - 32
                text: picker.listing.message || "No matching positions"
                visible: !videoList.count
                textFormat: Text.PlainText
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.Wrap
                maximumLineCount: 5
                elide: Text.ElideRight
                color: theme.muted
                font.pixelSize: 16
            }
        }
        Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: theme.muted; opacity: 0.22 }
        Text {
            Layout.fillWidth: true
            text: picker.listing.message || (picker.summary.changed || picker.summary.offline ?
                "Changed or inaccessible copies are left out of New & missing. Review them in the Library." :
                picker.summary.isMix ? "This Mix may change. Only the positions shown here will be used." :
                picker.summary.remaining < picker.selectedPositions.length ?
                    picker.summary.remaining + " free Library slots. Existing entries may be reused." :
                picker.fromLibrary ? (picker.newPositions.length ?
                    "New videos haven’t been saved from this playlist. Only checked videos will download." :
                    "No new videos found. You can still select individual videos to download again.") :
                "Verified files match their original checksum. The settings below apply to new downloads.")
            visible: picker.listing.rows.length > 0 && !!(picker.fromLibrary || picker.listing.message || picker.summary.verified ||
                     picker.summary.changed || picker.summary.offline || picker.summary.isMix ||
                     picker.summary.remaining < picker.selectedPositions.length)
            textFormat: Text.PlainText
            maximumLineCount: 2
            elide: Text.ElideRight
            wrapMode: Text.Wrap
            color: picker.listing.message ? theme.warning : theme.muted
            font.pixelSize: 13
        }
        RowLayout {
            visible: !!picker.summary.profile
            Text {
                text: picker.summary.profile || ""
                textFormat: Text.PlainText
                color: theme.text
                font.pixelSize: 14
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
                color: theme.muted
                font.pixelSize: 13
            }
            Text { text: picker.summary.free || ""; font.pixelSize: 13; color: theme.muted }
        }
        RowLayout {
            Text {
                objectName: "playlistSelectionCount"
                visible: picker.listing.rows.length > 0
                text: picker.selectedPositions.length + " of " + picker.available.length + " selected" +
                      (picker.gaps ? "  ·  " + picker.gaps + " unavailable" : "")
                wrapMode: Text.WordWrap
                color: theme.text
                font.pixelSize: 14
                Layout.fillWidth: true
            }
            Item { Layout.fillWidth: true; visible: !picker.listing.rows.length }
            StoneButton { label: "Cancel"; onActivated: picker.close() }
            StoneButton {
                objectName: "submitPlaylistChoices"
                label: (bridge.running ? "Queue" : "Download") + (picker.selectedPositions.length ? " " + picker.selectedPositions.length : " selected")
                primary: true
                emphasized: true
                enabled: picker.selectedPositions.length > 0
                onActivated: {
                    if (bridge.submitPlaylistChoices(picker.listing.source, picker.outputFormat, picker.selectedPositions))
                        picker.close()
                }
            }
        }
    }
}
