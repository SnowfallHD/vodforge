import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

StonePopup {
    id: picker
    objectName: "playlistPicker"
    required property string sourceLink
    required property string outputFormat
    property var selectedPositions: []
    property bool initiallySelectAll: false
    function review(all) {
        if (!bridge.openPlaylistChoices(sourceLink)) return
        initiallySelectAll = all
        open()
    }
    readonly property var listing: bridge.playlistChoices
    readonly property var available: listing.rows.filter(row => row.id)
    readonly property int gaps: listing.rows.length - available.length
    parent: Overlay.overlay
    anchors.centerIn: parent
    width: Math.min(560, parent.width - 32)
    height: Math.min(470, parent.height - 32)
    padding: 18
    modal: true
    closePolicy: Popup.CloseOnEscape
    onAboutToShow: selectedPositions = []
    onClosed: bridge.dismissPlaylistChoices()
    onListingChanged: {
        if (visible && !listing.source) close()
        else if (visible && initiallySelectAll && listing.rows.length) {
            initiallySelectAll = false
            selectedPositions = listing.rows.filter(row => row.id).map(row => row.position)
        }
    }

    function durationText(value) {
        if (!value) return ""
        const seconds = Math.floor(value)
        return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0")
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 10
        Text {
            text: picker.listing.title || "Choose videos"
            textFormat: Text.PlainText
            color: theme.text
            font.pixelSize: 20
            font.bold: true
            elide: Text.ElideRight
            Layout.fillWidth: true
        }
        Text {
            text: picker.listing.message
            textFormat: Text.PlainText
            visible: text.length > 0
            color: theme.muted
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }
        RowLayout {
            visible: picker.listing.rows.length > 0
            Text {
                objectName: "playlistSelectionCount"
                text: picker.selectedPositions.length + " of " + picker.available.length + " selected" +
                      (picker.gaps ? "  ·  " + picker.gaps + " unavailable" : "")
                wrapMode: Text.WordWrap
                color: theme.muted
                Layout.fillWidth: true
            }
            StoneButton {
                label: "Select all"
                objectName: "playlistSelectAll"
                enabled: picker.available.length > 0
                onActivated: picker.selectedPositions = picker.available.map(row => row.position)
            }
            StoneButton {
                label: "Clear"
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
            model: picker.listing.rows
            ScrollBar.vertical: ScrollBar {}
            delegate: StoneCheckBox {
                required property var modelData
                objectName: "playlistChoice" + modelData.position
                width: videoList.width - 16
                height: Math.max(36, implicitHeight)
                text: modelData.position + ". " + modelData.title + (modelData.duration ? "  ·  " + picker.durationText(modelData.duration) : "")
                enabled: !!modelData.id
                checked: enabled && picker.selectedPositions.includes(modelData.position)
                onToggled: {
                    if (checked) picker.selectedPositions = picker.selectedPositions.concat([modelData.position])
                    else picker.selectedPositions = picker.selectedPositions.filter(value => value !== modelData.position)
                }
            }
        }
        RowLayout {
            Layout.alignment: Qt.AlignRight
            StoneButton { label: "Cancel"; onActivated: picker.close() }
            StoneButton {
                objectName: "submitPlaylistChoices"
                label: (bridge.running ? "Queue" : "Download") + (picker.selectedPositions.length ? " " + picker.selectedPositions.length + " selected" : " selected")
                primary: true
                emphasized: true
                enabled: picker.selectedPositions.length > 0
                onActivated: {
                    if (bridge.submitPlaylistChoices(picker.sourceLink, picker.outputFormat, picker.selectedPositions))
                        picker.close()
                }
            }
        }
    }
}
