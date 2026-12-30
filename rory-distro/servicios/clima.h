/* De la respuesta de Open-Meteo a lo que dibuja la interfaz. Sin red ni archivos. */
#ifndef CLIMA_H
#define CLIMA_H
#include "engine/json.h"
#define CLIMA_HOST "api.open-meteo.com"
#define CLIMA_RUTA "/v1/forecast?latitude=%.2f&longitude=%.2f&timezone=auto&forecast_days=7&current=temperature_2m,relative_humidity_2m,is_day,weather_code,wind_speed_10m&hourly=temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code,is_day&daily=weather_code,temperature_2m_max,temperature_2m_min"
int clima_valida(const Json *j);                       /* 1 si tiene la forma y los valores esperados */
/* estado: «actual»; «guardado» (falló la última consulta o pasó hora y media); «antiguo» (más de CLIMA_ANTIGUO min); «nada» */
#define CLIMA_ANTIGUO 720
int clima_sinred(const char *motivo); /* 1 si el motivo es la conexión y no el servicio */
/* «ahora» y «cuando» son horas unix. Con datos de más de 90 min usa el pronóstico guardado para esta hora. 0 si aún sirven. */
int clima_datos(const Json *j, const char *lugar, double ahora, double cuando, const char *motivo, Buf *b);
void clima_nada(const char *lugar, const char *motivo, Buf *b);
#endif
