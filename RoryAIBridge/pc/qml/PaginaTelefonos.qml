import QtQuick
import QtQuick.Layouts
Pagina {
    id: p
    function vincular() { elegir.open() }
    titulo: "Teléfonos"; texto: "Los chats que ves aquí son los mismos que los del teléfono. Deben estar en la misma red Wi-Fi."
    Boton { principal: true; text: "Vincular un teléfono"; enabled: app.estado === "encendido"; onClicked: p.vincular() }
    Repeater {
        model: app.telefonos
        Tarjeta {
            id: t
            required property var modelData
            RowLayout {
                width: parent.width; spacing: 14
                Icono { nombre: "phone"; lado: 34; color: Estilo.danger }
                Column { Layout.fillWidth: true; Titulo { text: t.modelData.nombre } Texto { color: Estilo.muted; font.pixelSize: 13; text: t.modelData.proyectos + (t.modelData.proyectos === 1 ? " proyecto visible" : " proyectos visibles") + (t.modelData.id === app.telefono ? " · Comparte estos chats" : "") } }
                Boton { visible: t.modelData.id !== app.telefono; text: "Ver sus chats"; onClicked: app.compartirCon(t.modelData.id) }
                Boton { text: "Desvincular"; peligro: true; onClicked: { quitar.quien = t.modelData; quitar.open() } }
            }
        }
    }
    Texto { visible: app.telefonos.length === 0; color: Estilo.muted; text: "Todavía no hay ninguno. Puedes usar los chats solo desde la PC." }
    Dialogo {
        id: elegir
        property var elegidos: []
        titulo: app.qr ? "Escanea con Armidel" : "¿Qué podrá ver el teléfono?"
        onOpened: elegidos = app.proyectos.map(x => x.id)
        onClosed: if (app.qr) app.cancelarQr()
        Column { visible: !app.qr; width: parent.width; spacing: 4; Repeater { model: app.proyectos; Casilla { required property var modelData; text: modelData.nombre; checked: elegir.elegidos.includes(modelData.id); onToggled: elegir.elegidos = checked ? elegir.elegidos.concat(modelData.id) : elegir.elegidos.filter(x => x !== modelData.id) } } }
        Boton { visible: !app.qr; principal: true; text: "Mostrar QR"; enabled: elegir.elegidos.length > 0; onClicked: { espera.running = true; app.pedirQr(elegir.elegidos) } }
        Image { visible: app.qr !== ""; source: app.qr; width: 300; height: 300; smooth: false; anchors.horizontalCenter: parent.horizontalCenter }
        Texto { visible: app.qr !== ""; width: parent.width; wrapMode: Text.Wrap; horizontalAlignment: Text.AlignHCenter; color: Estilo.muted; text: "En el teléfono: Conexión, Agregar otra computadora. Sirve una vez y caduca en " + app.qrQueda + " s. No lo compartas." }
        Timer { id: espera; interval: 500; repeat: true; onTriggered: if (!app.qr) { running = false; elegir.close() } }
    }
    Dialogo {
        id: quitar
        property var quien: ({nombre: "", id: ""})
        titulo: "Desvincular " + quien.nombre
        Texto { width: parent.width; wrapMode: Text.Wrap; text: "Ese teléfono dejará de conectarse y sus chats desaparecerán también de esta ventana. Para volver a usarlo habrá que escanear un QR y empezará con los chats vacíos." }
        RowLayout { width: parent.width; Item { Layout.fillWidth: true } Boton { text: "Cancelar"; onClicked: quitar.close() } Boton { peligro: true; text: "Desvincular"; onClicked: { app.desvincular(quitar.quien.id); quitar.close() } } }
    }
}
