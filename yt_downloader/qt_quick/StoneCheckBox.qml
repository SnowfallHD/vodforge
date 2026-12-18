import QtQuick
import QtQuick.Controls

CheckBox {
    id: control
    property bool singleLine: false
    spacing: 8
    padding: 0
    implicitWidth: caption.implicitWidth
    implicitHeight: Math.max(28, caption.implicitHeight)
    background: null
    indicator: SceneIcon {
        x: 0
        y: (control.height - height) / 2
        width: 20; height: 20
        name: control.checked ? "checkbox-checked" : "checkbox"
        tone: !control.enabled ? theme.muted : control.activeFocus ? theme.action : theme.icon
    }
    contentItem: Text {
        id: caption
        leftPadding: control.indicator.width + control.spacing
        textFormat: Text.PlainText
        text: control.text
        color: control.enabled ? theme.text : theme.muted
        font.family: buttonFontFamily
        font.pixelSize: 15
        verticalAlignment: Text.AlignVCenter
        wrapMode: control.singleLine ? Text.NoWrap : Text.WordWrap
        elide: control.singleLine ? Text.ElideRight : Text.ElideNone
    }
}
