import QtQuick

VerticalScrollChain {
    id: handler
    property var verticalView
    nestedScrollView: verticalView
    // A vertical WheelHandler does not receive pure horizontal input.
    property WheelHandler horizontalHandler: WheelHandler {
        parent: handler.parent
        target: null
        orientation: Qt.Horizontal
        acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
        onWheel: function(wheel) {
            if (wheel.pixelDelta.y || wheel.angleDelta.y) wheel.accepted = false
            else handler.routeWheel(wheel)
        }
    }
}
