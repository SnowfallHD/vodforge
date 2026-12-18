import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

StonePopup {
    id: dialog
    objectName: "accentColorDialog"
    modal: true
    closePolicy: Popup.CloseOnEscape
    topMargin: modalTopMargin(16)
    bottomMargin: 16
    width: Math.min(472, parent.width - 32)
    height: Math.min(468, parent.height - topMargin - bottomMargin)
    x: Math.round((parent.width - width) / 2)
    y: Math.max(topMargin, Math.round((parent.height - height) / 2))
    padding: 22

    // The draft never reaches preferences until Apply. Keep hue even at
    // zero saturation, where an RGB round-trip would discard it.
    property real hue: 0
    property real saturation: 0
    property real brightness: 1
    function normalized(text) {
        const digits = text.trim().replace(/^#/, "")
        return /^[0-9a-fA-F]{6}$/.test(digits) ? "#" + digits.toLowerCase() : ""
    }
    readonly property string colorCode: normalized(hex.text)
    readonly property bool valid: !!colorCode
    readonly property var sample: bridge.previewPalette("Custom accent",
        valid ? colorCode : bridge.customAccent, bridge.lightMode)
    function readColor(code) {
        const value = parseInt(code.replace(/^#/, ""), 16)
        const color = Qt.rgba(((value >> 16) & 255) / 255, ((value >> 8) & 255) / 255, (value & 255) / 255, 1)
        if (color.hsvHue >= 0) hue = color.hsvHue
        saturation = color.hsvSaturation
        brightness = color.hsvValue
    }
    function setCode(code) {
        hex.text = code.toUpperCase()
        readColor(code)
    }
    function pick(h, s, v) {
        hue = Math.min(1, Math.max(0, h))
        saturation = Math.min(1, Math.max(0, s))
        brightness = Math.min(1, Math.max(0, v))
        hex.text = Qt.hsva(hue === 1 ? 0 : hue, saturation, brightness, 1).toString().toUpperCase()
    }
    function applyColor() {
        if (valid && bridge.setAppearance("Custom accent", colorCode)) close()
        else hex.forceActiveFocus(Qt.TabFocusReason)
    }
    onAboutToShow: {
        hue = 0
        setCode(bridge.customAccent)
    }
    onOpened: {
        hex.forceActiveFocus(Qt.TabFocusReason)
        hex.selectAll()
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: dialog.height < 425 ? 9 : 14
        Text {
            text: "Custom accent"
            color: theme.text; font.pixelSize: 21; font.bold: true
            Accessible.role: Accessible.Heading
            Accessible.name: text
        }
        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: 70
            spacing: 14
            Item {
                id: spectrum
                objectName: "accentSpectrum"
                Layout.fillWidth: true
                Layout.fillHeight: true
                activeFocusOnTab: true
                Accessible.role: Accessible.Slider
                Accessible.name: "Saturation and brightness"
                Accessible.description: "Use the left and right arrows for saturation, and up and down for brightness."
                Keys.onReturnPressed: dialog.applyColor()
                Keys.onEnterPressed: dialog.applyColor()
                Accessible.onIncreaseAction: dialog.pick(dialog.hue, dialog.saturation + 0.01, dialog.brightness)
                Accessible.onDecreaseAction: dialog.pick(dialog.hue, dialog.saturation - 0.01, dialog.brightness)
                Keys.onLeftPressed: dialog.pick(dialog.hue, dialog.saturation - 0.01, dialog.brightness)
                Keys.onRightPressed: dialog.pick(dialog.hue, dialog.saturation + 0.01, dialog.brightness)
                Keys.onUpPressed: dialog.pick(dialog.hue, dialog.saturation, dialog.brightness + 0.01)
                Keys.onDownPressed: dialog.pick(dialog.hue, dialog.saturation, dialog.brightness - 0.01)
                RoundedViewport {
                    anchors.fill: parent
                    radius: 8
                    Rectangle {
                        anchors.fill: parent
                        gradient: Gradient {
                            orientation: Gradient.Horizontal
                            GradientStop { position: 0; color: "white" }
                            GradientStop { position: 1; color: Qt.hsva(dialog.hue === 1 ? 0 : dialog.hue, 1, 1, 1) }
                        }
                    }
                    Rectangle {
                        anchors.fill: parent
                        gradient: Gradient {
                            GradientStop { position: 0; color: "transparent" }
                            GradientStop { position: 1; color: "black" }
                        }
                        border.color: spectrum.activeFocus ? theme.focus : "transparent"
                        border.width: 2
                    }
                }
                Rectangle {
                    x: dialog.saturation * parent.width - width / 2
                    y: (1 - dialog.brightness) * parent.height - height / 2
                    width: 15; height: 15; radius: 8
                    color: "transparent"
                    border.color: "#99000000"
                    Rectangle {
                        anchors.fill: parent; anchors.margins: 1
                        radius: 8; color: "transparent"; border.color: "white"; border.width: 2
                    }
                }
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.CrossCursor
                    function choose(event) {
                        dialog.pick(dialog.hue, event.x / width, 1 - event.y / height)
                    }
                    onPressed: mouse => {
                        spectrum.forceActiveFocus(Qt.MouseFocusReason)
                        choose(mouse)
                    }
                    onPositionChanged: mouse => { if (pressed) choose(mouse) }
                }
            }
            Slider {
                id: slider
                objectName: "accentHue"
                Accessible.name: "Hue"
                Keys.onReturnPressed: dialog.applyColor()
                Keys.onEnterPressed: dialog.applyColor()
                orientation: Qt.Vertical
                Layout.preferredWidth: 28
                Layout.fillHeight: true
                Layout.minimumHeight: 60
                padding: 0
                value: 1 - dialog.hue
                stepSize: 1 / 360
                onMoved: dialog.pick(1 - value, dialog.saturation, dialog.brightness)
                background: null
                Rectangle {
                    z: -1
                    anchors.centerIn: parent
                    width: 18; height: parent.height - 8; radius: 5
                    gradient: Gradient {
                        GradientStop { position: 0; color: "#ff0000" }
                        GradientStop { position: 1/6; color: "#ffff00" }
                        GradientStop { position: 2/6; color: "#00ff00" }
                        GradientStop { position: 3/6; color: "#00ffff" }
                        GradientStop { position: 4/6; color: "#0000ff" }
                        GradientStop { position: 5/6; color: "#ff00ff" }
                        GradientStop { position: 1; color: "#ff0000" }
                    }
                }
                handle: Rectangle {
                    width: 26; height: 10; radius: 4
                    x: (slider.width - width) / 2
                    y: slider.visualPosition * (slider.availableHeight - height)
                    color: "transparent"; border.width: 2
                    border.color: slider.activeFocus ? theme.focus : "white"
                    Rectangle { anchors.fill: parent; anchors.margins: 2; color: "transparent"; radius: 2; border.color: "#88000000" }
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            StoneField {
                Layout.preferredWidth: 168; Layout.preferredHeight: 44
                focused: hex.activeFocus
                Rectangle {
                    x: 13; anchors.verticalCenter: parent.verticalCenter
                    width: 21; height: 21; radius: 11
                    color: dialog.valid ? dialog.colorCode : "transparent"
                    border.color: theme.border
                }
                TextField {
                    id: hex
                    objectName: "accentInput"
                    Accessible.name: "Hex color"
                    anchors.fill: parent; anchors.leftMargin: 45; anchors.rightMargin: 10
                    selectByMouse: true
                    padding: 0; verticalAlignment: TextInput.AlignVCenter
                    color: theme.text
                    font.pixelSize: 15
                    background: Item {}
                    placeholderText: "#RRGGBB"
                    placeholderTextColor: theme.muted
                    onTextEdited: {
                        // textEdited can precede dependent property bindings.
                        const code = dialog.normalized(text)
                        if (code) dialog.readColor(code)
                    }
                    onAccepted: dialog.applyColor()
                }
            }
            Rectangle {
                objectName: "accentPreview"
                Layout.fillWidth: true; Layout.preferredHeight: 44
                radius: 9
                color: dialog.sample.bg
                border.color: dialog.sample.border
                Row {
                    anchors.centerIn: parent
                    spacing: 8
                    SceneIcon { name: "download"; width: 18; height: 18; tone: dialog.sample.accent }
                    Text { text: "Accent preview"; color: dialog.sample.accent; font.pixelSize: 15; font.bold: true }
                }
            }
        }
        Text {
            objectName: "accentHint"
            Layout.fillWidth: true; Layout.minimumWidth: 0
            text: dialog.valid ? "VODForge adjusts the shade for contrast." : "Enter six hex digits, for example #7170FF."
            font.pixelSize: 13
            color: dialog.valid ? theme.muted : theme.warning
            wrapMode: Text.WordWrap
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            StoneButton {
                objectName: "accentReset"
                label: "Reset"
                accessibilityLabel: "Reset color to default"
                Layout.preferredWidth: 90; Layout.preferredHeight: 40
                onActivated: dialog.setCode(bridge.defaultAccent)
            }
            Item { Layout.fillWidth: true }
            StoneButton {
                objectName: "accentCancel"
                label: "Cancel"
                Layout.preferredWidth: 90; Layout.preferredHeight: 40
                onActivated: dialog.close()
            }
            StoneButton {
                objectName: "accentApply"
                label: "Apply"
                primary: true
                enabled: dialog.valid
                Layout.preferredWidth: 96; Layout.preferredHeight: 40
                onActivated: dialog.applyColor()
            }
        }
    }
}
