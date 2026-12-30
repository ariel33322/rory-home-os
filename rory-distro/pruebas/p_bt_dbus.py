#!/usr/bin/env python3
"""Prueba de rory-bt (ASan/UBSan) contra un dbus-daemon privado real con org.bluez y org.bluealsa simulados. p_bt_dbus.py SALIDA"""
import json, os, select, socket, struct, subprocess, sys, tempfile, threading, time
from pathlib import Path
import dbus, dbus.bus, dbus.mainloop.glib, dbus.service
from gi.repository import GLib

P = Path(__file__).resolve().parents[1]
S = Path(sys.argv[1]).resolve()
S.mkdir(parents=True, exist_ok=True)
n = 0


def ok(c, q):
    global n
    n += 1
    if not c:
        sys.exit(f'FALLA: {q}')


# Compilar rory-bt nativo con ASan/UBSan
cflags = subprocess.check_output(['pkg-config', '--cflags', 'dbus-1'], text=True).split()
libs = subprocess.check_output(['pkg-config', '--libs', 'dbus-1'], text=True).split()
exe = S / 'rory-bt'
subprocess.run([
    'cc', '-std=gnu11', '-g', '-O1', '-Wall', '-Wextra', '-Werror',
    '-fsanitize=address,undefined', '-fno-sanitize-recover=undefined',
    f'-I{P}/origen', f'-I{P}/servicios', *cflags,
    P / 'servicios/rory-bt.c', P / 'servicios/comun.c', P / 'origen/engine/json.c',
    *libs, '-lpthread', '-o', exe,
], check=True)

# Levantar dbus-daemon privado
td = Path(tempfile.mkdtemp(dir=S))
sock_path = td / 'bus.sock'
cfg = td / 'bus.conf'
cfg.write_text(f"""<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-BUS Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <type>session</type>
  <listen>unix:path={sock_path}</listen>
  <auth>EXTERNAL</auth>
  <policy context="default">
    <allow send_destination="*" eavesdrop="true"/>
    <allow eavesdrop="true"/>
    <allow own="*"/>
  </policy>
</busconfig>
""")
dbus_proc = subprocess.Popen(['dbus-daemon', f'--config-file={cfg}', '--nofork'])
for _ in range(50):
    if sock_path.exists():
        break
    time.sleep(0.05)
bus_addr = f'unix:path={sock_path}'

dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
loop = GLib.MainLoop()

DEV_PATH = '/org/bluez/hci0/dev_AA_BB_CC_DD_EE_FF'
PL_PATH = DEV_PATH + '/player0'
PCM_PATH = '/org/bluealsa/hci0/dev_AA_BB_CC_DD_EE_FF/a2dpsnk/source'

log_ev = []
props_set = {}
pcm_wr_holder = []


class MockBlueZRoot(dbus.service.Object):
    @dbus.service.method('org.freedesktop.DBus.ObjectManager', out_signature='a{oa{sa{sv}}}')
    def GetManagedObjects(self):
        return dbus.Dictionary({
            dbus.ObjectPath('/org/bluez/hci0'): {
                'org.bluez.Adapter1': {'Powered': dbus.Boolean(True), 'Alias': 'Echo'}
            },
            dbus.ObjectPath(DEV_PATH): {
                'org.bluez.Device1': {
                    'Address': '02:00:00:DD:EE:FF', 'Alias': 'Demo Note 13',
                    'Paired': dbus.Boolean(True), 'Connected': dbus.Boolean(True), 'Trusted': dbus.Boolean(True),
                }
            },
            dbus.ObjectPath(PL_PATH): {
                'org.bluez.MediaPlayer1': {
                    'Device': dbus.ObjectPath(DEV_PATH), 'Status': 'playing',
                    'Position': dbus.UInt32(5000),
                    'Track': dbus.Dictionary({
                        'Title': 'Lamento Boliviano', 'Artist': 'Enanitos Verdes', 'Duration': dbus.UInt32(220000),
                    }, signature='sv'),
                }
            },
        }, signature='oa{sa{sv}}')


