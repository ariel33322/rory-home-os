import QtQuick
import QtQuick.Controls.Basic
Button {
    id: b
    property bool principal: false
    property bool peligro: false
    implicitHeight: 38; leftPadding: 16; rightPadding: 16
    font.pixelSize: 14; font.weight: Font.Medium
    opacity: enabled ? 1 : .45
    HoverHandler { cursorShape: Qt.PointingHandCursor }
    contentItem: Text { text: b.text; font: b.font; color: b.principal ? Estilo.sobreAcento : b.peligro ? Estilo.danger : Estilo.text; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight }
    background: Rectangle {
        radius: Estilo.radius
        color: b.principal ? (b.down ? Estilo.accent2 : b.hovered ? Qt.lighter(Estilo.accent, 1.12) : Estilo.accent) : b.down ? Estilo.selected : b.hovered ? Estilo.hover : Estilo.raised
        border.color: b.visualFocus ? Estilo.strong : b.principal ? "transparent" : Estilo.border; border.width: b.visualFocus ? 2 : 1
        Behavior on color { ColorAnimation { duration: Estilo.fast } }
    }
}
