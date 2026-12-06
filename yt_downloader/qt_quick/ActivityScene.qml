import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: scene
    property var appBridge
    // Lay out a screenful of recent history first. Keep the selectable native
    // document and prepend earlier entries only when the reader reaches them.
    readonly property int pageCharacters: 8192
    property double firstOffset: -1
    property double endOffset: -1
    property bool editingDocument: false
    property bool logDirty: true
    // A hidden ScrollView can report its document's implicit size until its
    // parent lays it out. Wrap the log only after the viewport has its real size.
    readonly property bool viewportReady: width > 0 && height > 0 && logViewport.contentItem
        && Math.abs(logViewport.width - width) < 1 && logViewport.contentItem.width > 0
        && logViewport.contentItem.height > 0 && logViewport.contentItem.height <= height + 1
    onViewportReadyChanged: if (viewportReady && visible) Qt.callLater(syncLog)
    function pageStart(text, end, characters) {
        let start = Math.max(0, end - characters)
        if (!start) return 0
        const newline = text.indexOf("\n", start)
        if (newline >= 0 && newline < end - characters / 2) return newline + 1
        const character = text.charCodeAt(start)
        return character >= 0xDC00 && character <= 0xDFFF ? start - 1 : start
    }
    function syncLog() {
        if (!visible || !appBridge || !viewportReady || editingDocument) return
        const view = logViewport.contentItem
        const start = appBridge.activityLogStart
        if (!logDirty && (firstOffset <= start || logText.contentHeight > view.height)) return
        const text = appBridge.activityLog
        const end = start + text.length
        const following = firstOffset < 0 || (view.atYEnd && logText.selectionStart === logText.selectionEnd)
        editingDocument = true
        if (endOffset < start || (following && end - firstOffset > pageCharacters * 2
                                  && logText.contentHeight > view.height * 2)) {
            const offset = pageStart(text, text.length, pageCharacters)
            logText.text = text.slice(offset)
            firstOffset = start + offset
        } else {
            if (firstOffset < start) {
                logText.remove(0, start - firstOffset)
                firstOffset = start
            }
            if (endOffset < end) logText.insert(logText.length, text.slice(endOffset - start))
        }
        endOffset = end
        logDirty = false
        if (firstOffset > start && logText.contentHeight <= view.height)
            prependEarlier(text, start, false)
        if (following) {
            logText.cursorPosition = logText.length
            view.contentY = Math.max(view.originY, view.originY + view.contentHeight - view.height)
        }
        editingDocument = false
    }
    function loadEarlier(all) {
        if (editingDocument || !visible || !appBridge || firstOffset <= appBridge.activityLogStart) return
        editingDocument = true
        prependEarlier(appBridge.activityLog, appBridge.activityLogStart, all)
        editingDocument = false
    }
    function prependEarlier(text, start, all) {
        const view = logViewport.contentItem
        const end = firstOffset - start
        const previousY = view.contentY
        const anchor = logText.positionAt(2, Math.max(0, previousY))
        const anchorY = logText.positionToRectangle(anchor).y
        const cursor = logText.cursorPosition
        const other = cursor === logText.selectionStart ? logText.selectionEnd : logText.selectionStart
        // A wide window can fit several pages of long lines. Grow the batch
        // until a wheel gesture can reach earlier text, or the whole log fits.
        let offset = end
        let budget = pageCharacters
        do {
            const next = all ? 0 : pageStart(text, offset, budget)
            logText.insert(0, text.slice(next, offset))
            offset = next
            budget *= 2
        } while (offset > 0 && logText.contentHeight <= view.height)
        const added = end - offset
        logText.select(other + added, cursor + added)
        firstOffset = start + offset
        view.contentY = previousY + logText.positionToRectangle(anchor + added).y - anchorY
    }
    onVisibleChanged: { if (visible) Qt.callLater(syncLog) }
    Component.onCompleted: Qt.callLater(syncLog)
    Connections {
        target: scene.appBridge
        function onActivityLogChanged() {
            scene.logDirty = true
            if (scene.visible) Qt.callLater(scene.syncLog)
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.topMargin: 12
        spacing: 8
        RowLayout {
            Layout.fillWidth: true
            width: parent.width
            ColumnLayout {
                spacing: 8
                Text { text: "Activity"; color: theme.text; font.pixelSize: 40; font.bold: true }
                Text { text: scene.appBridge.status; color: theme.muted; font.pixelSize: 17; font.bold: true }
            }
            Item { Layout.fillWidth: true }
            StoneButton {
                label: "Open log folder"
                Layout.preferredWidth: 160
                Layout.preferredHeight: 40
                onActivated: scene.appBridge.openActivityLogFolder()
            }
        }
        PageScrollView {
            id: logViewport
            objectName: "activityLogViewport"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            onWidthChanged: if (scene.visible) Qt.callLater(scene.syncLog)
            onHeightChanged: if (scene.visible) Qt.callLater(scene.syncLog)
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
            Connections {
                target: logViewport.contentItem
                function onContentYChanged() {
                    if (scene.viewportReady && !scene.editingDocument && !target.atYEnd && target.contentY < target.height / 3)
                        scene.loadEarlier(false)
                }
            }
            TextArea {
                id: logText
                objectName: "activityLogText"
                readOnly: true
                selectByMouse: true
                textFormat: TextEdit.PlainText
                onSelectedTextChanged: {
                    // The native editing menu also calls selectAll() directly.
                    if (!scene.editingDocument && length && selectionStart === 0 &&
                            selectionEnd === length && scene.firstOffset > scene.appBridge.activityLogStart) {
                        scene.loadEarlier(true)
                        selectAll()
                    }
                }
                Keys.onShortcutOverride: function(event) {
                    if (event.matches(StandardKey.SelectAll)) event.accepted = true
                }
                Keys.onPressed: function(event) {
                    if (event.matches(StandardKey.SelectAll)) {
                        scene.loadEarlier(true)
                        logText.selectAll()
                        event.accepted = true
                        return
                    }
                    if (event.matches(StandardKey.MoveToStartOfDocument) ||
                            event.matches(StandardKey.SelectStartOfDocument))
                        scene.loadEarlier(true)
                    event.accepted = false
                }
                color: theme.muted
                font.pixelSize: 14
                font.family: monoFontFamily
                wrapMode: TextArea.Wrap
                background: Item {}
                leftPadding: 0
                rightPadding: 10
                topPadding: 0
                bottomPadding: 15
            }
        }
    }
}
