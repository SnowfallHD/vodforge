import QtQuick

Item {
    objectName: "watchPlaceholderCard"
    Accessible.ignored: true
    StoneField { anchors.fill: parent }
    SceneIcon {
        name: "videos"
        tone: theme.border
        anchors.horizontalCenter: parent.horizontalCenter
        y: 35
        width: 44; height: 44
    }
    Rectangle {
        x: 26; y: 92
        width: Math.max(20, parent.width - 96)
        height: 10; radius: 5; color: theme.border
    }
    Rectangle {
        x: 26; y: 111
        width: Math.max(20, parent.width / 2 - 54)
        height: 10; radius: 5; color: theme.border
    }
}
