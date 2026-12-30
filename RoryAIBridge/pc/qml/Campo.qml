import QtQuick
import QtQuick.Controls.Basic
TextField {
    implicitHeight: 38; leftPadding: 12; rightPadding: 12
    color: Estilo.text; placeholderTextColor: Estilo.faint; font.pixelSize: 14
    selectionColor: Estilo.accent; selectedTextColor: Estilo.sobreAcento
    background: Rectangle { radius: Estilo.radius; color: Estilo.field; border.color: parent.activeFocus ? Estilo.accent : Estilo.border }
}
