import QtQuick
import QtQuick.Controls.Basic
MenuItem {
    id: o
    property string icono
    implicitHeight: 42
    contentItem: Row { spacing: 14; leftPadding: 8; Icono { nombre: o.icono; lado: 20; color: Estilo.muted; anchors.verticalCenter: parent.verticalCenter } Texto { text: o.text; anchors.verticalCenter: parent.verticalCenter } }
    background: Rectangle { radius: 6; color: o.highlighted || o.hovered ? Estilo.hover : "transparent" }
}
