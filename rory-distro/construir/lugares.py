#!/usr/bin/env python3
"""Lista de ciudades para elegir la ubicación en el Echo sin teclado. Se genera una vez con el buscador de Open-Meteo (GeoNames,
CC BY 4.0) y el resultado queda en motor/lugares.h; al compilar no se usa la red. Coordenadas a dos decimales (cerca de 1 km)."""
import json, sys, time, urllib.parse, urllib.request
from pathlib import Path
L = '''Hermosillo,Sonora;Ciudad Obregón,Sonora;Nogales,Sonora;Guaymas,Sonora;Navojoa,Sonora;San Luis Río Colorado,Sonora;Puerto Peñasco,Sonora;Heroica Caborca,Sonora;Aguascalientes,Aguascalientes;Tijuana,Baja California;Mexicali,Baja California;Ensenada,Baja California;La Paz,Baja California Sur;Campeche,Campeche;Tuxtla Gutiérrez,Chiapas;Chihuahua,Chihuahua;Ciudad Juárez,Chihuahua;Saltillo,Coahuila;Torreón,Coahuila;Colima,Colima;Mexico City,Mexico City;Durango,Durango;Guanajuato,Guanajuato;León,Guanajuato;Acapulco,Guerrero;Pachuca,Hidalgo;Guadalajara,Jalisco;Puerto Vallarta,Jalisco;Toluca,México;Morelia,Michoacán;Cuernavaca,Morelos;Tepic,Nayarit;Monterrey,Nuevo León;Oaxaca,Oaxaca;Puebla,Puebla;Querétaro,Querétaro;Cancún,Quintana Roo;San Luis Potosí,San Luis Potosí;Culiacán,Sinaloa;Mazatlán,Sinaloa;Villahermosa,Tabasco;Tampico,Tamaulipas;Tlaxcala,Tlaxcala;Veracruz,Veracruz;Xalapa,Veracruz;Mérida,Yucatán;Zacatecas,Zacatecas'''
import unicodedata
n = lambda s: ''.join(c for c in unicodedata.normalize('NFD', s.lower()) if not unicodedata.combining(c))
sal, mal = [], []
for x in L.split(';'):
    c, e = x.split(','); u = 'https://geocoding-api.open-meteo.com/v1/search?' + urllib.parse.urlencode(dict(name=c.split(' Guti')[0], count=20, language='es', format='json', countryCode='MX'))
    r = json.load(urllib.request.urlopen(u, timeout=15)).get('results', []); r = [p for p in r if n(e)[:6] in n(p.get('admin1', '')) or c == 'Mexico City']
    if not r: mal.append(x); continue
    p = max(r, key=lambda p: p.get('population') or 0); nom = 'Ciudad de México' if c == 'Mexico City' else f'{c.replace("Heroica ", "")}, {e}'
    sal.append((nom, round(p['latitude'], 2), round(p['longitude'], 2))); time.sleep(.1)
(Path(__file__).resolve().parents[1] / 'motor/lugares.h').write_text('/* Generado por construir/lugares.py. Coordenadas: GeoNames (CC BY 4.0), a dos decimales. */\nstatic const struct { const char *n; float la, lo; } lugares[] = {\n' + ''.join(f'    {{ "{a}", {b}f, {c}f }},\n' for a, b, c in sal) + '};\n')
print(len(sal), 'ciudades; sin encontrar:', mal); print(sal[:3], [s for s in sal if 'Paz' in s[0] or 'Ciudad de' in s[0] or 'León' in s[0]])
