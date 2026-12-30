# Problemas que tuvimos, cómo se corrigieron y qué puede fallar

Para personas y para asistentes de IA. Lee antes [AGENTS.md](../AGENTS.md): ahí están las reglas de instalación.
Cada caso dice qué se veía, cuál era la causa y dónde está el arreglo. **«Sin confirmar en el Echo»** significa que solo se probó en una PC o en el emulador.

## 1. Instalación y arranque

| Qué pasaba | Causa | Solución |
|---|---|---|
| El Echo se reiniciaba cada 15 minutos tras la primera instalación | Es un seguro temporal (`prueba-arranque`) que añade `instalar/instalar-ranura.sh` | Es normal hasta confirmar la instalación. No es un fallo de energía ni del sistema |
| `slotctl install` de TECHO5 rechaza la imagen | Solo acepta sistemas TECHO5 y borra lo que desempaquetó | Se usa `instalar/instalar-ranura.sh`, que hace los mismos pasos y no toca la ranura A, `vendor` ni `boot` |
| La consola USB no aparecía | El programa usaba `android_usb`, que este núcleo no tiene | Ahora usa configfs. Se abre con volumen + y − durante 5 s › «Abrir la consola USB» |
| Una ranura dañada tarda mucho en volver a la anterior | Cada intento puede gastar unos 15 minutos en el modo de rescate | Espera. No desconectes el equipo pensando que se colgó |
| El Echo cambiaba de dirección en cada arranque | La reparte el router | Reserva su IP en el router |

**`instalar/borrar-techo5.sh` es irreversible.** Quita la ranura A y, hasta la siguiente actualización, deja al Echo sin sistema de reserva. No lo ejecutes sin un respaldo completo comprobado y permiso expreso.
Nunca borres `/store/vendor` ni `boot`: Rory usa los controladores, el núcleo y el arranque que ya están ahí.

## 2. Actualizaciones por Wi-Fi

| Qué pasaba | Causa | Solución |
|---|---|---|
| Un Echo con 0.2.11 o anterior rechaza la imagen con YouTube | Solo aceptaba paquetes de hasta 40 MB y esta pesa unos 120 | Instala primero la 0.2.12, espera cinco minutos y luego la actual |
| Se rechaza justo después de encender | El arranque todavía no está confirmado | Espera unos cinco minutos |
| Se rechaza una versión igual o anterior | El Echo solo acepta algo más nuevo que lo último instalado | Sube el número en `VERSION` y vuelve a compilar |
| Firma no válida | La imagen se firmó con otra clave | Usa la clave original. Si se perdió, hay que reinstalar por USB |

## 3. Wi-Fi

| Qué pasaba | Causa | Solución |
|---|---|---|
| «Clave incorrecta» con la contraseña bien escrita | wpa_supplicant 2.11 anuncia unos contadores (WMM) que el controlador mt76x8 no repite, y el router expulsa al Echo | `parches/wpa-0100-sin-contadores-wmm.patch`. No lo quites al actualizar wpa_supplicant |
| Una contraseña con comillas o `\` rompía la configuración | Se escribía tal cual en `wifi.conf` | Se guarda la clave derivada (PBKDF2), no el texto |
| La interfaz creía no tener red al conectar | El router tardaba en dar la dirección | La espera se amplió a 45 s |

Solo admite WPA/WPA2 personal. Las redes de empresa (EAP) aparecen como no compatibles.

## 4. Voz y micrófono

| Qué pasaba | Causa | Solución |
|---|---|---|
| No oía «Armidel» al arrancar sin TECHO5 | El convertidor del micrófono quedaba desconectado y sin ganancia | `sonido_micro()` en `hw/sonido.c` conecta las entradas y pone +20 dB |
| Si el programa de voz se cerraba, el altavoz quedaba ocupado | `rory-hw` no recogía el proceso terminado | Corregido en `hw/rory-hw.c`; ahora lo reinicia |
| Las respuestas grabadas salían mudas | La IA cerraba el turno antes de que el aparato confirmara la orden | Corregido en `voz/echo/rory-voz.c`. Sin confirmar en el Echo |
| La respuesta del clima se perdía | Igual: el turno terminaba antes de llegar el audio | `espera_clima` en `rory-voz.c`. Sin confirmar en el Echo |
| Seguía escuchando pláticas ajenas | La conversación quedaba abierta | Atiende una petición por activación; para platicar está el modo charla |
| Se notaba el cambio de voz entre respuestas | Las grabaciones se hicieron con otro modelo | Se regrabaron con Gemini 4 Live y la voz Kore |

**Límites:** no hay cancelación de eco, así que con música alta puede no oír o activarse sola. En pruebas con voces sintéticas el modelo reconoció alrededor del 55 % de las llamadas con una activación falsa al día (76 % en silencio y 33 % con televisión fuerte). Ajusta la exigencia en Panel › Voz y activación, o usa el botón «Hablar».
Claude, DeepSeek, Groq y Ollama salen desactivados porque falta el paso de voz a texto. OpenAI está programado, pero no se ha probado con una clave real.

## 5. YouTube y sonido

| Qué pasaba | Causa | Solución |
|---|---|---|
| Video en cámara lenta | El canal del sonido tenía 16 KB de memoria, y el video sigue al sonido | 128 KB (`gstrory.c`): de 11 a 30 cuadros/s en el emulador, unos 30 también en el Echo |
| Tirones | El reloj del sonido avanza a saltos de hasta 85 ms | `suave()` lo reparte |
| Se perdían trozos de audio | El núcleo aceptaba solo parte y el resto se tiraba | `alt_escribir` en `voz/echo/audio.c`; afecta también a Spotify, Bluetooth y voz |
| El video quedaba en negro | Se borraba su posición al cambiar de dirección sin cargar otra página | Se conserva y `pagina.js` la repite cada 2 s |
| Deslizar iba lento o abría videos | Cada toque llegaba dos veces y las barras fijas obligaban a repintar todo | Se atiende una vez por imagen y las barras se esconden al deslizar |

**Lo que se probó y no conviene repetir:**
- Cambiar el núcleo para acelerar YouTube: el problema era el sonido.
- `GDK_RENDERING=image`: no ahorra nada.
- `content-visibility` en las listas: rompe los toques.
- Usar la gráfica para WebKit: con el núcleo 4.9 no hay controlador compatible.
- El navegador de 64 bits: carga un 15 % antes en el emulador, pero ocupa 115 MB más. No se ha probado en el Echo.

Si YouTube cambia su página, lo que se rompa estará casi seguro en `navegador/pagina.js`. Para medir, abre un video y consulta `http://IP_DEL_ECHO/api/estado`.

