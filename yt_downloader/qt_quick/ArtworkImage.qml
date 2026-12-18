import QtQuick
import QtQuick.Controls

Item {
    id: artwork
    property url source: ""
    // Avatar assets arrive as transparent circular PNGs from QtArtwork.
    // Only settled geometry admits a derived image; continuous resizing retains
    // the last ready reduction. The provider performs decoding off the UI thread.
    readonly property var reductions: typeof thumbnailReductions === "undefined" ? null : thumbnailReductions
    property int reductionRequest: 0
    property alias adoptedSource: prepared.source
    readonly property int cornerRadius: 7
    readonly property bool preparedReady: !circular && prepared.status === Image.Ready
    readonly property url presentedSource: preparedReady ? adoptedSource : source
    function cancelReduction() {
        if (reductionRequest && reductions) reductions.cancel(reductionRequest)
        reductionRequest = 0
    }
    function scheduleReduction() {
        cancelReduction()
        reductionDebounce.restart()
    }
    Component.onDestruction: cancelReduction()
    Connections {
        target: artwork.reductions
        enabled: artwork.reductionRequest !== 0
        function onReady(token, url) {
            if (token !== artwork.reductionRequest) return
            artwork.reductionRequest = 0
            if (url != "") artwork.adoptedSource = url
        }
    }
    onWidthChanged: scheduleReduction()
    onHeightChanged: scheduleReduction()
    onCoverChanged: scheduleReduction()
    onInsetChanged: scheduleReduction()
    onCircularChanged: {
        adoptedSource = ""
        scheduleReduction()
    }
    property real artworkDpr: Screen.devicePixelRatio
    onArtworkDprChanged: scheduleReduction()
    Timer {
        id: reductionDebounce
        interval: 80
        onTriggered: {
            if (artwork.circular || !artwork.hasArtwork || !artwork.reductions) return
            const w = Math.max(1, Math.round((artwork.width - 2 * artwork.inset) * artwork.artworkDpr))
            const h = Math.max(1, Math.round((artwork.height - 2 * artwork.inset) * artwork.artworkDpr))
            artwork.reductionRequest = artwork.reductions.request(
                artwork.source, w, h, artwork.cover, artwork.cornerRadius * artwork.artworkDpr)
        }
    }
    property bool circular: false
    property bool cover: false
    property bool pending: false
    property int inset: 4
    readonly property bool hasArtwork: source.toString().length > 0
    readonly property bool waitingForPaint: hasArtwork &&
        (picture.status === Image.Loading ||
         (picture.status === Image.Ready && !circular && !roundedPicture.paintedReady))
    property bool showDelayedLoading: false
    visible: hasArtwork || pending
    onPendingChanged: { showDelayedLoading = false }
    onSourceChanged: {
        showDelayedLoading = false
        adoptedSource = ""
        scheduleReduction()
    }
    Timer {
        interval: 300
        running: artwork.pending || artwork.waitingForPaint
        repeat: false
        onTriggered: artwork.showDelayedLoading = true
    }
    BusyIndicator {
        objectName: "delayedArtworkSpinner"
        anchors.centerIn: parent
        width: 28
        height: 28
        visible: artwork.showDelayedLoading && (artwork.pending || artwork.waitingForPaint)
        running: visible
        z: 2
    }

    // The prepared image is already clipped. Its source is read once, on
    // this thread, while the provider is handing over the finished pixels.
    Image {
        id: prepared
        objectName: "preparedArtwork"
        anchors.fill: parent
        anchors.margins: artwork.inset
        visible: artwork.preparedReady
        asynchronous: false
        cache: false
        fillMode: artwork.cover ? Image.PreserveAspectCrop : Image.PreserveAspectFit
        smooth: true
    }
    Image {
        id: picture
        anchors.fill: prepared
        // Original files paint immediately, including when no reduction is
        // available. Keep them until the new image has actually been adopted.
        visible: !artwork.preparedReady
        source: artwork.preparedReady ? "" : artwork.source
        asynchronous: true
        cache: false
        fillMode: artwork.cover ? Image.PreserveAspectCrop : Image.PreserveAspectFit
        smooth: true
        opacity: artwork.circular ? 1 : 0
        readonly property bool presentationPaintedReady: artwork.circular || roundedPicture.paintedReady
        onStatusChanged: roundedPicture.requestPaint()
    }
    Canvas {
        id: roundedPicture
        anchors.fill: picture
        visible: !artwork.circular && !artwork.preparedReady
        property bool paintedReady: false
        opacity: paintedReady ? 1 : 0
        property url localSource: visible && artwork.hasArtwork ? artwork.source : ""
        property url loadedSource: ""
        function releaseImage() {
            if (loadedSource != "" && (isImageLoaded(loadedSource) || isImageLoading(loadedSource)))
                unloadImage(loadedSource)
            loadedSource = ""
            paintedReady = false
        }
        onLocalSourceChanged: {
            releaseImage()
            loadedSource = localSource
            if (localSource != "") loadImage(localSource)
            requestPaint()
        }
        Component.onDestruction: releaseImage()
        Timer {
            id: resizePaint
            interval: 48
            onTriggered: roundedPicture.requestPaint()
        }
        onImageLoaded: requestPaint()
        onWidthChanged: resizePaint.restart()
        onHeightChanged: resizePaint.restart()
        onPaint: {
            if (localSource == "" || !isImageLoaded(localSource) ||
                    picture.status !== Image.Ready || picture.source !== localSource ||
                    picture.sourceSize.width <= 0 || picture.sourceSize.height <= 0) return
            const context = getContext("2d")
            context.clearRect(0, 0, width, height)
            const scale = artwork.cover
                ? Math.max(width / picture.sourceSize.width, height / picture.sourceSize.height)
                : Math.min(width / picture.sourceSize.width, height / picture.sourceSize.height)
            const paintedWidth = picture.sourceSize.width * scale
            const paintedHeight = picture.sourceSize.height * scale
            const left = (width - paintedWidth) / 2
            const top = (height - paintedHeight) / 2
            context.save()
            context.beginPath()
            const radius = artwork.cornerRadius
            if (artwork.cover) context.roundedRect(0, 0, width, height, radius, radius)
            else context.roundedRect(left, top, paintedWidth, paintedHeight, radius, radius)
            context.clip()
            context.drawImage(localSource, left, top, paintedWidth, paintedHeight)
            context.restore()
            paintedReady = true
        }
    }
}
