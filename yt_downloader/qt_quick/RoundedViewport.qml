import QtQuick
import QtQuick.Effects

// Keep the picture and the rounded mask on the same pixel grid.
Item {
    id: viewport
    property real radius: 11
    clip: true
    layer.enabled: GraphicsInfo.api !== GraphicsInfo.Software
    layer.effect: MultiEffect {
        maskEnabled: true
        maskSource: ShaderEffectSource {
            sourceItem: Rectangle {
                width: viewport.width
                height: viewport.height
                radius: viewport.radius
                color: "white"
            }
        }
    }
}