class MockAgentMgr(dbus.service.Object):
    agent_path = None
    agent_sender = None

    @dbus.service.method('org.bluez.AgentManager1', in_signature='os', sender_keyword='sender')
    def RegisterAgent(self, path, cap, sender=None):
        MockAgentMgr.agent_path = str(path)
        MockAgentMgr.agent_sender = str(sender)
        log_ev.append(('RegisterAgent', str(path), str(cap)))

    @dbus.service.method('org.bluez.AgentManager1', in_signature='o')
    def RequestDefaultAgent(self, path):
        log_ev.append(('RequestDefaultAgent', str(path)))


class MockAdapter(dbus.service.Object):
    @dbus.service.method('org.freedesktop.DBus.Properties', in_signature='ssv')
    def Set(self, iface, prop, val):
        props_set[(str(self.__dbus_object_path__), str(prop))] = val
        log_ev.append(('Set', str(self.__dbus_object_path__), str(prop), str(val)))

    @dbus.service.method('org.bluez.Adapter1', in_signature='o')
    def RemoveDevice(self, dev):
        log_ev.append(('RemoveDevice', str(dev)))


class MockDevice(dbus.service.Object):
    @dbus.service.method('org.freedesktop.DBus.Properties', in_signature='ssv')
    def Set(self, iface, prop, val):
        props_set[(str(self.__dbus_object_path__), str(prop))] = val
        log_ev.append(('Set', str(self.__dbus_object_path__), str(prop), str(val)))

    @dbus.service.method('org.bluez.Device1')
    def Disconnect(self):
        log_ev.append(('Disconnect', str(self.__dbus_object_path__)))


class MockPlayer(dbus.service.Object):
    @dbus.service.method('org.bluez.MediaPlayer1')
    def Play(self): log_ev.append(('AVRCP', 'Play'))
    @dbus.service.method('org.bluez.MediaPlayer1')
    def Pause(self): log_ev.append(('AVRCP', 'Pause'))
    @dbus.service.method('org.bluez.MediaPlayer1')
    def Next(self): log_ev.append(('AVRCP', 'Next'))
    @dbus.service.method('org.bluez.MediaPlayer1')
    def Previous(self): log_ev.append(('AVRCP', 'Previous'))


class MockBlueAlsaRoot(dbus.service.Object):
    @dbus.service.method('org.freedesktop.DBus.ObjectManager', out_signature='a{oa{sa{sv}}}')
    def GetManagedObjects(self):
        return dbus.Dictionary({
            dbus.ObjectPath(PCM_PATH): {
                'org.bluealsa.PCM1': {
                    'Device': dbus.ObjectPath(DEV_PATH), 'Transport': 'A2DP-sink', 'Mode': 'source',
                    'Channels': dbus.Byte(2), 'Rate': dbus.UInt32(48000), 'Running': dbus.Boolean(True),
                    'SoftVolume': dbus.Boolean(False),
                }
            }
        }, signature='oa{sa{sv}}')


class MockPcm(dbus.service.Object):
    @dbus.service.method('org.freedesktop.DBus.Properties', in_signature='ssv')
    def Set(self, iface, prop, val):
        props_set[(str(self.__dbus_object_path__), str(prop))] = val
        log_ev.append(('Set', str(self.__dbus_object_path__), str(prop), str(val)))

    @dbus.service.method('org.bluealsa.PCM1', out_signature='hh')
    def Open(self):
        r1, w1 = os.pipe()
        r2, w2 = os.pipe()
        pcm_wr_holder.append((w1, r2, w2))
        log_ev.append(('BlueALSA.Open', PCM_PATH))
        f1 = dbus.types.UnixFd(r1)
        f2 = dbus.types.UnixFd(w2)
        os.close(r1)
        return f1, f2


