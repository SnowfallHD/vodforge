import QtQuick
import QtQuick.Window

Item {
    id: control
    property string label: ""
    property string accessibilityLabel: label
    property string icon: ""
    property string sceneIcon: ""
    property color sceneIconTone: control.primary ? theme.primary_text : control.emphasized ? theme.action : theme.icon
    property bool selected: false
    property bool pressedWhenSelected: false
    property int labelFontWeight: control.primary || control.selected ? Font.DemiBold : Font.Normal
    property color labelTone: control.primary ? theme.primary_text : control.selected ? theme.accent : control.emphasized ? theme.action :
        control.quiet && !control.hovered && !control.activeFocus ? theme.muted : theme.text
    property bool emphasized: false
    // Keep the primary fill legible even with translucent secondary controls.
    property bool primary: false
    property bool flat: false
    property bool transientMaterial: true
    property bool hoverMaterial: true
    // Keyboard focus can remain distinct from a latched selected material.
    property bool persistentMaterial: true
    property bool deepHover: false
    property bool interactive: true
    property bool doubleActivationEnabled: false
    property bool quiet: false
    property int quietInset: 8
    property int trailingInset: 0
    // An illustrated control can supply its face and keep the shared input and accessibility behavior.
    property bool customFace: false
    property string size: "default"
    readonly property bool overflowGlyph: !icon.length && !sceneIcon.length &&
            ["⋯", "⋮", "…"].indexOf(label) >= 0
    readonly property bool hovered: mouse.containsMouse
    readonly property bool labelTruncated: caption.truncated
    readonly property bool pressed: mouse.pressed
    readonly property bool activeFace: (hoverMaterial && hovered) ||
            (persistentMaterial && (activeFocus || selected)) || (pressedWhenSelected && selected)
    // Artwork cards keep their content inside the same inset face in every state.
    readonly property int artworkFaceInset: 7 + (activeFace && transientMaterial ? 2 : 0)
    signal activated()
    signal doubleActivated()
    implicitWidth: Math.max(2 * buttonMetrics[size].horizontalPadding + caption.implicitWidth
                            + ((icon.length || sceneIcon.length) ? buttonMetrics[size].iconPixels + (label.length ? 8 : 0) : 0), 44)
    implicitHeight: buttonMetrics[size].height
    opacity: control.enabled ? 1 : 0.5
    activeFocusOnTab: control.interactive && control.enabled
    Accessible.role: control.interactive ? Accessible.Button : Accessible.StaticText
    Accessible.name: control.accessibilityLabel
    Accessible.ignored: !control.interactive && control.accessibilityLabel.length === 0
    Accessible.focusable: control.interactive && control.enabled
    Accessible.focused: control.activeFocus
    Accessible.selected: control.selected
    Accessible.onPressAction: {
        if (control.interactive && control.enabled) control.activated()
    }

    BorderImage {
        // All bevel and shadow detail is inside the outer 32 pixels. Share one
        // raster across larger cards and stretch only its uniform centre.
        readonly property int faceWidth: Math.min(65, Math.max(1, Math.round(control.width)))
        readonly property int faceHeight: Math.min(65, Math.max(1, Math.round(control.height)))
        border.left: faceWidth === 65 ? 32 : 0
        border.right: border.left
        border.top: faceHeight === 65 ? 32 : 0
        border.bottom: border.top
        opacity: control.primary ? 1 : Window.window && Window.window.glassControlOpacity !== undefined
                 ? Window.window.glassControlOpacity : 1.0
        property string presentationRole: "control"
        anchors.fill: parent
        visible: !control.customFace && (!(control.quiet || control.flat) || mouse.pressed || mouse.containsMouse || control.activeFocus || (control.pressedWhenSelected && control.selected))
        source: control.customFace || !bridge ? "" : "image://vodforge/button/" + faceWidth
                + "/" + faceHeight + "/"
                + (!control.transientMaterial || !control.enabled ? "normal" : mouse.pressed || (control.pressedWhenSelected && control.selected) ? "pressed" : (control.activeFace ? (control.deepHover ? "pressed" : "hover") : "normal"))
                + "/" + (!control.primary && control.emphasized ? "1" : "0")
                + (control.primary ? "/primary" : "")
                + "/r" + bridge.themeRevision
        cache: true
        smooth: true
    }
    Rectangle {
        objectName: "stoneKeyboardFocusRing"
        anchors.fill: parent
        anchors.margins: 2
        radius: 9
        color: "transparent"
        border.width: 2
        border.color: theme.focus
        visible: !control.customFace && control.activeFocus
    }
    Row {
        visible: !control.customFace
        anchors.centerIn: control.quiet ? undefined : parent
        anchors.left: control.quiet ? parent.left : undefined
        anchors.leftMargin: control.quiet ? control.quietInset : 0
        anchors.verticalCenter: parent.verticalCenter
        spacing: 8
        Image {
            objectName: "stoneButtonIcon"
            property string presentationRole: "control"
            visible: control.icon.length > 0
            width: visible ? buttonMetrics[control.size].iconPixels : 0
            height: buttonMetrics[control.size].iconPixels
            source: control.icon
            fillMode: Image.PreserveAspectFit
            smooth: true
        }
        SceneIcon {
            property string presentationRole: "control"
            visible: control.sceneIcon.length > 0
            width: visible ? buttonMetrics[control.size].iconPixels : 0
            height: width
            name: control.sceneIcon
            tone: control.sceneIconTone
        }
        Text {
            id: caption
            objectName: "stoneButtonCaption"
            visible: control.label.length > 0 && !control.overflowGlyph
            text: control.label
            textFormat: Text.PlainText
            readonly property real availableWidth: Math.max(0, control.width - control.trailingInset
                    - ((control.icon.length || control.sceneIcon.length) ? buttonMetrics[control.size].iconPixels + (control.label.length ? 8 : 0) : 0))
            readonly property real sidePadding: control.quiet ? control.quietInset : Math.min(
                    buttonMetrics[control.size].horizontalPadding,
                    Math.max(8, (availableWidth - implicitWidth) / 2))
            width: Math.min(implicitWidth, Math.max(0, availableWidth - 2 * sidePadding))
            elide: Text.ElideRight
            color: control.labelTone
            font.family: buttonFontFamily
            font.pixelSize: buttonMetrics[control.size].fontPixels
            font.weight: control.labelFontWeight
            anchors.verticalCenter: parent.verticalCenter
        }
    }
    // Overflow punctuation has font-dependent bearings and baseline placement.
    // Draw the shared symbol around the face centre, independent of text metrics.
    Item {
        id: overflowDots
        objectName: "stoneButtonOverflowGlyph"
        visible: !control.customFace && control.overflowGlyph
        anchors.fill: parent
        readonly property real span: buttonMetrics[control.size].fontPixels
        readonly property real diameter: Math.max(2, span * 0.15)
        readonly property bool vertical: control.label === "⋮"
        Repeater {
            model: 3
            Rectangle {
                required property int index
                width: overflowDots.diameter
                height: width
                radius: width / 2
                antialiasing: true
                x: overflowDots.width / 2 - width / 2 +
                   (overflowDots.vertical ? 0 : (index - 1) * overflowDots.span * 0.26)
                y: overflowDots.height / 2 - height / 2 +
                   (overflowDots.vertical ? (index - 1) * overflowDots.span * 0.26 : 0)
                color: caption.color
            }
        }
    }
    MouseArea {
        id: mouse
        anchors.fill: parent
        hoverEnabled: true
        enabled: control.interactive && control.enabled
        cursorShape: Qt.PointingHandCursor
        onClicked: control.activated()
    }
    Connections {
        // Qt suppresses the second click whenever doubleClicked is connected,
        // even if that handler rejects it. Connect only for a distinct action.
        target: control.doubleActivationEnabled ? mouse : null
        function onDoubleClicked(event) { control.doubleActivated() }
    }
    Keys.onReturnPressed: { if (control.interactive && control.enabled) control.activated() }
    Keys.onSpacePressed: { if (control.interactive && control.enabled) control.activated() }
}
