/* Lo que la interfaz sabe del servicio de alarmas (rory-reloj) y lo que la persona está editando. */
typedef struct { int id, h, m, dias, on, posp; char nombre[40], sonido[16]; double prox; } UiAlarma;
typedef struct { int id, total, pausa; char nombre[40]; double fin, resta; } UiTemp;
typedef struct {
    int hay, caido, fiable, guardado, volumen, posponer; UiAlarma a[12]; int na; UiTemp t[8]; int nt; double prox; char per[4][120]; int np;
    struct { int tipo, h, m, total; char nombre[40]; double desde; } s;
    int pest, edita, minutos; UiAlarma e; double confirma;
    char zona[48]; int zona_auto, zonas; /* zona horaria en uso, si sigue a la ubicación y si la lista está abierta */
} UiReloj;
