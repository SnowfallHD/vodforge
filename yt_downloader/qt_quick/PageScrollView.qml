import QtQuick
import QtQuick.Controls

ScrollView {
    id: view
    // Reserve the thumb lane even when a form fits. Changing its width
    // based on line wrapping can cause the scrollbar to toggle every frame.
    property bool persistentScrollBar: false
    rightPadding: persistentScrollBar ? 12 : 0
    ScrollBar.vertical.policy: !view.persistentScrollBar ? ScrollBar.AsNeeded :
        view.contentHeight > view.availableHeight + 1 ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
    ScrollBar.vertical.palette.mid: theme.subtle
    ScrollBar.vertical.palette.dark: theme.accent

    // Fade only the clipped edge, leaving the thumb and controls alone.
    Loader {
        parent: view
        z: 2
        enabled: false
        active: view.visible && view.persistentScrollBar && view.contentHeight > view.availableHeight + 1
        x: view.leftPadding; y: view.topPadding
        width: view.availableWidth; height: view.availableHeight
        sourceComponent: Item {
            component Edge: Rectangle {
                width: parent.width; height: 10
                gradient: Gradient {
                    GradientStop { position: 0; color: theme.surface }
                    GradientStop { position: 1; color: "transparent" }
                }
            }
            Edge { visible: !view.contentItem.atYBeginning }
            Edge {
                visible: !view.contentItem.atYEnd
                anchors.bottom: parent.bottom
                rotation: 180
            }
        }
    }

    function revealFocus(item) {
        const flick = contentItem
        if (!item || !item.visible || !flick || flick.contentHeight <= flick.height) return
        let owner = item
        while (owner && owner !== flick.contentItem) owner = owner.parent
        if (!owner) return
        // A pointer press must land on the same item on release. Only
        // move a page for keyboard navigation, never under a held click.
        if (bridge && bridge.isPointerPressed()) return
        const top = item.mapToItem(flick, 0, 0).y
        const bottom = top + item.height
        const inset = Math.max(0, Math.min(10, (flick.height - item.height) / 2))
        if (top <= 0 && bottom >= flick.height) return
        const delta = top < inset ? top - inset : Math.max(0, bottom + inset - flick.height)
        if (delta) flick.contentY = Math.max(flick.originY, Math.min(flick.contentY + delta,
            flick.originY + flick.contentHeight - flick.height))
    }
    Connections {
        target: view.visible ? view.Window.window : null
        function onActiveFocusItemChanged() { view.revealFocus(target.activeFocusItem) }
    }
    // Resizing a form can move the same focused field to a new column.
    // Check once layout has placed it. Scrolling alone does not move focus.
    function revealAfterLayout() {
        if (visible && activeFocus && Window.window) revealFocus(Window.window.activeFocusItem)
    }
    onContentHeightChanged: if (persistentScrollBar && activeFocus) Qt.callLater(revealAfterLayout)
    onAvailableHeightChanged: if (persistentScrollBar && activeFocus) Qt.callLater(revealAfterLayout)
    signal wheelScrolled()
    VerticalScrollChain {
        nestedScrollView: view
        onScrolled: view.wheelScrolled()
    }
}
