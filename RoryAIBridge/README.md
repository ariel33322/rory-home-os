# Rory AI Bridge · coordinador Linux para Armidel 0.15.0

El uso normal es la ventana de la PC (`pc/README.md`), que ya contiene el puente. Lo siguiente describe el uso desde la terminal.

Uso personal. Corre en primer plano con Python 3, OpenSSL y qrencode ya presentes en la Dell. Sin instalación, privilegios ni servicio. [Contrato de Android](shared/API.md).

## Vincular sin gastar cuota

1. Abre una terminal amplia en Linux. Usa `ip -br -4 addr` para identificar la dirección privada de la interfaz de la red doméstica. Elige solo esa dirección. Sustituye la IP de ejemplo.
2. Ejecuta desde tu sesión normal.

```bash
cd ~/Proyectos/RoryAIBridge
python3 linux/bridge.py serve --bind 192.168.1.10 --name Dell --project demo --pair
```

3. En la APK selecciona agregar PC y escanea el QR en persona dentro de 120 segundos. El teléfono debe estar en la misma red. El código se consume una vez. No lo envíes por chat ni fotografíes la terminal. El teléfono verifica la huella antes de enviar el código. Si vence, detén el puente con Ctrl+C y repite. Para probar solo en la PC, omite `--bind`. La dirección predeterminada 127.0.0.1 no conecta directamente con un móvil por Wi-Fi.
4. Al terminar pulsa Ctrl+C. En futuros arranques usa la misma orden sin `--pair`. Mantén la IP estable. Si cambia, revoca y vuelve a vincular. Cada PC genera su propia identidad. Para añadir otra copia solo el código de Bridge a esa PC y repite con su IP y nombre. Nunca copies la carpeta de estado ni sesiones. No abras el router. No se habilitó acceso externo. Solo cabría evaluar una VPN privada ya controlada por ti con IP privada admitida y reglas para sus dispositivos.
5. `--project` admite identificadores o nombre=ruta. Se puede repetir. El QR otorga los proyectos indicados al arrancar. Cada dispositivo conserva la intersección entre sus permisos originales y los proyectos actuales. Para añadir un proyecto a un teléfono ya vinculado, detén el puente y usa `python3 linux/bridge.py grant --project NOMBRE`. Para quitar permisos revoca y vincula de nuevo. Sin ruta, el proyecto es solo de texto. Al asociar una carpeta todos los teléfonos autorizados para ese identificador pueden pedir lecturas. Usa una carpeta de prueba dedicada sin secretos.

## Sin cargos adicionales

El arranque anterior permite probar vínculo, estado, y disponibilidad sin iniciar IA. Una IA desactivada no acepta mensajes. No hay compra, recarga, API alternativa ni cambio de plan. Las inferencias consumen cuota de las cuentas existentes y salen del equipo al proveedor.

