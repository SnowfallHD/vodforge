import QtQuick
import QtQuick.Controls

ToolTip {
    id: tooltip
    // A native header has no body-sized overlay for an item tooltip. Qt's
    // tooltip window keeps this informative surface outside its input aperture.
    property bool independentWindow: false
    popupType: independentWindow ? Popup.Window : Popup.Item
    // Let a pointer pass through several controls without opening each hint.
    readonly property int hoverDelay: 400
    delay: hoverDelay
    property real reveal: 0
    property bool singleLine: false
    property bool preferAbove: false
    readonly property var overlayItem: independentWindow ? null : Overlay.overlay
    readonly property var hostWindow: parent ? parent.Window.window : null
    // Optional pointer x in the parent's coordinates. When set, the tip opens
    // centered on the pointer instead of the middle of a wide parent.
    property real pointerX: NaN
    // Measured each time the tip opens. A binding to mapToItem() is evaluated
    // once, before layouts place the parent, and then never again because
    // nothing it reads changes: the tip opened hundreds of pixels away.
    property point anchorPosition: Qt.point(0, 0)
    property real openedPointerX: NaN
    function measureAnchor() {
        const origin = parent && overlayItem ? parent.mapToItem(overlayItem, 0, 0) : Qt.point(0, 0)
        if (anchorPosition.x !== origin.x || anchorPosition.y !== origin.y) anchorPosition = origin
    }
    onAboutToShow: {
        measureAnchor()
        openedPointerX = pointerX
    }
    Connections {
        // A header, scroll view or player can move while the pointer stays
        // still. Follow its layout, preserving the pointer that opened the tip.
        target: tooltip.visible && tooltip.overlayItem ? tooltip.hostWindow : null
        function onAfterAnimating() { tooltip.measureAnchor() }
    }
    readonly property real centerX: parent ? (isNaN(openedPointerX) ? parent.width / 2 : openedPointerX) : 0
    padding: 10
    margins: 12
    topMargin: overlayItem && hostWindow && hostWindow.integratedHeaderHeight
        ? hostWindow.integratedHeaderHeight + 8 : margins
    x: parent ? Math.max(margins - anchorPosition.x,
            Math.min(centerX - width / 2,
                (overlayItem ? overlayItem.width : width + margins * 2) - margins - anchorPosition.x - width)) : 0
    readonly property int anchorGap: 6
    readonly property real availableTextHeight: {
        if (!overlayItem || !parent) return Number.MAX_VALUE
        const above = anchorPosition.y - topMargin - anchorGap
        const below = overlayItem.height - margins - anchorPosition.y - parent.height - anchorGap
        return Math.max(1, Math.max(above, below) - topPadding - bottomPadding)
    }
    y: {
        if (!parent) return 0
        const below = parent.height + anchorGap
        if (!overlayItem) return below
        const above = -height - anchorGap
        const top = topMargin - anchorPosition.y
        const bottom = overlayItem.height - margins - anchorPosition.y - height
        const target = below > bottom || (preferAbove && above >= top) ? above : below
        return Math.max(top, Math.min(bottom, target))
    }
    width: Math.min(singleLine ? Number.MAX_VALUE : 420,
            overlayItem ? Math.max(1, overlayItem.width - margins * 2) : 420,
            Math.ceil(tooltipLabel.naturalWidth) + leftPadding + rightPadding)
    enter: Transition {
        NumberAnimation { target: tooltip; property: "reveal"; to: 1; duration: motion.tipIn; easing.type: Easing.OutCubic }
    }
    exit: Transition {
        NumberAnimation { target: tooltip; property: "reveal"; to: 0; duration: motion.tipOut; easing.type: Easing.OutCubic }
    }
    // A short fade keeps the label and its background together, including
    // when the pointer moves away during the first few frames.
    opacity: reveal
    background: Rectangle {
        radius: 8
        color: theme.bg
        border.color: theme.border
    }
    contentItem: Text {
        id: tooltipLabel
        objectName: "liquidTooltipLabel"
        text: tooltip.text
        textFormat: Text.PlainText
        color: theme.text
        font.pixelSize: 13
        // Bound the lines before layout. Constraining the popup's height
        // by its own elided text can cause a binding loop on long titles.
        FontMetrics { id: metrics; font: tooltipLabel.font }
        // advanceWidth() does not subscribe a binding to font changes.
        // Wait for the pixel font above before measuring static labels.
        readonly property real naturalWidth: metrics.font.pixelSize > 0
            ? text.split("\n").reduce((widest, line) => Math.max(widest, metrics.advanceWidth(line)), 0)
            : 0
        maximumLineCount: tooltip.singleLine ? 1 :
            Math.max(1, Math.min(12, Math.floor(tooltip.availableTextHeight / Math.ceil(metrics.height))))
        wrapMode: tooltip.singleLine ? Text.NoWrap : Text.Wrap
        elide: Text.ElideRight
        clip: true
    }
}
