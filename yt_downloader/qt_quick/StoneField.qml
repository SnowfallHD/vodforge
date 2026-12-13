import QtQuick
import QtQuick.Window

Item {
    id: field
    property bool focused: false
    property real surfaceOpacity: Window.window && Window.window.glassControlOpacity !== undefined
                                  ? Window.window.glassControlOpacity : 1.0
    property bool interactive: false
    property real materialWidth: width
    property real materialHeight: height
    property string accessibilityLabel: ""
    signal activated()
    implicitHeight: 48
    activeFocusOnTab: interactive
    Accessible.role: interactive ? Accessible.Button : Accessible.NoRole
    Accessible.name: accessibilityLabel
    Accessible.focusable: interactive
    Accessible.focused: activeFocus
    Accessible.onPressAction: { if (interactive && enabled) activated() }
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
        border.color: field.activeFocus ? theme.focus : theme.accent
        opacity: field.activeFocus || mouse.pressed ? 1 : mouse.containsMouse ? 0.55 : 0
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
    Keys.onReturnPressed: { if (interactive && enabled) activated() }
    Keys.onSpacePressed: { if (interactive && enabled) activated() }
}
