"""Fill Kite data gaps only with same-security NSE observations and verified scale."""
from pathlib import Path
import json,zipfile
import pandas as pd
import numpy as np
R=Path(__file__).parent
names=['GOLDBEES','SILVERBEES','LIQUIDCASE','MOGSEC','GSEC10IETF','GILT5YBEES','LTGILTBEES']
aliases={'G5':'MOGSEC','ICICI10GS':'GSEC10IETF'}
cache=R/'etf_bhav_parsed_v2';cache.mkdir(exist_ok=True)
raw=[]
for p in sorted((R/'bhav').glob('*.zip')):
 if p.stem<'20160101':continue
 cp=cache/(p.stem+'.pkl')
 if cp.exists():d=pd.read_pickle(cp)
 else:
  with zipfile.ZipFile(p) as z:d=pd.read_csv(z.open(next(n for n in z.namelist() if n.lower().endswith('.csv'))),low_memory=False)
  d=d.rename(columns={'SYMBOL':'symbol','SERIES':'series','OPEN':'open','HIGH':'high','LOW':'low','CLOSE':'close','TOTTRDQTY':'volume','TckrSymb':'symbol','SctySrs':'series','OpnPric':'open','HghPric':'high','LwPric':'low','ClsPric':'close','TtlTradgVol':'volume'})
  d['symbol']=d.symbol.replace(aliases)
  d=d[d.symbol.isin(names)&d.series.eq('EQ')][['symbol','open','high','low','close','volume']].copy()
  d['date']=pd.to_datetime(p.stem,format='%Y%m%d');d.to_pickle(cp)
 raw.append(d)
raw=pd.concat(raw,ignore_index=True);raw.to_csv(R/'etf_nse_observations.csv',index=False)
out=[];audit=[]
for name in names:
 rows=[]
 for p in (R/'prices').glob(name+'_*.json'):
  z=json.loads(p.read_text());rows.extend(json.loads(z['response']['content'][0]['text']))
 kite=pd.DataFrame(rows);kite['date']=pd.to_datetime(kite.date.str[:10]);kite=kite.drop_duplicates('date').set_index('date').sort_index()
 nse=raw[raw.symbol.eq(name)].set_index('date').sort_index()
 ratio=(kite.close/nse.close).dropna()
 kite['source']='Kite';kite['symbol']=name
 for dt,row in nse.loc[kite.index.min():kite.index.max()].iterrows():
  if dt in kite.index:continue
  before=ratio[ratio.index<dt];after=ratio[ratio.index>dt]
  if len(before) and len(after) and abs(before.iloc[-1]/after.iloc[0]-1)<.001:
   factor=(before.iloc[-1]+after.iloc[0])/2
   values={c:row[c]*factor for c in ['open','high','low','close']}
   values.update(volume=row.volume,source='NSE gap fill; adjacent Kite scale agreed',symbol=name)
   kite.loc[dt,list(values)]=list(values.values())
   audit.append({'symbol':name,'date':dt,'scale':factor,'status':'filled from actual NSE observation'})
  else:audit.append({'symbol':name,'date':dt,'scale':None,'status':'unresolved scale'})
 out.append(kite.reset_index())
pd.concat(out,ignore_index=True).to_csv(R/'reconciled_etf_prices.csv',index=False)
pd.DataFrame(audit).to_csv(R/'etf_gap_reconciliation.csv',index=False)
print(json.dumps({'nse_etf_rows':len(raw),'gaps_reviewed':len(audit),'filled':sum(x['status'].startswith('filled') for x in audit)}))
