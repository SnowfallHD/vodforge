import QtQuick

Item {
    id: empty
    objectName: "watchEmptyScene"
    required property var appBridge
    signal importRequested()
    Column {
        anchors.centerIn: parent
        spacing: 13
        width: Math.min(520, parent.width - 48)
        Image {
            anchors.horizontalCenter: parent.horizontalCenter
            source: empty.visible ? "image://vodforge/watch-welcome/r" + empty.appBridge.themeRevision : ""
            width: Math.min(236, empty.height * 0.34)
            height: width * 218 / 256
            fillMode: Image.PreserveAspectFit
        }
        Text {
            objectName: "watchEmptyTitle"
            width: parent.width
            text: "Watch and listen offline"
            color: theme.text
            font.pixelSize: empty.width > 940 ? 39 : 32
            font.bold: true
            horizontalAlignment: Text.AlignHCenter
        }
        Text {
            width: parent.width
            text: "Save a video or add files from your computer. Pick up where you left off the next time you play them."
            color: theme.muted
            font.pixelSize: 16
            lineHeight: 1.3
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
        }
        Item { height: 4; width: 1 }
        Row {
            anchors.horizontalCenter: parent.horizontalCenter
            spacing: 12
            StoneButton {
                objectName: "watchEmptyGoForge"
                width: 170; height: 48
                label: "Go to Forge"
                sceneIcon: "download"
                primary: true
                onActivated: empty.appBridge.select("Forge")
            }
            StoneButton {
                objectName: "watchEmptyImportMedia"
                width: 174; height: 48
                label: empty.appBridge.importBusy ? "Importing…" : "Import media"
                sceneIcon: "folder"
                enabled: !empty.appBridge.importBusy
                onActivated: empty.importRequested()
            }
        }
        Item { height: empty.height * 0.075; width: 1 }
    }
}
