import QtQuick

AnchoredPopup {
    id: menu
    required property var choices
    required property string selectedValue
    signal chosen(string value)

    onVisibleChanged: if (visible) focusSelection(false)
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
                onActivated: {
                    const choice = value
                    menu.close()
                    menu.chosen(choice)
                }
            }
        }
    }
}
