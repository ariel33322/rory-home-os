pragma Singleton
import QtQuick

// Colores y medidas de Rory Desktop Studio, tema Crimson Original.
QtObject {
    readonly property color bg: "#120a0e"
    readonly property color surface: "#211820"
    readonly property color raised: "#2a1d26"
    readonly property color hover: "#34212a"
    readonly property color selected: "#421725"
    readonly property color border: "#43262f"
    readonly property color borderStrong: "#6b2a3a"
    readonly property color accent: "#ba4255"
    readonly property color accent2: "#b1162e"
    readonly property color accentSoft: "#2f1520"
    readonly property color sobreAcento: "#fff1f4"
    readonly property color text: "#f4e8eb"
    readonly property color strong: "#fff5f7"
    readonly property color muted: "#b7a3ab"
    readonly property color faint: "#98848c"
    readonly property color field: "#170f13"
    readonly property color saved: "#8fcfa6"
    readonly property color dirty: "#f0b56e"
    readonly property color danger: "#ff7d95"
    readonly property color claude: "#e8896a"
    readonly property color codex: "#9aa5ff"
    readonly property color antigravity: "#7fcfb4"
    readonly property color rory: "#ff6b82"
    readonly property var nombres: ({rory: "Rory", codex: "Codex", claude: "Claude", antigravity: "Antigravity"})
    function ia(q) { return nombres[q] || q || "" }
    // Niveles de permisos: nombre, qué da y advertencia. Las reglas están en linux/native.py (free).
    readonly property var niveles: [
        ["Pregunta todo", "Solo leen sin preguntar. Cada cambio, cada orden y hasta abrir un programa espera tu permiso.", ""],
        ["Solo lo sencillo", "Sin preguntar: abrir o cerrar un programa que nombraste, la música y mirar. Cada cambio de archivos y las demás órdenes preguntan.", ""],
        ["Editar archivos", "Además crean y modifican archivos de tus proyectos, guardando antes una copia. Preguntan para borrar, tocar archivos ocultos y ejecutar órdenes.", ""],
        ["Trabajo normal", "Además ejecutan órdenes corrientes en tus proyectos. Preguntan si ven que borran, instalan, usan internet, piden administrador, tocan servicios o claves, o salen de tus proyectos.", "Armidel reconoce lo peligroso por las palabras de la orden, así que algo puede escapársele: un programa puede borrar o usar internet sin que se note. Lo que cambien con órdenes no tiene copia."],
        ["Sin preguntar nada", "Hacen cualquier cosa sin tu permiso: borrar, instalar, usar internet y cambiar cualquier archivo tuyo.", "Nadie revisa nada antes, tampoco lo que pidas desde el teléfono. Pueden cambiar archivos fuera de este proyecto. Hay copia de lo que editan, pero no de lo que cambien o borren con órdenes."]
    ]
    readonly property color visto: "#53bdeb"
    readonly property int radius: 8
    readonly property int cardRadius: 14
    readonly property int fast: 120
    readonly property int normal: 180
    function deIa(q) { return q === "codex" ? codex : q === "claude" ? claude : q === "antigravity" ? antigravity : q === "rory" ? rory : text }
}
