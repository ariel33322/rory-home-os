import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs
import QtQuick.Layouts
// El chat abierto: cabecera, mensajes y cuadro de texto.
Item {
    id: c
    property var chat: app.chat
    signal revisar(var permiso)
    signal comparar(string tarea)
    signal panel(string cual)
    signal borrar(bool eliminar)
    signal permitir(string proyecto)
    property bool conVuelta: false      // ventana estrecha: la lista está en otra vista
    signal volver()
    property bool buscando: false
    property var hallados: []
    property int actual: 0
    function llano(t) { return t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase() }
    function busca() {
        const q = llano(aguja.text.trim()), h = []
        for (let i = 0; q && i < lista.count; i++) { const m = app.mensajes.data(app.mensajes.index(i, 0), 257); if (m.clase !== "dia" && llano(m.texto + " " + m.adjuntos.map(f => f.nombre).join(" ")).includes(q)) h.push(i) }
        hallados = h; ir(h.length - 1)
    }
    function ir(i) { if (!hallados.length) return; actual = (i + hallados.length) % hallados.length; lista.positionViewAtIndex(hallados[actual], ListView.Center) }
    function cierraBusqueda() { buscando = false; aguja.clear(); hallados = []; campo.forceActiveFocus() }
    function enfoca() { campo.forceActiveFocus() }
    function manda() { if (app.mandar()) lista.alFinal = true }

    Image { anchors.right: parent.right; anchors.bottom: pie.top; anchors.margins: -40; source: "../recursos/panel-rose.svg"; sourceSize.width: 380; opacity: .10 }
    Image { anchors.left: parent.left; anchors.verticalCenter: lista.verticalCenter; source: "../recursos/floral-corner.svg"; sourceSize.height: 480; opacity: .10 }

    Rectangle {
        id: cab
        width: parent.width; height: 64; color: Estilo.surface
        Rectangle { width: parent.width; height: 1; anchors.bottom: parent.bottom; color: Estilo.border }
        Image { source: "../recursos/floral-center.svg"; sourceSize.width: 260; visible: cab.width > 760; anchors.horizontalCenter: parent.horizontalCenter; anchors.verticalCenter: parent.bottom }
        RowLayout {
            anchors.fill: parent; anchors.leftMargin: 18; anchors.rightMargin: 12; spacing: 14
            BotonIcono { visible: c.conVuelta; icono: "back"; text: "Volver a los chats"; onClicked: c.volver() }
            Avatar { tipo: c.chat.tipo || ""; nombre: c.chat.titulo || ""; lado: 42 }
            Column {
                Layout.fillWidth: true
                Titulo { text: c.chat.titulo || ""; width: parent.width; elide: Text.ElideRight }
                Row {
                    spacing: 6; width: parent.width; clip: true
                    Repeater {
                        model: app.ias
                        Row { required property var modelData; visible: c.chat.tipo === "both" ? (c.chat.grupo || []).includes(modelData.id) : c.chat.tipo === modelData.id; spacing: 6
                            Rectangle { width: 8; height: 8; radius: 4; anchors.verticalCenter: parent.verticalCenter; color: modelData.estado === "ready" ? Estilo.saved : modelData.estado === "busy" ? Estilo.codex : modelData.estado === "waiting" ? Estilo.dirty : Estilo.faint }
                            Texto { text: modelData.nombre + (modelData.estado === "ready" ? "" : " " + modelData.texto.toLowerCase()); font.pixelSize: 12; color: Estilo.muted; rightPadding: 8 } }
                    }
                }
            }
            BotonIcono { visible: c.chat.tipo !== "rory"; icono: "documento"; text: "Contexto de este chat"; onClicked: c.panel("contexto") }
            BotonIcono { icono: "lupa"; text: "Buscar en el chat (Ctrl+F)"; elegido: c.buscando; onClicked: c.buscando ? c.cierraBusqueda() : (c.buscando = true, aguja.forceActiveFocus()) }
            BotonIcono {
                id: tres; icono: "more"; text: "Opciones del chat"; onClicked: opciones.open()
                MenuArmidel {
                    id: opciones; y: parent.height + 4; x: parent.width - width
                    Opcion { icono: "plus"; text: "Añadir o quitar IA"; visible: c.chat.tipo === "both"; height: visible ? implicitHeight : 0; onTriggered: c.panel("info") }
                    Repeater { model: [["documento", "Contexto", "contexto"], ["info", "Información", "info"], ["history", "Historial y permisos", "historial"], ["image", "Multimedia", "multimedia"]]; Opcion { required property var modelData; icono: modelData[0]; text: modelData[1]; onTriggered: c.panel(modelData[2]) } }
                    Opcion { icono: "trash"; text: "Vaciar chat"; onTriggered: c.borrar(false) }
                    Opcion { icono: "trash"; text: c.chat.tipo === "both" ? "Eliminar grupo" : "Eliminar chat"; onTriggered: c.borrar(true) }
                }
            }
        }
    }
    Rectangle {
        id: barraBusca
        visible: c.buscando; anchors.top: cab.bottom; width: parent.width; height: visible ? 56 : 0; color: Estilo.surface; z: 2
        RowLayout {
            anchors.fill: parent; anchors.margins: 9; spacing: 8
            Campo { id: aguja; Layout.fillWidth: true; placeholderText: "Buscar en este chat"; onTextChanged: c.busca(); Keys.onReturnPressed: c.ir(c.actual - 1); Keys.onEscapePressed: c.cierraBusqueda() }
            Texto { text: !aguja.text ? "" : c.hallados.length ? (c.actual + 1) + " de " + c.hallados.length : "Sin resultados"; color: Estilo.muted; font.pixelSize: 13 }
            BotonIcono { icono: "up"; text: "Anterior"; onClicked: c.ir(c.actual - 1) }
            BotonIcono { icono: "down"; text: "Siguiente"; onClicked: c.ir(c.actual + 1) }
            BotonIcono { icono: "close"; text: "Cerrar búsqueda"; onClicked: c.cierraBusqueda() }
        }
    }

    ListView {
        id: lista
        property bool alFinal: true
        anchors.top: barraBusca.visible ? barraBusca.bottom : cab.bottom; anchors.bottom: pie.top; width: parent.width
        topMargin: 18; bottomMargin: 14; clip: true; model: app.mensajes; boundsBehavior: Flickable.StopAtBounds; cacheBuffer: 2000
        delegate: Mensaje { required property var model; required property int index; width: ListView.view.width; m: model.m; hallado: c.hallados.length > 0 && c.hallados[c.actual] === index; onRevisar: p => c.revisar(p); onComparar: t => c.comparar(t) }
        onMovementEnded: alFinal = atYEnd
        onContentHeightChanged: if (alFinal) Qt.callLater(positionViewAtEnd)
        onHeightChanged: if (alFinal) Qt.callLater(positionViewAtEnd)
        ScrollBar.vertical: Barra { onPressedChanged: if (!pressed) lista.alFinal = lista.atYEnd }
        WheelHandler { onWheel: e => { lista.contentY = Math.max(lista.originY - lista.topMargin, Math.min(lista.contentY - e.angleDelta.y * .7, Math.max(lista.originY - lista.topMargin, lista.originY + lista.contentHeight + lista.bottomMargin - lista.height))); lista.alFinal = lista.atYEnd } }
    }
    Column {
        visible: lista.count === 0; anchors.centerIn: lista; spacing: 10; width: Math.min(420, lista.width - 40)
        Titulo { anchors.horizontalCenter: parent.horizontalCenter; text: c.chat.tipo === "both" ? "Grupo con " + c.chat.integrantes : "Chat con " + (c.chat.titulo || "") }
        Texto { width: parent.width; wrapMode: Text.Wrap; horizontalAlignment: Text.AlignHCenter; color: Estilo.muted; text: c.chat.tipo === "both" ? "Lo que escribas lo reciben todas. Escribe @ y elige a quién: contestan solo las que llames, en ese orden." : "Lo que escribas aquí solo lo recibe " + (c.chat.titulo || "") + "." }
        Texto { width: parent.width; wrapMode: Text.Wrap; horizontalAlignment: Text.AlignHCenter; color: c.chat.trabajo ? Estilo.saved : Estilo.muted; text: c.chat.tipo === "rory" ? (!c.chat.trabajo ? "Aquí solo conversa: no toca tu PC." : c.chat.nivel === 1 ? "Hace encargos sencillos en tu PC y te pregunta antes de cada uno." : "Hace encargos sencillos en tu PC sin gastar tokens. Solo pregunta antes de cerrar algo delicado.") : c.chat.trabajo ? "Pueden trabajar en la carpeta. Permisos: nivel " + c.chat.nivel + ", " + Estilo.niveles[c.chat.nivel - 1][0].toLowerCase() + "." + (c.chat.tipo === "both" ? ((c.chat.grupo || []).length > 1 ? " Aquí trabaja " + Estilo.ia(c.chat.grupo[0]) + " y las demás revisan, salvo que llames a una." : "") : "") : "" }
    }
    BotonIcono {
        visible: !lista.alFinal && lista.count > 0; icono: "down"; text: "Ir al final"; anchors.right: parent.right; anchors.bottom: pie.top; anchors.margins: 18; onClicked: { lista.alFinal = true; lista.positionViewAtEnd() }
        background: Rectangle { radius: 20; color: Estilo.raised; border.color: Estilo.borderStrong }
    }

    Rectangle {
        id: pie
        anchors.bottom: parent.bottom; width: parent.width; height: abajo.implicitHeight + 20; color: Estilo.surface
        Rectangle { width: parent.width; height: 1; color: Estilo.border }
        ColumnLayout {
            id: abajo
            x: 12; y: 10; width: parent.width - 24; spacing: 8
            RowLayout {
                visible: app.clave !== "" && !c.chat.trabajo && app.estado === "encendido"; spacing: 12
                Texto { Layout.fillWidth: true; wrapMode: Text.Wrap; font.pixelSize: 13; color: Estilo.dirty; text: "Aquí solo conversan: no pueden tocar tu PC." }
                Boton { principal: true; text: "Dejar que trabajen"; onClicked: if (c.chat.carpeta) c.permitir(c.chat.proyecto); else app.empezar(c.chat.proyecto) }
            }
            Rectangle {
                visible: campo.nombres.length > 0; Layout.fillWidth: true; Layout.maximumWidth: 420; implicitHeight: elige.height + 12; radius: Estilo.radius; color: Estilo.raised; border.color: Estilo.borderStrong
                Column {
                    id: elige; objectName: "elige"
                    x: 6; y: 6; width: parent.width - 12
                    Repeater {
                        model: campo.nombres
                        Rectangle {
                            required property var modelData; required property int index
                            width: elige.width; height: 42; radius: 6; color: index === campo.marcado || toque.containsMouse ? Estilo.hover : "transparent"
                            Avatar { tipo: modelData.id === "todos" ? "both" : modelData.id; lado: 28; x: 8; anchors.verticalCenter: parent.verticalCenter }
                            Texto { x: 48; anchors.verticalCenter: parent.verticalCenter; text: modelData.nombre }
                            Texto { anchors.right: parent.right; anchors.rightMargin: 10; anchors.verticalCenter: parent.verticalCenter; text: modelData.encendida ? "" : "apagada"; color: Estilo.dirty; font.pixelSize: 12 }
                            MouseArea { id: toque; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: campo.pone(modelData.id) }
                        }
                    }
                }
            }
            RowLayout {
                visible: app.envio.solo !== ""; spacing: 8
                Texto { text: "Solo para " + app.envio.solo; color: Estilo.text; font.pixelSize: 13; font.weight: Font.Medium }
            }
            RowLayout {
                visible: app.envio.nota !== ""; Layout.fillWidth: true
                Texto { Layout.fillWidth: true; text: app.envio.nota; color: Estilo.dirty; font.pixelSize: 13; wrapMode: Text.Wrap }
                Boton { visible: app.ias.some(i => !i.encendida); text: "Encender IA"; implicitHeight: 30; font.pixelSize: 13; onClicked: c.panel("ias") }
            }
            Flow {
                visible: app.adjuntos.length > 0 || app.subiendo > 0; spacing: 8; Layout.fillWidth: true
                Repeater {
                    model: app.adjuntos
                    Rectangle {
                        required property var modelData; required property int index
                        width: 220; height: 54; radius: Estilo.radius; color: Estilo.field; border.color: Estilo.border
                        Image { id: mini; visible: modelData.mini !== ""; source: modelData.mini; width: 42; height: 42; x: 6; y: 6; fillMode: Image.PreserveAspectCrop; sourceSize.width: 120 }
                        Icono { visible: !mini.visible; nombre: modelData.tipo === "audio" ? "wave" : "documento"; lado: 32; x: 10; y: 11; color: Estilo.danger }
                        Texto { x: 56; width: 118; anchors.verticalCenter: parent.verticalCenter; text: modelData.nombre; elide: Text.ElideMiddle; font.pixelSize: 13 }
                        BotonIcono { icono: "close"; text: "Quitar"; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; onClicked: app.quitarAdjunto(index) }
                    }
                }
                Texto { visible: app.subiendo > 0; text: "Preparando archivo…"; color: Estilo.muted; height: 54; verticalAlignment: Text.AlignVCenter }
            }
            RowLayout {
                spacing: 8
                BotonIcono { icono: "clip"; text: "Adjuntar fotos, videos, audios o documentos"; Layout.alignment: Qt.AlignBottom; implicitHeight: 44; onClicked: elegir.open() }
                Rectangle {
                    Layout.fillWidth: true; implicitHeight: Math.min(150, Math.max(44, campo.implicitHeight)); radius: 12; color: Estilo.field; border.color: campo.activeFocus ? Estilo.accent : Estilo.border
                    ScrollView {
                        anchors.fill: parent; ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                        TextArea {
                            id: campo
                            objectName: "campo"
                            // Lo escrito tras una @ junto al cursor, o null. Con el nombre completo ya no se sugiere.
                            readonly property var llamada: { const m = c.chat.tipo === "both" && !cerrada && /(?:^|[\s(\[{,;:.¿?¡!\/])@([a-z]*)$/i.exec(text.slice(0, cursorPosition)); return m && !/^[\w@-]/.test(text.slice(cursorPosition)) ? m[1].toLowerCase() : null }
                            readonly property var nombres: llamada === null ? [] : app.ias.filter(i => (c.chat.grupo || []).includes(i.id)).concat([{id: "todos", nombre: "Todas", encendida: true}]).filter(i => i.id.startsWith(llamada) && i.id !== llamada)
                            property int marcado: 0
                            property bool cerrada: false
                            onLlamadaChanged: marcado = 0
                            function pone(id) { const a = cursorPosition - llamada.length; remove(a, cursorPosition); insert(a, id + (/^\s/.test(text.slice(a)) ? "" : " ")); if (/\s/.test(text.charAt(cursorPosition))) cursorPosition++; forceActiveFocus() }
                            Accessible.name: "Mensaje"
                            placeholderText: c.chat.tipo === "rory" ? "Habla con Rory o pídele algo: abre Dolphin, pon música de…" : "Escribe un mensaje"; placeholderTextColor: Estilo.faint; color: Estilo.text; font.pixelSize: 14; wrapMode: TextArea.Wrap; textFormat: TextEdit.PlainText
                            selectionColor: Estilo.accent; selectedTextColor: Estilo.sobreAcento; leftPadding: 14; rightPadding: 14; topPadding: 12; bottomPadding: 12; background: null
                            onTextChanged: { cerrada = false; if (text !== app.borrador) app.escribe(text) }
                            Keys.onPressed: e => {
                                const n = nombres.length
                                if (n && (e.key === Qt.Key_Up || e.key === Qt.Key_Down)) { e.accepted = true; marcado = (marcado + (e.key === Qt.Key_Up ? n - 1 : 1)) % n }
                                else if (n && (e.key === Qt.Key_Return || e.key === Qt.Key_Enter || e.key === Qt.Key_Tab)) { e.accepted = true; pone(nombres[marcado].id) }
                                else if (n && e.key === Qt.Key_Escape) { e.accepted = true; cerrada = true }
                                else if ((e.key === Qt.Key_Return || e.key === Qt.Key_Enter) && !(e.modifiers & Qt.ShiftModifier)) { e.accepted = true; c.manda() }
                                else if (e.matches(StandardKey.Paste) && app.pegar()) e.accepted = true
                            }
                        }
                    }
                }
                Boton { principal: true; implicitWidth: 50; implicitHeight: 44; Layout.alignment: Qt.AlignBottom; enabled: app.envio.puede; Accessible.name: "Enviar"; onClicked: c.manda(); contentItem: Item { Icono { anchors.centerIn: parent; nombre: "enviar"; color: Estilo.sobreAcento } } }
            }
        }
    }
    DropArea { id: suelta; anchors.fill: parent; keys: ["text/uri-list"]; onDropped: d => { app.adjuntar(d.urls); d.accept() } }
    Rectangle { anchors.fill: parent; visible: suelta.containsDrag; color: "#d0120a0e"; border.color: Estilo.accent; border.width: 2; radius: Estilo.cardRadius; Titulo { anchors.centerIn: parent; text: "Suelta aquí los archivos" } }
    FileDialog { id: elegir; title: "Adjuntar"; fileMode: FileDialog.OpenFiles; onAccepted: app.adjuntar(selectedFiles) }
    Connections {
        target: app
        function onCambiaBorrador() { if (campo.text !== app.borrador) { campo.text = app.borrador; campo.cursorPosition = campo.length } }
        function onAbrirChatPedido() { c.cierraBusqueda(); lista.alFinal = true; lista.positionViewAtEnd() }
    }
    Shortcut { sequences: [StandardKey.Find]; enabled: c.visible; onActivated: { c.buscando = true; aguja.forceActiveFocus() } }
}
