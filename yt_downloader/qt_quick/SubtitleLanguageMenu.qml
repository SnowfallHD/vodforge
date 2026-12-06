import QtQuick
import QtQuick.Controls

AnchoredPopup {
    id: menu
    required property var choices
    required property string selectedCode
    required property string choicePrefix
    readonly property string selectedLabel: choices.find(choice => choice.code === selectedCode)?.label || "Off"
    signal chosen(string code)
    width: fieldWidth(270); height: Math.min(320, parent.height - 48, rowsHeight(menu.choices.length))
    PageScrollView {
        anchors.fill: parent
        clip: true
        contentWidth: availableWidth
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
        Column {
            width: parent.width
            spacing: menuMetrics.gap
            Repeater {
                model: menu.visible ? menu.choices : []
                StoneButton {
                    required property var modelData
                    objectName: menu.choicePrefix + modelData.code
                    width: parent.width; height: menuMetrics.row
                    size: "compact"
                    label: modelData.label
                    selected: menu.selectedCode === modelData.code
                    onActivated: { menu.chosen(modelData.code); menu.close() }
                }
            }
        }
    }
}