## 6. Música y Bluetooth

| Qué pasaba | Causa | Solución |
|---|---|---|
| «Rory Echo» no aparecía en Spotify | El cortafuegos bloqueaba la respuesta de búsqueda en la red | Corregido en la 0.2.10 (5353/udp, solo en casa) |
| Riesgo de cortes al emparejar | El núcleo 4.9 no maneja bien las claves P-256 | `servicios/rory-btbridge.c` las convierte a P-192, que es menos seguro |
| Cualquier teléfono podía pedir audio | Faltaba comprobar si estaba emparejado | Corregido en la 0.2.12 |

Spotify usa go-librespot, que no es oficial y puede dejar de funcionar. Ni Spotify con una cuenta ni Bluetooth con teléfonos reales están comprobados.

## 7. Aparatos Tuya

- Muchos aceptan **una sola conexión**: si no contestan, cierra la app u otro programa que los esté usando.
- Las claves se pasan una vez con `rory-enlace-echo aparatos`. Repítelo si cambias nombres o vuelves a vincular un aparato en Smart Life.
- Un nombre como «apagador sala/frente» crea dos luces. Comprueba que no salgan invertidas.
- Sensores, cerraduras e infrarrojos no están soportados. Para vincular aparatos nuevos todavía hace falta una PC.

## 8. Compilar y probar

- **Ejecuta un solo emulador a la vez.** Con tres, la PC llegó a 100 °C y el Wi-Fi emulado fallaba.
- `emular/pruebas.py` necesita `fakeroot`; dentro de algunos entornos aislados para IA no arranca. Eso no es un fallo del sistema.
- `gestos` puede fallar si cambia el minuto del reloj entre dos fotos, y `dock` por los tiempos del emulador. Repítelas solas.
- El emulador **no mide la velocidad real** del Echo.
- `pruebas/p_bt_dbus.py` tiene una comprobación antigua de `Trusted`; debe esperar `Paired=True`.
- La copia pública se compiló usando piezas ya hechas de Spotify y del navegador. Falta comprobar una compilación completa desde cero.

## 9. Pendiente y riesgos

- Confirmar en el Echo: las 10 grabaciones de volumen y brillo, OpenAI, voz local, modo charla y que la sesión de Google siga tras reiniciar.
- El núcleo 4.9 ya no recibe parches de seguridad.
- Las claves de IA, las de Tuya y la sesión de Google se guardan sin cifrar: quien tenga el Echo en la mano podría extraerlas.
- `bluetoothd`, `bluealsa` y `rory-btbridge` funcionan como administrador, y durante los 3 minutos de emparejamiento no se pide código.
- Los certificados del clima van dentro de la imagen: si el servicio cambia de autoridad, hay que actualizar.

## Al reportar un problema

Indica versión, si fue en el Echo o en el emulador, qué hiciste, qué esperabas y qué pasó. Quita antes direcciones, cuentas y claves.
