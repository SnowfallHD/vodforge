import QtQuick

StoneButton {
    id: control
    property bool reducedMotion: false
    property real fontPixels: 13
    property bool trailingIcon: false
    property bool reverseIcon: false
    property real iconSize: 14
    customFace: true
    implicitWidth: Math.max(44, contents.implicitWidth + 22)
    implicitHeight: 44

    Rectangle {
        id: face
        readonly property color faceColor: control.primary ? theme.accent : theme.surface_2
        property real offset: control.pressed ? 1 : 0
        anchors.centerIn: parent
        width: parent.width
        height: Math.min(parent.height, Math.max(32, caption.implicitHeight + 10))
        radius: 8
        visible: !control.quiet || control.hovered || control.pressed
        color: control.hovered && control.enabled ? (control.primary ? Qt.lighter(faceColor, 1.08) : theme.accent_surface) : faceColor
        border.width: 1
        border.color: control.primary ? Qt.lighter(theme.accent, 1.12) : theme.border
        transform: Translate { y: face.offset }
        Behavior on color { ColorAnimation { duration: control.reducedMotion ? 0 : 120 } }
        Behavior on offset { NumberAnimation { duration: control.reducedMotion ? 0 : 80 } }
    }
    Row {
        id: contents
        anchors.centerIn: parent
        spacing: 5
        layoutDirection: control.trailingIcon ? Qt.RightToLeft : Qt.LeftToRight
        transform: Translate { y: face.offset }
        SceneIcon {
            visible: !!name
            name: control.sceneIcon
            tone: caption.color
            anchors.verticalCenter: parent.verticalCenter
            rotation: control.reverseIcon ? 180 : 0
            width: control.iconSize; height: control.iconSize
        }
        Text {
            id: caption
            anchors.verticalCenter: parent.verticalCenter
            visible: !!text
            text: control.label
            color: control.primary ? theme.primary_text : theme.text
            font.pixelSize: control.fontPixels
            font.weight: control.primary ? Font.DemiBold : Font.Medium
        }
    }
    Rectangle {
        anchors.centerIn: parent
        width: parent.width + 4
        height: face.height + 4
        radius: 10
        color: "transparent"
        border.color: theme.focus
        border.width: 2
        visible: control.activeFocus
    }
}
