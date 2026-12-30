# Cómo se evitan los avisos falsos de permisos

Medido el 2026-12-20 con Claude Code 2.1.353 real, sin red, contra una API falsa.

| Situación | Lo que ocurre |
|---|---|
| Aparece la pregunta | `PermissionRequest` al instante; la sesión pasa a `waiting` |
| Se aprueba | La sesión pasa a `busy` en ~0,05 s. `PostToolUse` **no llega hasta que el comando termina** |
| Se niega (Esc o «No») | `Interrupt` con `reason: permission_denied` |
| Segundo permiso | Nuevo `PermissionRequest` y nueva fecha `statusUpdatedAt` |
| Cierre forzado | Ningún evento, y el archivo de sesión se queda en `waiting` |

Reglas:
1. Solo crea un pendiente una solicitud del propio cliente. La inactividad nunca.
2. Se esperan 3 s antes del primer aviso, para no anunciar lo que contestas enseguida.
3. Cada segundo, y justo antes de avisar, se consulta el estado real de la sesión.
4. Se comprueba que el proceso existe y es el mismo (PID y hora de inicio).
5. Si no se puede confirmar, el aviso es de nivel bajo y lo dice. No se afirma que siga pendiente.
6. Si Claude Code o Codex responden y la sesión ya no figura, está cerrada y el pendiente se cancela.
7. Tras arrancar se esperan 15 s antes de dar algo por incierto, para poder reconectar.
8. Si se contesta tarde, el aviso pasa a «resuelto».

Fuentes:
- **Claude Code:** hooks oficiales, más `~/.claude/sessions/*.json` para confirmar. Ese archivo no está documentado: si cambia, se aplica la regla 5.
- **Codex:** servidor local `app-server` (protocolo publicado por el propio cliente, marcado experimental): `waitingOnApproval`, resultado del turno y `usageLimitExceeded`. No necesita hooks para las sesiones de ese servidor. `codex exec` y otras sesiones fuera de él no se ven. Las sesiones efímeras no informan cómo acabó el turno: no se anuncia su fin.
- **Gemini CLI:** solo `Notification: ToolPermission`. No hay forma documentada de confirmar, así que siempre aplica la regla 5. Sin probar: no está instalado.

Sin probar: permisos pedidos por subagentes, preguntas que no son permisos y suspensión de la laptop durante la espera.
