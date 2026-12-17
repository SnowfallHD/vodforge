import QtQuick

AnchoredPopup {
    id: menu
    required property var choices
    required property string selectedValue
    signal chosen(string value)
    // Room for the longest choice in the current font, including its check.
    readonly property real longestChoice: {
        let widest = 0
        for (let i = 0; i < entries.count; i++) {
            const entry = entries.itemAt(i)
            if (entry) widest = Math.max(widest, entry.implicitWidth + entry.trailingInset)
        }
        return Math.ceil(widest) + leftPadding + rightPadding
    }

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
