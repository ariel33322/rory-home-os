import QtQuick
import QtQuick.Controls.Basic
// Foto, video, audio o documento. Los audios se reproducen aquí; los demás se abren en el programa habitual.
Rectangle {
    id: a
    property var f
    property bool cuadro: false
    readonly property bool esAudio: f.tipo === "audio"
    readonly property bool visual: f.tipo === "image" || f.tipo === "video"
    readonly property bool mio: esAudio && app.audio.id === f.id
    readonly property bool sonando: mio && app.audio.sonando
    readonly property int pos: mio ? app.audio.posicion : 0
    readonly property int dur: mio ? app.audio.duracion : 0
    function reloj(ms) {
        const s = Math.floor(Math.max(0, ms) / 1000)
        const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, r = s % 60
        return h > 0 ? h + ":" + String(m).padStart(2, "0") + ":" + String(r).padStart(2, "0") : m + ":" + String(r).padStart(2, "0")
    }
    width: 280; height: visual ? (cuadro ? width : 190) : esAudio ? 78 : 58
    radius: Estilo.radius; color: Estilo.field; border.color: mio || zona.containsMouse || btnAudio.containsMouse ? Estilo.accent : Estilo.border; clip: true
    Accessible.role: Accessible.Button; Accessible.name: f.nombre
    Image { visible: a.visual; anchors.fill: parent; anchors.margins: 1; source: a.f.mini; fillMode: Image.PreserveAspectCrop; asynchronous: true; sourceSize.width: 640 }
    Rectangle { visible: a.f.tipo === "video"; anchors.centerIn: parent; width: 46; height: 46; radius: 23; color: "#b0000000"; Icono { anchors.centerIn: parent; nombre: "play"; color: "white" } }
    Item {
        visible: a.esAudio; anchors.fill: parent; anchors.margins: 10
        Rectangle {
            id: playBtn
            objectName: "audio-" + a.f.id
            width: 40; height: 40; radius: 20; anchors.verticalCenter: parent.verticalCenter
            color: a.sonando ? Estilo.accent : btnAudio.containsMouse ? Estilo.hover : Estilo.accentSoft
            border.color: a.mio || btnAudio.containsMouse ? Estilo.accent : Estilo.borderStrong
            Accessible.role: Accessible.Button; Accessible.name: (a.sonando ? "Pausar " : "Reproducir ") + a.f.nombre
            Icono { anchors.centerIn: parent; nombre: a.sonando ? "pausa" : "play"; lado: 18; color: a.sonando ? Estilo.sobreAcento : Estilo.danger }
            MouseArea { id: btnAudio; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: app.reproducirAudio(a.f.id, a.f.nombre) }
        }
        Column {
            anchors.left: playBtn.right; anchors.leftMargin: 10; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; spacing: 4
            Item {
                width: parent.width; height: 22
                Texto { text: a.f.nombre; width: parent.width - 26; anchors.verticalCenter: parent.verticalCenter; elide: Text.ElideMiddle; font.pixelSize: 13 }
                Rectangle {
                    width: 24; height: 24; radius: 6; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                    color: abrirExt.containsMouse ? Estilo.hover : "transparent"
                    Icono { anchors.centerIn: parent; nombre: "expand"; lado: 14; color: abrirExt.containsMouse ? Estilo.strong : Estilo.muted }
                    MouseArea { id: abrirExt; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: app.abrirArchivo(a.f.id, a.f.nombre) }
                    ToolTip { visible: abrirExt.containsMouse; delay: 500; text: "Abrir en otro programa"; contentItem: Texto { text: "Abrir en otro programa"; font.pixelSize: 12 } background: Rectangle { color: Estilo.surface; border.color: Estilo.borderStrong; radius: 6 } }
                }
            }
            Item {
                id: barra
                width: parent.width; height: 14
                Rectangle { anchors.verticalCenter: parent.verticalCenter; width: parent.width; height: 4; radius: 2; color: Estilo.surface }
                Rectangle { anchors.verticalCenter: parent.verticalCenter; height: 4; radius: 2; color: a.mio ? Estilo.accent : Estilo.borderStrong; width: a.dur > 0 ? Math.max(4, parent.width * Math.min(1, a.pos / a.dur)) : 0 }
                Rectangle { visible: a.mio && a.dur > 0; anchors.verticalCenter: parent.verticalCenter; width: 10; height: 10; radius: 5; color: Estilo.danger; x: Math.max(0, Math.min(parent.width - width, (a.dur > 0 ? parent.width * (a.pos / a.dur) : 0) - width / 2)) }
                MouseArea {
                    anchors.fill: parent; enabled: a.mio && a.dur > 0; cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                    function salta(mx) { app.moverAudio(a.f.id, Math.round(a.dur * Math.max(0, Math.min(1, mx / width)))) }
                    onPressed: m => salta(m.x)
                    onPositionChanged: m => { if (pressed) salta(m.x) }
                }
            }
            Texto { text: a.mio && a.dur > 0 ? a.reloj(a.pos) + " / " + a.reloj(a.dur) : a.mio ? "Preparando…" : a.f.tamano; font.pixelSize: 11; color: Estilo.muted }
        }
    }
    Row {
        visible: !a.visual && !a.esAudio; anchors.fill: parent; anchors.margins: 10; spacing: 10
        Icono { nombre: "documento"; lado: 32; color: Estilo.danger; anchors.verticalCenter: parent.verticalCenter }
        Column { anchors.verticalCenter: parent.verticalCenter; width: parent.width - 46; Texto { text: a.f.nombre; width: parent.width; elide: Text.ElideMiddle } Texto { text: a.f.tamano; font.pixelSize: 12; color: Estilo.muted } }
    }
    MouseArea { id: zona; visible: !a.esAudio; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: app.abrirArchivo(a.f.id, a.f.nombre) }
}
