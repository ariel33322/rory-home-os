import QtQuick
Rectangle { default property alias dentro: c.data; property alias espacio: c.spacing; width: parent ? parent.width : 0; height: c.height + 36; radius: Estilo.cardRadius; color: Estilo.surface; border.color: Estilo.border; Column { id: c; x: 18; y: 18; width: parent.width - 36; spacing: 12 } }
