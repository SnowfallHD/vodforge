import QtQuick

Item {
    id: panel
    property bool collections: false
    property string collectionKind: "collections"
    property bool filtered: false
    property bool importing: false
    signal forgeRequested()
    signal importRequested()
    signal clearRequested()
    height: message.height + 66

    Column {
        id: message
        anchors.centerIn: parent
        width: Math.min(parent.width - 20, 510)
        spacing: 14
        Rectangle {
            width: 72; height: 72; radius: 23
            anchors.horizontalCenter: parent.horizontalCenter
            color: theme.accent_surface
            SceneIcon {
                anchors.centerIn: parent
                name: panel.filtered ? "search" : "folder"
                tone: theme.accent
                width: 33; height: 33
            }
        }
        Text {
            width: parent.width
            text: panel.filtered ? "No matches" : panel.collections ? "No " + panel.collectionKind + " yet" : "Start your library"
            color: theme.text
            font.pixelSize: 26
            font.bold: true
            horizontalAlignment: Text.AlignHCenter
        }
        Text {
            width: parent.width
            text: panel.filtered ? "Try another search or clear your filters." :
                panel.collections ? (panel.collectionKind === "collections" ?
                    "Select saved media in your library to create a collection." :
                    "Save media from a source with " + (panel.collectionKind === "channels" ? "a channel" : "a playlist") + " to group it here.") :
                "Add video and audio without moving your files. Downloads from Forge appear here automatically."
            color: theme.muted
            font.pixelSize: 15
            lineHeight: 1.28
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
        }
        Item { width: 1; height: 2 }
        StoneButton {
            objectName: "libraryEmptyClearFilters"
            visible: panel.filtered
            anchors.horizontalCenter: parent.horizontalCenter
            width: 168; height: 48
            primary: true
            label: "Clear filters"
            onActivated: panel.clearRequested()
        }
        Row {
            visible: !panel.filtered
            anchors.horizontalCenter: parent.horizontalCenter
            spacing: 10
            StoneButton {
                objectName: "libraryEmptyImportMedia"
                width: 172; height: 48
                label: panel.importing ? "Importing…" : "Import media"
                sceneIcon: "folder"
                primary: true
                enabled: !panel.importing
                onActivated: panel.importRequested()
            }
            StoneButton {
                objectName: "libraryEmptyGoForge"
                width: 192; height: 48
                label: "Download a video"
                sceneIcon: "download"
                onActivated: panel.forgeRequested()
            }
        }
    }
}