Antes de habilitar una IA, comprueba **en la cuenta** que no se pueden consumir créditos adicionales. En [Claude, Settings → Usage](https://support.claude.com/en/articles/12429409-manage-usage-credits-for-paid-claude-plans) deben estar deshabilitados los créditos de uso y la recarga. En [ChatGPT, Settings → Usage](https://help.openai.com/en/articles/12642688-chatgpt-rate-card-for-plus-pro-and-business) comprueba que no haya saldo de créditos utilizable, pago por exceso ni recarga automática. Si no puedes confirmarlo, deja esa IA apagada. No se consultaron ni modificaron ajustes de facturación.

Codex además consulta la cuota antes de abrir el hilo y bloquea si no confirma uso ordinario sin créditos. Claude se detiene al recibir una señal de exceso o cuota rechazada, pero ese evento puede llegar después del envío. Estas protecciones complementan la comprobación de la cuenta.

Solo si ya verificaste lo anterior, añade `--agent claude` o `--agent codex` al arranque, o ambos. Hay una confirmación local por agente en cada inicio. Enter, ejecución no interactiva o sesión no compatible lo dejan bloqueado. La confirmación humana no es una comprobación del proveedor. Detén el puente si cambia la cuenta. No existe un límite monetario verificable por el puente.

Claude requiere la CLI conectada a claude.ai. Codex usa una carpeta propia para no importar historial, extensiones ni claves de otro cliente. Para habilitarlo por primera vez, tras el primer arranque y con el puente detenido, inicia sesión con tu cuenta ChatGPT desde la CLI oficial. No introduzcas una clave de API.

```bash
CODEX_HOME="$HOME/.local/state/rory-ai-bridge/codex" codex login
```

El puente pasa un conjunto reducido de variables al proceso. No lee ni copia las credenciales gestionadas por las CLI. No añadas configuraciones, MCP ni plugins al perfil dedicado.

## Decisiones, registros y revocación

El grupo por proyecto comparte las últimas 12 entradas, hasta 800 caracteres cada una. Mensajes, respuestas, resúmenes y traspasos se procesan sin confirmación. Para probar archivos en la Dell con el vínculo existente, verifica primero la IP y usa una carpeta nueva. Ejecuta una sola instancia.

```bash
cd ~/Proyectos/RoryAIBridge
carpeta=$(mktemp -d "$HOME/Armidel-demo.XXXXXXXX") &&
python3 linux/bridge.py serve --bind 192.168.1.10 --name Dell --project "demo=$carpeta" --agent claude --agent codex
```

(Proyectos sin `--work`. Con `--work NOMBRE` las IA usan sus herramientas y piden permiso por cada acción: `shared/API.md`, sección 0.7.0.)

Pide «Crea prueba.txt con el texto Hola». Revisa el diff y la carpeta, rechaza y comprueba que no apareció. Repite y acepta. Con `/leer prueba.txt` se envía el contenido al proveedor elegido. Solo se admiten archivos .txt y .md en la raíz, lectura de hasta 8192 bytes y creación exclusiva de hasta 4096 bytes. Los cambios sobre archivos existentes, comandos y operaciones de sistema siguen bloqueados. No se activan herramientas nativas. Desconectar el teléfono conserva el vínculo y deja las tareas en la PC.

```bash
cd ~/Proyectos/RoryAIBridge
python3 linux/bridge.py devices
python3 linux/bridge.py audit
# Detén primero el puente con Ctrl+C y sustituye el identificador
python3 linux/bridge.py revoke --device ID_DEL_TELEFONO
python3 -m unittest discover -s linux -v
```

También puedes revocar desde el móvil conectado. Olvidar una PC desconectada solo elimina el vínculo local. Revoca en la PC si perdiste el teléfono. No hay inicio automático. Un futuro inicio opcional de sesión podría lanzar el mismo comando sin QR ni agentes. No se ha creado una unidad ni una entrada de inicio.

## Límites operativos

Un turno simultáneo por PC. Valores iniciales `--turns 2 --handoffs 1 --hour 0 --day 0 --timeout 120`. El 0 significa sin tope: responde mientras quede cuota incluida. Al agotarse, esa IA espera a la renovación y vuelve sola; si hay indicios de uso de pago, queda pausada hasta reiniciar. Un fallo pasajero la pausa un minuto. Ventanas móviles por PC que cuentan también peticiones rechazadas para contener abusos. Cada autorización vence en 300 s. El límite de turnos por conversación solo afecta a hilos antiguos. La cola caduca en 10 min. Un traspaso nunca origina otro y se limita a uno por tarea. Dos avisos de reintento del proveedor o un fallo sin resultado detienen el proceso y pausan el agente hasta reiniciar. El puente no reenvía turnos inciertos. El corte no garantiza cancelar procesamiento ya iniciado en el proveedor.

En `~/.local/state/rory-ai-bridge/` se conservan el certificado y clave TLS, el perfil aislado y SQLite con resúmenes, instrucciones y respuestas del puente en claro, accesibles al usuario. Solo se guarda la huella de cada token de vínculo. La auditoría guarda metadatos, sin transcripciones ni tokens. No pegues secretos en las tareas. No hay rotación automática ni aislamiento frente a otros procesos de la misma cuenta. El certificado dura 365 días. Una nueva identidad TLS requiere volver a vincular. El prototipo original de Descargas queda intacto.
