import QtQuick
import Quickshell
import Quickshell.Io
ShellRoot {
    id: t
    property bool quiet: false
    RoryNotificationSource { id: s; enabledReceiver: true }
    RoryAgentToast { id: a; source: s; quiet: t.quiet }
    IpcHandler {
        target: "p"
        function estado(): string { return JSON.stringify({receptor: s.receiverStatus, campana: s.notifications.map(n => [n.appName, n.summary, n.body]), visible: a.current ? a.current.title : null,
            tono: a.current ? a.current.sound : null, volumen: a.current ? a.current.volume : null, popups: a.popups, sonidos: a.sounds}) }
        function silencio(v: bool): void { t.quiet = v }
        function limpiar(): void { s.clear() }
    }
}
