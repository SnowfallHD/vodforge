import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

StonePopup {
    id: dialog
    objectName: "transcriptDialog"
    required property var session
    required property var captions
    required property var timeLabel
    required property bool canSeek
    signal seekRequested(real seconds)
    property int playbackGeneration: -1
    property int stream: -1
    readonly property var tracks: (captions.readable || []).map(row => ({ code: String(row.index), label: row.label }))
    readonly property var results: session && visible ? session.transcript : ({rows: [], count: 0, first: 0})
    readonly property bool busy: !!results.pending
    readonly property int last: results.first + results.rows.length
    parent: Overlay.overlay
    anchors.centerIn: parent
    width: Math.min(780, parent.width - 44)
    topMargin: modalTopMargin(22)
    bottomMargin: 22
    height: Math.min(634, parent.height - topMargin - bottomMargin)
    padding: 22
    surfaceOpacity: 1
    modal: true
    closePolicy: Popup.CloseOnEscape

    function find() {
        if (busy || stream < 0 || playbackGeneration !== captions.generation) return
        session.searchTranscript(playbackGeneration, stream, phrase.text)
    }
    function jump(row) {
        if (!canSeek || playbackGeneration !== captions.generation) return
        const ms = session.transcriptTime(row.revision, row.number)
        if (ms >= 0) {
            close()
            seekRequested(ms / 1000)
        }
    }
    onCaptionsChanged: if (visible && playbackGeneration !== captions.generation) close()
    onAboutToShow: {
        playbackGeneration = captions.generation
        stream = captions.translationIndex >= 0 ? captions.translationIndex : Number(tracks[0]?.code ?? -1)
    }
    onOpened: {
        phrase.forceActiveFocus()
        find()
    }
    onClosed: {
        languages.close()
        phrase.clear()
        if (session && playbackGeneration === captions.generation) session.closeTranscript()
        playbackGeneration = -1
        stream = -1
    }
    onResultsChanged: if (results.rows.length) lines.positionViewAtBeginning()

    SubtitleLanguageMenu {
        id: languages
        objectName: "transcriptTracks"
        parent: dialog.parent
        choices: dialog.tracks
        selectedCode: String(dialog.stream)
        choicePrefix: "transcriptTrack_"
        surfaceOpacity: 1
        onChosen: function(code) {
            if (Number(code) === dialog.stream) return
            dialog.stream = Number(code)
            dialog.find()
        }
    }
    ColumnLayout {
        anchors.fill: parent
        spacing: 12
        RowLayout {
            Layout.fillWidth: true
            Text {
                text: "Transcript"
                font.pixelSize: 26
                font.bold: true
                color: theme.text
                Layout.fillWidth: true
            }
            StoneButton {
                objectName: "transcriptTrackButton"
                label: languages.selectedLabel + (dialog.tracks.length > 1 ? "  ▾" : "")
                size: "compact"
                flat: dialog.tracks.length === 1
                interactive: dialog.tracks.length > 1
                enabled: !dialog.busy
                Layout.maximumWidth: 340
                Layout.preferredHeight: 40
                onActivated: { languages.anchorItem = this; languages.toggleFrom(this) }
            }
            StoneButton {
                objectName: "transcriptClose"
                label: "Done"
                size: "compact"
                Layout.preferredWidth: 83
                Layout.preferredHeight: 40
                onActivated: dialog.close()
            }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            TextField {
                id: phrase
                objectName: "transcriptQuery"
                placeholderText: "Find a word or phrase…"
                Accessible.name: "Find a word or phrase in saved captions"
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                Layout.preferredHeight: 44
                leftPadding: 14
                rightPadding: 12
                maximumLength: 160
                font.pixelSize: 15
                color: theme.text
                placeholderTextColor: theme.muted
                selectionColor: theme.accent
                selectedTextColor: theme.primary_text
                background: StoneField { focused: phrase.activeFocus }
                onAccepted: dialog.find()
            }
            StoneButton {
                objectName: "transcriptFind"
                label: "Find"
                sceneIcon: "search"
                primary: true
                enabled: !dialog.busy
                Layout.preferredHeight: 48
                Layout.preferredWidth: 103
                onActivated: dialog.find()
            }
            StoneButton {
                objectName: "transcriptReset"
                label: "Show all"
                size: "compact"
                visible: !!dialog.results.phrase || phrase.text.length > 0
                enabled: !dialog.busy
                Layout.preferredHeight: 44
                onActivated: { phrase.clear(); dialog.find() }
            }
        }
        Text {
            objectName: "transcriptSummary"
            Layout.fillWidth: true
            font.pixelSize: 14
            color: theme.muted
            textFormat: Text.PlainText
            elide: Text.ElideRight
            text: dialog.busy ? "Reading saved captions…" : dialog.results.error ? dialog.results.error :
                !dialog.results.count ? (dialog.results.phrase ? "No matches for “" + dialog.results.phrase + "”" : "No readable lines in this track.") :
                (dialog.results.count === 1 ? "1" : (dialog.results.first + 1) + "–" + dialog.last + " of " + dialog.results.count) +
                (dialog.results.phrase ? (dialog.results.count === 1 ? " match" : " matches") + " for “" + dialog.results.phrase + "”" :
                    dialog.results.count === 1 ? " saved caption" : " saved captions")
        }
        Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.border }
        ListView {
            id: lines
            objectName: "transcriptLines"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            model: dialog.results.rows
            spacing: 4
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
            VerticalScrollChain { scrolledItem: lines }
            delegate: RowLayout {
                id: row
                required property var modelData
                readonly property string stamp: dialog.timeLabel(modelData.startMs / 1000)
                width: lines.width - 18
                height: Math.max(48, words.implicitHeight + 12)
                spacing: 14
                StoneButton {
                    objectName: "transcriptGo_" + row.modelData.number
                    label: row.stamp
                    accessibilityLabel: "Jump to " + row.stamp
                    size: "compact"
                    emphasized: true
                    enabled: dialog.canSeek
                    Layout.preferredWidth: 106
                    Layout.preferredHeight: 42
                    onActivated: dialog.jump(row.modelData)
                }
                SelectableText {
                    id: words
                    objectName: "transcriptText_" + row.modelData.number
                    text: row.modelData.text
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    wrapMode: TextEdit.Wrap
                    font.pixelSize: 15
                }
                CopyButton {
                    objectName: "transcriptCopy_" + row.modelData.number
                    appBridge: dialog.session
                    owner: String(row.modelData.revision)
                    displayedText: row.modelData.text
                    accessibilityLabel: "Copy timestamp and caption"
                    copyAction: function(owner) { return dialog.session.copyTranscriptLine(Number(owner), row.modelData.number) }
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            Text {
                text: "Choose a time to jump there. Copy includes the timestamp."
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                wrapMode: Text.WordWrap
                color: theme.muted
                font.pixelSize: 13
            }
            StoneButton {
                objectName: "transcriptPrevious"
                visible: dialog.results.first > 0
                label: "Previous"
                size: "compact"
                onActivated: dialog.session.turnTranscriptPage(dialog.results.revision, -1)
            }
            StoneButton {
                objectName: "transcriptNext"
                visible: dialog.last < dialog.results.count
                label: "Next"
                size: "compact"
                onActivated: dialog.session.turnTranscriptPage(dialog.results.revision, 1)
            }
        }
    }
}
