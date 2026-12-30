# Rory AI Bridge · API 1 estable

JSON UTF-8. Tiempos Unix en segundos, IDs opacos de texto, agent = codex | claude (también both al enviar). Un servidor por PC. Escanear en persona, conservar alias editable por pc. QR de uso único (120 s):
```json
{"v":1,"url":"https://192.168.1.10:8743","pc":"id","name":"Dell","pin":"sha256hex","code":"secreto"}
```
Validar antes de enviar cualquier dato la huella SHA256 del certificado hoja DER (64 hex minúsculas), LAN IPv4 privada o loopback, sin redirección. POST /v1/pair {"code":"...","name":"Android"} devuelve {"pc":"id","device":"id","token":"..."}. Proteger token con Keystore, descartar code. Para todo lo demás Authorization: Bearer TOKEN y X-Rory-PC: id. POST application/json. Éxito 200. Ningún secreto en logs.

GET /v1/state?after=0 devuelve instantánea y hasta 100 eventos posteriores al cursor exclusivo por PC. Guardar next tras procesar y repetir si more. Al iniciar usar after=0, no notificar el historial.
```json
{"pc":"id","name":"Dell","status":"online","device":"id","projects":[{"id":"demo","summary":"","codex":"","claude":""}],"agents":[{"id":"codex","status":"ready"},{"id":"claude","status":"disabled"}],"tasks":[{"id":"uuid","conversation":"uuid","project":"demo","agent":"codex","sender":"id","text":"hola","status":"queued","reply":"","parent":null,"created":1798000000}],"approvals":[{"id":"uuid","task":"uuid","pc":"id","project":"demo","agent":"codex","action":"...","expires":1798000060,"status":"pending"}],"events":[{"seq":1,"time":1798000000,"task":"uuid","type":"queued","message":"..."}],"next":1,"more":false}
```
Hasta 100 tareas, priorizando activas y recientes con un presupuesto de 3 MB. Desde la 0.18.0 se reservan las 8 últimas de cada conversación. Se admiten hasta 20 operaciones activas por PC y 40 proyectos. Agrupar por conversation. Agentes disabled, ready (configurado, sin garantía de red), busy, unavailable. Sin respuesta mostrar offline con causa desconocida. No inferir apagado. Eventos type libre, mostrar message. Estados de tarea queued, starting, running, awaiting_approval, rejected, completed, failed, uncertain. Autorizaciones pendientes solo para el dispositivo autor. La decisión local no confirma ejecución.
- POST /v1/tasks {"id":"UUID-v4","project":"demo","agent":"codex","text":"texto sin límite de caracteres (hasta 4 MiB de JSON por envío, también en /v1/rory/send)"} opcional conversation (projects[].conversation o id de tarea raíz propia del mismo proyecto). Reintento idéntico con mismo id. Devuelve {"id":"uuid","status":"queued"} en el primer envío y el estado vigente en reintentos. Traspasos por el buzón del coordinador con parent y misma conversation.
- POST /v1/decisions {"id":"uuid de autorización","decision":"approve"} o reject. Devuelve {"id":"uuid","status":"submitted"} o rejected. Mostrar íntegra action, pc, project, agent y caducidad antes de confirmar.
- POST /v1/revoke {} revoca este teléfono en esta PC, devuelve {"status":"revoked"}. Olvidar localmente sin red no revoca en PC.
- Errores {"error":"invalid","message":"..."} con 400 invalid, 401 unauthorized, 403 forbidden, 404 missing, 409 conflict, 410 expired, 429 limit, 503 unavailable. No reintentar automáticamente decisiones ni tareas inciertas.

Extensiones aditivas de v1. GET state admite wait=0..25 s, agents[].reason y projects[].name son textos. Los proyectos contienen su contexto. El id aleatorio de autorización identifica exactamente una operación inmutable. Repetir la misma decisión no repite la operación. Una decisión contraria da 409. 

## Extensiones de Armidel 0.2.0

