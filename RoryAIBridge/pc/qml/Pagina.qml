import QtQuick
import QtQuick.Controls.Basic
// Página de ajustes con el encabezado floral de Studio.
Flickable {
    id: f
    property string titulo
    property string texto
    default property alias dentro: cuerpo.data
    clip: true; contentHeight: todo.height + 60; boundsBehavior: Flickable.StopAtBounds; ScrollBar.vertical: Barra {}
    Column {
        id: todo
        width: Math.min(760, f.width - 64); anchors.horizontalCenter: parent.horizontalCenter; y: 30; spacing: 16
        Titulo { text: f.titulo; font.pixelSize: 24 }
        Texto { text: f.texto; width: parent.width; wrapMode: Text.Wrap; color: Estilo.muted }
        Image { source: "../recursos/floral-center.svg"; sourceSize.width: 420; anchors.horizontalCenter: parent.horizontalCenter }
        Column { id: cuerpo; width: parent.width; spacing: 14 }
    }
}
