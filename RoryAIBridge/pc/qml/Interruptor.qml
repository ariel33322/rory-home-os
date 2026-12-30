import QtQuick
import QtQuick.Controls.Basic
Switch {
    id: s
    implicitWidth: 44; implicitHeight: 26; padding: 0
    HoverHandler { cursorShape: Qt.PointingHandCursor }
    indicator: Rectangle {
        width: 44; height: 24; radius: 12; y: 1
        color: s.checked ? Estilo.accent : Estilo.field; border.color: s.visualFocus ? Estilo.strong : Estilo.borderStrong
        Rectangle { width: 18; height: 18; radius: 9; y: 3; x: s.checked ? 23 : 3; color: Estilo.strong; Behavior on x { NumberAnimation { duration: Estilo.fast } } }
    }
}
