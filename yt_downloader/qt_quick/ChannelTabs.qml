import QtQuick

Item {
    id: tabs
    required property bool playlists
    required property int newVideos
    required property int newPlaylists
    required property bool reducedMotion
    signal switched(bool toPlaylists)
    implicitHeight: 43
    Accessible.role: Accessible.PageTabList

    function select(showLists, focusTab) {
        switched(showLists)
        if (focusTab) (showLists ? lists : videos).forceActiveFocus()
    }
    function focusPlaylists() { lists.forceActiveFocus() }

    component ChannelTab: StoneButton {
        id: tab
        required property string title
        required property string symbol
        required property int count
        required property bool listTab
        selected: tabs.playlists === listTab
        label: title + (count < 0 ? "" : ", " + count + " new")
        Accessible.role: Accessible.PageTab
        customFace: true
        implicitWidth: details.implicitWidth + 24
        implicitHeight: tabs.height
        onActivated: tabs.select(listTab, videos.activeFocus || lists.activeFocus)
        Keys.onLeftPressed: tabs.select(false, true)
        Keys.onRightPressed: tabs.select(true, true)
        Rectangle {
            anchors.fill: parent
            anchors.bottomMargin: 4
            radius: 8
            color: tab.pressed ? theme.accent_surface : tab.hovered ? theme.surface_2 : "transparent"
            border.color: tab.activeFocus ? theme.focus : "transparent"
            border.width: 2
        }
        Row {
            id: details
            anchors.centerIn: parent
            anchors.verticalCenterOffset: -2
            spacing: 9
            SceneIcon {
                anchors.verticalCenter: parent.verticalCenter
                width: 18; height: 18
                name: tab.symbol
                tone: tab.selected ? theme.action : theme.muted
            }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: tab.title
                font.pixelSize: 15
                font.weight: Font.DemiBold
                color: tab.selected || tab.hovered ? theme.text : theme.muted
            }
            Rectangle {
                visible: tab.count > 0
                width: countLabel.implicitWidth + 16
                height: 21
                radius: height / 2
                color: theme.accent_surface
                Text {
                    id: countLabel
                    anchors.centerIn: parent
                    text: tab.count + " new"
                    color: theme.action
                    font.pixelSize: 12
                    font.weight: Font.DemiBold
                }
            }
        }
    }

    Row {
        spacing: 8
        ChannelTab {
            id: videos
            objectName: "channelVideosTab"
            title: "Videos"
            symbol: "videos"
            count: tabs.newVideos
            listTab: false
        }
        ChannelTab {
            id: lists
            objectName: "channelPlaylistsTab"
            title: "Playlists"
            symbol: "list"
            count: tabs.newPlaylists
            listTab: true
        }
    }
    Rectangle {
        anchors.bottom: parent.bottom
        width: parent.width
        height: 1
        color: theme.border
    }
    Rectangle {
        anchors.bottom: parent.bottom
        x: tabs.playlists ? lists.x : videos.x
        width: tabs.playlists ? lists.width : videos.width
        radius: 1
        height: 2
        color: theme.action
        Behavior on x {
            enabled: tabs.visible && !tabs.reducedMotion
            NumberAnimation { duration: 145; easing.type: Easing.OutCubic }
        }
        Behavior on width {
            enabled: tabs.visible && !tabs.reducedMotion
            NumberAnimation { duration: 145; easing.type: Easing.OutCubic }
        }
    }
}
