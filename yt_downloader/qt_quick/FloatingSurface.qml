import QtQuick

StoneField {
    id: surface
    surfaceOpacity: 1

    Image {
        objectName: "popupElevationShadow"
        // Paint outside the face without expanding the input area.
        x: -24; y: -24
        width: surface.width + 48
        height: surface.height + 48
        z: -1
        source: surface.visible ? "image://vodforge/popup-shadow/"
                + Math.max(1, Math.round(surface.materialWidth)) + "/"
                + Math.max(1, Math.round(surface.materialHeight)) : ""
        fillMode: Image.Stretch
        cache: true
        smooth: true
    }
}
