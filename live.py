"""Subscription-backed decision loop. Only synthetic task data. Default transport stays local."""
import re,os,json,time,tempfile,hashlib,subprocess,sys
from pathlib import Path
import sentry_sdk
from sentry_sdk.transport import Transport, HttpTransport
from sentry_sdk.envelope import PayloadRef
records=[]

class Capture(Transport):
 def capture_envelope(self,envelope):
  for item in envelope.items:
   if item.headers.get('type')=='span':
    for s in json.loads(item.get_bytes())['items']:
     records.append({k:s[k] for k in ('trace_id','span_id','parent_span_id','name','status') if k in s}|{'elapsed_ms':round(1000*(s['end_timestamp']-s['start_timestamp'])),'fields':{k:v['value'] for k,v in s['attributes'].items() if k.startswith(('gen_ai.','audit.','sentry.op'))}})
class SyntheticOnly(HttpTransport):
 def __init__(self,options):
  super().__init__(options)
  self.responses=[]
  self.sent=0
 def _request(self,*a,**kw):
  try:response=super()._request(*a,**kw)
  except Exception as exc:
   print("Sentry transport failure",type(exc).__name__,flush=True)
   raise
  self.responses.append(response.status)
  print("Sentry HTTP",response.status,flush=True)
  if response.status>=400:print(str(response.data)[:150],flush=True)
  return response
 def capture_envelope(self,envelope):
  envelope.items=[i for i in envelope.items if i.headers.get("type")=="span"]
  if not envelope.items:return
  for i in envelope.items:
   j=json.loads(i.get_bytes())
   for span in j["items"]:
    span["attributes"]={k:v for k,v in span["attributes"].items() if k.startswith(("sentry.","gen_ai.","audit."))}
   i.payload=PayloadRef(bytes=json.dumps(j,separators=(",",":")).encode())
  Capture.capture_envelope(self,envelope)
  self.sent+=1
  super().capture_envelope(envelope)
def call(p):
 with tempfile.TemporaryDirectory() as d:
  t=time.monotonic()
  x=subprocess.run(['codex','exec','--ignore-user-config','--ephemeral','--skip-git-repo-check','--sandbox','read-only','-c','model_reasoning_effort="low"','--json',p],cwd=d,capture_output=True,text=True,timeout=125,env={k:v for k,v in os.environ.items() if k.lower().endswith('_proxy') or k in ('HOME','PATH','TMPDIR','LANG','CODEX_HOME')})
  events=[json.loads(line) for line in x.stdout.splitlines()]
  items=[e['item'] for e in events if e['type']=='item.completed']
  assert len(items)==1 and items[0]['type']=='agent_message' and events[-1].get('usage'),[z.get('type') for z in events]
  return dict(reply=items[0]['text'].strip(),usage=events[-1]['usage'],ms=round(1000*(time.monotonic()-t)),sha256=hashlib.sha256(p.encode()).hexdigest())
cloud='--send' in sys.argv
kwargs=dict(server_name='synthetic',default_integrations=False,traces_sample_rate=1.0,environment='synthetic',release='blindspot@3')
if cloud:
 kwargs.update(transport=SyntheticOnly,dsn=os.environ['BLINDSPOT_DSN'])
else:kwargs.update(dsn='https://local@localhost/1',transport=Capture)
sentry_sdk.init(**kwargs)
run='location-'+str(int(time.time()))
def span(op,name,**attrs):
 return sentry_sdk.start_span(name=op+' '+name,attributes={'sentry.op':'gen_ai.'+op,'gen_ai.operation.name':op,'gen_ai.conversation.id':run,'audit.format':mode,**attrs})
def message(role,text):
 return json.dumps([dict(role=role,parts=[dict(type='text',content=text)])])