- `features=["auto","group","work"]`. Cada proyecto incluye `conversation` estable para este teléfono y `path` (vacío si es de solo texto). Un envío a `both` genera dos tareas en la misma transacción. La primera conserva el ID enviado. Ambas llevan ese ID en `message`. Cada tarea consume un turno de cuota. Un fallo revierte ambas.
- Ordenar texto por `sentSeq` y respuestas por `replySeq` (nulo hasta responder). Agrupar el texto por `message`. `progress` resume el último evento. Cada evento añade `actor` y `agent`. El agente puede estar en `waiting` por una decisión. El grupo comparte los últimos 40 mensajes de hasta 800 caracteres por entrada. Los traspasos automáticos incluyen solo la tarea y el contexto del proyecto. Los resúmenes se guardan automáticamente.
- En proyectos con ruta se admite `/leer nota.txt` en el mensaje del usuario (hasta 8192 bytes UTF-8). La IA puede devolver `{"reply":"Pendiente","create":{"path":"nota.txt","content":"hola"}}`. Antes de tocar el disco el coordinador registra la propuesta y detiene esa tarea. El resto de la cola puede avanzar. Las herramientas nativas permanecen desactivadas.
- `approvals` incluye pendientes y recientes, hasta 70. Cada una contiene `action` completa y `detail` con kind=files, summary, effect, cwd, commands=[], truncated=false y files=[{path,change:"create",diff}]. Mostrar todos los datos antes de decidir. Caduca en 300 s. Una decisión submitted identifica la aceptación. Consultar `result` (done, failed o vacío), `seq` para el orden en el chat, `decided` en segundos y estado final de la tarea. El rechazo y la caducidad cierran la tarea. Un reinicio invalida pendientes.
- Desconectar suspende consultas y notificaciones locales para esa PC. Conservar token, huella y cursor. Volver a consultar state al reconectar. No llamar revoke ni parar el puente.

## Extensiones de Armidel 0.5.0

- `features` añade `direct` y `files`. `projects[].direct={codex,claude}` son conversaciones individuales estables, con historial propio y sin límite por hilo. Solo admiten a su IA (403 si no).
- POST /v1/files?id=UUID-v4&name=nota.pdf con el archivo como cuerpo, Content-Type real y Content-Length (1 byte a 100 MB, sin chunked). Devuelve {id,name,mime,kind,size}, con kind = image | audio | video | document. Repetir el mismo id y tamaño no duplica. 400 con motivo legible si el formato no sirve. Límite de 2 GB en total por PC.
- POST /v1/tasks acepta `attachments` (hasta 5 ids propios). Con adjuntos `text` puede ir vacío. `tasks[].attachments` devuelve los datos de cada archivo.
- GET /v1/files/ID devuelve el original y GET /v1/files/ID?preview=1 un JPEG. Solo para el teléfono que lo subió.
- Conversión en la PC: imagen a JPEG sin metadatos; video a 6 fotogramas sin sonido; PDF a texto y páginas; .docx, .odt y texto a texto. Hasta 20000 caracteres por archivo y 12 imágenes por mensaje. Se guardan en `files/` del estado, fuera de los proyectos.
- Audio (MP3, WAV, M4A, AAC, OGG, Opus, FLAC, AMR): original sin miniatura en attachments o captures, con kind=audio. La IA recibe datos técnicos, no una transcripción automática.
- Desde 0.11.0 el destinatario por @ lo decide el puente (ver el final). Las apps solo lo muestran.
- `bridge.py grant [--device ID] --project NOMBRE` amplía desde la PC, con el puente detenido, los proyectos de un teléfono ya vinculado.

## Extensiones de Armidel 0.6.0

