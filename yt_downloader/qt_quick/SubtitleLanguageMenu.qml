import QtQuick
import QtQuick.Controls

AnchoredPopup {
    id: menu
    required property var choices
    required property string selectedCode
    required property string choicePrefix
    readonly property string selectedLabel: choices.find(choice => choice.code === selectedCode)?.label || "Off"
    signal chosen(string code)
    width: fieldWidth(270)
    height: Math.min(parent.height - 48, rowsHeight(Math.min(7, menu.choices.length)))
    function focusChoice(index) {
        const row = entries.itemAt(index)
        if (!row) return
        row.forceActiveFocus(Qt.PopupFocusReason)
        const list = scroll.contentItem
        list.contentY = Math.max(0, Math.min(row.y, Math.max(list.contentY, row.y + row.height - scroll.availableHeight)))
    }
    onOpened: focusChoice(Math.max(0, choices.findIndex(choice => choice.code === selectedCode)))
    PageScrollView {
        id: scroll
        anchors.fill: parent
        clip: true
        contentWidth: availableWidth
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
        ScrollBar.vertical.policy: menu.choices.length > 7 ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded
        Column {
            width: parent.width
            spacing: menuMetrics.gap
            Repeater {
                id: entries
                model: menu.visible ? menu.choices : []
                OutputChoice {
                    required property int index
                    Keys.onUpPressed: menu.focusChoice((index + entries.count - 1) % entries.count)
                    Keys.onDownPressed: menu.focusChoice((index + 1) % entries.count)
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
