import QtQuick
import QtQuick.Layouts
Pagina {
    titulo: "Inteligencias"; texto: "Enciende las que quieras usar. Responden mientras quede cuota incluida en tu plan; si se acaba, esperan y vuelven solas."
    Repeater {
        model: app.ias
        Tarjeta {
            required property var modelData
            RowLayout {
                width: parent.width; spacing: 16
                Avatar { tipo: modelData.id; lado: 48 }
                Column { Layout.fillWidth: true; spacing: 3; Titulo { text: modelData.nombre } Texto { text: modelData.texto; color: modelData.estado === "ready" ? Estilo.saved : Estilo.muted }
                    RowLayout { visible: modelData.cuota !== ""; width: parent.width; spacing: 8
                        Rectangle { visible: modelData.cuotaPct >= 0; width: 72; height: 6; radius: 3; color: Estilo.field; clip: true
                            Rectangle { height: 6; radius: 3; width: parent.width * (100 - Math.max(0, Math.min(100, modelData.cuotaPct))) / 100; color: modelData.cuotaPct > 25 ? Estilo.saved : modelData.cuotaPct > 10 ? Estilo.dirty : Estilo.danger } }
                        Texto { Layout.fillWidth: true; wrapMode: Text.Wrap; font.pixelSize: 12; color: Estilo.muted; text: modelData.cuota } }
                    Texto { visible: modelData.id === "rory"; width: parent.width; wrapMode: Text.Wrap; font.pixelSize: 12; color: Estilo.muted; text: "Tu asistente del escritorio. Abre y cierra programas, busca y pone música en esta PC sin gastar tokens. Al conversar usa la IA que elegiste en sus ajustes, web o local." } Texto { visible: modelData.razon !== ""; text: modelData.razon; width: parent.width; wrapMode: Text.Wrap; color: Estilo.dirty; font.pixelSize: 13 } }
                Boton { visible: modelData.encendida && modelData.fuera > 0; principal: true; text: "Añadir a mis grupos"; onClicked: app.enTodos(modelData.id) }
                Boton { visible: modelData.encendida; text: "Apagar"; onClicked: app.confirmarIa(modelData.id, false) }
                Boton { visible: modelData.encendida && modelData.estado === "unavailable"; principal: true; text: "Reanudar"; onClicked: if (modelData.id === "rory") app.confirmarIa("rory", true); else { cuota.ia = modelData.id; cuota.nombre = modelData.nombre; cuota.open() } }
                Boton { visible: !modelData.encendida; principal: true; text: modelData.espera ? "Comprobando…" : "Encender"; enabled: !modelData.espera && app.estado === "encendido"; onClicked: if (modelData.id === "rory") app.confirmarIa("rory", true); else { cuota.ia = modelData.id; cuota.nombre = modelData.nombre; cuota.open() } }
            }
        }
    }
    Dialogo {
        id: cuota; objectName: "cuota"
        property string ia
        property string nombre
        titulo: "Encender " + nombre
        onOpened: si.checked = false
        Texto { width: parent.width; wrapMode: Text.Wrap; text: "Armidel no compra nada, pero no puede ver la facturación de tu cuenta. Antes de encenderla, comprueba allí que no haya créditos utilizables, recargas automáticas ni pagos por exceso." }
        Texto { visible: cuota.ia === "antigravity"; width: parent.width; wrapMode: Text.Wrap; color: Estilo.dirty; text: "En Antigravity, deja apagado «Enable AI credit overages»: con eso encendido, Google puede gastar créditos al acabarse la cuota." }
        Casilla { id: si; width: parent.width; text: "Ya lo comprobé: solo cuota incluida" }
        Texto { width: parent.width; wrapMode: Text.Wrap; color: Estilo.muted; font.pixelSize: 12; text: "Se queda encendida cada vez que abras Armidel, hasta que la apagues aquí. Si activas pagos en esa cuenta, apágala." }
        RowLayout { width: parent.width; Item { Layout.fillWidth: true } Boton { text: "Cancelar"; onClicked: cuota.close() } Boton { principal: true; text: "Encender"; enabled: si.checked; onClicked: { app.confirmarIa(cuota.ia, true); cuota.close() } } }
    }
}
