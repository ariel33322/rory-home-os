import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
// Lateral derecho del chat: información, historial y multimedia.
Rectangle {
    id: p
    property string cual: "info"
    property var chat: app.chat
    property string filtro: "Todo"
    signal cerrar()
    signal revisar(var permiso)
    color: Estilo.bg
    Rectangle { width: 1; height: parent.height; color: Estilo.border }
    ColumnLayout {
        anchors.fill: parent; spacing: 0
        Rectangle { Layout.fillWidth: true; height: 64; color: Estilo.surface
            RowLayout { anchors.fill: parent; anchors.margins: 12; BotonIcono { icono: "close"; text: "Cerrar panel"; onClicked: p.cerrar() } Titulo { Layout.fillWidth: true; text: ({contexto: "Contexto", info: "Información", historial: "Historial", multimedia: "Multimedia"})[p.cual] || "" } }
            Rectangle { width: parent.width; height: 1; anchors.bottom: parent.bottom; color: Estilo.border } }
        Flickable {
            Layout.fillWidth: true; Layout.fillHeight: true; clip: true; contentHeight: col.height + 32; boundsBehavior: Flickable.StopAtBounds; ScrollBar.vertical: Barra {}
            Column {
                id: col
                x: 16; y: 16; width: parent.width - 32; spacing: 12
                Column {
                    id: ctx
                    readonly property var f: app.ficha
                    readonly property bool ocupada: f.estado === "writing" || f.estado === "waiting"
                    visible: p.cual === "contexto"; width: parent.width; spacing: 12
                    Texto { width: parent.width; wrapMode: Text.Wrap; color: Estilo.muted; font.pixelSize: 13; text: "Las IA lo reciben con cada mensaje. Así continúan donde se quedaron aunque se llene su memoria." }
                    Texto { width: parent.width; wrapMode: Text.Wrap; font.pixelSize: 13; color: ctx.ocupada ? Estilo.dirty : ctx.f.autor ? Estilo.saved : Estilo.muted; text: ctx.f.estado === "writing" ? "Actualizando…" : ctx.f.estado === "waiting" ? "En espera de turno…" : ctx.f.autor ? "Actualizado por " + ctx.f.autor + " · " + ctx.f.cuando : ctx.f.texto ? "Tomado de los documentos del proyecto" : "Todavía sin resumen de este chat" }
                    Texto { visible: !!ctx.f.error; width: parent.width; wrapMode: Text.Wrap; font.pixelSize: 13; color: Estilo.dirty; text: ctx.f.error || "" }
                    Boton { principal: true; width: parent.width; text: ctx.ocupada ? "Actualizando…" : "Actualizar ahora"; enabled: !ctx.ocupada; onClicked: app.actualizarFicha() }
                    RowLayout {
                        width: parent.width; spacing: 10
                        Column { Layout.fillWidth: true; Texto { text: "Actualizar cada día" } Texto { width: parent.width; wrapMode: Text.Wrap; font.pixelSize: 12; color: Estilo.muted; text: "Solo si hubo cambios. Usa un turno de tu cuota incluida." } }
                        Interruptor { objectName: "fichaSola"; checked: !!ctx.f.sola; Accessible.name: "Actualizar cada día"; onToggled: { app.fichaSola(checked); checked = Qt.binding(() => !!ctx.f.sola) } }
                    }
                    Repeater {
                        model: [["De este chat", p.chat.tipo === "both" ? "" : ctx.f.texto], [p.chat.tipo === "both" ? "" : "Del proyecto", p.chat.tipo === "both" ? ctx.f.texto : ctx.f.proyecto]]
                        Column {
                            required property var modelData
                            visible: !!modelData[1]; width: ctx.width; spacing: 6
                            Titulo { visible: text !== ""; text: modelData[0]; font.pixelSize: 15 }
                            Rectangle { width: parent.width; height: te.height + 24; radius: Estilo.radius; color: Estilo.surface; border.color: Estilo.border
                                TextEdit { id: te; x: 12; y: 12; width: parent.width - 24; text: modelData[1] || ""; readOnly: true; selectByMouse: true; textFormat: TextEdit.PlainText; wrapMode: TextEdit.Wrap; color: Estilo.text; font.pixelSize: 13; selectionColor: Estilo.accent; selectedTextColor: Estilo.sobreAcento } }
                        }
                    }
                }
                Column {
                    visible: p.cual === "info"; width: parent.width; spacing: 14
                    Avatar { tipo: p.chat.tipo || ""; nombre: p.chat.titulo || ""; lado: 96; anchors.horizontalCenter: parent.horizontalCenter }
                    Titulo { text: p.chat.titulo || ""; font.pixelSize: 20; anchors.horizontalCenter: parent.horizontalCenter }
                    Image { source: "../recursos/floral-center.svg"; sourceSize.width: 240; anchors.horizontalCenter: parent.horizontalCenter }
                    Niveles { visible: !!p.chat.trabajo; width: parent.width; proyecto: p.chat.proyecto || ""; nombre: (p.chat.proyecto || "").replace(/[-_]/g, " "); nivel: p.chat.nivel || 2 }
                    Column {
                        visible: p.chat.tipo === "both"; width: parent.width; spacing: 4
                        Titulo { text: "IA de este grupo"; font.pixelSize: 15 }
                        Repeater {
                            model: app.ias
                            RowLayout {
                                id: g
                                required property var modelData
                                readonly property bool dentro: (p.chat.grupo || []).includes(modelData.id)
                                width: parent.width; height: 44; spacing: 10
                                Avatar { tipo: g.modelData.id; lado: 28 }
                                Texto { Layout.fillWidth: true; text: g.modelData.nombre; elide: Text.ElideRight; color: g.dentro ? Estilo.text : Estilo.muted }
                                Boton { implicitHeight: 32; font.pixelSize: 13; principal: !g.dentro; text: g.dentro ? "Quitar" : "Añadir"; enabled: !g.dentro || g.modelData.id === "rory" || p.chat.grupo.filter(i => i !== "rory").length > 1; onClicked: app.participa(p.chat.proyecto, g.modelData.id, !g.dentro) }
                            }
                        }
                        Texto { width: parent.width; wrapMode: Text.Wrap; font.pixelSize: 12; color: Estilo.muted; text: "Cada mensaje del grupo lo contestan todas: más IA, más cuota. Rory habla al final, no toca los archivos y, si la llamas con @rory, también hace encargos en el escritorio." }
                    }
                    Repeater {
                        model: [["Participantes", p.chat.tipo === "both" ? "Tú, " + p.chat.integrantes : "Tú y " + (p.chat.titulo || "")], ["Carpeta", p.chat.carpeta || "Solo texto, sin carpeta"], ["Actividad reciente", (p.chat.tareas || 0) + " tareas, " + (p.chat.permisos || []).length + " permisos y " + (p.chat.archivos || []).length + " archivos"], ["Contexto compartido", p.chat.resumen || ""]]
                        Column { required property var modelData; visible: modelData[1] !== ""; width: parent.width; spacing: 3; Texto { text: modelData[0]; font.pixelSize: 12; color: Estilo.muted } Texto { text: modelData[1]; width: parent.width; wrapMode: Text.WrapAnywhere } }
                    }
                }
                Row { visible: p.cual === "historial"; spacing: 6; Repeater { model: ["Todo", "Permisos", "Traspasos", "Errores"]; Filtro { required property string modelData; text: modelData; checked: p.filtro === modelData; onClicked: p.filtro = modelData } } }
                Column {
                    visible: p.cual === "historial"; width: parent.width; spacing: 8
                    Repeater {
                        id: his
                        model: app.mensajes
                        Rectangle {
                            id: h
                            required property var model
                            readonly property var m: model.m
                            visible: m.clase !== "dia" && m.clase !== "curso" && (p.filtro === "Todo" || p.filtro === "Permisos" && m.clase === "permiso" || p.filtro === "Traspasos" && m.clase === "envio" && m.quien !== "" || p.filtro === "Errores" && (m.clase === "fallo" || m.clase === "respuesta" && m.nota !== ""))
                            width: parent.width; height: visible ? hc.height + 20 : 0; radius: Estilo.radius; color: Estilo.surface; border.color: Estilo.border
                            Column {
                                id: hc; x: 12; y: 10; width: parent.width - 24; spacing: 4
                                RowLayout { width: parent.width; Avatar { visible: h.m.quien !== ""; tipo: h.m.quien; lado: 18 } Texto { Layout.fillWidth: true; font.pixelSize: 12; font.weight: Font.Medium; color: h.m.quien ? Estilo.deIa(h.m.quien) : Estilo.danger; text: Estilo.ia(h.m.quien) || "Tú" } Texto { text: h.m.reloj; font.pixelSize: 11; color: Estilo.muted } }
                                Texto { width: parent.width; wrapMode: Text.Wrap; maximumLineCount: 3; elide: Text.ElideRight; font.pixelSize: 13; text: h.m.permiso ? h.m.permiso.resumen : h.m.texto || h.m.adjuntos.map(f => f.nombre).join(", ") }
                                Texto { visible: !!h.m.permiso; text: h.m.permiso ? h.m.permiso.resultado : ""; font.pixelSize: 12; color: h.m.permiso && h.m.permiso.bien ? Estilo.saved : Estilo.dirty }
                            }
                            MouseArea { anchors.fill: parent; enabled: !!h.m.permiso; cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor; onClicked: p.revisar(h.m.permiso) }
                        }
                    }
                }
                Texto { visible: p.cual === "multimedia" && !(p.chat.archivos || []).length; width: parent.width; wrapMode: Text.Wrap; color: Estilo.muted; text: "Las fotos, los videos, los audios y los documentos de este chat aparecerán aquí." }
                Grid { visible: p.cual === "multimedia" && (p.chat.archivos || []).some(f => f.tipo === "image" || f.tipo === "video"); columns: 3; spacing: 6; Repeater { model: (p.chat.archivos || []).filter(f => f.tipo === "image" || f.tipo === "video"); Adjunto { required property var modelData; f: modelData; cuadro: true; width: (col.width - 12) / 3 } } }
                Column { visible: p.cual === "multimedia" && (p.chat.archivos || []).some(f => f.tipo === "audio"); width: parent.width; spacing: 8; Repeater { model: (p.chat.archivos || []).filter(f => f.tipo === "audio"); Adjunto { required property var modelData; f: modelData; width: col.width } } }
                Column { visible: p.cual === "multimedia" && (p.chat.archivos || []).some(f => f.tipo === "document"); width: parent.width; spacing: 8; Repeater { model: (p.chat.archivos || []).filter(f => f.tipo === "document"); Adjunto { required property var modelData; f: modelData; width: col.width } } }
            }
        }
    }
}
