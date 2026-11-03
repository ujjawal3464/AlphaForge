import json,re
from pathlib import Path
import pandas as pd
R=Path(__file__).parent
# Identity aliases only. MINDTREE is deliberately NOT merged with LTI.
aliases={'ZOMATO':'ETERNAL','LTI':'LTM','LTIM':'LTM','ADANITRANS':'ADANIENSOL','ADANIGAS':'ATGL','GMRINFRA':'GMRAIRPORT','L&TFH':'LTF','IBULHSGFIN':'SAMMAANCAP','IBVENTURES':'DHANI','RNAM':'NAM-INDIA','IDFCBANK':'IDFCFIRSTB','AMARAJABAT':'ARE&M','NIITTECH':'COFORGE','TATAGLOBAL':'TATACONSUM','MCDOWELL-N':'UNITDSPR','SRTRANSFIN':'SHRIRAMFIN','CADILAHC':'ZYDUSLIFE','ALSTOMT&D':'GVT&D','GET&D':'GVT&D','MOTHERSUMI':'MOTHERSON','TATAMOTORS':'TMPV'}
def canon(s):return aliases.get(s,s)
events=[]
skip={'ind_prs18022020.pdf','ind_prs19032020.pdf','ind_prs29082017.pdf'}
for r in json.loads((R/'events_draft.json').read_text()):
 if not r['effective'] or r['effective']<'2016-01-01' or r['file'] in skip:continue
 for b in r['blocks']:
  if not b['excluded'] and not b['included']:continue
  outs=b['excluded'];ins=b['included']
  if r['file']=='ind_prs10062020.pdf':ins=ins+['IRCTC'] # company name wraps across PDF lines
  if r['file']=='ind_prs28022024.pdf':ins=['BSE' if s=='IREDA' else s for s in ins]
  if r['file']=='ind_prs23082024.pdf':outs=[s for s in outs if s!='IDEA'];ins=[s for s in ins if s!='CENTRALBK']
  events.append({'date':r['effective'],'out':list(map(canon,outs)),'in':list(map(canon,ins)),'source':r['file']})
events.extend([
 {'date':'2021-09-30','out':list(map(canon,['ABBOTINDIA','BBTC','CESC','GODREJAGRO','IBULHSGFIN','VGUARD'])),'in':['ASTRAL','HINDCOPPER','INDIANB','IRFC','NATIONALUM','TATACOMM'],'source':'ind_prs23082021.pdf pages 1 and 14 manually read'},
 {'date':'2024-08-30','out':['TATAMTRDVR'],'in':[],'source':'ind_prs23082024_1.pdf'},
])
events.sort(key=lambda x:x['date'],reverse=True)
current=set(pd.read_csv(R/'current200.csv').Symbol.map(canon));rows=[];audit=[]
for e in events:
 rows.extend({'effective_date':e['date'],'symbol':s} for s in sorted(current))
 missing=set(e['in'])-current;already=set(e['out'])&current
 audit.append({**e,'count_after':len(current),'missing_inclusions':','.join(sorted(missing)),'excluded_already_present':','.join(sorted(already))})
 current=(current-set(e['in']))|set(e['out'])
rows.extend({'effective_date':'2016-01-01','symbol':s} for s in sorted(current))
pd.DataFrame(rows).to_csv(R/'membership_draft.csv',index=False)
pd.DataFrame(audit).to_csv(R/'membership_audit.csv',index=False)
(R/'membership_events.json').write_text(json.dumps(events,indent=2))
print(pd.DataFrame(audit)[['date','count_after','missing_inclusions','excluded_already_present']].to_string(index=False))
print('2016 count',len(current))
