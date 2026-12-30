# Panel web del Echo

- `web/`: diseño original v0.3.1, sin tocar (`sha256sum -c SHA256SUMS`).
- `echo/`: el mismo diseño conectado al Echo; es lo que va en la imagen (`/usr/share/rory/panel/`). Desde la 0.2.6.

## Cómo funciona
- `https://IP/` (443): panel. TLS 1.3 con una clave y un certificado que el Echo se hace la primera vez (`/data/rory/sistema/web-tls`);
  el navegador avisa porque nadie lo avala. `http://IP/` (80) lleva a https; `/basica` es la página sencilla para actualizar, y queda
  también en la raíz si el cifrado no arranca. `/api/estado` y `/api/actualizar` siguen en 80: los usa `instalar/por_red.py`.
- `servicios/rory-web.c` atiende la red (uid 65534) y pasa `/api` a `servicios/rory-panel.c` (uid 205, sin red) por un socket abstracto;
  ambos comprueban el uid del otro. rory-panel pide a rory-hw solo: estado, volumen, brillo, ajustes de voz, ubicación, zona horaria, clave y código.
- Inteligencia artificial: proveedor (`IAS` en `app.js`, `IA_ID` y `VOCES` en `rory-panel.c`; hay que cambiarlos juntos), modelo, clave y voz en línea o local.
- La cuenta se crea o se recupera con un código de 8 cifras que se ve en la pantalla del Echo 3 minutos. PBKDF2 (60 000), sesiones de una
  hora en memoria, cookie HttpOnly/Secure/SameSite=Strict, X-CSRF-Token y 5 intentos cada 5 minutos por dirección.

## Sin conectar (no se muestra)
Las IA que solo trabajan con texto (Claude, DeepSeek, Groq, Ollama, API personalizada; salen desactivadas en el selector), «Rory» o «Ambas» como activación, cancelación de eco y ruido, Memoria, Notificaciones,
apagado automático, formato de reloj, modo nocturno y búsqueda en GitHub.

## Pruebas
`emular/pruebas.py panel` (Echo emulado) y `pruebas/panel_nativo.sh` + `pruebas/p_panel_firefox.py` (Firefox).
