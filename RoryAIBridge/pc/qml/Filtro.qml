import QtQuick
import QtQuick.Controls.Basic
AbstractButton {
    id: f
    checkable: false; implicitHeight: 30; leftPadding: 12; rightPadding: 12
    HoverHandler { cursorShape: Qt.PointingHandCursor }
    contentItem: Texto { text: f.text; font.pixelSize: 12; font.weight: Font.Medium; color: f.checked ? Estilo.strong : Estilo.muted; verticalAlignment: Text.AlignVCenter }
    background: Rectangle { radius: 15; color: f.checked ? Estilo.selected : f.hovered ? Estilo.hover : Estilo.surface; border.color: f.checked || f.visualFocus ? Estilo.accent : Estilo.border }
}