- `features` añade `context`. Cada chat tiene una ficha de contexto que las IA reciben con cada mensaje; la del grupo es también la del proyecto. `projects[].contexts={conversation:{state,author,updated,auto,error}}`, con state = ready | waiting | writing. `author` vacío: tomada de los documentos del proyecto, sin consultar a ninguna IA.
- GET /v1/context?conversation=ID devuelve además `text` y, en los chats individuales, `project` con la ficha del proyecto. No gasta cuota.
- POST /v1/context {"conversation":"ID","refresh":true} pide actualizarla ahora (503 si no hay IA encendida). {"conversation":"ID","auto":false} apaga la actualización diaria. Ambas devuelven la ficha.
- Actualización automática (un turno de cuota): una vez al día si cambiaron los documentos o hubo mensajes; en un proyecto con carpeta, tras su primera conversación; y antes de un día si hay 10 respuestas sin recoger. Solo con el puente abierto, la IA encendida y dos minutos sin actividad. Tras un fallo espera 6 horas y conserva la ficha anterior.
- Se leen solo documentos de estado (.md y similares) de la raíz y de docs/, sin seguir enlaces, y se omiten las claves detectadas. No se leen CLAUDE.md ni AGENTS.md.

## Extensiones de Armidel 0.7.0

- `features` añade `delete` y `stop`. `projects[].work` indica si las IA pueden trabajar en su carpeta. Se activa solo desde la PC (ventana, o `--work NOMBRE`); cambiar la carpeta lo apaga.
- POST /v1/stop {"id":"tarea"} detiene una tarea propia: queda `cancelled`. Lo ya autorizado no se deshace.
- POST /v1/delete {"conversation":"ID"} vacía ese chat: mensajes, ficha y adjuntos. Con "group":true y la conversación del grupo, retira el proyecto de este dispositivo; si nadie más lo usa, desaparece también de la PC (`removed`). Nunca toca la carpeta del proyecto. 409 si una IA está trabajando ahí.
- Trabajo: Claude Code y Codex usan sus propias herramientas dentro de la carpeta. Leen sin preguntar; cada cambio de archivo y cada orden con efectos se detiene y crea una autorización `detail.kind=native`, con `files[].change` = create | update | delete, `commands`, `effect` (con ATENCIÓN si detecta riesgo) y `truncated`. Caduca en 600 s. Decidir devuelve la tarea a `running`; puede haber varias por tarea.
- Siempre se niega, sin preguntar: escribir archivos fuera del proyecto con las herramientas de edición, `.env` y claves con las de lectura, y enviar texto a órdenes en marcha. Una orden autorizada se ejecuta sin aislamiento, con el usuario de la PC.
- En el grupo trabaja Codex y Claude revisa sin poder cambiar nada, salvo que el mensaje sea para una sola.

## Extensiones de Armidel 0.8.0

- `features` añade `projects`. POST /v1/projects {"name":"Mi app"} crea en la PC la carpeta vacía ~/Proyectos/Mi-app, añade el proyecto a este dispositivo y permite trabajar en ella. Con el nombre de un proyecto sin carpeta, se la da. 409 si la carpeta tiene algo o el proyecto ya tenía otra: el trabajo en carpetas con archivos solo se activa en la PC. Devuelve {status,project,path}.
- Codex mantiene su aislamiento (sin red, escritorio ni escritura) incluso en las órdenes autorizadas. Para lo demás recibe una herramienta del cliente, `orden_en_pc` {command, reason}: crea la misma autorización `native`, y si se aprueba Armidel ejecuta ese texto exacto fuera del aislamiento, con el usuario de la PC (`native.execute`). Claude Code usa su propio Bash con el mismo permiso.
- Las órdenes autorizadas ven el escritorio. Las aplicaciones se abren con `systemd-run --user`, para que no se cierren al terminar la orden.
- 0.8.1: el proyecto `General` es el de los chats individuales sin proyecto. Se crea al abrir el primero, reutiliza ~/Proyectos/General si ya existe, y su grupo no se lista mientras no tenga mensajes.

## Acciones sin permiso (14:05, sin cambio de APK)

- Pedido por la persona: lo sencillo no debe interrumpir. `native.simple` aprueba solo una lista cerrada, en una sola orden sin expansiones ni encadenados: `escritorio abrir|cerrar PROGRAMA`, `escritorio abrir 'URL'`, `escritorio ventanas`, `escritorio musica …`, `ls`, `pwd`, `git status` y `git log --oneline`.
- Abrir y cerrar exige que la persona haya nombrado el programa o el sitio en ese chat en la última media hora. Cerrar terminales, Claude, Codex o Armidel siempre se pregunta.
- Queda en Actividad como «Hizo sin preguntar: …». Todo lo demás sigue pidiendo permiso.
- `linux/bin/escritorio` hace la acción y comprueba el resultado, para gastar un solo paso.

