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
    function pageStart(text, end) {
        let start = Math.max(0, end - pageCharacters)
        if (!start) return 0
        const newline = text.indexOf("\n", start)
        if (newline >= 0 && newline < end - pageCharacters / 2) return newline + 1
        const character = text.charCodeAt(start)
        return character >= 0xDC00 && character <= 0xDFFF ? start - 1 : start
    }
    function syncLog() {
        if (!visible || !appBridge || !logDirty || !logViewport.contentItem) return
        const view = logViewport.contentItem
        const text = appBridge.activityLog
        const start = appBridge.activityLogStart
        const end = start + text.length
        const following = firstOffset < 0 || (view.atYEnd && logText.selectionStart === logText.selectionEnd)
        editingDocument = true
        if (endOffset < start || (following && end - firstOffset > pageCharacters * 2)) {
            const offset = pageStart(text, text.length)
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
        if (following) {
            logText.cursorPosition = logText.length
            view.contentY = Math.max(view.originY, view.originY + view.contentHeight - view.height)
        }
        editingDocument = false
    }
    function loadEarlier(all) {
        if (editingDocument || !visible || !appBridge || firstOffset <= appBridge.activityLogStart) return
        const view = logViewport.contentItem
        const start = appBridge.activityLogStart
        const text = appBridge.activityLog
        const end = firstOffset - start
        const offset = all ? 0 : pageStart(text, end)
        const prefix = text.slice(offset, end)
        const previousY = view.contentY
        const anchor = logText.positionAt(2, Math.max(0, previousY))
        const anchorY = logText.positionToRectangle(anchor).y
        const cursor = logText.cursorPosition
        const other = cursor === logText.selectionStart ? logText.selectionEnd : logText.selectionStart
        editingDocument = true
        logText.insert(0, prefix)
        logText.select(other + prefix.length, cursor + prefix.length)
        firstOffset = start + offset
        view.contentY = previousY + logText.positionToRectangle(anchor + prefix.length).y - anchorY
        editingDocument = false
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
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
            Connections {
                target: logViewport.contentItem
                function onContentYChanged() {
                    if (!scene.editingDocument && target.contentY < target.height / 3)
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