bus = dbus.bus.BusConnection(bus_addr)
name_bz = dbus.service.BusName('org.bluez', bus)
name_ba = dbus.service.BusName('org.bluealsa', bus)
objs = [
    MockBlueZRoot(bus, '/'),
    MockAgentMgr(bus, '/org/bluez'),
    MockAdapter(bus, '/org/bluez/hci0'),
    MockDevice(bus, DEV_PATH),
    MockDevice(bus, '/org/bluez/hci0/dev_11_22_33_44_55_66'),
    MockPlayer(bus, PL_PATH),
    MockBlueAlsaRoot(bus, '/org/bluealsa'),
    MockPcm(bus, PCM_PATH),
]
threading.Thread(target=loop.run, daemon=True).start()

cs_m, cs_bt = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
pcm_r, pcm_w = os.pipe()
os.set_blocking(pcm_r, False)
log_bt = S / 'rory-bt.txt'
proc = subprocess.Popen(
    ['sh', '-c', f'exec "$0" 3<&{cs_bt.fileno()} 4>&{pcm_w}', exe],
    pass_fds=[cs_bt.fileno(), pcm_w],
    env=dict(PATH='/usr/bin:/bin', BT_DBUS=bus_addr, MUSICA_NOMBRE='Rory Echo', ASAN_OPTIONS='detect_leaks=0'),
    stderr=open(log_bt, 'w'),
)
cs_bt.close()
os.close(pcm_w)

msgs = []


def espera(pred, seg=6.0):
    fin = time.time() + seg
    while True:
        for i, m in enumerate(msgs):
            if pred(m):
                return msgs.pop(i)
        if time.time() > fin or proc.poll() is not None:
            ok(False, f'timeout esperando; msgs={msgs[-5:]}; ev={log_ev[-8:]}\n{log_bt.read_text()[-1000:]}')
        cs_m.settimeout(0.15)
        try:
            d = cs_m.recv(4096).decode()
            if d:
                msgs.append(d)
        except (TimeoutError, OSError):
            pass


