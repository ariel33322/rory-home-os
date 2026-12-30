# YouTube en el Echo (desde la 0.3.0; rendimiento, 0.3.1)
Un icono «YouTube» en el dock abre la página móvil de YouTube a pantalla completa, sin barras de navegador. Es la página oficial: con sus anuncios, sin descargar ni separar nada.

- **Motor:** WebKitGTK 2.48 de Alpine v3.24 para armv7 (no hay Chromium para esa arquitectura). Sin tarjeta gráfica: dibuja en un Xvfb en memoria.
- **Video:** pintarlo dentro de la página costaba más que decodificarlo. `gstrory.c` decodifica H.264 (hasta 360p, 30 f/s), deja los fotogramas en `/run/rory/nav/video` a su hora y a WebKit le da una miniatura; `rory-shell` (`nv_compone`) los pone en el hueco `#010203` de la página. En la Dell: 54 % → 22 % de un núcleo.
- **Rendimiento (0.3.1):** medido en la Dell con el mismo WebKit para x86_64 y CPU limitada (no en el Echo). A la página le llega una miniatura por segundo, no todas (cada una repinta el hueco entero); sin animaciones CSS (un indicador invisible repintaba a 60 Hz); umbrales de memoria subidos (vaciaba cachés cada 5 s); JavaScript sin DFG. Reproducir: 43 % → ~14 % de un núcleo; del toque a la imagen, ~20 % menos. `content-visibility` en las listas rompe los toques: no usarlo.
- **Deslizar (0.3.4):** los avisos del dedo se juntan en uno por imagen y no llegan a YouTube; las barras fijas se esconden mientras se mueve, porque con ellas WebKit repinta la pantalla entera. `rory-shell` repinta cuando cambia `NavVideo.pagina`.
- **Hueco negro (corregido en 0.3.1):** la posición se borraba al cambiar la dirección sin cargar página y no se volvía a mandar. Ahora solo se borra al cargar otra página, y `pagina.js` la repite cada 2 s.
- **Aviso «Obtén la mejor experiencia»:** pausa el video; `pagina.js` lo cierra con su X y sigue. Probado con un aviso simulado.
- **Cola de fotogramas:** `roryh264` frena al decodificador cuando está llena, pero nunca en pausa: el reproductor necesita un cuadro para reanudar.
- **Sonido:** `roryson` → `/run/rory/nav-sonido` → `rory-musica` (fuente `F_NAV`). Al hablar con Armidel o sonar una alarma el video se pausa y luego sigue.
- **Página:** `pagina.js` (calidad, hueco, teclado en pantalla, deslizar con el dedo, botón «Inicio»). Si YouTube cambia su web, lo que se rompa estará casi seguro ahí.
- **Procesos:** `rory-hw` lanza `rory-nav` (uid 207) solo al abrirlo y con al menos 420 MB libres. Al volver al inicio se pausa y a los 5 minutos se cierra. Si falta memoria, es el primero que cierra el núcleo.
- **Aislamiento:** solo sale a Internet por 443, nunca a la casa; solo navega por YouTube y la cuenta de Google; sin cámara, micrófono, descargas ni ventanas. El recinto propio de WebKit (bwrap) no se usa. WebKit hay que renovarlo de vez en cuando: `navegador/compilar.sh nuevo`.
- **Salir:** botón «Inicio» o subir el dedo desde el borde de abajo.
- **Voz:** acción `youtube` de `controlar_musica` («pon en YouTube…»); abre el primer resultado.
- **Compilar:** `navegador/compilar.sh` (deja `bin/raiz.tar.gz`) y después `construir/compilar.sh` e `imagen.py`.

## Instalación, en dos pasos
La 0.2.11 no acepta paquetes de más de 40 MB y esta imagen pesa 120. Primero `instalar/por_red.py 0.2.12 192.168.1.50`, esperar cinco minutos, y luego `instalar/por_red.py 192.168.1.50`.

## Sin saber hasta probarlo en el Echo
Fluidez real en el MT8163, memoria con todo en marcha, que WebKit funcione con el núcleo 4.9, y si Google deja iniciar sesión (suele rechazar navegadores incrustados).
