# Voz local del Echo: SVOX Pico
Voz femenina en español de España, a 16 kHz, sin internet ni clave. Apache 2.0 (`pico/NOTICE`).
Origen: `svox_1.0+git20130326.orig.tar.gz` de Debian (SHA-256 `337b25e6ccb3764f0df1e176470b883c90e40e98840d4133340fcc89eb3cea0c`); solo `pico/lib` y los dos archivos de español. Único cambio: `rest_mem_size` es `picoos_objsize_t` en `picoapi.c` (para compilar en 64 bits).
La usa `voz/echo/local.c`. Prueba: `pruebas/p_voz_local.sh`.