## Varias IA (0.9.0)

- `agents` del estado lista las IA que la PC sabe usar: `codex`, `claude`, `antigravity`. Los clientes deben leer la lista, no suponerla. `projects[].direct` y `contexts` tienen una entrada por IA.
- `features` añade `members`. `projects[].members` son las IA del grupo; sin elegir nada, `codex` y `claude`. POST /v1/members {"project","members":[…]} las cambia: al menos una; no borra mensajes.
- `agent:"both"` va a todas las del grupo. `agents:[…]` opcional limita a algunas (por ejemplo, las encendidas).
- Trabaja la primera y revisan las demás. Si la primera falla sin haber cambiado nada, trabaja la siguiente.
- Antigravity: lee sin preguntar solo dentro del proyecto y nunca claves; cada cambio u orden crea la misma autorización `native`. Ayudantes, flujos, web directa y procesos en segundo plano quedan negados o desaconsejados: `search_web` e `invoke_subagent` no pasan por permiso, pero lo que cambien sí.
- Antes de cada turno se consulta su cuota sin gastarla. Agotada, espera a la renovación. Sin plan de Google en la sesión, no se envía nada.

## Relevo entre IA (0.10.0)

- `features` añade `relay`. En un mensaje del grupo con trabajo permitido, la IA que trabaja puede acabar con `RELEVO Nombre: encargo`. El puente quita esa línea, muestra `→ Nombre: encargo` y le da el turno de trabajo a esa IA.
- Los turnos comparten `message` y la misma instrucción de la persona. Reciben `relevo` y `turnos_anteriores` como información. Cada cambio u orden sigue creando su autorización.
- Máximo 6 tareas por mensaje, contando las que esperan. No hay relevo si la persona rechazó algo en ese turno, si la IA no es del grupo o si no está disponible. Detener una tarea de un encargo con relevos cancela las que esperan.
- Las que no recibieron relevo revisan al final, como antes.
- `reply` puede llevar negritas, código, títulos y viñetas de Markdown. Los clientes lo muestran sin interpretar HTML, imágenes ni enlaces.

## 0.11.0: @menciones y debate
- En la conversación del grupo, `@codex`, `@claude` y `@antigravity` en `text` mandan sobre `agent` y `agents`: se crea una tarea por IA llamada, en el orden escrito, sin revisión ni relevo. `@todos` o ninguna: el grupo. No cuentan dentro de código, citas ni correos, ni en respuestas de IA. `400` si la IA no está en el grupo y `503` si está apagada; en ambos casos no se crea nada.
- `features` añade `mentions` y `debate`. No hay campos nuevos: acuerdo, objeción y congelamiento llegan como texto en `reply`, y los turnos extra son tareas del mismo `message`.

## 0.13.0: trabajo en equipo
En un grupo con trabajo activado, un mensaje para todas lo trabajan todas por turnos (antes, una trabajaba y las demás leían). Tras un permiso rechazado, las siguientes de ese mensaje solo leen. Detener cancela lo que quede en cola de ese mensaje. Sin cambios de formato.

## Rory (0.17.0, sin cambio de APK)

`rory` aparece en `agents`, `direct` y `contexts`. Solo admite su conversación individual: en `members`, en la del grupo o con archivos que no pueda ver, no participa. No lleva ficha: pedir que se actualice devuelve 400.

## Niveles de permisos (0.16.0, sin cambio de APK)

- Cada proyecto con trabajo activado tiene un nivel del 1 al 5, solo modificable en la PC (`Store.set_level`). Sin elegir, 2. Los proyectos creados desde el teléfono empiezan en el 2.
- 1: todo crea autorización. 2: `native.simple` no. 3: tampoco los archivos corrientes, con copia previa. 4: tampoco las órdenes corrientes. 5: nada.
- Se mira en cada acción: cambiarlo afecta al trabajo en marcha, pero no a una autorización ya pendiente. Lo hecho sin preguntar queda en Actividad.

