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
    PageScrollView {
        id: languageList
        anchors.fill: parent
        clip: true
        contentWidth: availableWidth
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
        ScrollBar.vertical.policy: menu.choices.length > 7 ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded
        Column {
            width: parent.width
            spacing: menuMetrics.gap
            onPositioningComplete: if (menu.visible) Qt.callLater(languageList.revealAfterLayout)
            Repeater {
                model: menu.visible ? menu.choices : []
                // The language rows are created lazily on each open. Select
                // once they exist, before the user can move to another row.
                onCountChanged: if (count && menu.visible) menu.focusSelection(true)
                OutputChoice {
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
