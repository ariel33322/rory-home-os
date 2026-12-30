# Armidel para la PC

Se abre desde el menú de aplicaciones (`./instalar.sh`; `--quitar` la retira). Necesita PySide6, ffmpeg, pdftotext y qrencode.

- **Un solo puente**: `armidel.py` contiene el de `linux/`, con el mismo candado, base, certificado y puerto. No puede estar abierta a la vez que `bridge.py serve`; si lo está, espera y toma su lugar.
- **Mismos chats que el teléfono**: actúa con la identidad del teléfono elegido (`Store.me`). Sin teléfonos usa una propia, que hereda el primero que se vincule. La PC ve todos los proyectos; cada teléfono, solo los marcados.
- **IA apagadas al iniciar**: encenderlas exige confirmar «solo cuota incluida» en cada arranque. No se guarda.
- **Cerrar la ventana**: con bandeja, sigue abierta para el teléfono; «Salir» la cierra del todo. No hay servicios ni inicio automático.
- **Importar proyectos** (`proyectos.py`): propone los conocidos y lo que haya en `~/Proyectos`. Se ofrece solo una vez; después, desde Proyectos. No mueve ni copia nada.
- **Trabajar en esta carpeta**: interruptor por proyecto, apagado al principio. El nivel de permisos, del 1 al 5, decide qué pregunta. Reglas en `shared/API.md`, sección 0.16.0, y el resto en `shared/API.md`, sección 0.7.0.
- **Borrar**: menú ⋮ del chat, clic derecho en la lista o la papelera de Proyectos. La carpeta no se toca.
- **Contexto**: una ficha por chat, en el botón del documento. Reglas en `shared/API.md`, sección 0.6.0.
- Preferencias en `~/.local/state/rory-ai-bridge/ventana.json`: proyectos, leídos y borradores.
- Estilo: colores, iconos y adornos de Rory Desktop Studio, tema Crimson (`qml/Estilo.qml`, `qml/Iconos.js`, `recursos/`).

Pruebas: `pruebas/prueba_modelo.py` y `pruebas/prueba_ventana.py CARPETA chats|trabajo` (ventana y puente reales, IA simuladas, HOME temporal).
La regla de destinatario está en dos sitios: `modelo.para` y `Textos.para` de Android. Cambiar ambas.
