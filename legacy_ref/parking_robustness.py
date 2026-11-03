from pathlib import Path
from itertools import combinations
import json
import numpy as np
import pandas as pd
R=Path(__file__).parent
nav=pd.read_csv(R/'draft_parking_nav.csv',parse_dates=['date'])
metrics=pd.read_csv(R/'draft_parking_metrics.csv')
cash=metrics[metrics.choice.eq('CASH_0')][['cohort','parking_cost_per_side','final_wealth','cagr']].rename(columns={'final_wealth':'cash_baseline_wealth','cagr':'cash_baseline_cagr'})
metrics=metrics.merge(cash,on=['cohort','parking_cost_per_side'])
metrics['incremental_rupees']=metrics.final_wealth-metrics.cash_baseline_wealth
metrics['cagr_difference']=metrics.cagr-metrics.cash_baseline_cagr
metrics.to_csv(R/'draft_parking_metrics.csv',index=False)
rows=[]
for (cohort,choice),d in nav.groupby(['cohort','choice']):
 d=d.sort_values('date');r=d.nav.pct_change(fill_method=None);r.iloc[0]=d.nav.iloc[0]/1_000_000-1
 for name,mask in [('excluding_2025',d.date.dt.year.ne(2025)),('2016_2020',d.date.dt.year.le(2020)),('2021_2024',d.date.dt.year.between(2021,2024)),('2025',d.date.dt.year.eq(2025)),('2026',d.date.dt.year.eq(2026))]:
  kept=r[mask]
  if not len(kept):continue
  wealth=(1+kept).cumprod();peak=np.maximum.accumulate(np.r_[1,wealth])[1:]
  rows.append({'cohort':cohort,'choice':choice,'sample':name,'observations':len(kept),'compounded_return':wealth.iloc[-1]-1,'annualized_252_session_return':wealth.iloc[-1]**(252/len(kept))-1 if len(kept)>=252 else None,'max_drawdown_on_retained_path':float((wealth/peak-1).min()),'note':'Excluding 2025 stitches retained daily returns; not a tradable continuous path.' if name=='excluding_2025' else ''})
pd.DataFrame(rows).to_csv(R/'draft_subperiod_robustness.csv',index=False)
etf=pd.read_csv(R/'reconciled_etf_prices.csv',parse_dates=['date']).pivot(index='date',columns='symbol',values='close')
base=pd.read_csv(R/'draft_nav_net.csv',parse_dates=['date']).set_index('date')
returns=etf.reindex(base.index).pct_change(fill_method=None)
bench=[]
for p in (R/'prices').glob('NIFTY50_*.json'):
 z=json.loads(p.read_text());bench.extend(json.loads(z['response']['content'][0]['text']))
b=pd.DataFrame(bench);b['date']=pd.to_datetime(b.date.str[:10]);returns['NIFTY50']=b.drop_duplicates('date').set_index('date').close.reindex(base.index).pct_change(fill_method=None)
mask=base.regime.eq('cash')&base.regime.shift().eq('cash')
corr=[]
for a,b in combinations(returns.columns,2):
 pair=returns.loc[mask,[a,b]].dropna()
 corr.append({'asset_a':a,'asset_b':b,'cash_observations':len(pair),'correlation':pair[a].corr(pair[b]) if len(pair)>2 else None,'start':pair.index.min(),'end':pair.index.max()})
pd.DataFrame(corr).to_csv(R/'draft_cash_conditional_correlations.csv',index=False)
print(json.dumps({'robustness_rows':len(rows),'conditional_correlations':len(corr)}))
