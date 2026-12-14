import QtQuick

StoneButton {
    id: preference
    required property string preferenceName
    label: !enabled ? "Unavailable" : selected ? "On" : "Off"
    accessibilityLabel: preferenceName + ", " + label
    customFace: enabled
    Accessible.role: Accessible.CheckBox
    Accessible.checkable: true
    Accessible.onToggleAction: Accessible.pressAction()
    Accessible.checked: selected
    Rectangle {
        visible: preference.customFace
        width: 50
        height: 23
        radius: height / 2
        anchors.centerIn: parent
        color: preference.selected ? theme.action : theme.surface_2
        border.color: preference.selected ? color : preference.hovered ? theme.muted : theme.border
        Text {
            x: preference.selected ? 7 : 24
            anchors.verticalCenter: parent.verticalCenter
            text: preference.label
            font.pixelSize: 11
            font.weight: Font.DemiBold
            color: preference.selected ? theme.primary_text : theme.muted
        }
        Rectangle {
            width: 17
            height: 17
            x: preference.selected ? parent.width - width - 3 : 3
            anchors.verticalCenter: parent.verticalCenter
            radius: width / 2
            color: preference.selected ? theme.primary_text : preference.hovered ? theme.text : theme.muted
            Behavior on x { NumberAnimation { duration: motion.menuIn; easing.type: Easing.OutCubic } }
        }
    }
    Rectangle {
        width: 58
        height: 31
        radius: height / 2
        anchors.centerIn: parent
        visible: preference.activeFocus
        border.width: 2
        border.color: theme.focus
        color: "transparent"
    }
}
