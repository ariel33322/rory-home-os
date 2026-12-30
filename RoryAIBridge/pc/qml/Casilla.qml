import QtQuick
import QtQuick.Controls.Basic
CheckBox {
    id: c
    padding: 4; spacing: 10; font.pixelSize: 14
    HoverHandler { cursorShape: Qt.PointingHandCursor }
    indicator: Rectangle { width: 20; height: 20; radius: 5; x: c.leftPadding; y: (c.height - height) / 2; color: c.checked ? Estilo.accent : Estilo.field; border.color: c.visualFocus ? Estilo.strong : Estilo.borderStrong; Icono { anchors.centerIn: parent; visible: c.checked; nombre: "check"; lado: 16; color: Estilo.sobreAcento } }
    contentItem: Texto { text: c.text; font: c.font; leftPadding: c.indicator.width + c.spacing; verticalAlignment: Text.AlignVCenter; wrapMode: Text.Wrap }
}
