import QtQuick

StoneButton {
    id: choice
    quiet: true
    quietInset: 16
    trailingInset: 24
    pressedWhenSelected: true
    labelTone: selected ? theme.accent : theme.text
    Accessible.role: Accessible.RadioButton
    Accessible.checkable: true
    Accessible.onToggleAction: Accessible.pressAction()
    Accessible.checked: choice.selected
    Loader {
        active: choice.labelTruncated && choice.visible
        sourceComponent: LiquidToolTip {
            parent: choice
            visible: choice.hovered && !choice.pressed
            delay: 400
            text: choice.label
        }
    }
    SceneIcon {
        objectName: "outputChoiceCheck"
        visible: choice.selected
        width: 16
        height: 16
        name: "check"
        tone: theme.accent
        anchors.right: parent.right
        anchors.rightMargin: 16
        anchors.verticalCenter: parent.verticalCenter
    }
}
