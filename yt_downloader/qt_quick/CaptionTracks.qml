import QtQuick
import QtQuick.Controls

AnchoredPopup {
    id: menu
    property var tracks: []
    property int selectedIndex: -1
    property int playbackGeneration: -1
    onPlaybackGenerationChanged: if (visible) close()
    signal trackRequested(int index)
    onVisibleChanged: if (visible) focusSelection(true)
    preferAbove: true
    alignRight: true
    width: Math.min(245, parent.width - 24)
    height: Math.min(250, Math.max(0, parent.height - chromeHeight - edgeMargin * 2),
                     captionChoices.implicitHeight + topPadding + bottomPadding)
    PageScrollView {
        anchors.fill: parent
        clip: true
        contentWidth: menu.availableWidth
        contentHeight: captionChoices.implicitHeight
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
        Column {
            id: captionChoices
            width: menu.availableWidth
            spacing: menuMetrics.gap
            StoneButton {
                width: parent.width; height: menuMetrics.row
                size: "compact"
                label: "Off"
                selected: menu.selectedIndex < 0
                onActivated: { menu.trackRequested(-1); menu.close() }
            }
            Text {
                visible: menu.tracks.length === 0
                width: parent.width; height: visible ? 24 : 0
                text: "No translated subtitles saved"
                color: theme.muted
                font.pixelSize: 13
            }
            Repeater {
                model: menu.tracks
                StoneButton {
                    required property var modelData
                    objectName: menu.objectName + "_track_" + modelData.index
                    width: parent.width; height: menuMetrics.row
                    size: "compact"
                    label: modelData.label
                    selected: menu.selectedIndex === modelData.index
                    onActivated: { menu.trackRequested(modelData.index); menu.close() }
                }
            }
        }
    }
}
