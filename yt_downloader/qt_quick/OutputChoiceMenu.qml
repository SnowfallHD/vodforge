import QtQuick

AnchoredPopup {
    id: menu
    required property var choices
    required property string selectedValue
    signal chosen(string value)
    surfaceOpacity: 0.99

    onOpened: {
        for (let i = 0; i < entries.count; i++) {
            const entry = entries.itemAt(i)
            if (entry && entry.selected) {
                entry.forceActiveFocus(Qt.PopupFocusReason)
                break
            }
        }
    }
    Column {
        width: parent.width
        spacing: menuMetrics.gap
        Repeater {
            id: entries
            model: menu.choices
            OutputChoice {
                required property var modelData
                required property int index
                readonly property string value: typeof modelData === "string" ? modelData : modelData.value
                objectName: menu.objectName + "_choice_" + index
                width: parent.width
                height: menuMetrics.row
                label: typeof modelData === "string" ? modelData : modelData.label
                size: "compact"
                selected: menu.selectedValue === value
                Keys.onUpPressed: entries.itemAt((index + entries.count - 1) % entries.count).forceActiveFocus(Qt.BacktabFocusReason)
                Keys.onDownPressed: entries.itemAt((index + 1) % entries.count).forceActiveFocus(Qt.TabFocusReason)
                onActivated: {
                    const choice = value
                    menu.close()
                    menu.chosen(choice)
                }
            }
        }
    }
}
