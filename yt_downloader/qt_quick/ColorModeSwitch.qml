import QtQuick
import QtQuick.Controls.Basic as Basic

// The native switch owns toggling, drag, focus and accessibility. The moon
// is the checked end of the track, so the spoken control name stays stable.
Basic.Switch {
    id: mode
    objectName: "colorModeSwitch"
    implicitWidth: 166
    implicitHeight: 40
    padding: 0
    spacing: 10
    hoverEnabled: true
    checked: !bridge.lightMode
    Accessible.name: "Dark mode"
    Accessible.checkable: true
    text: checked ? "Dark mode" : "Light mode"
    onToggled: bridge.setLightMode(!checked)
    Keys.onLeftPressed: bridge.setLightMode(true)
    Keys.onRightPressed: bridge.setLightMode(false)
    Keys.onReturnPressed: event => { if (!event.isAutoRepeat) bridge.setLightMode(checked) }
    Keys.onEnterPressed: event => { if (!event.isAutoRepeat) bridge.setLightMode(checked) }
    HoverHandler { cursorShape: Qt.PointingHandCursor }

    contentItem: Text {
        text: mode.text
        font.pixelSize: 14
        color: theme.text
        rightPadding: mode.indicator.width + mode.spacing
        verticalAlignment: Text.AlignVCenter
        horizontalAlignment: Text.AlignRight
    }
    indicator: Rectangle {
        id: track
        x: mode.width - width
        y: (mode.height - height) / 2
        width: 76
        height: 36
        radius: height / 2
        color: theme.surface_2
        border.width: mode.visualFocus ? 2 : 1
        border.color: mode.visualFocus ? theme.focus : mode.hovered ? theme.muted : theme.border
        Rectangle {
            id: thumb
            objectName: "colorModeThumb"
            width: 28; height: width; radius: width / 2
            x: Math.max(4, Math.min(track.width - width - 4, mode.position * track.width - width / 2))
            y: 4
            color: theme.accent
            Behavior on x {
                enabled: mode.visible && !mode.down && motion.menuIn > 0
                NumberAnimation { duration: motion.menuIn; easing.type: Easing.OutCubic }
            }
        }
        Repeater {
            model: ["sun", "moon"]
            SceneIcon {
                required property int index
                required property string modelData
                width: 18; height: 18
                name: modelData
                anchors.verticalCenter: parent.verticalCenter
                x: (track.height - width) / 2 + index * (track.width - track.height)
                tone: Math.abs(x + width / 2 - thumb.x - thumb.width / 2) < thumb.radius
                      ? theme.primary_text : theme.muted
            }
        }
    }
}
