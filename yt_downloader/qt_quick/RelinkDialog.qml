import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

StonePopup {
    id: dialog
    objectName: "relinkPopup"
    readonly property var info: bridge.relinkInfo
    readonly property bool folder: !!info.fromFolder
    readonly property bool committing: info.phase === "working"
    readonly property bool pending: info.phase === "checking" || info.phase === "preview"
    parent: Overlay.overlay
    anchors.centerIn: parent
    width: Math.min(folder ? 720 : 560, parent.width - 40)
    topMargin: modalTopMargin(20)
    bottomMargin: 20
    height: Math.min(folder ? 580 : 320, parent.height - topMargin - bottomMargin)
    padding: 22
    surfaceOpacity: 1
    modal: true
    closePolicy: committing ? Popup.NoAutoClose : Popup.CloseOnEscape
    onClosed: {
        if (pending) bridge.cancelRelink()
    }

    component PathLabel: Text {
        required property string path
        text: path
        textFormat: Text.PlainText
        elide: Text.ElideMiddle
        color: theme.muted
        font.pixelSize: 14
        Layout.fillWidth: true
        HoverHandler { id: locationHover }
        LiquidToolTip { visible: locationHover.hovered && parent.truncated; text: parent.path }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 14
        Text {
            text: dialog.folder ? "Review moved files" : "Update saved file location"
            color: theme.text
            font.pixelSize: 23
            font.bold: true
            Layout.fillWidth: true
        }
        GridLayout {
            columns: 2
            columnSpacing: 12
            rowSpacing: 7
            Layout.fillWidth: true
            Text {
                visible: dialog.folder
                text: "From"
                color: theme.text
                font.pixelSize: 14
                font.weight: Font.Medium
            }
            PathLabel { visible: dialog.folder; path: dialog.info.fromFolder }
            Text {
                text: dialog.folder ? "To" : "Chosen file"
                color: theme.text
                font.pixelSize: 14
                font.weight: Font.Medium
            }
            PathLabel { path: dialog.info.destination }
        }
        Text {
            objectName: "relinkSummary"
            text: dialog.info.status
            textFormat: Text.PlainText
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: ["error", "stale", "timed_out"].includes(dialog.info.phase) ? theme.warning : theme.text
            font.pixelSize: 16
        }
        Rectangle { visible: dialog.folder; Layout.fillWidth: true; implicitHeight: 1; color: theme.muted; opacity: 0.2 }
        BusyIndicator {
            running: dialog.visible && (dialog.info.phase === "checking" || dialog.committing)
            visible: running
            Layout.alignment: Qt.AlignHCenter
            Layout.preferredHeight: 32
            Layout.preferredWidth: 32
        }
        ListView {
            id: locations
            objectName: "relinkFiles"
            Layout.fillWidth: true
            Layout.fillHeight: true
            model: dialog.info.files
            clip: true
            spacing: 4
            ScrollBar.vertical: ScrollBar {}
            VerticalScrollChain { scrolledItem: locations }
            delegate: RowLayout {
                id: file
                required property var modelData
                width: locations.width - 14
                height: 38
                spacing: 14
                PathLabel { path: file.modelData.name; color: theme.text; font.pixelSize: 15 }
                Text {
                    text: file.modelData.label
                    color: file.modelData.matched ? theme.success : theme.warning
                    font.pixelSize: 14
                    font.weight: Font.Medium
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            StoneButton {
                objectName: "acceptRelink"
                visible: dialog.info.eligible
                label: dialog.folder ? "Update " + dialog.info.ready + (dialog.info.ready === 1 ? " location" : " locations") :
                                         "Update location"
                primary: true
                onActivated: bridge.acceptRelink()
            }
            Item { Layout.fillWidth: true }
            StoneButton {
                objectName: "closeRelink"
                label: dialog.committing ? "Stop pending update" : dialog.pending ? "Cancel" : "Done"
                onActivated: {
                    if (dialog.committing) bridge.cancelRelink()
                    else dialog.close()
                }
            }
        }
    }
}
