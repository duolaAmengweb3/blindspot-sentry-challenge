import json
from pathlib import Path
read=lambda k:json.loads(Path(k+'.json').read_text())
rows=read('four')
assert len(rows)==8
for tool in ('deep','oc','pi','oh'):
 pair=[]
 for b in (True,False):
  r,=[r for r in rows if r['tool']==tool and r['dirty']==b]
  assert r['exit']==0
  hist=r['history']
  assert [h['action'] for h in hist if h['action']]==['grep']
  assert hist[-1]['returned'] and set(hist[-1]['returned'])==set(r['visible'])
  pair.append(hist[-1]['answer'])
 print(tool,pair)
run=read('live')
obs=read('observed')
assert len(run['spans'])==len(obs)==8
n=0
for s in run['spans']:
 actual=obs[s['span_id'][:8]]
 for k,v in s['fields'].items():
  if k.startswith(('audit.','gen_ai.usage.','gen_ai.conversation.id','gen_ai.operation.name','gen_ai.tool.name')):
   assert actual[k]==(str(v).lower() if isinstance(v,bool) else str(v)),(k,v,actual)
   n+=1
for mode in ('inherited','isolated'):
 batch=[r for r in obs.values() if r['audit.format']==mode]
 root,=[r for r in batch if 'audit.answer' in r]
 tool,=[r for r in batch if 'audit.location' in r]
 assert tool['audit.hits']=='1' and root['audit.answer']==tool['audit.location']
 assert root['audit.correct']==str(root['audit.answer']=='current.md').lower()
 assert root['audit.correct']==str(mode=='isolated').lower()
 print(mode,root['audit.answer'])
print(n,'matching fields')
for r in run['results']:
 pair=[s for s in run['spans'] if s['fields']['audit.format']==r['mode']]
 root,=[s for s in pair if 'audit.answer' in s['fields']]
 assert all(s['parent_span_id']==root['span_id'] for s in pair if s!=root)
 calls=[s['fields'] for s in pair if 'gen_ai.output.messages' in s['fields']]
 assert len(calls)==2
 reply=json.loads(calls[-1]['gen_ai.output.messages'])[0]['parts'][0]['content']
 assert reply.strip().strip(chr(96)).removeprefix('/')==r['answer']==root['fields']['audit.answer']
 assert r['answer'] in calls[-1]['gen_ai.input.messages']
 assert r['seen']==[r['answer']]
