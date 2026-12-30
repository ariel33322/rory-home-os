import QtQuick
import QtQuick.Layouts
// Nivel de permisos de un proyecto, del 1 (pregunta todo) al 5 (no pregunta nada). Se elige leyendo qué da cada uno.
Column {
    id: n
    property string proyecto
    property string nombre
    property int nivel: 2
    spacing: 8
    RowLayout {
        width: parent.width; spacing: 10
        Texto { Layout.fillWidth: true; wrapMode: Text.Wrap; text: "Permisos: nivel " + n.nivel + " · " + Estilo.niveles[n.nivel - 1][0] }
        Boton { implicitHeight: 32; font.pixelSize: 13; text: "Cambiar nivel"; enabled: app.estado === "encendido"; onClicked: elegir.open() }
    }
    Texto { width: parent.width; wrapMode: Text.Wrap; font.pixelSize: 12; color: n.nivel > 3 ? Estilo.dirty : Estilo.muted; text: Estilo.niveles[n.nivel - 1][1] }
    Dialogo {
        id: elegir
        objectName: "niveles-" + n.proyecto
        property int elegido: 2
        onAboutToShow: elegido = n.nivel
        titulo: "Permisos en " + n.nombre
        Repeater {
            model: Estilo.niveles
            Rectangle {
                id: f
                required property int index
                required property var modelData
                readonly property bool este: elegir.elegido === index + 1
                width: parent.width; height: textos.height + 20; radius: Estilo.radius
                color: este ? Estilo.selected : raton.containsMouse ? Estilo.hover : Estilo.field; border.color: este || activeFocus ? Estilo.accent : Estilo.border
                activeFocusOnTab: true; Accessible.role: Accessible.RadioButton; Accessible.name: "Nivel " + (index + 1) + ", " + modelData[0]; Accessible.description: modelData[1]; Accessible.checked: este
                Keys.onSpacePressed: elegir.elegido = index + 1
                MouseArea { id: raton; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: elegir.elegido = f.index + 1 }
                Titulo { x: 14; anchors.verticalCenter: parent.verticalCenter; text: String(f.index + 1); font.pixelSize: 20 }
                Column { id: textos; x: 44; y: 10; width: parent.width - 56; spacing: 2
                    Texto { text: f.modelData[0]; font.weight: Font.DemiBold }
                    Texto { width: parent.width; wrapMode: Text.Wrap; font.pixelSize: 12; color: Estilo.muted; text: f.modelData[1] } }
            }
        }
        Texto { visible: text !== ""; width: parent.width; wrapMode: Text.Wrap; font.pixelSize: 13; color: Estilo.dirty; text: Estilo.niveles[elegir.elegido - 1][2] }
        RowLayout { width: parent.width; Item { Layout.fillWidth: true } Boton { text: "Cancelar"; onClicked: elegir.close() } Boton { principal: true; text: "Poner nivel " + elegir.elegido; enabled: elegir.elegido !== n.nivel; onClicked: { app.ponerNivel(n.proyecto, elegir.elegido); elegir.close() } } }
    }
}
