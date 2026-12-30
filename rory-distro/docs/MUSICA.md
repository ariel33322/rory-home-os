# Música en el Echo (29-12-2026)

| Servicio | Reproducción propia en el Echo | Vía elegida |
|---|---|---|
| Spotify | Sí, con Premium: Spotify Connect con go-librespot. No es oficial: Spotify puede cambiar algo y romperlo | **Hecho** (0.2.10) |
| Amazon Music | No: su API web está en beta cerrada, solo para desarrolladores aprobados (developer.amazon.com/docs/music) | **Bluetooth A2DP** (0.2.11) |
| Apple Music | No hay biblioteca oficial para Linux; MusicKit JS necesita un navegador con DRM y una cuenta de desarrollador. AirPlay solo serviría desde iPhone o Mac | **Bluetooth A2DP** (0.2.11) |
| YouTube | Sí, con video: su página móvil en un navegador propio (`navegador/LEEME.md`) | **Hecho** (0.3.0, sin instalar) y Bluetooth A2DP (0.2.11, solo sonido) |

## Spotify: cómo funciona
- go-librespot recibe la música y la deja en la tubería `/data/rory/musica/sonido` (44,1 kHz); `rory-musica` la pasa a 48 kHz y pide el altavoz a `rory-hw`.
- El altavoz se cede a Armidel, a las alarmas y a los temporizadores; después la música sigue sola, salvo que se pidiera pausarla.
- Con música, `rory-hw` manda `musica 1` a rory-voz y se atiende a «Armidel» aunque suene el altavoz. No hay cancelación de eco: con volumen alto puede no oírla o activarse sola.
- Voz: `controlar_musica` (poner, pausar, seguir, siguiente, anterior, que_suena). La búsqueda usa un servicio interno de Spotify que go-librespot marca como experimental.
- Red: 32651/tcp y 5353/udp abiertos solo a la casa; la API local (3678) solo en el propio Echo. Cualquiera en el Wi-Fi con Premium puede poner música, como en cualquier altavoz Connect.
- La sesión queda en `/data/rory/musica/state.json` (0600), solo legible por ese servicio.

## Bluetooth A2DP (0.2.11): cómo funciona
- Núcleo sin tocar: el 4.9.337 instalado ya trae `CONFIG_BT=y`, `CONFIG_BT_BREDR=y`, `CONFIG_BT_HCIVHCI=y` y `/vendor/lib/modules/mt76x8_bt.ko` + `mt7668_patch_e2_hdr.bin`.
- `/usr/libexec/rory/bluetooth` carga `mt76x8_bt.ko` una sola vez (tras `wlan0`, nunca se descarga), arranca `rory-btbridge` (`/dev/stpbt` ↔ `/dev/vhci`, fija la MAC de `/proc/idme/bt_mac_addr` con `0xFC1A`, rellena octetos LE 25–28 y convierte claves P-256 a P-192 para evitar cortes por E0 en el núcleo 4.9), `dbus-daemon`, `bluetoothd --noplugin=network,sap,input,hog` (clase `0x0414` altavoz) y `bluealsa -p a2dp-sink`.
- `rory-bt` corre sin privilegios como hijo de `rory-musica` (uid 206, permitido en `/etc/dbus-1/system.d/rory-bt.conf`): registra agente `NoInputNoOutput` que solo acepta emparejamientos en ventana abierta (3 min) y solo autoriza UUID de audio/AVRCP, abre `org.bluealsa.PCM1` con `SoftVolume=true`, filtra silencio y pasa PCM a `rory-musica` (48 kHz directo o 44,1 → 48 kHz).
- Convivencia: `rory-musica` arbitra Spotify y Bluetooth (el que empieza pausa al otro), cede el altavoz a Armidel y alarmas (pausa y reanuda por AVRCP), muestra título/artista en Multimedia y atiende voz (`bluetooth_emparejar`, `bluetooth_desconectar`, `bluetooth_estado`, `pausar`, `seguir`, `siguiente`, `anterior`, `que_suena`) y panel web (sección «Bluetooth y música»).
- Emparejamientos persistentes en `/data/rory/bt/` (caché del adaptador en tmpfs para no desgastar la eMMC).
