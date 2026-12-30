import QtQuick
import QtQuick.Layouts
// Una fila de la conversación: fecha, burbuja o permiso.
Item {
    id: r
    property var m
    property bool hallado: false
    signal revisar(var permiso)
    signal comparar(string tarea)
    readonly property bool mia: m.clase === "envio" && m.quien === ""
    readonly property real maximo: Math.max(120, Math.min(620, width * .72, width - 58 - 48))
    height: (m.clase === "dia" ? fecha.height + 20 : burbuja.height) + (m.primera ? 10 : 3)
    Rectangle { id: fecha; visible: r.m.clase === "dia"; anchors.horizontalCenter: parent.horizontalCenter; y: 12; width: td.width + 26; height: 28; radius: Estilo.radius; color: Estilo.surface; border.color: Estilo.border; Texto { id: td; anchors.centerIn: parent; text: r.m.texto; font.pixelSize: 12; color: Estilo.muted } }
    Avatar { visible: !r.mia && r.m.clase !== "dia" && r.m.primera; tipo: visible ? r.m.quien : ""; lado: 32; x: 18; y: 10 }
    Rectangle {
        id: burbuja
        visible: r.m.clase !== "dia"
        y: r.m.primera ? 10 : 3
        x: r.mia ? r.width - width - 24 : 58
        width: Math.max(cuerpo.implicitWidth + 24, 90); height: cuerpo.implicitHeight + 16
        radius: 12; topLeftRadius: !r.mia && r.m.primera ? 2 : 12; topRightRadius: r.mia && r.m.primera ? 2 : 12
        color: r.mia ? "#5a1828" : Estilo.surface
        border.color: r.hallado ? Estilo.dirty : r.m.permiso && r.m.permiso.viva ? Estilo.dirty : r.mia ? "#7d2740" : Estilo.border; border.width: r.hallado ? 2 : 1
        ColumnLayout {
            id: cuerpo
            x: 12; y: 8; spacing: 4
            Texto { visible: !r.mia && r.m.primera; text: Estilo.ia(r.m.quien); color: Estilo.deIa(r.m.quien); font.pixelSize: 13; font.weight: Font.DemiBold }
            Texto { visible: r.m.clase === "envio" && r.m.nota !== ""; text: r.m.nota; font.pixelSize: 12; color: r.mia ? "#ffb3bf" : Estilo.muted }
            Repeater { model: r.m.adjuntos; Adjunto { required property var modelData; f: modelData } }
            TextEdit {
                visible: text !== ""
                text: r.m.clase === "permiso" ? "" : r.m.rico || r.m.texto
                readOnly: true; selectByMouse: true; textFormat: r.m.rico ? TextEdit.RichText : TextEdit.PlainText; wrapMode: TextEdit.Wrap
                color: r.m.clase === "fallo" ? Estilo.dirty : r.m.clase === "curso" ? Estilo.muted : Estilo.text; font.pixelSize: 14; font.italic: r.m.clase === "curso"
                selectionColor: Estilo.accent; selectedTextColor: Estilo.sobreAcento
                Layout.maximumWidth: r.maximo; Layout.preferredWidth: Math.min(implicitWidth, r.maximo)
            }
            ColumnLayout {
                visible: r.m.clase === "permiso"; spacing: 4
                readonly property var p: r.m.permiso || ({resumen: "", archivos: [], viva: false, resultado: "", bien: false})
                Texto { text: parent.p.viva ? "Pide tu autorización" : "Pidió autorización"; font.pixelSize: 12; color: parent.p.viva ? Estilo.dirty : Estilo.muted }
                Texto { text: parent.p.resumen; wrapMode: Text.Wrap; Layout.maximumWidth: r.maximo }
                Texto { visible: !parent.p.viva; text: parent.p.resultado; font.pixelSize: 13; color: parent.p.bien ? Estilo.saved : Estilo.dirty }
                Boton { text: parent.p.viva ? "Revisar y decidir" : "Ver detalle"; principal: parent.p.viva; onClicked: r.revisar(r.m.permiso); Layout.topMargin: 4 }
            }
            // Con pasos anunciados por la IA enseña los terminados. Sin ellos solo dice que sigue trabajando: no se inventa un porcentaje.
            ColumnLayout {
                id: avance; objectName: "avance"
                visible: r.m.barra; spacing: 4
                readonly property bool sabe: r.m.pasos.length === 3
                readonly property real parte: sabe ? (r.m.pasos[0] - 1) / r.m.pasos[1] : 0
                property int van: 0
                function cuenta() { van = r.m.desde ? Math.max(0, Date.now() / 1000 - r.m.desde) : 0 }
                Timer { interval: 1000; repeat: true; triggeredOnStart: true; running: avance.visible; onTriggered: avance.cuenta() }
                Texto { visible: avance.sabe && r.m.pasos[2] !== ""; text: avance.sabe ? r.m.pasos[2] : ""; wrapMode: Text.Wrap; Layout.maximumWidth: r.maximo }
                Rectangle {
                    id: riel
                    Layout.preferredWidth: Math.min(340, r.maximo); implicitHeight: 6; radius: 3; color: Estilo.field; clip: true
                    Accessible.role: Accessible.ProgressBar; Accessible.name: tiempo.text
                    Rectangle { visible: avance.sabe; height: 6; radius: 3; color: Estilo.accent; width: Math.max(6, riel.width * avance.parte); Behavior on width { NumberAnimation { duration: 400; easing.type: Easing.OutCubic } } }
                    Rectangle { visible: !avance.sabe; height: 6; radius: 3; width: riel.width * .28; color: Estilo.accent; opacity: .75
                        NumberAnimation on x { running: avance.visible && !avance.sabe; loops: Animation.Infinite; from: -riel.width * .28; to: riel.width; duration: 1700 } }
                }
                Texto { id: tiempo; font.pixelSize: 12; color: Estilo.muted; text: (avance.sabe ? "Paso " + r.m.pasos[0] + " de " + r.m.pasos[1] + " · " + Math.round(avance.parte * 100) + " % · " : "") + (avance.van < 60 ? avance.van + " s" : Math.floor(avance.van / 60) + " min") }
            }
            Boton { visible: !!r.m.cambios; text: r.m.cambios ? r.m.cambios.texto : ""; implicitHeight: 30; font.pixelSize: 12; onClicked: r.comparar(r.m.cambios.tarea) }
            Boton { visible: r.m.tarea !== ""; text: "Detener"; implicitHeight: 30; font.pixelSize: 12; onClicked: app.detener(r.m.tarea) }
            Row {
                visible: r.m.reloj !== ""; spacing: 5; Layout.alignment: Qt.AlignRight
                Texto { visible: r.m.clase === "respuesta" && r.m.nota !== ""; text: r.m.nota + " ·"; font.pixelSize: 11; color: Estilo.dirty }
                Texto { text: r.m.reloj; font.pixelSize: 11; color: r.mia ? "#d9a9b3" : Estilo.muted }
                Texto { visible: r.m.marcas !== ""; text: r.m.marcas; font.pixelSize: 11; color: r.m.marcas === "✓✓" ? Estilo.visto : "#d9a9b3" }
            }
        }
    }
}
