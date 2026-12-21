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

# Autonomous 10-file repo audit (policy-audit-1797841607)
auto_live=read('autonomous_live')
auto_obs=read('autonomous_observed')
assert auto_obs['conversation_id']=='policy-audit-1797841607'
assert auto_obs['trace_id']=='f5ede9aff7014a32a857cdc918164027'
assert len(auto_live['spans'])==14
assert all(s['fields']['gen_ai.conversation.id']=='policy-audit-1797841607' for s in auto_live['spans'])
assert all(s['fields']['audit.ripgrep_config_active'] is True for s in auto_live['spans'])
by_prefix={s['span_id'][:8]:s for s in auto_live['spans']}
for pfx,exp in auto_obs['spans'].items():
 s=by_prefix[pfx]
 assert s['fields']['sentry.op']=='gen_ai.'+exp['operation']
 assert s['fields']['audit.format']==exp['audit.format']
unp,pat=auto_live['results']
assert unp['mode']=='unpatched_deepagents' and pat['mode']=='patched_no_config'
assert unp['ripgrep_config_active'] is True and pat['ripgrep_config_active'] is True
assert len(unp['turns'])==5 and len(unp['tool_events'])==4
assert len(pat['turns'])==2 and len(pat['tool_events'])==1
unp_tok=sum(t['usage']['input_tokens']+t['usage']['output_tokens'] for t in unp['turns'])
pat_tok=sum(t['usage']['input_tokens']+t['usage']['output_tokens'] for t in pat['turns'])
assert unp_tok==90300 and pat_tok==36302
assert unp_tok-pat_tok==53998
assert unp['tool_events'][0]['hits']==1 and pat['tool_events'][0]['hits']==2
assert unp['answer']==pat['answer']=='ed25519_strict (/config/signing-policy.yaml)'
print('autonomous policy-audit-1797841607 verified:',unp_tok,'->',pat_tok,'tokens (-59.8%)')