## 0.19.0: IA a la vez, comparar y deshacer

- Cada IA tiene su propio turno. Un mensaje del grupo se atiende de una en una y los de un mismo chat, en orden; una llamada con @ no espera a los mensajes anteriores. `agents[].status` puede ser `busy` en varias.
- Dos IA no cambian el mismo proyecto a la vez: la segunda sigue leyendo y contestando, y espera solo al ir a cambiar algo («Espera a que … termine de cambiar …» en `progress`).
- `features` añade `undo`. Las tareas que cambiaron archivos llevan `changes`: {files, undone}. Las demás no llevan el campo.
- GET /v1/changes?id=TAREA → {id,agent,project,total,can,files:[{path,change: create|modify|delete,diff,note,undone}]}. `can`: queda algo que deshacer. `note` explica por qué no hay diff (claves, binario, sin copia) o si se volvió a cambiar después.
- POST /v1/undo {"id":"tarea"} → {id,status: undone|partial,message}. Todo o nada si algo cambió después: 409 con los nombres en `message`. También 409 si la tarea sigue, si otra IA está cambiando ese proyecto o si no hay nada que deshacer.
- Una tarea `completed` con `reply` vacío no tiene nada que decir: los clientes no muestran ningún mensaje.
- Extensiones aditivas en `GET /v1/state`: `projects[].level` (1..5), `tasks[].started` (segundos Unix) y `tasks[].steps` (`[actual, total, texto]` mientras está activa), `agents[].quota` (`{percent, reset, text, updated}` cuando se conoce la última cuota). Con `?captures=1`, las capturas llegan solo en `tasks[].captures` dentro de la respuesta, sin el envío artificial aparte de las versiones 0.11–0.12.

## Controles de PC
- Con feature controls y autenticación, GET /v1/controls devuelve volume, muted y brightness (omite lo no disponible). POST acepta solo los ajustes modificados: volume entero 0–100, muted booleano, brightness entero 5–100. Devuelve {ok:true}; ante fallo parcial volver a consultar.

## Rory en los grupos
- `features` añade `rory-group`. `rory` se admite en `members`, siempre junto a otra IA (400 si queda sola), en `agents` y con `@rory`. Nadie la añade por su cuenta: `members` sin elegir sigue siendo `codex` y `claude`. Sustituye a lo dicho en 0.17.0.
- Contesta al final. No trabaja en los archivos, no recibe relevos ni ejecuta acuerdos de un debate. Recibe lo último dicho en el grupo, y lo lee el cerebro que tenga elegido (local o nube). Sin nada que aportar, `reply` llega vacío.
- Solo hace encargos en el escritorio si se la llama con `@rory`, el proyecto tiene trabajo permitido y según su nivel. Cada grupo tiene su conversación en el núcleo de Rory, «Armidel · PROYECTO».

## 0.20.0: monitor de la PC
- `features` añade `monitor`. GET /v1/monitor → {time,sensors,fans,memory,every,history,battery,uptime}. Solo lectura; no ajusta nada. Pedirlo solo con la pantalla a la vista.
- Opcionales y nulos si no hay lectura: `battery` {percent,status} (estado de Linux), `uptime` en segundos desde el arranque, incluida la suspensión.
- `sensors[]`: {kind: cpu|gpu|disk, name, temp (°C o null), level: 0 normal, 1 caliente, 2 muy caliente}. Opcionales: `use` (%, puede ser null), `hotspot` (°C o null) y `asleep` (gráfica en reposo: no se lee para no despertarla).
- `fans[]`: {name,rpm}. `memory`: {used,total} en bytes o null. `history`: hasta una hora de [hora Unix, procesador, gráfica más caliente], un punto cada `every` segundos; se pierde al cerrar Armidel.

## 0.21.0: las conversaciones de Rory

