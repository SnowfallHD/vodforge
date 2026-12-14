import QtQuick
import QtQuick.Window

ActionItem {
    id: field
    property bool focused: false
    property bool hovered: mouse.containsMouse
    property real surfaceOpacity: Window.window && Window.window.glassControlOpacity !== undefined
                                  ? Window.window.glassControlOpacity : 1.0
    interactive: false
    property real materialWidth: width
    property real materialHeight: height
    implicitHeight: 48
    Image {
        opacity: field.surfaceOpacity
        property string presentationRole: "control"
        anchors.fill: parent
        // Hidden scenes retain their fields; admit material work only when visible.
        source: visible ? ("image://vodforge/field/" + Math.max(1, Math.round(field.materialWidth))
                + "/" + Math.max(1, Math.round(field.materialHeight))
                + "/" + (field.focused ? "focus" : "normal") + "/r" + bridge.themeRevision) : ""
        fillMode: Image.Stretch
        cache: true
        smooth: true
    }
    // Some interactive wells (including cover artwork) paint over the
    // entire field. Keep their keyboard and pointer feedback above it.
    Rectangle {
        objectName: "fieldInteractionOutline"
        z: 1
        anchors.fill: parent
        anchors.margins: 1
        radius: 9
        color: "transparent"
        visible: field.interactive && field.enabled
        border.width: field.activeFocus || mouse.pressed ? 2 : 1
        border.color: field.activeFocus && !field.keyPressed ? theme.focus : theme.accent
        opacity: field.activeFocus || mouse.pressed ? 1 : field.hovered ? 0.55 : 0
        Behavior on opacity {
            enabled: !field.activeFocus && !mouse.pressed
            NumberAnimation { duration: motion.fade; easing.type: Easing.OutCubic }
        }
    }
    MouseArea {
        id: mouse
        anchors.fill: parent
        hoverEnabled: field.interactive
        enabled: field.interactive
        cursorShape: Qt.PointingHandCursor
        onClicked: field.activated()
    }
}
