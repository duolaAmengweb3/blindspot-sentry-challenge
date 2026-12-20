import os,json,tempfile,subprocess,threading,sys,time
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
base=Path(__file__).resolve().parent
f=Path(os.environ['F'])
prompt='Use grep once to search recursively for the exact case-sensitive text needle. Return the matching filename.'
def run(tool,dirty):
 hist=[]
 class Handler(BaseHTTPRequestHandler):
  def log_message(self,*a):pass
  def do_POST(self):
   x=json.loads(self.rfile.read(int(self.headers['content-length'])))
   names=[t.get('function',{}).get('name') for t in x.get('tools',[])]
   msgs=x.get('messages',[])
   obs=[str(m['content']) for m in msgs if m['role']=='tool']
   found=[p for p in ['current.md','legacy.py'] if obs and p in obs[-1]]
   name=next((k for k in names if k and k.lower()=='grep'),None)
   act=not obs and name and len(hist)<3
   answer=','.join(found) or 'UNKNOWN'
   hist.append(dict(names=names,action=name if act else None,returned=found,answer=None if act else answer))
   msg=dict(role='assistant',content=None if act else answer)
   if act:msg.update(tool_calls=[dict(id='call_1',type='function',function=dict(name=name,arguments=json.dumps({'pattern':'needle'})))])
   stream=x.get('stream')
   finish='tool_calls' if act else 'stop'
   def pack(m,stop):
    return json.dumps(dict(id='chatcmpl-demo',object='chat.completion.chunk' if stream else 'chat.completion',created=int(time.time()),model=x.get('model','gpt-4o'),choices=[{'index':0,'finish_reason':stop,'delta' if stream else 'message':m}],usage=dict(prompt_tokens=5,completion_tokens=2,total_tokens=7)))
   if stream:
    if act:msg['tool_calls'][0]['index']=0
    data='data: '+pack(msg,None)+'\n\ndata: '+pack({},finish)+'\n\ndata: [DONE]\n\n'
   else:data=pack(msg,finish)
   self.send_response(200);self.send_header('Content-Type','text/event-stream' if stream else 'application/json');self.end_headers();self.wfile.write(data.encode())
 with tempfile.TemporaryDirectory() as td,ThreadingHTTPServer(('127.0.0.1',0),Handler) as server:
  threading.Thread(target=server.serve_forever,daemon=True).start()
  h=Path(td).resolve();d=h/'repo';d.mkdir()
  (d/'current.md').write_text('needle\n');(d/'legacy.py').write_text('NEEDLE\n')
  url='http://127.0.0.1:%s/v1'%server.server_port
  env=dict(PATH=os.environ['PATH'],HOME=str(h),LANG='en_US.UTF-8',NO_PROXY='*',LITELLM_LOCAL_MODEL_COST_MAP='True',DO_NOT_TRACK='1',OPENCODE_DISABLE_MODELS_FETCH='1',OPENCODE_DISABLE_AUTOUPDATE='1',OPENCODE_DISABLE_DEFAULT_PLUGINS='1',PI_SKIP_VERSION_CHECK='1')
  if dirty:
   (h/'prefs').write_text('--type=py\n--ignore-case\n');env['RIPGREP_CONFIG_PATH']=str(h/'prefs')
  if tool=='pi':
   env['PI_CODING_AGENT_DIR']=str(h)
   (h/'models.json').write_text(json.dumps(dict(providers=dict(local=dict(baseUrl=url,api='openai-completions',apiKey='local',models=[dict(id='test')])))))
   cmd=[f/'node_modules/.bin/pi','--no-session','-ne','-ns','-nc','--no-mcp','--tools','grep','--model','local/test','-p',prompt]
  elif tool=='oc':
   env['OPENCODE_CONFIG_CONTENT']=json.dumps(dict(provider=dict(local=dict(npm='@ai-sdk/openai-compatible',name='local',options=dict(baseURL=url,apiKey='local'),models=dict(test=dict(name='test')))),permission={'*':'deny','grep':'allow'}))
   cmd=['opencode','run','-m','local/test',prompt]
  else:cmd=[os.environ['PY'] if tool=='deep' else f/'oh/bin/python',base/'client.py',tool,url,prompt]
  try:
   p=subprocess.run(cmd,cwd=d,env=env,capture_output=True,text=True,timeout=45)
   (f/(tool+'.log')).write_text(p.stdout+'\n'+p.stderr)
   result=dict(tool=tool,dirty=dirty,exit=p.returncode,history=hist,visible=[k for k in ['legacy.py','current.md'] if k in p.stdout])
   print(tool,dirty,p.returncode,len(hist),hist[-1]['answer'] if hist else '-',result['visible'],flush=True)
   return result
  finally:server.shutdown()
if __name__=='__main__':
 for t in sys.argv[1:]:
  for dirty in (True,False):
   r=run(t,dirty)
   (f/(t+str(dirty)+'.json')).write_text(json.dumps(r))
   if r['exit'] or not any(x['action'] for x in r['history']):break