try:
    # 1. Registro de agente, propiedades del adaptador, estado inicial y Open() de BlueALSA
    m = espera(lambda x: x.startswith('bt_estado ') and '"listo":true' in x)
    st = json.loads(m[10:])
    ok(st['conectado'] and st['dispositivo'] == 'Demo Note 13', st)
    ok(st['titulo'] == 'Lamento Boliviano' and st['artista'] == 'Enanitos Verdes', st)
    ok(('RegisterAgent', '/org/rory/bt/agent', 'NoInputNoOutput') in log_ev, log_ev)
    ok(('RequestDefaultAgent', '/org/rory/bt/agent') in log_ev, log_ev)
    ok(('BlueALSA.Open', PCM_PATH) in log_ev, log_ev)
    ok(props_set.get((PCM_PATH, 'SoftVolume')) == dbus.Boolean(True), props_set)
    ok(props_set.get(('/org/bluez/hci0', 'Alias')) == 'Rory Echo', props_set)

    # 2. Agente rechaza emparejamiento fuera de ventana y rechaza perfiles no-audio (HID)
    cli = dbus.bus.BusConnection(bus_addr)
    ag = dbus.Interface(cli.get_object(MockAgentMgr.agent_sender, MockAgentMgr.agent_path), 'org.bluez.Agent1')
    try:
        ag.RequestConfirmation(dbus.ObjectPath('/org/bluez/hci0/dev_11_22_33_44_55_66'), dbus.UInt32(123456))
        ok(False, 'aceptó emparejamiento fuera de ventana')
    except dbus.DBusException as e:
        ok('Rejected' in e.get_dbus_name(), e)

    # AuthorizeService: acepta A2DP (0000110a), rechaza HID (00001124)
    ag.AuthorizeService(dbus.ObjectPath(DEV_PATH), '0000110a-0000-1000-8000-00805f9b34fb')
    ok(True, 'A2DP aceptado')
    try:
        ag.AuthorizeService(dbus.ObjectPath(DEV_PATH), '00001124-0000-1000-8000-00805f9b34fb')
        ok(False, 'aceptó HID')
    except dbus.DBusException as e:
        ok('Rejected' in e.get_dbus_name(), e)

    # Audio de un equipo sin emparejar: rechazado con la ventana cerrada
    try:
        ag.AuthorizeService(dbus.ObjectPath('/org/bluez/hci0/dev_11_22_33_44_55_66'), '0000110a-0000-1000-8000-00805f9b34fb')
        ok(False, 'aceptó audio de un equipo sin emparejar')
    except dbus.DBusException as e:
        ok('Rejected' in e.get_dbus_name(), e)

    # 3. Abrir emparejamiento -> RequestConfirmation aceptado y marca Trusted=True
    cs_m.send(b'emparejar')
    espera(lambda x: '"emparejando":true' in x)
    ok(props_set.get(('/org/bluez/hci0', 'Discoverable')) == dbus.Boolean(True), props_set)
    ok(props_set.get(('/org/bluez/hci0', 'Pairable')) == dbus.Boolean(True), props_set)
    ag.RequestConfirmation(dbus.ObjectPath('/org/bluez/hci0/dev_11_22_33_44_55_66'), dbus.UInt32(654321))
    ok(props_set.get(('/org/bluez/hci0/dev_11_22_33_44_55_66', 'Trusted')) == dbus.Boolean(True), props_set)
    ag.AuthorizeService(dbus.ObjectPath('/org/bluez/hci0/dev_11_22_33_44_55_66'), '0000110a-0000-1000-8000-00805f9b34fb')
    ok(True, 'audio aceptado con la ventana abierta')
    cs_m.send(b'cerrar_emparejar')
    espera(lambda x: '"emparejando":false' in x)

    # 4. Silencio no dispara audio en fd 4; señal audible sí entrega PCM y marca audible=true
    ba_wr = pcm_wr_holder[0][0]
    os.write(ba_wr, b'\x00' * 4096)
    time.sleep(0.15)
    r, _, _ = select.select([pcm_r], [], [], 0.05)
    ok(not r, 'silencio pasó a fd 4')

    muestra = struct.pack('<hh', 5000, -5000) * 512
    os.write(ba_wr, muestra)
    r, _, _ = select.select([pcm_r], [], [], 2.0)
    ok(bool(r), 'audio audible no llegó a fd 4')
    got = os.read(pcm_r, 8192)
    ok(got == muestra, f'PCM distinto ({len(got)} vs {len(muestra)})')
    espera(lambda x: '"audible":true' in x)

    # 5. Controles AVRCP, desconectar y olvidar
    for c_ in (b'pause', b'play', b'next', b'prev', b'desconectar', b'olvidar 02:00:00:DD:EE:FF'):
        cs_m.send(c_)
    time.sleep(0.3)
    for esp in (('AVRCP', 'Pause'), ('AVRCP', 'Play'), ('AVRCP', 'Next'), ('AVRCP', 'Previous'), ('Disconnect', DEV_PATH), ('RemoveDevice', DEV_PATH)):
        ok(esp in log_ev, f'faltó {esp} en {log_ev}')

    proc.terminate()
    proc.wait(5)
    ok(proc.returncode == 0, proc.returncode)
    txt = log_bt.read_text()
    ok('ERROR' not in txt and 'runtime error' not in txt, txt)
    print(f'p_bt_dbus: {n} comprobaciones con dbus-daemon real (ASan/UBSan)')
finally:
    if proc.poll() is None:
        proc.kill()
    loop.quit()
    dbus_proc.terminate()
    dbus_proc.wait(5)
    cs_m.close()
    os.close(pcm_r)
    for w1, r2, w2 in pcm_wr_holder:
        for fd in (w1, r2, w2):
            try: os.close(fd)
            except OSError: pass
sys.stdout.flush()
os._exit(0)