- `features` añade `rory`. No hay copia en el puente: se leen y se continúan en el núcleo de Rory (`linux/talks.py`), las mismas que en su chat del escritorio. Las ve cualquier dispositivo vinculado. 503 si Rory está apagada. Consultar solo con la pantalla a la vista.
- GET /v1/rory → {conversations:[{id,title,updated,created,count,preview}],hands}, hasta 200, la más reciente primero. `hands`: si puede hacer encargos en la PC; exige el proyecto `General` con trabajo permitido y nivel 2 o más.
- GET /v1/rory/conversation?id=N&mark=M → {conversation,messages,earlier,busy,hands,mark}, o {same:true,mark} si nada cambió. Hasta 80 mensajes; `earlier` cuenta los que no caben. `messages[]`: {id,role: user|assistant,text,time,status: ok|streaming|stopped|error|interrupted} y, si los hay, files, error, note, via (local|nube) y work.
- POST /v1/rory/files?name=foto.jpg con el archivo como cuerpo (hasta 20 MB; sin video ni audio) → {lease,name,kind}. El recibo vale unas horas o hasta que Rory se reinicie.
- POST /v1/rory/send {"id":"UUID-v4","conversation":N o null,"text":"…","attachments":[{lease,name,kind}]} → {conversation,message}. null empieza otra. Repetir el mismo id no duplica mientras el puente siga abierto.
- POST /v1/rory/stop, retry y delete {"conversation":N}; rename añade "title". Borrar también la borra en la PC.
- GET /v1/rory/image?sha=…&preview=1: imagen de una conversación, según `files[].ruta`.
- Desde el teléfono nunca se autoriza un envío nuevo a la nube: solo valen los permisos «siempre» ya dados en la PC. Rory no lee en voz alta estas respuestas.

## 0.22.0: opciones de Rory, voz en el teléfono, internet y videos

- `features` añade `rory-options`.
- GET /v1/rory/options → `{mode: hybrid|local|auto|cloud, web, finds, voice, local: {name,ok}, cloud: {name,ok,reason}}`. Sin claves ni otros ajustes.
- POST /v1/rory/options acepta subconjunto de `{mode, web, finds, voice}` y devuelve el nuevo estado.
- GET /v1/rory/voice?message=ID&part=N → WAV (`audio/wav`) sintetizado localmente en la PC sin sonar en sus altavoces; 404 cuando no hay más partes.
- POST /v1/rory/files admite videos (`video/*`) hasta 100 MB y 10 min (reducidos en la PC si superan 20 MB o requieren conversión): Rory extrae 6 fotogramas y transcribe los primeros 3 min de voz en local.
- `messages[]` en `/v1/rory/conversation` incluye además `sources` (`[{title,url}]`) e imágenes compartidas en `files[]` con `credit` y `page`.
- `GET /v1/state` (solo remoto) incluye `rory: {id,conversation,text,time}` con el último aviso sin leer que Rory escribió por iniciativa propia (< 12 h); abrir la conversación lo marca leído en la PC.

## 0.22.1: avisos de respuestas de Rory con la app cerrada

- `GET /v1/state` (solo remoto) amplía `rory` con `kind` (`reply` | `error` | omitido para iniciativa): cuando el teléfono envía o reintenta un mensaje (`/v1/rory/send`, `/v1/rory/retry`) y Rory termina mientras la conversación no está abierta, el puente publica la respuesta en `rory` en pocos segundos; abrir `/v1/rory/conversation` la marca vista y la retira.

## 0.23.0: estado de ánimo de Rory

- `features` añade `rory-mood`. GET /v1/rory/mood → {state,label,intensity,trend: aumentando|estable|recuperandose,cause,since,paused,values:[{name,value}],others:[{state,label,value}]}. Solo lectura.
- Es el estado real de su núcleo (`emotion.state`), el mismo que se ve bajo su nombre en Super+C. `since`: segundos con ese estado, o null. Valores de 0 a 100. 503 si Rory está apagada. Consultar solo con la pantalla a la vista.
