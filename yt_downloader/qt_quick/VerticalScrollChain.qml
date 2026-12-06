import QtQuick

WheelHandler {
    id: handler
    property var nestedScrollView
    property var scrolledItem: nestedScrollView ? nestedScrollView.contentItem : null
    property var horizontalView: null
    signal scrolled(bool horizontal)
    target: null
    acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad

    function travel(wheel, horizontal, extent) {
        // Keep both axes in the same units, including momentum and fractional notches.
        if (wheel.pixelDelta.x || wheel.pixelDelta.y)
            return horizontal ? wheel.pixelDelta.x : wheel.pixelDelta.y
        const angle = horizontal ? wheel.angleDelta.x : wheel.angleDelta.y
        const lines = Qt.styleHints.wheelScrollLines
        return angle / 120 * (lines < 0 || lines === 0x7fffffff ? extent : lines * 24)
    }
    function move(view, delta, horizontal) {
        const origin = horizontal ? view.originX : view.originY
        const extent = horizontal ? view.contentWidth - view.width : view.contentHeight - view.height
        const before = horizontal ? view.contentX : view.contentY
        const after = Math.max(origin, Math.min(origin + Math.max(0, extent), before - delta))
        if (horizontal) view.contentX = after
        else view.contentY = after
        return after !== before
    }
    function routeWheel(wheel) {
        if (!scrolledItem) {
            wheel.accepted = false
            return
        }
        const rail = horizontalView ? horizontalView.contentItem : null
        const dx = travel(wheel, true, rail ? rail.width : scrolledItem.width)
        const dy = travel(wheel, false, scrolledItem.height)
        if (dy && Math.abs(dy) >= Math.abs(dx) * 0.2) {
            let view = scrolledItem
            if (view.contentHeight <= view.height && !rail) {
                // A field that fits gives its nearest overflowing ancestor the event.
                move(view, 0, false)
                view = view.parent
                while (view && !(typeof view.originY === "number" && view.contentHeight > view.height))
                    view = view.parent
            }
            if (view && move(view, dy, false)) scrolled(false)
        } else if (dx && rail) {
            if (move(rail, dx, true)) scrolled(true)
        } else {
            // A disabled wheel preference must not fall through to native acceleration.
            wheel.accepted = !wheel.pixelDelta.x && !wheel.pixelDelta.y &&
                             Qt.styleHints.wheelScrollLines === 0
            return
        }
        // Overflowing inner fields own both edges. A delta is delivered exactly once.
        wheel.accepted = true
    }
    onWheel: function(wheel) {
        if (!wheel.pixelDelta.y && !wheel.angleDelta.y) wheel.accepted = false
        else routeWheel(wheel)
    }
}
