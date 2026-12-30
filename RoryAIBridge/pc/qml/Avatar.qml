import QtQuick
// Icono de una IA, o el de un proyecto para los grupos.
Item {
    id: a
    property string tipo
    property string nombre
    property real lado: 46
    width: lado; height: lado
    Rectangle { anchors.fill: parent; radius: width / 2; visible: a.tipo === "both"; color: Estilo.accentSoft; border.color: Estilo.borderStrong
        Icono { anchors.centerIn: parent; lado: a.lado * .5; color: Estilo.danger; nombre: /home|casa/i.test(a.nombre) ? "home" : /thermal|temp/i.test(a.nombre) ? "thermo" : /desk|escritorio/i.test(a.nombre) ? "window" : /web/i.test(a.nombre) ? "network" : "folder" } }
    Image { anchors.fill: parent; anchors.margins: a.lado * .06; visible: a.tipo !== "both"; source: visible && a.tipo ? "../recursos/ia_" + a.tipo + ".png" : ""; smooth: true; mipmap: true; fillMode: Image.PreserveAspectFit }
}
