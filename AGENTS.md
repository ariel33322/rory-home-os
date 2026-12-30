# Rory Home OS 0.3.4 · Antes de tocar el Echo

Si eres una IA, identifica primero si te piden **compilar**, **instalar por primera vez** o **actualizar**. No son equivalentes. Explica qué cambiará y espera autorización antes de escribir en el dispositivo. No actives aparatos domésticos como prueba sin permiso.

## Qué se puede hacer

Para un recorrido con capturas reales de la pantalla del Echo y del panel web, consulta la [guía visual de uso (13 láminas)](docs/GUIA-VISUAL.md).

- **Pantalla:** reloj, alarmas, temporizadores, fondos, brillo, volumen, red, zona horaria y ubicación para el clima. Panel web local por HTTPS.
- **Voz:** di «Armidel» y una orden, o «Armidel, quiero platicar». La charla termina tras unos cinco segundos sin voz. Gemini Live usa Kore por defecto; también hay opción de OpenAI. Requieren conexión y credenciales propias; consulta posibles costes. Las 40 respuestas grabadas incluyen volumen y brillo; hora y clima se calculan al pedirlos. No confundas las grabaciones con una IA completa sin internet.
- **Casa:** control local de dispositivos Tuya compatibles ya configurados. En apagadores dobles verifica qué canal corresponde a cada luz. No presupongas compatibilidad con sensores ni mandos infrarrojos.
- **YouTube:** búsqueda, teclado, video, Shorts y acceso a cuenta mediante la web móvil. Se consiguió iniciar sesión; falta confirmar que se conserve al reiniciar. La web puede cambiar.
- **Música:** Spotify Connect no oficial (Premium); para Apple Music y Amazon Music se recibe audio del teléfono por Bluetooth, no hay apps nativas. Falta validar con cuenta y equipos reales. [Detalles técnicos e historial](rory-distro/docs/MUSICA.md).
- **Armidel para Android:** en Conexión → Echo Show introduce la clave de Ajustes → Rory Studio. En la misma red permite gestionar fondos, alarmas, temporizadores, brillo, volumen y Hablar sin PC. El [puente con Linux](RoryAIBridge/README.md) y la [pasarela de IA](rory-ai-gateway/README.md) son componentes aparte.

## Instalación: puntos de parada

1. Solo se ha trabajado con **Echo Show 5 de segunda generación, Cronos**. Si no puedes confirmar el modelo, detente. No uses imágenes de otro equipo ni reemplaces el núcleo original.
2. Sigue el [README](README.md) en Linux. Conserva la clave privada de actualizaciones fuera del repositorio, con copia segura. No la regeneres para actualizar. Comprueba que se hayan construido también navegador y música: un resultado con piezas ya compiladas no demuestra una compilación limpia desde cero.
3. **De fábrica:** el archivo comprimido no se instala desde el panel de Amazon. Se requiere TECHO5 ya preparado, respaldo completo verificado fuera del Echo, alimentación estable y una vía de recuperación por USB comprobada. Sin ello, detente. No ejecutes los scripts de instalación en bloque ni borres TECHO5. Esta guía no cubre el desbloqueo. Revisa el procedimiento de primera instalación con alguien que conozca el equipo.
4. **Con Rory instalado:** confirma destino, clave original y versión estrictamente superior. Desde rory-distro, `instalar/por_red.py firma` solo prepara el paquete firmado; `instalar/por_red.py IP_DEL_ECHO` instala. **Sin argumentos también instala**. No cortes la corriente. Si falla el arranque puede volver a la versión anterior: comprueba la versión en pantalla, no solo que responda la red.
5. Comprueba panel HTTPS, toque, sonido, micrófono tras silenciar y reactivar, alarma sobre video y conexión de la app. Anota versión, síntoma y si ocurrió en emulador o equipo físico. No publiques registros sin ocultar cuentas, direcciones, sesiones y claves.

## Problemas observados y cómo distinguirlos

Resumen rápido. El historial completo, con causas, archivos y pruebas descartadas, está en [docs/PROBLEMAS.md](docs/PROBLEMAS.md): léelo antes de instalar o corregir algo.

| Síntoma | Qué aprendimos / qué revisar |
|---|---|
| Video a cámara lenta | El audio iba a media velocidad y arrastraba al video. Al corregir el ritmo de audio se observaron unos 30 cuadros/s en el Echo. Comprueba primero duración y sonido; no fue necesario cambiar el núcleo. |
| Deslizar abre videos o selecciona texto | En 0.3.4 se eliminaron eventos duplicados y redibujados completos. Las barras se ocultan al mover la lista y regresan al parar; en un extremo pueden tardar un poco más. Prueba también la lista lateral. |
| YouTube tarda en abrir | Cargar la página es distinto de reproducir video. La página sigue siendo pesada; no se adoptó el navegador de 64 bits por su mayor consumo de memoria. |
| Falla la barra de apps en el emulador | Se oculta a los 6 segundos. La captura puede llegar tarde o durante una animación. Repite la prueba aislada y contrasta con el Echo antes de atribuirlo a YouTube. |
| No oye «Armidel» con música | Baja el volumen y repite sin música: no hay cancelación de eco. Comprueba también el botón de silencio. |
| Bluetooth aparece pero no suena | Verifica que el emparejamiento haya terminado y que el teléfono envíe audio multimedia. La ventana de enlace dura tres minutos; ábrela solo en un lugar de confianza. |
| Actualización rechazada | Revisa versión y firma. Si perdiste la clave, una nueva no autoriza el equipo anterior: se requiere reinstalación por USB. No desactives la verificación. |

**Privacidad:** usa una red de confianza, sin exponer puertos a internet. El núcleo es antiguo y hay sesiones y claves sin cifrar en el Echo. Revoca las sesiones antes de cederlo. Las actualizaciones viajan por HTTP con firma: la firma verifica su origen, no oculta el contenido.
