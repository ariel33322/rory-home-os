import sys, time; sys.path.insert(0, '../prueba-ram5'); import echo
def abre(plazo=150):
    t0 = time.time()
    while True:
        try: e = echo.Echo(); e.sh('cut -d. -f1 /proc/uptime >/run/rory/vivo'); return e
        except Exception as x:
            if time.time() - t0 > plazo: raise
            time.sleep(3)
if __name__ == '__main__':
    e = abre()
    try:
        for c in sys.argv[1:]: e.ver(c, 120)
    finally: e.cerrar()
