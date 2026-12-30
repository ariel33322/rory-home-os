import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs
import QtQuick.Layouts
Pagina {
    id: p
    signal eliminar(var proyecto)
    function permite(id) { permitir.p = app.proyectos.find(x => x.id === id); permitir.open() }
    function crear() { nuevo.open() }
    function importa() { traer.open() }
    titulo: "Proyectos"; texto: "Cada proyecto es un grupo con tus IA. Si activas el trabajo en su carpeta, las IA pueden leerla y hacer cambios. El nivel, del 1 al 5, decide cuánto te preguntan."
    Row { spacing: 10
        Boton { principal: true; text: "Importar proyectos"; enabled: app.estado === "encendido"; onClicked: p.importa() }
        Boton { text: "Nuevo proyecto"; enabled: app.estado === "encendido"; onClicked: p.crear() } }
    Repeater {
        model: app.proyectos
        Tarjeta {
            id: t
            required property var modelData
            RowLayout {
                width: parent.width; spacing: 14
                Avatar { tipo: "both"; nombre: t.modelData.nombre; lado: 42 }
                Column { Layout.fillWidth: true; Titulo { text: t.modelData.nombre } Texto { width: parent.width; elide: Text.ElideMiddle; font.pixelSize: 13; color: t.modelData.falta ? Estilo.dirty : Estilo.muted; text: t.modelData.falta ? "No se encuentra " + t.modelData.ruta : t.modelData.ruta || "Solo texto, sin carpeta" } }
                Boton { text: t.modelData.ruta ? "Cambiar carpeta" : "Elegir carpeta"; enabled: app.estado === "encendido"; onClicked: { carpeta.id = t.modelData.id; carpeta.open() } }
                Boton { visible: t.modelData.ruta !== ""; text: "Quitar"; onClicked: app.cambiarCarpeta(t.modelData.id, "") }
                BotonIcono { icono: "trash"; text: "Eliminar grupo"; enabled: app.estado === "encendido"; onClicked: p.eliminar(t.modelData) }
            }
            RowLayout {
                visible: t.modelData.ruta !== "" && !t.modelData.falta; width: parent.width; spacing: 12
                Interruptor { checked: t.modelData.trabajo; Accessible.name: "Trabajar en esta carpeta"; enabled: app.estado === "encendido"; onToggled: { const si = checked; checked = Qt.binding(() => t.modelData.trabajo); if (si) { permitir.p = t.modelData; permitir.open() } else app.trabajar(t.modelData.id, false) } }
                Column { Layout.fillWidth: true; Texto { text: "Trabajar en esta carpeta" } Texto { width: parent.width; wrapMode: Text.Wrap; font.pixelSize: 12; color: t.modelData.trabajo ? Estilo.saved : Estilo.muted; text: t.modelData.trabajo ? "Pueden leerla y trabajar en ella, según el nivel de abajo." : "Ahora solo conversan." } }
            }
            Niveles { visible: t.modelData.trabajo && !t.modelData.falta; width: parent.width; proyecto: t.modelData.id; nombre: t.modelData.nombre; nivel: t.modelData.nivel }
            Repeater { model: app.telefonos; Casilla { required property var modelData; text: "Visible en " + modelData.nombre; checked: t.modelData.telefonos.includes(modelData.id); onToggled: app.permitir(modelData.id, t.modelData.id, checked) } }
        }
    }
    FolderDialog { id: carpeta; property string id; title: "Carpeta del proyecto"; onAccepted: app.cambiarCarpeta(id, selectedFolder) }
    FolderDialog { id: carpetaNueva; title: "Carpeta del proyecto"; onAccepted: nuevo.ruta = selectedFolder.toString() }
    Dialogo {
        id: permitir
        objectName: "permitir"
        property var p: ({nombre: "", ruta: "", id: ""})
        titulo: "Trabajar en " + permitir.p.nombre
        Texto { width: parent.width; wrapMode: Text.WrapAnywhere; color: Estilo.muted; text: permitir.p.ruta }
        Texto { width: parent.width; wrapMode: Text.Wrap; text: "Las IA del grupo podrán leer los archivos de esta carpeta sin preguntar, y lo que lean se envía a su servicio. Los archivos .env y las claves quedan bloqueados." }
        Texto { width: parent.width; wrapMode: Text.Wrap; text: "Empiezan en el nivel 2: cada cambio y cada orden espera tu permiso. Después puedes subirlo o bajarlo, del 1 al 5. Una orden autorizada se ejecuta con tu usuario y puede hacer lo mismo que tú: léela antes." }
        RowLayout { width: parent.width; Item { Layout.fillWidth: true } Boton { text: "Cancelar"; onClicked: permitir.close() } Boton { principal: true; text: "Permitir"; onClicked: { app.trabajar(permitir.p.id, true); permitir.close() } } }
    }
    Dialogo {
        id: traer
        objectName: "traer"
        property var lista: []
        property var elegidos: []
        titulo: lista.length ? "Importar tus proyectos" : "Ya están todos"
        onAboutToShow: { lista = app.importables(); elegidos = lista.map(x => x.id); movil.checked = true }
        Texto { width: parent.width; wrapMode: Text.Wrap; color: Estilo.muted; text: traer.lista.length ? "Encontré estos en la PC. Cada uno tendrá su grupo y su contexto, sacado de sus documentos. No se mueve ni se copia nada." : "No hay más carpetas de proyectos por importar. Para otra carpeta usa Nuevo proyecto." }
        ListView {
            visible: traer.lista.length > 0; width: parent.width; height: Math.min(contentHeight, 380, traer.parent ? traer.parent.height - 360 : 380); clip: true; model: traer.lista; boundsBehavior: Flickable.StopAtBounds; ScrollBar.vertical: Barra {}
            delegate: Casilla { required property var modelData; width: ListView.view.width - 14; text: modelData.nombre + "\n" + modelData.corta; checked: traer.elegidos.includes(modelData.id); onToggled: traer.elegidos = checked ? traer.elegidos.concat(modelData.id) : traer.elegidos.filter(x => x !== modelData.id) }
        }
        Casilla { id: movil; visible: traer.lista.length > 0 && app.telefonos.length > 0; width: parent.width; text: "Mostrarlos también en el teléfono" }
        Casilla { id: labora; checked: true; visible: traer.lista.length > 0; width: parent.width; text: "Dejar que las IA trabajen en ellos\nLeen sus archivos; cada cambio y cada orden te pide permiso" }
        Texto { visible: traer.lista.length > 0; width: parent.width; wrapMode: Text.Wrap; font.pixelSize: 12; color: Estilo.muted; text: "Al escribir en un proyecto, su contexto se envía a la IA con tu mensaje, sin las claves que se detecten." }
        RowLayout { visible: traer.lista.length > 0; width: parent.width; Item { Layout.fillWidth: true } Boton { text: "Ahora no"; onClicked: traer.close() } Boton { principal: true; text: "Importar " + traer.elegidos.length; enabled: traer.elegidos.length > 0; onClicked: { app.importar(traer.elegidos, movil.checked, labora.checked); traer.close() } } }
    }
    Dialogo {
        id: nuevo
        property string ruta
        titulo: "Nuevo proyecto"
        onOpened: { nombre.clear(); ruta = ""; error.text = ""; nombre.forceActiveFocus() }
        function acepta() { error.text = app.anadirProyecto(nombre.text, ruta, enMovil.checked); if (!error.text) close() }
        Campo { id: nombre; width: parent.width; placeholderText: "Nombre, por ejemplo Rory Thermal"; maximumLength: 48; onAccepted: nuevo.acepta() }
        RowLayout { width: parent.width; Texto { Layout.fillWidth: true; elide: Text.ElideMiddle; color: Estilo.muted; text: nuevo.ruta ? decodeURIComponent(nuevo.ruta.replace("file://", "")) : "Carpeta nueva en Proyectos" } Boton { text: "Elegir carpeta"; onClicked: carpetaNueva.open() } }
        Casilla { id: enMovil; checked: true; visible: app.telefonos.length > 0; width: parent.width; text: "Mostrarlo también en el teléfono" }
        Texto { width: parent.width; wrapMode: Text.Wrap; font.pixelSize: 12; color: Estilo.muted; text: nuevo.ruta ? "Para que las IA trabajen en esta carpeta, activa su interruptor en la lista." : "Las IA podrán trabajar en ella desde el principio, pidiéndote permiso para cada cambio y cada orden." }
        Texto { id: error; visible: text !== ""; width: parent.width; wrapMode: Text.Wrap; color: Estilo.danger }
        RowLayout { width: parent.width; Item { Layout.fillWidth: true } Boton { text: "Cancelar"; onClicked: nuevo.close() } Boton { principal: true; text: "Crear"; enabled: nombre.text.trim() !== ""; onClicked: nuevo.acepta() } }
    }
}
