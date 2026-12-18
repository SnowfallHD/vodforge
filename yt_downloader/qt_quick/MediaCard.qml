import QtQuick

StoneButton {
    id: card
    // The click area loses hover to captions, actions and selection marks.
    // Observe the whole card so each child keeps its own input.
    hovered: pointer.hovered
    HoverHandler {
        id: pointer
        enabled: card.enabled && card.interactive
        cursorShape: Qt.PointingHandCursor
    }
}
