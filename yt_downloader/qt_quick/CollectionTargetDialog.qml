import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

StonePopup {
    id: dialog
    objectName: "libraryCollectionTargetPopup"
    required property var appBridge
    required property var collections
    property var selectedOwners: []
    property string destination: ""
    property string editError: ""
    signal createRequested(var owners)
    x: Math.round((parent.width - width) / 2)
    y: Math.max(topMargin, Math.round((parent.height - height) / 2))
    width: Math.min(460, parent.width - 40)
    topMargin: modalTopMargin(20)
    bottomMargin: 20
    height: Math.min(body.implicitHeight + topPadding + bottomPadding, parent.height - topMargin - bottomMargin)
    padding: 18
    modal: true
    onAboutToShow: {
        destination = ""
        editError = ""
        choices.positionViewAtBeginning()
    }

    ColumnLayout {
        id: body
        anchors.fill: parent
        spacing: 12
        Text {
            text: "Choose a collection"
            color: theme.text; font.pixelSize: 21; font.bold: true
            Accessible.role: Accessible.Heading
            Accessible.name: text
        }
        Text {
            Layout.fillWidth: true
            text: !choices.count ? "Create your first collection for this selection." :
                dialog.selectedOwners.length === 1 ?
                "Choosing a new collection replaces this item’s current one." :
                dialog.selectedOwners.length + " items selected. Applying a collection replaces any previous collection for each item."
            color: theme.muted; font.pixelSize: 14
            wrapMode: Text.Wrap
        }
        ListView {
            id: choices
            objectName: "collectionTargetList"
            VerticalScrollChain { scrolledItem: choices }
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.preferredHeight: Math.max(0, Math.min(count, 6) * (menuMetrics.row + spacing) - spacing)
            visible: count > 0
            clip: true
            spacing: menuMetrics.gap
            model: dialog.collections
            highlightMoveDuration: 0
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
            delegate: OutputChoice {
                required property string modelData
                width: choices.width - (choices.count > 6 ? 12 : 0)
                height: menuMetrics.row
                size: "compact"
                label: modelData
                selected: dialog.destination === modelData
                onActivated: {
                    dialog.editError = ""
                    dialog.destination = modelData
                }
            }
        }
        Text {
            visible: dialog.editError.length > 0
            Layout.fillWidth: true
            text: dialog.editError
            color: theme.warning; font.pixelSize: 13
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
        }
        RowLayout {
            Layout.fillWidth: true
            StoneButton {
                label: "New collection…"
                size: "compact"
                primary: !choices.count
                onActivated: {
                    dialog.close()
                    dialog.createRequested(dialog.selectedOwners.slice())
                }
            }
            Item { Layout.fillWidth: true }
            StoneButton {
                label: "Cancel"; size: "compact"
                Layout.preferredWidth: 90
                onActivated: dialog.close()
            }
            StoneButton {
                objectName: "collectionTargetApply"
                visible: choices.count > 0
                enabled: !!dialog.destination && dialog.collections.includes(dialog.destination)
                primary: enabled
                label: "Apply"; size: "compact"
                accessibilityLabel: enabled ? "Apply collection " + dialog.destination : "Apply"
                Layout.preferredWidth: 90
                onActivated: {
                    if (dialog.appBridge.addToCollection(dialog.destination, dialog.selectedOwners)) dialog.close()
                    else dialog.editError = dialog.appBridge.status
                }
            }
        }
    }
}
