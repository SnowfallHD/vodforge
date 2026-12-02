import QtQuick
import QtQuick.Controls

Button {
    id: control
    property bool primary: false
    property bool quiet: false
    property bool reducedMotion: false
    property real fontPixels: 13
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    implicitWidth: Math.max(44, label.implicitWidth + 22)
    implicitHeight: 44
    padding: 0

    contentItem: Text {
        id: label
        text: control.text
        color: control.primary ? theme.focus_surface : theme.text
        font.pixelSize: control.fontPixels
        font.weight: control.primary ? Font.DemiBold : Font.Medium
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        transform: Translate { y: face.offset }
    }
    background: Item {
        Rectangle {
            id: face
            readonly property color faceColor: control.primary ? Qt.lighter(theme.accent, 1.18) : theme.surface_2
            property real offset: control.down ? 1 : 0
            anchors.centerIn: parent
            width: parent.width
            height: Math.min(parent.height, Math.max(32, label.implicitHeight + 10))
            radius: 8
            visible: !control.quiet || control.hovered || control.down
            color: control.hovered && control.enabled ? Qt.lighter(faceColor, 1.08) : faceColor
            border.width: 1
            border.color: control.primary ? Qt.lighter(theme.accent, 1.28) : Qt.lighter(theme.border, 1.30)
            transform: Translate { y: face.offset }
            Behavior on color { ColorAnimation { duration: control.reducedMotion ? 0 : 120 } }
            Behavior on offset { NumberAnimation { duration: control.reducedMotion ? 0 : 80 } }
        }
        Rectangle {
            anchors.centerIn: parent
            width: parent.width + 4
            height: face.height + 4
            radius: 10
            color: "transparent"
            border.color: theme.focus
            border.width: 2
            visible: control.visualFocus
        }
    }
}
