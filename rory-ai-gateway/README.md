# Rory AI Gateway

Servicio local de la Dell: tres chats independientes (GPT, Claude, Gemini) y monitor de agentes de programación.
Etapa 3 de Rory Home OS 0.3.0: instalado como servicio de usuario. Sin claves, sin puertos de red y con las API de pago bloqueadas.

```sh
bin/rory-gateway chat claude "Hola"     # responde en modo simulado
bin/rory-gateway avisos | agentes | seguir | estado
bin/rory-gateway clave guardar openai   # pide la clave sin mostrarla y la guarda cifrada
bin/rory-gateway facturacion autorizar  # única forma de permitir peticiones de pago
bin/rory-gateway hooks instalar|quitar|comprobar
tests/probar.sh                         # pruebas, sin red externa
unshare -rn .venv/bin/python -I tests/extremo_a_extremo.py ~/.local/bin/claude
```

| Pieza | Responsabilidad |
|---|---|
| `ajustes.py` | Rutas y ajustes validados. Nunca claves |
| `claves.py` | Claves cifradas con `systemd-creds` para este usuario y equipo; sin alternativa en texto plano |
| `historial.py` | Una base SQLite por asistente |
| `proveedores.py` | SDK oficiales, errores unificados y la única puerta a las API de pago (`elegir`) |
| `chats.py` | Contexto, interrupción y tope diario de cada asistente |
| `monitor.py` | Permisos pendientes y avisos (lógica pura) |
| `sondas.py` | Estado real de Claude Code y Codex, solo lectura |
| `escritorio.py` | Entrega cada aviso al escritorio por D-Bus, como mucho una vez |
| `servicio.py` | Socket Unix 0600, JSON por líneas |
| `bin/rory-agente-evento` | Hook informativo: no escribe nada y siempre sale con 0 |

Datos: `~/.config/rory-ai-gateway`, `~/.local/share/rory-ai-gateway`, `$XDG_RUNTIME_DIR/rory-ai-gateway`.
`integracion/` contiene las plantillas de los hooks y de la unidad de systemd. Ver `docs/PERMISOS.md`.

## Notificaciones de escritorio

```sh
bin/rory-gateway notificaciones estado | activar | desactivar
bin/rory-gateway notificaciones probar fin            # fin, pregunta, fallo, limite, permiso_vencido
bin/rory-gateway notificaciones ajustar volumen=0.3 segundos=6
bin/rory-gateway notificaciones ajustar sonido.fin=no  # fin, error, permiso
bin/rory-gateway notificaciones ajustar tipo.pregunta=no
bin/rory-gateway notificaciones ajustar tono_error=freedesktop/dialog-error   # o la ruta de un archivo de audio
```

«Terminó una tarea» exige que el agente usara herramientas y trabajara al menos 15 s (`monitor.tarea_minima_s`); Codex no informa herramientas y solo cuenta el tiempo.
Si la respuesta acaba en pregunta, el aviso es «espera tu respuesta». Las respuestas cortas no avisan.
El escritorio (`~/rory-hyprland/RoryAgentToast.qml`) decide si se ve y suena: respeta No molestar y la pantalla completa.
Prueba aislada: `dbus-run-session -- .venv/bin/python tests/escritorio_real.py ~/rory-hyprland CARPETA`.

## Enlace con el Echo Show (sin activar)

`rory_gateway/enlace_echo.py` es un proceso aparte: lee los avisos por el socket local y abre una conexión saliente TLS 1.3 al Echo. El gateway sigue sin red.

```sh
bin/rory-enlace-echo registrar IP_DEL_ECHO   # pide el código que muestra el Echo
bin/rory-enlace-echo estado | borrar
bin/rory-enlace-echo proyecto no             # no enviar el nombre del proyecto
```

La plantilla `integracion/rory-ai-gateway-echo.service` no está instalada. Formato y reglas: `../rory-home-os/docs/AVISOS.md`.

## Detener o desactivar

```sh
systemctl --user stop rory-ai-gateway            # detener hasta el próximo inicio de sesión
systemctl --user disable --now rory-ai-gateway   # desactivar
bin/rory-gateway hooks quitar                    # quitar los hooks de Claude Code
journalctl --user -u rory-ai-gateway -f          # registro
systemctl --user reset-failed rory-ai-gateway    # tras 5 arranques en 5 minutos, permite volver a iniciarlo
```

Si los hooks fallan tres comprobaciones seguidas (cada 5 minutos, luego cada 10 s), el servicio los retira solo.
`RestrictAddressFamilies=AF_UNIX` impide que el servicio use la red; habrá que cambiarlo al autorizar las API.
