#!/usr/bin/env python3
"""AI HIVE local bridge; loopback only, no cloud API or credential access."""
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from urllib.parse import urlparse,parse_qs
from collections import deque
import json,threading,time,uuid
HOST,PORT='127.0.0.1',8765
lock=threading.RLock();agents={};queues={};history=deque(maxlen=300)
settings={'enabled':True,'auto_send':True}
class Handler(BaseHTTPRequestHandler):
 def log_message(self,*a):pass
 def send(self,code,obj):
  raw=json.dumps(obj,ensure_ascii=False).encode();self.send_response(code);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Access-Control-Allow-Origin','*');self.send_header('Access-Control-Allow-Headers','Content-Type');self.send_header('Access-Control-Allow-Methods','GET,POST,OPTIONS');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
 def do_OPTIONS(self):self.send(204,{})
 def body(self):
  n=int(self.headers.get('Content-Length','0'))
  if n<0 or n>200000:raise ValueError()
  try:return json.loads(self.rfile.read(n) or b'{}')
  except Exception:return {}
 def do_GET(self):
  p=urlparse(self.path)
  if p.path=='/api/status':
   with lock:
    now=time.time();a=[{'id':k,'site':v['site'],'online':now-v['last_seen']<12} for k,v in agents.items()]
    return self.send(200,{'agents':a,'history':list(history),'settings':settings})
  if p.path=='/api/poll':
   aid=parse_qs(p.query).get('id',[''])[0]
   with lock:
    if aid not in agents:return self.send(200,{'messages':[],'settings':settings})
    agents[aid]['last_seen']=time.time();q=queues.setdefault(aid,deque());out=[]
    while q and len(out)<8:out.append(q.popleft())
    return self.send(200,{'messages':out,'settings':settings})
  self.send(404,{'error':'not found'})
 def do_POST(self):
  try:d=self.body()
  except ValueError:return self.send(413,{'error':'request too large'})
  p=urlparse(self.path).path
  if p=='/api/register':
   aid=str(d.get('id') or uuid.uuid4());site=str(d.get('site','AI site'))[:80]
   with lock:agents[aid]={'site':site,'last_seen':time.time(),'last_forward':0};queues.setdefault(aid,deque())
   return self.send(200,{'id':aid})
  if p=='/api/response':
   aid=str(d.get('id',''));site=str(d.get('site','AI'))[:80];role=str(d.get('role','assistant'))[:20];txt=str(d.get('text','')).strip()[:12000]
   if role not in ('user','assistant','activity'):role='assistant'
   if not txt:return self.send(400,{'error':'empty'})
   event_id=str(d.get('event_id') or '')
   with lock:
    if aid in agents:agents[aid]['last_seen']=time.time()
    if event_id and any(x.get('event_id')==event_id for x in history):return self.send(200,{'ok':True,'duplicate':True})
    item={'event_id':event_id or str(uuid.uuid4()),'site':site,'role':role,'text':txt,'time':time.time()}
    history.append(item)
    now=time.time()
    if settings['enabled'] and settings['auto_send'] and aid in agents and now-agents[aid]['last_forward']>=2:
     agents[aid]['last_forward']=now
     packet={'event_id':item['event_id'],'from':site,'role':role,'text':f'[AI HIVE | {site} | {"KULLANICI" if role=="user" else "ASİSTAN" if role=="assistant" else "ETKİNLİK"}]\nBunu ortak konuşma bağlamı olarak değerlendir. Önceki mesajları da dikkate al.\n\n{txt}'}
     for other in agents:
      if other!=aid:
       q=queues.setdefault(other,deque())
       if len(q)>=40:q.popleft()
       q.append(packet)
   return self.send(200,{'ok':True})
  if p=='/api/broadcast':
   txt=str(d.get('text','')).strip()[:6000]
   with lock:
    for aid in agents:
     q=queues.setdefault(aid,deque())
     if len(q)>=40:q.popleft()
     q.append({'from':'HIVE CORE','text':'[AI HIVE ortak görev]\n'+txt})
    history.append({'site':'HIVE CORE','text':txt,'time':time.time()})
   return self.send(200,{'ok':True})
  if p=='/api/settings':
   with lock:
    for k in ('enabled','auto_send'):
     if k in d:settings[k]=bool(d[k])
   return self.send(200,{'settings':settings})
  self.send(404,{'error':'not found'})
if __name__=='__main__':
 print(f'AI HIVE bridge: http://{HOST}:{PORT}')
 ThreadingHTTPServer((HOST,PORT),Handler).serve_forever()