from deepagents import create_deep_agent
from deepagents.backends.filesystem import FilesystemBackend
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage,ToolMessage
from langchain_core.outputs import ChatGeneration,ChatResult
from unittest.mock import patch
from functools import wraps
question='Run grep once for the exact case-sensitive text needle across all files. Return only the matching filename.'
class Bridge(BaseChatModel):
 @property
 def _llm_type(self):return 'codex-cli'
 def bind_tools(self,tools,**kw):
  assert 'grep' in [t.name for t in tools]
  return self
 def _generate(self,messages,stop=None,run_manager=None,**kw):
  last=messages[-1]
  assert last.type in ('human','tool')
  if last.type=='human':
   prompt='No external tools. Return exactly this JSON if the request asks to search for needle: {"name":"grep","pattern":"needle"}. No other keys. '+question
  else:
   assert last.name=='grep' and len(seen)==1
   prompt='No tools. '+question+' The search already ran. Use its result only. Tool returned: '+str(last.content)
   assert seen[0] in prompt and len(prompt)<500
  with span('chat','Codex CLI',**{'gen_ai.request.model':'codex-default','gen_ai.provider.name':'openai'}) as t:
   ans=call(prompt);v=ans['reply']
   for key in ('input_tokens','output_tokens'):t.set_attribute('gen_ai.usage.'+key,ans['usage'][key])
   t.set_attribute('gen_ai.input.messages',message('user',prompt));t.set_attribute('gen_ai.output.messages',message('assistant',v))
   if last.type=='human':
    obj=json.loads(v);assert obj==dict(name='grep',pattern='needle'),v
    m=AIMessage(content='',tool_calls=[dict(name=obj['name'],args={'pattern':obj['pattern']},id='call1')])
   else:m=AIMessage(content=v)
   turns.append(ans)
   return ChatResult(generations=[ChatGeneration(message=m)])
orig=FilesystemBackend.grep
@wraps(orig)
def traced(self,*a,**kw):
 with span('execute_tool','grep',**{'gen_ai.tool.name':'grep'}) as t:
  r=orig(self,*a,**kw)
  assert len(r.matches)==1 and not r.error and not r.truncated
  hit=Path(r.matches[0]['path']).name
  assert hit in ('legacy.py','current.md')
  seen.append(hit)
  t.set_attribute('audit.location',hit);t.set_attribute('audit.hits',len(r.matches))
  t.set_attribute('gen_ai.tool.call.arguments',json.dumps({'pattern':'needle'}))
  t.set_attribute('gen_ai.tool.output',json.dumps(r.matches))
  return r
results=[]
with tempfile.TemporaryDirectory() as td,patch.object(FilesystemBackend,'grep',traced):
 p=Path(td).resolve();d=p/'repo';d.mkdir()
 (d/'current.md').write_text('needle\n');(d/'legacy.py').write_text('NEEDLE\n')
 cfg=p/'prefs';cfg.write_text('--type=py\n--ignore-case\n')
 for mode in ('inherited','isolated'):
  if mode=='inherited':os.environ['RIPGREP_CONFIG_PATH']=str(cfg)
  else:os.environ.pop('RIPGREP_CONFIG_PATH',None)
  seen=[];turns=[]
  with span('invoke_agent','DeepAgents',**{'gen_ai.agent.name':'DeepAgents','audit.expected':'current.md'}) as root:
   agent=create_deep_agent(model=Bridge(),backend=FilesystemBackend(root_dir=d,virtual_mode=True))
   answer=agent.invoke({'messages':[('user',question)]})['messages'][-1].content
   answer=answer.strip().strip("x60").removeprefix("/")
   assert answer in ('legacy.py','current.md'),answer
   root.set_attribute('audit.answer',answer)
   root.set_attribute('audit.correct',answer=='current.md')
   results.append(dict(mode=mode,answer=answer,seen=seen,turns=turns))
  sentry_sdk.flush(timeout=25)
  Path('live.json').write_text(json.dumps(dict(run=run,results=results,spans=records),indent=2))
  print(run,mode,seen,answer,flush=True)
