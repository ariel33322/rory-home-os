"""Comprueba que la prueba de puertos detecta intrusos (UDP, TCP y uno de rory-clima que no se cierra)."""
import sys, time
from pruebas import *
m=maquina('valida-puertos',equipo=dict(ESTABLE_SEGUNDOS=60),clave=sync.new_key()); mal=0
def debe_fallar(n,cmd,texto):
    global mal
    m.sh(f'({cmd}) >/dev/null 2>&1 &',10,False); time.sleep(3)
    print('abierto:',abiertos(m))
    try: solo_32650(m,8); print('MAL no detectado:',n); mal+=1
    except AssertionError as e: r=texto in str(e); mal+=not r; print('detectado' if r else 'MAL otro motivo',n,e)
    m.sh('for p in $(/run/sim/busybox ps -o pid,args | grep "[n]c -l" | sed "s/^ *//;s/ .*//"); do kill -9 $p; done; true',10,False); time.sleep(2)
try:
    m.lista(300); m.espera(lambda:'con dirección' in m.hw(),300)
    print('limpio:',solo_32650(m))
    debe_fallar('udp de root','/run/sim/busybox nc -lu -p 5353','puertos de más')
    debe_fallar('tcp de root','/run/sim/busybox nc -l -p 8080','puertos de más')
    debe_fallar('udp de 202 que no se cierra','/run/sim/aparato como 202 3003 /run/sim/busybox nc -lu -s 0.0.0.0 -p 45000','no se cierra')
    for i in range(8): m.sh('kill -9 $(pidof rory-clima)',10,False); time.sleep(1.5); print('tras reiniciar clima:',solo_32650(m))
except Exception as e: mal+=1; traceback.print_exc()
finally: m.apaga(True)
print('errores',mal); sys.exit(bool(mal))
