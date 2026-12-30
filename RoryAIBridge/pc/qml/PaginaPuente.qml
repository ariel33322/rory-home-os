import QtQuick
import QtQuick.Layouts
Pagina {
    titulo: "Puente"; texto: "Une esta PC con tu teléfono dentro de tu red. No usa ningún servidor externo; solo las IA que enciendas."
    Tarjeta {
        RowLayout {
            width: parent.width; spacing: 14
            Rectangle { width: 14; height: 14; radius: 7; color: app.estado === "encendido" ? Estilo.saved : app.estado === "error" ? Estilo.danger : Estilo.dirty }
            Column { Layout.fillWidth: true; Titulo { text: ({encendido: "Encendido", apagado: "Apagado", arrancando: "Iniciando…", cerrando: "Cerrando…", ocupado: "Abierto en otro lugar", error: "No se pudo iniciar"})[app.estado] } Texto { width: parent.width; wrapMode: Text.Wrap; color: Estilo.muted; text: app.detalle || "El teléfono no puede conectarse." } }
            Boton { visible: app.estado === "encendido"; text: "Detener"; onClicked: app.apagar() }
            Boton { visible: app.estado === "apagado" || app.estado === "error"; principal: true; text: "Iniciar"; onClicked: app.arrancar() }
        }
    }
    Tarjeta {
        Component.onCompleted: app.medirEspacio()
        Titulo { text: "Limpieza automática" }
        Texto { width: parent.width; wrapMode: Text.Wrap; color: Estilo.muted; text: "Borra copias de deshacer y adjuntos viejos o por encima del tope (0 desactiva un límite). Nunca borra copias de tareas en marcha." }
        Texto { width: parent.width; font.pixelSize: 13; color: Estilo.muted; text: "Ahora ocupan: copias " + app.espacio.copias + " · adjuntos " + app.espacio.archivos }
        GridLayout {
            width: parent.width; columns: 4; columnSpacing: 10; rowSpacing: 8
            Texto { text: "Copias (días)" } Campo { id: cDias; Layout.preferredWidth: 80; text: String(app.purga.copiasDias) }
            Texto { text: "Tope (MB)" } Campo { id: cMb; Layout.preferredWidth: 90; text: String(app.purga.copiasMb) }
            Texto { text: "Adjuntos (días)" } Campo { id: fDias; Layout.preferredWidth: 80; text: String(app.purga.archivosDias) }
            Texto { text: "Tope (MB)" } Campo { id: fMb; Layout.preferredWidth: 90; text: String(app.purga.archivosMb) }
        }
        RowLayout {
            width: parent.width; spacing: 10
            Boton { principal: true; text: "Guardar límites"; onClicked: app.guardarPurga(parseInt(cDias.text) || 0, parseInt(fDias.text) || 0, parseInt(cMb.text) || 0, parseInt(fMb.text) || 0) }
            Boton { text: "Limpiar ahora"; enabled: app.estado === "encendido"; onClicked: app.limpiarAhora() }
            Item { Layout.fillWidth: true }
        }
    }
    Tarjeta {
        Titulo { text: "Al cerrar la ventana" }
        Texto { width: parent.width; wrapMode: Text.Wrap; color: Estilo.muted; text: ventana.conBandeja ? "Armidel sigue en la bandeja para que el teléfono no pierda la conexión. Para cerrarla del todo usa Salir." : "Tu barra no tiene bandeja de iconos, así que al cerrar la ventana también se detiene el puente." }
        Boton { text: "Salir de Armidel"; onClicked: app.salir() }
    }
}
