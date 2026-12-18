import QtQuick
import QtQuick.Layouts

StoneField {
    id: card
    RunStatusTone { id: runStatusTone }
    property var record: ({})
    property string artworkSource: record.artwork || ""
    property bool compact: false
    property bool selected: false
    property bool hintsEnabled: true
    property bool showActions: true
    property int slotIndex: -1
    signal chosen()
    // point: where a right-click happened, in card coordinates (null for ⋯).
    signal actionsRequested(var anchor, var point)

    interactive: true
    focused: selected
    hovered: cardPointer.hovered
    HoverHandler {
        id: cardPointer
        enabled: card.enabled && card.interactive
        cursorShape: Qt.PointingHandCursor
    }
    Accessible.selected: selected
    accessibilityLabel: (record.title || "Run") + ", " + (record.status || "") +
                        (record.optionalWarning ? ", " + record.optionalWarning : "")
    implicitHeight: compact ? 50 : 68
    onActivated: {
        if (textHover.hovered) textHover.acknowledged = true
        chosen()
    }

    MouseArea {
        objectName: "runCardContextArea"
        anchors.fill: parent
        acceptedButtons: Qt.RightButton
        enabled: card.showActions
        // Open on press, as native context menus do.
        onPressed: function(mouse) { card.actionsRequested(card, Qt.point(mouse.x, mouse.y)) }
    }

    RowLayout {
        anchors.fill: parent
        anchors.margins: 6
        spacing: 7
        Item {
            Layout.preferredWidth: card.compact ? 48 : 61
            Layout.preferredHeight: card.compact ? 36 : 48
            ArtworkImage {
                objectName: card.slotIndex >= 0 ? "runDeckArtwork_" + card.slotIndex : "allRunsArtwork"
                anchors.fill: parent
                visible: !!card.artworkSource
                source: card.artworkSource
                inset: 0
            }
            Image {
                objectName: card.slotIndex >= 0 ? "runDeckPlaceholder_" + card.slotIndex : "allRunsPlaceholder"
                anchors.centerIn: parent
                width: card.compact ? 32 : 40
                height: width
                visible: !card.artworkSource
                source: assetUrl + "brand/icon-180.png"
                mipmap: true
                fillMode: Image.PreserveAspectFit
                smooth: true
            }
        }
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 3
            HoverHandler {
                id: textHover
                property bool acknowledged: false
                onHoveredChanged: if (!hovered) acknowledged = false
            }
            LiquidToolTip {
                parent: card
                visible: card.visible && card.hintsEnabled && textHover.hovered && !textHover.acknowledged &&
                    (title.truncated || status.truncated || status.text !== card.record.status || warning.truncated)
                preferAbove: true
                text: title.text + "\n" + (card.record.status || "") +
                    (warning.visible ? "  ·  " + warning.text : "")
            }
            Text {
                id: title
                objectName: "runDeckCardTitle"
                text: card.record.title || ""
                textFormat: Text.PlainText
                color: card.selected ? theme.accent : theme.text
                font.pixelSize: 13
                font.bold: true
                elide: Text.ElideRight
                Layout.fillWidth: true
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 6
                Text {
                    id: status
                    objectName: "runDeckStatus"
                    // Abbreviate only a completed file. Never collapse
                    // failure, recovery or pending states into success.
                    FontMetrics { id: metrics; font: status.font }
                    // The label's own implicit width changes with its text.
                    // Measure against the row's allocation from the first frame.
                    readonly property real available: parent.width - (warning.visible ? warning.width + parent.spacing : 0)
                    text: {
                        const full = card.record.status || ""
                        if (card.record.kind !== "completed" || metrics.advanceWidth(full) <= available) return full
                        const short = "Saved · " + card.record.type
                        return card.record.type && metrics.advanceWidth(short) <= available ? short : "Saved"
                    }
                    textFormat: Text.PlainText
                    color: runStatusTone.colorFor(card.record.kind,
                                                  card.record.phase === "failed" ? "Failed" : card.record.status,
                                                  theme)
                    font.pixelSize: 12
                    elide: Text.ElideRight
                    Layout.fillWidth: true
                    Layout.preferredWidth: 0
                }
                Text {
                    id: warning
                    objectName: "runDeckOptionalWarning"
                    textFormat: Text.PlainText
                    visible: !!card.record.optionalWarning
                    text: card.record.optionalWarning || ""
                    color: theme.warning
                    font.pixelSize: 10
                    elide: Text.ElideRight
                    Layout.maximumWidth: parent.width * 0.5
                }
            }
            RunProgress {
                visible: card.record.kind === "active"
                Layout.fillWidth: true
                Layout.preferredHeight: visible ? 3 : 0
                kind: card.record.kind || ""
                status: card.record.status || ""
                progress: card.record.progress || 0
            }
        }
        StoneButton {
            id: actionButton
            visible: card.showActions
            objectName: card.slotIndex >= 0 ? "runDeckAction_" + card.slotIndex : "allRunsAction"
            label: "⋯"
            accessibilityLabel: "Actions for " + (card.record.title || "")
            size: "inline"
            Layout.preferredWidth: visible ? 31 : 0
            onActivated: card.actionsRequested(this, null)
        }
    }
}
