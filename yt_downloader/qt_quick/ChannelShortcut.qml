import QtQuick

ActionItem {
    id: shortcut
    required property var appBridge
    required property var channel
    required property bool hintsEnabled
    implicitWidth: 44
    implicitHeight: 44
    visible: !!channel.key
    accessibilityLabel: interactive ? "Open channel " + (channel.title || "") : ""
    Accessible.ignored: !interactive
    Rectangle {
        anchors.fill: parent
        radius: width / 2
        color: theme.surface_2
        border.color: shortcut.activeFocus ? theme.focus : pointer.containsMouse ? theme.accent : theme.border
        border.width: shortcut.activeFocus || pointer.containsMouse ? 2 : 1
        Text {
            anchors.centerIn: parent
            text: shortcut.channel.initial || ""
            textFormat: Text.PlainText
            font.pixelSize: 17
            font.bold: true
            color: theme.accent
        }
        ArtworkImage {
            anchors.fill: parent
            anchors.margins: 3
            inset: 0
            circular: true
            source: {
                const revision = shortcut.appBridge.artworkRevision
                return shortcut.visible && shortcut.channel.owner ?
                    shortcut.appBridge.watchChannelAvatar(shortcut.channel.owner) : ""
            }
        }
    }
    MouseArea {
        id: pointer
        enabled: shortcut.interactive
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: shortcut.activated()
    }
    LiquidToolTip {
        visible: shortcut.visible && shortcut.hintsEnabled && pointer.containsMouse && !pointer.pressed
        text: shortcut.accessibilityLabel
    }
}
