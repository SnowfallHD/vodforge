import QtQuick

Canvas {
    id: icon
    property string name: ""
    property color tone: theme.icon
    property bool prominent: false
    onProminentChanged: requestPaint()
    width: 22
    height: 22
    onNameChanged: requestPaint()
    onToneChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()

    onPaint: {
        const c = getContext("2d")
        c.clearRect(0, 0, width, height)
        const s = Math.min(width, height)
        // A paint queued while the transport was visible can arrive after
        // it collapses. There is no glyph or valid font at that size.
        if (s < 2) return
        c.strokeStyle = tone
        c.fillStyle = tone
        c.lineWidth = 2
        c.lineJoin = "round"
        c.lineCap = "round"
        function line(points) {
            c.beginPath()
            c.moveTo(points[0][0] * s, points[0][1] * s)
            for (let i = 1; i < points.length; i++)
                c.lineTo(points[i][0] * s, points[i][1] * s)
            c.stroke()
        }
        function oval(x, y, w, h, filled) {
            c.beginPath()
            c.ellipse(x * s, y * s, w * s, h * s, 0, 0, 2 * Math.PI)
            if (filled) c.fill(); else c.stroke()
        }
        if (name === "checkbox" || name === "checkbox-checked") {
            c.strokeRect(.1 * s, .1 * s, .8 * s, .8 * s)
            if (name === "checkbox-checked")
                line([[.25, .49], [.43, .68], [.76, .32]])
        } else if (name === "check") {
            line([[.12,.53],[.39,.79],[.89,.21]])
        } else if (name === "close") {
            // Diagonals through pixel centers stay crisp at standard density.
            const inset = (Math.round(s * .2) + .5) / s
            c.lineWidth = Math.max(1.5, s * .085)
            line([[inset,inset],[1-inset,1-inset]])
            line([[1-inset,inset],[inset,1-inset]])
        } else if (name === "x") {
            c.beginPath()
            for (const [i, p] of [[.08,.08],[.31,.08],[.92,.92],[.69,.92],[.08,.08]].entries()) {
                if (i === 0) c.moveTo(p[0]*s,p[1]*s); else c.lineTo(p[0]*s,p[1]*s)
            }
            c.closePath(); c.stroke()
            line([[.86,.08],[.08,.92]])
        } else if (name === "folder-solid") {
            const back = c.createLinearGradient(0, .12*s, 0, .82*s)
            back.addColorStop(0, Qt.lighter(tone, 1.14)); back.addColorStop(1, tone)
            c.fillStyle = back
            c.beginPath()
            c.moveTo(.05*s,.25*s); c.lineTo(.05*s,.15*s)
            c.quadraticCurveTo(.05*s,.09*s,.11*s,.09*s)
            c.lineTo(.36*s,.09*s); c.lineTo(.48*s,.23*s)
            c.lineTo(.89*s,.23*s); c.quadraticCurveTo(.95*s,.23*s,.95*s,.29*s)
            c.lineTo(.95*s,.83*s); c.lineTo(.05*s,.83*s); c.closePath(); c.fill()
            const front = c.createLinearGradient(0,.30*s,0,.90*s)
            front.addColorStop(0, Qt.lighter(tone,1.24)); front.addColorStop(1,Qt.darker(tone,1.16))
            c.fillStyle = front
            c.beginPath(); c.moveTo(.10*s,.31*s); c.lineTo(.90*s,.31*s)
            c.quadraticCurveTo(.96*s,.31*s,.96*s,.37*s)
            c.lineTo(.96*s,.84*s); c.quadraticCurveTo(.96*s,.90*s,.90*s,.90*s)
            c.lineTo(.10*s,.90*s); c.quadraticCurveTo(.04*s,.90*s,.04*s,.84*s)
            c.lineTo(.04*s,.37*s); c.quadraticCurveTo(.04*s,.31*s,.10*s,.31*s)
            c.closePath(); c.fill()
        } else if (name === "folder") {
            line([[0, .22], [.35, .22], [.48, .38], [1, .38], [1, .94], [0, .94], [0, .22]])
        } else if (name === "file") {
            line([[.18, .06], [.65, .06], [.88, .29], [.88, .94], [.18, .94], [.18, .06]])
            line([[.65, .06], [.65, .29], [.88, .29]])
            line([[.32, .53], [.72, .53]])
            line([[.32, .70], [.72, .70]])
        } else if (name === "search") {
            oval(.09, .09, .58, .58, false)
            line([[.6,.6],[.92,.92]])
        } else if (name === "download") {
            line([[.5, 0], [.5, .70]])
            line([[.25, .45], [.5, .70], [.75, .45]])
            line([[0, .65], [0, 1], [1, 1], [1, .65]])
        } else if (name === "channels") {
            oval(.32, .08, .36, .36, false)
            oval(.02, .25, .25, .25, false)
            oval(.72, .25, .25, .25, false)
            line([[.22, .94], [.22, .68], [.35, .55], [.65, .55], [.78, .68], [.78, .94]])
            line([[0, .90], [0, .64], [.19, .60]])
            line([[1, .90], [1, .64], [.81, .60]])
        } else if (name === "list") {
            for (const y of [.2, .5, .8]) {
                oval(0, y - .045, .09, .09, true)
                line([[.29, y], [1, y]])
            }
        } else if (name === "videos") {
            c.strokeRect(0, 1, s, s - 2)
            for (const x of [.23, .77]) line([[x, 1 / s], [x, 1 - 1 / s]])
            for (const y of [.28, .5, .72]) {
                line([[0, y], [.23, y]])
                line([[.77, y], [1, y]])
            }
        } else if (name === "audio") {
            line([[.35, .78], [.35, .18], [.87, .05], [.87, .65]])
            line([[.35, .33], [.87, .20]])
            oval(0, .67, .35, .28, false)
            oval(.53, .55, .34, .28, false)
        } else if (name === "plus") {
            line([[.5, 0], [.5, 1]])
            line([[0, .5], [1, .5]])
        } else if (name === "chevron") {
            line([[.35, .15], [.70, .5], [.35, .85]])
        } else if (name === "play" && prominent) {
            c.beginPath()
            c.moveTo(.27*s, .12*s)
            c.lineTo(.86*s, .50*s)
            c.lineTo(.27*s, .88*s)
            c.closePath()
            c.fill()
        } else if (name === "play") {
            line([[.25, .12], [.82, .5], [.25, .88], [.25, .12]])
        } else if (name === "stop") {
            c.fillRect(s * .18, s * .18, s * .64, s * .64)
        } else if (name === "pause") {
            if (prominent) c.lineWidth = s * .14
            line([[.28, .14], [.28, .86]])
            line([[.72, .14], [.72, .86]])
        } else if (name === "info") {
            c.lineWidth = Math.max(1.5, s * .085)
            oval(.10, .10, .80, .80, false)
            oval(.45, .26, .10, .10, true)
            line([[.5, .48], [.5, .70]])
        } else if (name === "replay" || name === "backward" || name === "forward") {
            // Keep the arrow clear of the hub, with the head tangent to the
            // return stroke. A mirrored path leaves the numeral upright.
            c.lineWidth = Math.max(1.5, s * .088)
            c.save()
            if (name === "forward") { c.translate(s, 0); c.scale(-1, 1) }
            c.beginPath()
            c.moveTo(.13 * s, .11 * s)
            c.lineTo(.13 * s, .35 * s)
            c.lineTo(.37 * s, .35 * s)
            c.moveTo(.13 * s, .35 * s)
            c.bezierCurveTo(.22*s, .20*s, .34*s, .12*s, .51*s, .12*s)
            c.bezierCurveTo(.73*s, .12*s, .90*s, .30*s, .90*s, .52*s)
            c.bezierCurveTo(.90*s, .74*s, .72*s, .91*s, .51*s, .91*s)
            c.bezierCurveTo(.32*s, .91*s, .17*s, .79*s, .12*s, .61*s)
            c.stroke()
            c.restore()
            if (name === "replay") {
                c.beginPath()
                c.moveTo(.43 * s, .37 * s)
                c.lineTo(.69 * s, .53 * s)
                c.lineTo(.43 * s, .69 * s)
                c.closePath()
                c.fill()
            } else {
                c.font = "bold " + Math.round(s * .4) + "px sans-serif"
                c.textAlign = "center"
                c.fillText("10", .51 * s, .70 * s)
            }
        } else if (name === "volume" || name === "muted") {
            line([[.06, .37], [.27, .37], [.51, .14], [.51, .86], [.27, .63], [.06, .63], [.06, .37]])
            if (name === "muted") {
                line([[.67, .32], [.93, .68]])
                line([[.93, .32], [.67, .68]])
            } else {
                c.beginPath(); c.arc(.50 * s, .50 * s, .35 * s, -.8, .8); c.stroke()
            }
        } else if (name === "captions") {
            c.strokeRect(.08 * s, .18 * s, .84 * s, .64 * s)
            line([[.40, .43], [.30, .39], [.22, .48], [.30, .59], [.40, .55]])
            line([[.78, .43], [.68, .39], [.60, .48], [.68, .59], [.78, .55]])
        } else if (name === "fullscreen") {
            line([[.08, .37], [.08, .08], [.37, .08]])
            line([[.63, .08], [.92, .08], [.92, .37]])
            line([[.08, .63], [.08, .92], [.37, .92]])
            line([[.63, .92], [.92, .92], [.92, .63]])
        } else if (name === "exit-fullscreen") {
            line([[.08, .36], [.36, .36], [.36, .08]])
            line([[.64, .08], [.64, .36], [.92, .36]])
            line([[.08, .64], [.36, .64], [.36, .92]])
            line([[.64, .92], [.64, .64], [.92, .64]])
        } else if (name === "dock") {
            c.strokeRect(.08 * s, .15 * s, .84 * s, .70 * s)
            line([[.64, .66], [.35, .36], [.60, .36]])
            line([[.35, .36], [.35, .61]])
        } else if (name === "floating") {
            c.strokeRect(.08 * s, .15 * s, .84 * s, .70 * s)
            c.fillRect(.47 * s, .49 * s, .37 * s, .28 * s)
        } else if (name === "shield-check") {
            line([[.5,.08],[.83,.22],[.78,.64],[.5,.89],[.22,.64],[.17,.22],[.5,.08]])
            line([[.33,.47],[.44,.58],[.67,.36]])
        } else if (name === "activity") {
            line([[.08,.53],[.28,.53],[.39,.22],[.58,.81],[.72,.47],[.92,.47]])
        } else if (name === "trending-up") {
            line([[.17,.81],[.17,.61]])
            line([[.44,.81],[.44,.44]])
            line([[.72,.81],[.72,.22]])
            line([[.14,.39],[.72,.08],[.72,.22]])
        } else if (name === "picture") {
            c.beginPath()
            c.roundedRect(.10*s, .14*s, .80*s, .72*s, .11*s, .11*s)
            c.stroke()
            line([[.18,.83],[.55,.48],[.88,.78]])
            oval(.25,.29,.16,.16,true)
        } else if (name === "sun") {
            c.lineWidth = s * .09
            oval(.30,.30,.40,.40,false)
            for (let ray = 0; ray < 8; ++ray) {
                const dx = Math.cos(ray * Math.PI / 4)
                const dy = Math.sin(ray * Math.PI / 4)
                line([[.5+.34*dx,.5+.34*dy],[.5+.44*dx,.5+.44*dy]])
            }
        } else if (name === "moon") {
            c.lineWidth = s * .09
            c.beginPath()
            c.moveTo(.43*s,.1*s)
            c.bezierCurveTo(.09*s,.16*s,.00*s,.56*s,.22*s,.78*s)
            c.bezierCurveTo(.44*s,1.00*s,.84*s,.91*s,.90*s,.57*s)
            c.bezierCurveTo(.58*s,.68*s,.32*s,.42*s,.43*s,.10*s)
            c.closePath(); c.stroke()
        } else if (name === "palette") {
            c.beginPath()
            c.moveTo(.5*s,.1*s)
            c.bezierCurveTo(.24*s,.1*s,.09*s,.28*s,.09*s,.5*s)
            c.bezierCurveTo(.09*s,.75*s,.28*s,.91*s,.47*s,.91*s)
            c.bezierCurveTo(.69*s,.91*s,.42*s,.63*s,.67*s,.63*s)
            c.bezierCurveTo(.99*s,.66*s,1.01*s,.16*s,.5*s,.1*s)
            c.stroke()
            for (const [x,y] of [[.27,.50],[.42,.31],[.66,.36]])
                oval(x-.065,y-.065,.13,.13,true)
        } else if (name === "sliders") {
            for (const [y, x] of [[.25,.33],[.50,.67],[.75,.44]]) {
                line([[.11,y],[x-.09,y]])
                line([[x+.09,y],[.89,y]])
                oval(x-.08,y-.08,.16,.16,false)
            }
        } else if (name === "settings") {
            oval(.16, .16, .68, .68, false)
            oval(.40, .40, .20, .20, false)
            for (const [x1, y1, x2, y2] of [[.5,0,.5,.15],[.5,.85,.5,1],[0,.5,.15,.5],[.85,.5,1,.5]])
                line([[x1,y1],[x2,y2]])
        } else if (name === "fit") {
            line([[.08, .40], [.08, .08], [.40, .08]])
            line([[.60, .08], [.92, .08], [.92, .40]])
            line([[.08, .60], [.08, .92], [.40, .92]])
            line([[.60, .92], [.92, .92], [.92, .60]])
        }
    }
}
