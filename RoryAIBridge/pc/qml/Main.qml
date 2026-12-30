import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
ApplicationWindow {
    id: ventana
    property bool conBandeja: false
    property string pagina: "chats"
    property string panel: ""
    property bool avisado: false
    // Hyprland reparte la pantalla y puede dejar la ventana estrecha: entonces se ve la lista o el chat, y el panel ocupa el sitio del chat.
    readonly property bool estrecha: width < 860
    readonly property bool sinSitio: width < 1190
    property bool verLista: false
    readonly property bool enLista: pagina === "chats" && estrecha && (verLista || !app.chat.titulo)
    readonly property bool leyendo: active && pagina === "chats" && !enLista
    width: 1280; height: 800; minimumWidth: 520; minimumHeight: 560; visible: true
    title: "Armidel"; color: Estilo.bg
    onLeyendoChanged: app.delante(leyendo)
    Connections { target: app; function onAbrirChatPedido() { ventana.verLista = false } }
    onClosing: e => { if (conBandeja && app.estado === "encendido") { e.accepted = false; hide(); if (!avisado) { avisado = true; app.notifica("Armidel sigue abierta", "El teléfono continúa conectado. Para cerrarla usa Salir en la bandeja.") } } else app.salir() }
    function muestra() { show(); raise(); requestActivate() }
    function nuevo(cual) {
        if (cual === "importar") { pagina = "proyectos"; proyectos.importa() }
        else if (cual === "proyecto") { pagina = "proyectos"; proyectos.crear() }
        else if (cual === "telefono") { pagina = "telefonos"; telefonos.vincular() }
        else if (!app.proyectos.some(p => p.id !== "General")) app.suelto(cual)
        else { sobre.ia = cual; sobre.open() }
    }
    readonly property int pendientes: app.chats.filter(c => c.espera).length
    readonly property int nuevas: app.chats.reduce((n, c) => n + c.nuevas, 0)

    RowLayout {
        anchors.fill: parent; spacing: 0
        Rectangle {
            Layout.fillHeight: true; implicitWidth: 66; color: Estilo.surface
            Rectangle { width: 1; height: parent.height; anchors.right: parent.right; color: Estilo.border }
            Image { source: "../recursos/logo.png"; width: 46; height: 46; x: 10; y: 12; mipmap: true; fillMode: Image.PreserveAspectFit }
            Column {
                x: 10; y: 78; spacing: 8
                Repeater {
                    model: [["chats", "chat", "Chats"], ["proyectos", "folder", "Proyectos"], ["telefonos", "phone", "Teléfonos"], ["ias", "sparkle", "Inteligencias"]]
                    BotonIcono {
                        required property var modelData
                        width: 46; height: 46; icono: modelData[1]; text: modelData[2]; elegido: ventana.pagina === modelData[0]; onClicked: ventana.pagina = modelData[0]
                        Rectangle { visible: modelData[0] === "chats" && ventana.nuevas + ventana.pendientes > 0; width: 18; height: 18; radius: 9; x: 27; y: 1; color: ventana.pendientes ? Estilo.dirty : Estilo.accent; Texto { anchors.centerIn: parent; font.pixelSize: 10; font.weight: Font.Bold; color: ventana.pendientes ? "#120a0e" : Estilo.sobreAcento; text: ventana.nuevas + ventana.pendientes } }
                        Rectangle { visible: modelData[0] === "ias" && !app.ias.some(i => i.encendida); width: 10; height: 10; radius: 5; x: 32; y: 5; color: Estilo.dirty }
                    }
                }
            }
            BotonIcono { width: 46; height: 46; x: 10; anchors.bottom: parent.bottom; anchors.bottomMargin: 28; icono: "wifi"; text: "Puente: " + app.estado; elegido: ventana.pagina === "puente"; tinta: app.estado === "encendido" ? Estilo.saved : Estilo.dirty; onClicked: ventana.pagina = "puente" }
            Texto { width: 65; horizontalAlignment: Text.AlignHCenter; anchors.bottom: parent.bottom; anchors.bottomMargin: 9; text: "v" + app.version; font.pixelSize: 11; color: Estilo.muted }
        }
        ListaChats { visible: ventana.pagina === "chats" && (!ventana.estrecha || ventana.enLista); Layout.fillHeight: true; Layout.fillWidth: ventana.enLista; Layout.minimumWidth: 336; Layout.preferredWidth: Math.max(336, Math.min(390, ventana.width * .3)); onNuevo: c => ventana.nuevo(c); onBorrar: (c, e) => borrado.pregunta(c.proyecto, c.tipo, c.titulo, e) }
        Rectangle { visible: ventana.pagina === "chats" && !ventana.estrecha; Layout.fillHeight: true; implicitWidth: 1; color: Estilo.border }
        Item {
            visible: !ventana.enLista; Layout.fillWidth: true; Layout.fillHeight: true
            ColumnLayout {
                anchors.fill: parent; spacing: 0
                Rectangle {
                    visible: app.estado !== "encendido"; Layout.fillWidth: true; implicitHeight: 52; color: Estilo.accentSoft
                    RowLayout { anchors.fill: parent; anchors.leftMargin: 18; anchors.rightMargin: 12; Texto { Layout.fillWidth: true; elide: Text.ElideRight; color: Estilo.dirty; text: app.detalle || "El puente está apagado" } Boton { visible: app.estado === "apagado" || app.estado === "error"; text: "Iniciar"; onClicked: app.arrancar() } }
                }
                Item {
                    Layout.fillWidth: true; Layout.fillHeight: true
                    RowLayout {
                        anchors.fill: parent; spacing: 0; visible: ventana.pagina === "chats" && !!app.chat.titulo
                        Conversacion { id: conv; visible: !(ventana.sinSitio && ventana.panel !== ""); conVuelta: ventana.estrecha; onVolver: ventana.verLista = true; onPermitir: p => proyectos.permite(p); onBorrar: e => borrado.pregunta(app.chat.proyecto, app.chat.tipo, app.chat.titulo, e); Layout.fillWidth: true; Layout.fillHeight: true; onRevisar: x => permiso.muestra(x); onComparar: t => cambios.muestra(t); onPanel: x => { if (x === "ias") ventana.pagina = "ias"; else ventana.panel = x } }
                        PanelChat { visible: ventana.panel !== ""; Layout.fillHeight: true; Layout.fillWidth: ventana.sinSitio; Layout.preferredWidth: 340; cual: ventana.panel; onCerrar: ventana.panel = ""; onRevisar: x => permiso.muestra(x) }
                    }
                    Item {
                        anchors.fill: parent; visible: ventana.pagina === "chats" && !app.chat.titulo
                        Column {
                            anchors.centerIn: parent; spacing: 16; width: 460
                            Image { source: "../recursos/panel-rose.svg"; sourceSize.width: 210; anchors.horizontalCenter: parent.horizontalCenter }
                            Image { source: "../recursos/floral-center.svg"; sourceSize.width: 440; anchors.horizontalCenter: parent.horizontalCenter }
                            Titulo { text: "Armidel en " + app.nombrePc; font.pixelSize: 24; anchors.horizontalCenter: parent.horizontalCenter }
                            Texto { width: parent.width; wrapMode: Text.Wrap; horizontalAlignment: Text.AlignHCenter; color: Estilo.muted; text: "Elige un chat. Lo que escribas aquí aparece también en tu teléfono." }
                            Boton { visible: app.estado === "encendido" && !app.ias.some(i => i.encendida); principal: true; text: "Encender las IA"; anchors.horizontalCenter: parent.horizontalCenter; onClicked: ventana.pagina = "ias" }
                        }
                    }
                    PaginaProyectos { id: proyectos; onEliminar: p => borrado.pregunta(p.id, "both", p.nombre, true); anchors.fill: parent; visible: ventana.pagina === "proyectos" }
                    PaginaTelefonos { id: telefonos; anchors.fill: parent; visible: ventana.pagina === "telefonos" }
                    PaginaIas { anchors.fill: parent; visible: ventana.pagina === "ias" }
                    PaginaPuente { anchors.fill: parent; visible: ventana.pagina === "puente" }
                }
            }
        }
    }
    Dialogo {
        id: permiso; objectName: "permiso"
        property var p: ({resumen: "", efecto: "", carpeta: "", ordenes: [], archivos: [], caduca: 0, viva: false, resultado: "", quien: "", id: "", proyecto: "", recortado: false})
        property int queda: 0
        readonly property bool puede: p.viva && queda > 0
        onAboutToShow: cuenta()
        function muestra(x) { p = x; open() }
        function cuenta() { queda = Math.max(0, p.caduca - Date.now() / 1000) }
        titulo: p.resumen; width: Math.min(700, ventana.width - 48)
        Timer { interval: 1000; repeat: true; running: permiso.visible; onTriggered: permiso.cuenta() }
        Row { spacing: 8; Avatar { tipo: permiso.p.quien; lado: 22 } Texto { text: Estilo.ia(permiso.p.quien) + " · " + permiso.p.proyecto; color: Estilo.deIa(permiso.p.quien); anchors.verticalCenter: parent.verticalCenter } }
        Texto { width: parent.width; wrapMode: Text.Wrap; text: permiso.p.efecto }
        Texto { width: parent.width; wrapMode: Text.WrapAnywhere; color: Estilo.muted; font.pixelSize: 13; text: "Carpeta: " + permiso.p.carpeta + (permiso.p.ordenes.length ? "\nOrden que se ejecutará:" : "\nÓrdenes: ninguna") }
        ScrollView {
            width: parent.width; height: Math.min(300, diffs.height + 20); clip: true
            background: Rectangle { color: Estilo.field; radius: Estilo.radius; border.color: Estilo.border }
            Column { id: diffs; padding: 10; spacing: 8; Repeater { model: permiso.p.ordenes; Texto { required property string modelData; text: modelData; width: 620; wrapMode: Text.WrapAnywhere; font.family: "monospace"; font.pixelSize: 13 } } Repeater { model: permiso.p.archivos; Column { required property var modelData; Texto { text: modelData.cambio + ": " + modelData.ruta; font.weight: Font.DemiBold } Texto { text: modelData.diff; font.family: "monospace"; font.pixelSize: 12 } } } }
        }
        Texto { text: permiso.puede ? "Vale solo para esta acción. Caduca en " + Math.floor(permiso.queda / 60) + ":" + String(permiso.queda % 60).padStart(2, "0") : permiso.p.viva ? "Caducó. No se ejecutó" : permiso.p.resultado; color: permiso.p.bien ? Estilo.saved : Estilo.dirty; font.pixelSize: 13 }
        RowLayout { visible: permiso.puede; width: parent.width; Item { Layout.fillWidth: true } Boton { text: "Rechazar"; onClicked: { app.decidir(permiso.p.id, false); permiso.close() } } Boton { principal: true; text: "Autorizar"; enabled: !permiso.p.recortado; onClicked: { app.decidir(permiso.p.id, true); permiso.close() } } }
    }
    Dialogo {
        id: cambios; objectName: "cambios"
        property var c: ({id: "", quien: "", proyecto: "", puede: false, total: 0, archivos: []})
        function muestra(t) { const x = app.verCambios(t); if (x.id) { c = x; open() } }
        titulo: c.total === 1 ? "Un archivo cambiado" : c.total + " archivos cambiados"; width: Math.min(760, ventana.width - 48)
        Row { spacing: 8; Avatar { tipo: cambios.c.quien; lado: 22 } Texto { text: Estilo.ia(cambios.c.quien) + " · " + cambios.c.proyecto; color: Estilo.deIa(cambios.c.quien); anchors.verticalCenter: parent.verticalCenter } }
        ScrollView {
            id: visor
            width: parent.width; height: Math.min(ventana.height - 330, lista.height + 20); clip: true; contentWidth: availableWidth
            background: Rectangle { color: Estilo.field; radius: Estilo.radius; border.color: Estilo.border }
            Column {
                id: lista; padding: 10; spacing: 10
                Repeater {
                    model: cambios.c.archivos
                    Column {
                        id: uno; required property var modelData; width: visor.availableWidth - 20; spacing: 2
                        Texto { text: uno.modelData.cambio + ": " + uno.modelData.ruta; font.weight: Font.DemiBold; width: parent.width; wrapMode: Text.WrapAnywhere }
                        Texto { visible: text !== ""; text: uno.modelData.nota; color: Estilo.dirty; font.pixelSize: 12; width: parent.width; wrapMode: Text.Wrap }
                        Texto { visible: text !== ""; text: uno.modelData.diff; textFormat: Text.PlainText; font.family: "monospace"; font.pixelSize: 12; width: parent.width; wrapMode: Text.WrapAnywhere }
                    }
                }
            }
        }
        Texto { visible: cambios.c.puede; width: parent.width; wrapMode: Text.Wrap; color: Estilo.muted; font.pixelSize: 13; text: "Deshacer devuelve estos archivos a como estaban antes de este turno. No revierte lo que se instaló ni lo hecho fuera de tus proyectos." }
        RowLayout { width: parent.width; Item { Layout.fillWidth: true } Boton { text: "Cerrar"; onClicked: cambios.close() } Boton { visible: cambios.c.puede; peligro: true; text: "Deshacer cambios"; onClicked: { if (app.deshacer(cambios.c.id)) cambios.close() } } }
    }
    Dialogo {
        id: borrado
        objectName: "borrado"
        property string proyecto
        property string tipo
        property string nombre
        property bool eliminar
        function pregunta(p, t, n, e) { proyecto = p; tipo = t; nombre = n; eliminar = e; open() }
        titulo: (eliminar ? "¿Eliminar " : "¿Vaciar ") + nombre + "?"
        Texto { width: parent.width; wrapMode: Text.Wrap; text: (borrado.eliminar && borrado.tipo === "both" ? "Se borran el grupo, sus chats individuales, su contexto y los archivos que enviaste." : "Se borran sus mensajes, su contexto y los archivos que enviaste.") + " También desaparece del teléfono y no se puede deshacer." }
        Texto { width: parent.width; wrapMode: Text.Wrap; color: Estilo.saved; text: "La carpeta del proyecto y sus archivos no se tocan." }
        RowLayout { width: parent.width; Item { Layout.fillWidth: true } Boton { text: "Cancelar"; onClicked: borrado.close() } Boton { peligro: true; text: borrado.eliminar ? "Eliminar" : "Vaciar"; onClicked: { app.borrarChat(borrado.proyecto, borrado.tipo, borrado.eliminar); borrado.close() } } }
    }
    Dialogo {
        id: sobre
        property string ia
        titulo: "¿Sobre qué proyecto?"
        Boton { principal: true; width: parent.width; text: "Sin proyecto"; onClicked: { sobre.close(); app.suelto(sobre.ia) } }
        Repeater { model: app.proyectos.filter(p => p.id !== "General"); Boton { required property var modelData; width: parent.width; text: modelData.nombre; onClicked: { sobre.close(); app.abrir(modelData.id, sobre.ia) } } }
    }
    Rectangle {
        id: tostada
        function di(t) { tt.text = t; visible = true; cierra.restart() }
        visible: false; anchors.horizontalCenter: parent.horizontalCenter; anchors.bottom: parent.bottom; anchors.bottomMargin: 90; z: 9
        width: Math.min(560, tt.implicitWidth + 40); height: tt.height + 24; radius: 10; color: Estilo.raised; border.color: Estilo.accent
        Texto { id: tt; anchors.centerIn: parent; width: Math.min(implicitWidth, 520); wrapMode: Text.Wrap; horizontalAlignment: Text.AlignHCenter }
        Timer { id: cierra; interval: 4500; onTriggered: tostada.visible = false }
    }
    Connections { target: app; function onAviso(t) { tostada.di(t) } function onOfrecerImportar() { ventana.pagina = "proyectos"; proyectos.importa() } function onMostrar() { ventana.muestra() } function onAbrirChatPedido() { ventana.pagina = "chats"; conv.enfoca() } }
}
