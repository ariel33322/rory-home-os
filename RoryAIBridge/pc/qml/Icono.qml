import QtQuick
import QtQuick.Shapes
import "Iconos.js" as Trazos

// Iconos vectoriales de Studio, en una cuadrícula de 24.
Item {
    id: r
    property string nombre
    property color color: Estilo.text
    property real lado: 22
    // Los que Studio no tiene.
    readonly property var propios: ({
        chat: "M4 5.5 H20 V16.5 H11 L7 20 V16.5 H4 Z",
        clip: "M20 11.5 L11.8 19.7 A5 5 0 0 1 4.7 12.6 L13 4.3 A3.4 3.4 0 0 1 17.8 9.1 L9.7 17.2 A1.6 1.6 0 0 1 7.4 14.9 L14.8 7.5",
        enviar: "M4.5 5 L20 12 L4.5 19 L7.5 12 Z M7.5 12 H13",
        lupa: "M4 10.5 A6.5 6.5 0 1 0 17 10.5 A6.5 6.5 0 1 0 4 10.5 M15.3 15.3 L20.5 20.5",
        documento: "M6 3.5 H14 L18.5 8 V20.5 H6 Z M14 3.5 V8 H18.5 M9 12.5 H15.5 M9 16 H15.5",
        pausa: "M8 5.5 H10.5 V18.5 H8 Z M13.5 5.5 H16 V18.5 H13.5 Z"
    })
    implicitWidth: lado; implicitHeight: lado
    Shape {
        width: 24; height: 24
        scale: r.lado / 24; transformOrigin: Item.TopLeft
        preferredRendererType: Shape.CurveRenderer
        ShapePath { strokeColor: r.color; strokeWidth: 1.6; fillColor: "transparent"; capStyle: ShapePath.RoundCap; joinStyle: ShapePath.RoundJoin; PathSvg { path: r.propios[r.nombre] || Trazos.stroke(r.nombre) } }
        ShapePath { strokeColor: "transparent"; strokeWidth: 0; fillColor: r.color; PathSvg { path: Trazos.fill(r.nombre) } }
    }
}
