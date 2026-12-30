import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
Item {
    id: l
    clip: true
    property string filtro: "Todos"
    signal nuevo(string cual)
    signal borrar(var chat, bool eliminar)
    function llano(t) { return t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase() }
    readonly property var vistos: app.chats.filter(c => (filtro === "Todos" || filtro === "Sin leer" && (c.nuevas > 0 || c.espera) || filtro === "Grupos" && c.tipo === "both" || filtro === "Individuales" && c.tipo !== "both") && llano(c.titulo + " " + c.sub + " " + c.vista).includes(llano(busca.text)))
    MenuArmidel {
        id: quitar
        property var chat: ({tipo: ""})
        Opcion { icono: "trash"; text: "Vaciar chat"; onTriggered: l.borrar(quitar.chat, false) }
        Opcion { icono: "trash"; text: quitar.chat.tipo === "both" ? "Eliminar grupo" : "Eliminar chat"; onTriggered: l.borrar(quitar.chat, true) }
    }
    ColumnLayout {
        anchors.fill: parent; spacing: 0
        RowLayout {
            Layout.margins: 16; Layout.bottomMargin: 10; spacing: 10
            Titulo { text: "Armidel"; font.pixelSize: 23; Layout.fillWidth: true }
            BotonIcono {
                icono: "plus"; text: "Nuevo chat"; onClicked: menu.open()
                MenuArmidel { id: menu; y: parent.height + 4; x: parent.width - width
                    Repeater { model: [["chat", "Chat con Rory", "rory"], ["chat", "Chat con Codex", "codex"], ["chat", "Chat con Claude", "claude"], ["chat", "Chat con Antigravity", "antigravity"], ["import", "Importar proyectos", "importar"], ["folder", "Nuevo proyecto", "proyecto"], ["phone", "Vincular teléfono", "telefono"]]; Opcion { required property var modelData; icono: modelData[0]; text: modelData[1]; onTriggered: l.nuevo(modelData[2]) } } }
            }
        }
        Campo { id: busca; Layout.fillWidth: true; Layout.leftMargin: 16; Layout.rightMargin: 16; leftPadding: 40; placeholderText: "Buscar un chat"; Icono { nombre: "lupa"; lado: 18; color: Estilo.faint; x: 13; anchors.verticalCenter: parent.verticalCenter } }
        Flow {
            Layout.fillWidth: true; Layout.margins: 16; Layout.topMargin: 10; Layout.bottomMargin: 10; spacing: 6
            Repeater { model: ["Todos", "Sin leer", "Grupos", "Individuales"]; Filtro { required property string modelData; text: modelData; checked: l.filtro === modelData; onClicked: l.filtro = modelData } }
        }
        ListView {
            Layout.fillWidth: true; Layout.fillHeight: true; clip: true; model: l.vistos; boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: Barra {}
            delegate: ItemDelegate {
                id: d
                required property var modelData
                readonly property bool elegido: modelData.clave === app.clave
                width: ListView.view.width; height: 76; onClicked: app.abrir(modelData.proyecto, modelData.tipo)
                Accessible.name: modelData.titulo + ". " + modelData.vista
                TapHandler { acceptedButtons: Qt.RightButton; onTapped: { quitar.chat = d.modelData; quitar.popup() } }
                HoverHandler { cursorShape: Qt.PointingHandCursor }
                background: Rectangle {
                    color: d.elegido ? Estilo.selected : d.hovered || d.visualFocus ? Estilo.hover : "transparent"
                    Rectangle { width: 3; height: parent.height; color: Estilo.accent; visible: d.elegido }
                    Rectangle { x: 78; width: parent.width - 78; height: 1; anchors.bottom: parent.bottom; color: Estilo.border; opacity: .6 }
                }
                contentItem: RowLayout {
                    spacing: 14
                    Avatar { tipo: d.modelData.tipo; nombre: d.modelData.titulo; Layout.leftMargin: 6 }
                    ColumnLayout {
                        spacing: 3; Layout.fillWidth: true
                        RowLayout {
                            Titulo { text: d.modelData.titulo; font.pixelSize: 15; elide: Text.ElideRight }
                            Texto { text: d.modelData.sub; color: Estilo.faint; font.pixelSize: 12; Layout.fillWidth: true; elide: Text.ElideRight }
                            Texto { text: d.modelData.reloj; font.pixelSize: 12; color: d.modelData.nuevas ? Estilo.danger : Estilo.muted }
                        }
                        RowLayout {
                            Texto { Layout.fillWidth: true; text: d.modelData.vista; elide: Text.ElideRight; font.pixelSize: 13; color: d.modelData.espera ? Estilo.dirty : d.modelData.activo ? Estilo.codex : Estilo.muted }
                            Rectangle { visible: d.modelData.nuevas > 0; implicitWidth: Math.max(20, n.width + 10); implicitHeight: 20; radius: 10; color: Estilo.accent; Texto { id: n; anchors.centerIn: parent; text: d.modelData.nuevas; font.pixelSize: 11; font.weight: Font.Bold; color: Estilo.sobreAcento } }
                        }
                    }
                }
            }
            Texto { visible: parent.count === 0; anchors.centerIn: parent; width: parent.width - 60; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.Wrap; color: Estilo.muted; text: app.chats.length ? "Ningún chat coincide" : app.estado === "encendido" ? "Crea un proyecto con + para empezar" : "" }
        }
    }
}
