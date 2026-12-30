import QtQuick
import QtQuick.Controls.Basic
AbstractButton {
    id: b
    property string icono
    property bool elegido: false
    property color tinta: elegido ? Estilo.strong : Estilo.muted
    implicitWidth: 40; implicitHeight: 40
    opacity: enabled ? 1 : .4
    Accessible.name: text
    HoverHandler { cursorShape: Qt.PointingHandCursor }
    ToolTip { visible: b.hovered && b.text; delay: 500; text: b.text; contentItem: Texto { text: b.text; font.pixelSize: 12 } background: Rectangle { color: Estilo.surface; border.color: Estilo.borderStrong; radius: 6 } }
    background: Rectangle { radius: Estilo.radius; color: b.elegido ? Estilo.selected : b.hovered ? Estilo.hover : "transparent"; border.color: Estilo.accent; border.width: b.visualFocus ? 2 : 0; Behavior on color { ColorAnimation { duration: Estilo.fast } } }
    contentItem: Item { Icono { anchors.centerIn: parent; nombre: b.icono; color: b.tinta } }
}
