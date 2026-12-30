import QtQuick
import QtQuick.Controls.Basic
ScrollBar { id: b; width: 9; visible: size < 1; contentItem: Rectangle { radius: 4; color: b.pressed ? Estilo.accent : Estilo.borderStrong; opacity: b.active || b.hovered ? 1 : .5 } background: null }
