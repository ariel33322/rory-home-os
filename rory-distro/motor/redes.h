/* Redes Wi-Fi en Ajustes: lo que cuenta rory-wifi y lo que se está escribiendo. La contraseña se borra al salir de la pantalla. */
#ifndef REDES_H
#define REDES_H
typedef struct { char id[65], nombre[100]; int senal, seg, guardada, actual; } UiRed; /* id: el nombre en hexadecimal; seg: 0 abierta, 1 con contraseña, 2 no compatible */
typedef struct {
    UiRed v[20], s; int n, visto, fase, det, tecl; /* s: la elegida; det: su ficha; tecl: teclado */
    int capa, mayus, ver; char clave[65], aviso[128]; double pedido, quita;
} UiRedes;
#endif
