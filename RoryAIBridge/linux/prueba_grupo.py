"""Prueba sin red. Ejecuta solo los dos simuladores incluidos en el proyecto."""
import os
import threading
import time
from pathlib import Path
from unittest.mock import patch
from test_bridge import Tests,uid


def run():
    case=Tests()
    case.setUp()
    root=case.root
    (root/'codex').mkdir()
    folder=root/'demo'
    folder.mkdir()
    case.args.paths['demo']=folder
    simulators=Path(__file__).resolve().parents[1]/'android/pruebas/ia_simulada'
    with patch.dict(os.environ,HOME=str(root),PATH=str(simulators)):
        worker=threading.Thread(target=case.b.worker)
        worker.start()
        try:
            group=case.state()['projects'][0]['conversation']
            for agent,text in [('codex','Hola'),('claude','Hola'),('both','Saludos'),
                               ('claude','CREA y rechazar'),('claude','CREA y aceptar')]:
                key=uid()
                case.post('tasks',dict(case.t,conversation=group,agent=agent,text=text,id=key))
                deadline=time.monotonic()+30
                while time.monotonic()<deadline:
                    state=case.state()
                    turns=[t for t in state['tasks'] if t['message']==key]
                    if all(t['status'] not in ('queued','starting','running') for t in turns): break
                    time.sleep(.1)
                case.assertEqual(len(turns),2 if agent=='both' else 1)
                print(agent,[(t['agent'],t['status'],t['reply']) for t in turns],flush=True)
                if text.startswith('CREA'):
                    case.assertFalse(list(folder.iterdir()))
                    action=state['approvals'][0]
                    case.assertEqual(action['status'],'pending')
                    decision='reject' if 'rechazar' in text else 'approve'
                    case.post('decisions',dict(id=action['id'],decision=decision))
                else:
                    case.assertFalse(state['approvals'])
                    case.assertTrue(all(t['status']=='completed' and t['reply'] for t in turns))
            files=list(folder.iterdir())
            case.assertEqual(len(files),1)
            case.assertEqual(files[0].read_text(),'Hola desde Armidel\nSegunda línea\n')
            print('Archivo verificado tras rechazo y aceptación')
        finally:
            with case.b.cv:
                case.s.stopping=True
                case.b.cv.notify_all()
            worker.join()
            case.doCleanups()


if __name__=='__main__':
    run()
