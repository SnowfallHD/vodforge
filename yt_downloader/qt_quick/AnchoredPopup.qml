import QtQuick
import QtQuick.Controls
import QtQuick.Window

StonePopup {
    id: popup
    liquidMotion: true
    // Menus share one inset; a menu sizes to its rows unless it sets a height.
    padding: menuMetrics.padding
    property Item anchorItem
    property Item scrollViewport
    property bool preferAbove: false
    property bool alignRight: false
    property bool openRight: false
    property int overlap: 3
    // A right-click menu opens at the pointer: a point in anchorItem's
    // coordinates. Null for menus opened from a button.
    property var anchorPoint: null
    // Distance kept from the window edge.
    property int edgeMargin: 8

    // Keep navigation local to the focused menu. Virtualized lists (like
    // All runs) own their own current index, identity and scrolling.
    readonly property Item menuGroup: contentChildren.length === 1 && !(contentChildren[0] instanceof StoneButton)
        ? contentChildren[0] : contentItem
    readonly property Item menuFlickable: menuGroup instanceof PageScrollView ? menuGroup.contentItem : null
    readonly property Item menuRows: menuFlickable && menuGroup.contentChildren.length ? menuGroup.contentChildren[0] : menuGroup
    function availableActions() {
        const buttons = []
        if (!menuRows || menuRows instanceof ListView) return buttons
        for (const child of menuRows.children) {
            if (child instanceof StoneButton && child.visible && child.enabled && child.activeFocusOnTab)
                buttons.push(child)
        }
        return buttons
    }
    function focusSelection(fallback) {
        const buttons = availableActions()
        const row = buttons.find(action => action.selected) || (fallback && buttons[0])
        if (row) row.forceActiveFocus(Qt.PopupFocusReason)
    }
    function navigate(key) {
        const buttons = availableActions()
        if (!buttons.length) return
        const index = buttons.findIndex(action => action.activeFocus)
        const last = buttons.length - 1
        let target
        if (key === "Down") target = index === last ? 0 : index + 1
        else if (key === "Up") target = index <= 0 ? last : index - 1
        else target = key === "Home" ? 0 : last
        buttons[target].forceActiveFocus(key === "Up" ? Qt.BacktabFocusReason : Qt.TabFocusReason)
    }
    Instantiator {
        active: popup.visible && popup.activeFocus && !popup.exitInProgress &&
                !!popup.menuGroup && !(popup.menuGroup instanceof ListView)
        model: ["Down", "Up", "Home", "End"]
        delegate: Shortcut {
            required property string modelData
            sequence: modelData
            onActivated: popup.navigate(modelData)
        }
    }
    Connections {
        target: popup.visible && popup.menuFlickable && popup.parent ? popup.parent.Window.window : null
        function onActiveFocusItemChanged() {
            const row = target.activeFocusItem
            if (!row || !popup.menuFlickable || row.parent !== popup.menuRows) return
            const top = row.mapToItem(popup.menuFlickable.contentItem, 0, 0).y
            const bottom = top + row.height
            popup.menuFlickable.contentY = Math.max(0, Math.min(top, Math.max(popup.menuFlickable.contentY, bottom - popup.menuFlickable.height)))
        }
    }

    // A value dropdown (a field showing its current choice) is at least as
    // wide as that field; action menus keep their own width.
    function fieldWidth(minimum) {
        return Math.max(minimum, anchorItem ? anchorItem.width : 0)
    }

    // Exact height of a scrolling list of `count` standard menu rows.
    function rowsHeight(count) {
        return Math.max(0, count * menuMetrics.row + (count - 1) * menuMetrics.gap)
               + topPadding + bottomPadding
    }

    // Snap to the display's pixel grid: crisp edges, and on a Retina screen
    // within a quarter point of a card that sits at a fractional position.
    function snap(value) {
        const ratio = parent && parent.Screen.devicePixelRatio > 0 ? parent.Screen.devicePixelRatio : 1
        return Math.round(value * ratio) / ratio
    }

    function revealFrom(atX, atY, sideways = false) {
        growSideways = sideways
        const u = Math.max(0, Math.min(1, (atX - x) / Math.max(width, 1)))
        const v = Math.max(0, Math.min(1, (atY - y) / Math.max(height, 1)))
        if (revealOrigin.x !== u || revealOrigin.y !== v) revealOrigin = Qt.point(u, v)
    }

    function reposition(beforeShow = false) {
        if ((!visible && !beforeShow) || !parent) return
        if (!anchorItem) {
            if (triggerItem || scrollViewport) close()
            return
        }
        let owner = anchorItem
        while (owner) {
            if (!owner.visible) {
                close()
                return
            }
            owner = owner.parent
        }
        if (scrollViewport) {
            const inView = anchorItem.mapToItem(scrollViewport, 0, 0)
            if (inView.y + anchorItem.height <= 0 || inView.y >= scrollViewport.height ||
                    inView.x + anchorItem.width <= 0 || inView.x >= scrollViewport.width) {
                close()
                return
            }
        }
        const point = anchorItem.mapToItem(parent, 0, 0)
        // Limits: inside the parent, and a margin inside the window, so a
        // popup never touches the window edge but stays flush with a parent
        // edge that lies inside the window.
        const root = parent.Window.window ? parent.Window.window.contentItem : null
        const origin = root ? parent.mapFromItem(root, 0, 0) : Qt.point(0, 0)
        const minX = Math.max(0, root ? origin.x + edgeMargin : 0)
        const maxX = Math.min(parent.width, root ? origin.x + root.width - edgeMargin : parent.width)
        const minY = Math.max(0, root ? origin.y + chromeHeight + edgeMargin : 0)
        const maxY = Math.min(parent.height, root ? origin.y + root.height - edgeMargin : parent.height)
        if (anchorPoint) {
            // Like a native context menu: below and to the right of the
            // pointer, flipped to the other side where there is no room.
            const at = anchorItem.mapToItem(parent, anchorPoint.x, anchorPoint.y)
            const right = at.x + width <= maxX
            const down = at.y + height <= maxY
            growUp = !down
            x = snap(Math.max(minX, Math.min(maxX - width, right ? at.x : at.x - width)))
            y = snap(Math.max(minY, Math.min(maxY - height, down ? at.y : at.y - height)))
            revealFrom(at.x, at.y)
            return
        }
        const below = point.y + anchorItem.height - overlap
        const above = point.y - height + overlap
        const fitsAbove = above >= minY
        const fitsBelow = below + height <= maxY
        // A submenu should meet the side of its row, including when the
        // only space for it is to the left. Keep tall menus off the trigger
        // too, so another click on the same button can still dismiss them.
        const rightX = point.x + anchorItem.width - overlap
        const leftX = point.x - width + overlap
        const fitsRight = rightX + width <= maxX
        const fitsLeft = leftX >= minX
        if ((openRight || (!fitsAbove && !fitsBelow)) && (fitsLeft || fitsRight)) {
            growUp = point.y + height > maxY
            x = snap(fitsRight ? rightX : leftX)
            y = snap(Math.max(minY, Math.min(maxY - height, point.y - topPadding)))
            revealFrom(fitsRight ? x : x + width, point.y + anchorItem.height / 2, true)
            return
        }
        const useAbove = (preferAbove && fitsAbove) || (!fitsBelow && fitsAbove)
        growUp = useAbove
        const preferredX = alignRight ? point.x + anchorItem.width - width : point.x
        // A popup wider than the space left starts at the left limit.
        x = snap(Math.max(minX, Math.min(maxX - width, preferredX)))
        y = snap(Math.max(minY, Math.min(maxY - height, useAbove ? above : below)))
        revealFrom(point.x + anchorItem.width / 2, useAbove ? y + height : y)
    }
    onAboutToShow: reposition(true)
    onOpened: reposition()
    onAnchorItemChanged: reposition()
    onWidthChanged: reposition()
    onHeightChanged: reposition()
    Connections {
        target: popup.scrollViewport ? popup.scrollViewport.contentItem : null
        function onContentXChanged() { popup.reposition() }
        function onContentYChanged() { popup.reposition() }
    }
    Connections {
        target: popup.anchorItem
        function onXChanged() { popup.reposition() }
        function onYChanged() { popup.reposition() }
        function onVisibleChanged() { popup.reposition() }
    }
    // A parent can move without changing the trigger's local coordinates.
    // Follow the rendered frames instead of polling at idle or lagging a
    // resize by a tenth of a second.
    Connections {
        target: popup.visible && popup.parent ? popup.parent.Window.window : null
        function onAfterAnimating() { popup.reposition() }
    }
}
