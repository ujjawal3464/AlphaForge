"""Audit Kite's adjusted OHLC against same-day unadjusted NSE observations."""
from pathlib import Path
import json
import pandas as pd
import numpy as np
R=Path(__file__).parent
raw=pd.read_pickle(R/'raw_nse_prices.pkl')
frames=[];errors=[];empty=[]
for p in (R/'stocks').glob('*.json'):
 try:
  z=json.loads(p.read_text());rows=json.loads(z['response']['content'][0]['text'])
  if rows is None or rows==[]:
   req=z['request'];observed=raw[raw.symbol.eq(req['symbol'])&raw.date.between(req['from'],req['to'])]
   empty.append({'file':p.name,'nse_observations_in_requested_window':len(observed)})
   continue
  if not isinstance(rows,list):raise ValueError('non-candle response')
  if not rows:continue
  d=pd.DataFrame(rows);d['date']=pd.to_datetime(d.date.str[:10]);d['symbol']=z['request']['symbol'];frames.append(d)
 except Exception as e:errors.append({'file':p.name,'error':str(e)})
kite=pd.concat(frames,ignore_index=True)
duplicates=kite[kite.duplicated(['symbol','date'],keep=False)]
duplicates.to_csv(R/'kite_duplicate_candles.csv',index=False)
if len(duplicates):
 inconsistent=duplicates.groupby(['symbol','date'])[['open','high','low','close']].nunique().max(axis=1).gt(1)
 if inconsistent.any():raise ValueError('Conflicting duplicate Kite candles: '+str(inconsistent[inconsistent].index.tolist()[:10]))
 kite=kite.drop_duplicates(['symbol','date'])
joined=raw.merge(kite,on=['symbol','date'],suffixes=('_nse','_kite')).sort_values(['symbol','date'])
joined['scale']=joined.close_kite/joined.close_nse
joined['expected_kite_open']=joined.open_nse*joined.scale
joined['open_discrepancy']=joined.open_kite/joined.expected_kite_open-1
joined['scale_change']=joined.groupby('symbol').scale.pct_change(fill_method=None)
anomalies=joined[(joined.open_discrepancy.abs()>.01)&((joined.open_kite-joined.expected_kite_open).abs()>.02)]
anomalies[['symbol','date','open_nse','close_nse','open_kite','close_kite','scale','open_discrepancy']].to_csv(R/'kite_ohlc_discrepancies.csv',index=False)
changes=joined[joined.scale_change.abs()>.02].copy()
actions=pd.read_csv(R/'relevant_corporate_actions.csv',parse_dates=['date'])
changes=changes.merge(actions.groupby(['symbol','date']).subject.agg(' | '.join),on=['symbol','date'],how='left')
changes[['symbol','date','scale','scale_change','subject']].to_csv(R/'kite_adjustment_changes.csv',index=False)
coverage=joined.groupby('symbol').agg(overlap_days=('date','size'),first=('date','min'),last=('date','max'))
coverage.to_csv(R/'kite_nse_overlap.csv')
pd.DataFrame(empty).to_csv(R/'empty_kite_windows.csv',index=False)
summary={'kite_candles':len(kite),'kite_symbols':kite.symbol.nunique(),'overlap_candles':len(joined),'ohlc_discrepancies_over_1pct':len(anomalies),'scale_changes_over_2pct':len(changes),'scale_changes_without_same_day_action':int(changes.subject.isna().sum()),'empty_windows':len(empty),'empty_windows_with_nse_data':sum(r['nse_observations_in_requested_window']>0 for r in empty),'identical_duplicate_candles_removed':len(duplicates)//2,'invalid_saved_responses':errors}
(R/'kite_reconciliation_summary.json').write_text(json.dumps(summary,indent=2));print(json.dumps(summary))
