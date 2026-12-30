import QtQuick
import QtQuick.Controls.Basic
Popup {
    id: d
    property string titulo
    default property alias dentro: cuerpo.data
    parent: Overlay.overlay; anchors.centerIn: parent
    modal: true; focus: true; padding: 24
    width: Math.min(560, parent ? parent.width - 48 : 560)
    Overlay.modal: Rectangle { color: "#b0080406" }
    enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Estilo.fast } }
    background: Rectangle {
        color: Estilo.surface; border.color: Estilo.borderStrong; radius: Estilo.cardRadius
        Image { source: "../recursos/floral-center.svg"; sourceSize.width: 260; anchors.horizontalCenter: parent.horizontalCenter; anchors.verticalCenter: parent.top }
    }
    contentItem: Column {
        spacing: 14
        Item {
            width: parent.width; height: 40
            Titulo { text: d.titulo; font.pixelSize: 20; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 48; elide: Text.ElideRight }
            BotonIcono { icono: "close"; text: "Cerrar"; anchors.right: parent.right; onClicked: d.close() }
        }
        Column { id: cuerpo; width: parent.width; spacing: 12 }
    }
}
