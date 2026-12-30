"""API de Anthropic falsa para probar Claude Code sin red ni cuenta."""
import json,sys,time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
def txt(m):
    c=m.get('content'); return c if isinstance(c,str) else ' '.join(b.get('text','') for b in c if b.get('type')=='text')
class H(BaseHTTPRequestHandler):
    def log_message(s,*a): pass
    def do_GET(s): s.send_response(404); s.end_headers()
    def do_HEAD(s): s.send_response(200); s.end_headers()
    def do_POST(s):
        d=json.loads(s.rfile.read(int(s.headers.get('Content-Length',0))) or b'{}')
        if 'count_tokens' in s.path:
            b=b'{"input_tokens":10}'; s.send_response(200); s.send_header('Content-Type','application/json'); s.send_header('Content-Length',str(len(b))); s.end_headers(); s.wfile.write(b); return
        todos=d.get('messages',[]); i=max([n for n,m in enumerate(todos) if m['role']=='assistant'],default=-1); cola=[]
        for m in todos[i+1:]: cola+=[{'type':'text','text':m['content']}] if isinstance(m['content'],str) else m['content']
        u=max([n for n,b in enumerate(cola) if b.get('type')=='tool_result'],default=-1); cola=cola[u+1:] if any('CASO_' in (b.get('text') or '') for b in cola[u+1:]) else cola; last={'content':cola}
        res=isinstance(last.get('content'),list) and any(b.get('type')=='tool_result' for b in last['content'])
        cmd=None
        if d.get('tools') and not res:
            for k,c in (('CASO_APROBAR','sleep 12 && touch aprobado.txt'),('CASO_NEGAR','touch negado.txt'),('CASO_ESPERAR','touch espera.txt'),('CASO_LIBRE','ls'),('CASO_DOBLE','touch uno.txt'),('CASO_MATAR','touch matar.txt')):
                if k in txt(last): cmd=c
        if 'CASO_LIMITE' in txt(last) and 'CASO_MATAR' not in txt(last):
            b=b'{"type":"error","error":{"type":"rate_limit_error","message":"limite de prueba"}}'; s.send_response(429); s.send_header('x-should-retry','false'); s.send_header('Content-Type','application/json'); s.send_header('Content-Length',str(len(b))); s.end_headers(); s.wfile.write(b); return
        ev=[('message_start',{'message':{'id':'msg_%d'%time.time_ns(),'type':'message','role':'assistant','model':d.get('model','x'),'content':[],'stop_reason':None,'stop_sequence':None,'usage':{'input_tokens':5,'output_tokens':1}}})]
        if cmd:
            ev+=[('content_block_start',{'index':0,'content_block':{'type':'tool_use','id':'toolu_%d'%time.time_ns(),'name':'Bash','input':{}}}),('content_block_delta',{'index':0,'delta':{'type':'input_json_delta','partial_json':json.dumps({'command':cmd,'description':'prueba'})}})]
        else: ev+=[('content_block_start',{'index':0,'content_block':{'type':'text','text':''}}),('content_block_delta',{'index':0,'delta':{'type':'text_delta','text':'Listo.'}})]
        if cmd=='touch uno.txt': ev+=[('content_block_stop',{'index':0}),('content_block_start',{'index':1,'content_block':{'type':'tool_use','id':'toolu_%d'%time.time_ns(),'name':'Bash','input':{}}}),('content_block_delta',{'index':1,'delta':{'type':'input_json_delta','partial_json':json.dumps({'command':'mkdir dos','description':'b'})}}),('content_block_stop',{'index':1})]
        else: ev+=[('content_block_stop',{'index':0})]
        ev+=[('message_delta',{'delta':{'stop_reason':'tool_use' if cmd else 'end_turn','stop_sequence':None},'usage':{'output_tokens':5}}),('message_stop',{})]
        s.send_response(200); s.send_header('Content-Type','text/event-stream'); s.end_headers()
        for n,o in ev: s.wfile.write(f'event: {n}\ndata: {json.dumps(dict(o,type=n))}\n\n'.encode())
ThreadingHTTPServer(('127.0.0.1',9911),H).serve_forever()
