"""Draft frozen-rule signals from NSE prices with explicit split/bonus adjustments.

Outputs are diagnostic until security identities and action gaps are reviewed.
No portfolio returns are produced here.
"""
from pathlib import Path
import json
import numpy as np
import pandas as pd
R=Path(__file__).parent
raw=pd.read_pickle(R/'raw_nse_prices.pkl')
assert not raw.duplicated(['date','symbol']).any()
days=pd.to_datetime((R/'trading_days.txt').read_text().splitlines())
cl=raw.pivot(index='date',columns='symbol',values='close').reindex(days)
actions=pd.read_csv(R/'parsed_entitlements.csv',parse_dates=['date']).fillna({'review':''})
for a in actions[actions.share_multiplier.ne(1)].itertuples():
 if a.symbol in cl:cl.loc[cl.index<a.date,a.symbol]/=a.share_multiplier
cl=cl.where(cl.gt(0))
bench=[]
for p in (R/'prices').glob('NIFTY50_*.json'):
 x=json.loads(p.read_text());bench.extend(json.loads(x['response']['content'][0]['text']))
b=pd.DataFrame(bench);b['date']=pd.to_datetime(b.date.str[:10]);b=b.drop_duplicates('date').set_index('date').close.reindex(days)
assert b.notna().all()
ret=cl.pct_change(fill_method=None);rf=(1.065)**(1/252)-1
y=ret-rf;x=b.pct_change(fill_method=None)-rf
cov=y.rolling(378,min_periods=378).cov(x)
alpha=y.rolling(378,min_periods=378).mean()-cov.div(x.rolling(378,min_periods=378).var(),axis=0).mul(x.rolling(378,min_periods=378).mean(),axis=0)
momentum=sum(w*(cl/cl.shift(n)-1) for w,n in [(.4,63),(.3,126),(.3,252)])
# Wilder seed: arithmetic average of the first 14 changes; restart after gaps.
def rsi_wilder(s):
 vals=s.to_numpy();out=np.full(len(vals),np.nan);g=[];l=[];ag=al=None
 for i in range(1,len(vals)):
  if not np.isfinite(vals[i]) or not np.isfinite(vals[i-1]):g=[];l=[];ag=al=None;continue
  delta=vals[i]-vals[i-1];gain=max(delta,0);loss=max(-delta,0)
  if ag is None:
   g.append(gain);l.append(loss)
   if len(g)<14:continue
   ag=np.mean(g);al=np.mean(l)
  else:ag=(ag*13+gain)/14;al=(al*13+loss)/14
  out[i]=50 if ag==al==0 else (100 if al==0 else 100-100/(1+ag/al))
 return pd.Series(out,index=s.index)
rsi=cl.apply(rsi_wilder)
count=cl.rolling(200,min_periods=200).count()
tests=(cl/cl.shift(55)).gt(b/b.shift(55),axis=0).astype(float)+rsi.gt(50).astype(float)
for window in [20,50,100,200]:tests+=cl.gt(cl.rolling(window,min_periods=window).mean()).astype(float)
eligible=count.eq(200)&cl.notna()&rsi.notna()&cl.shift(55).notna()
membership=pd.read_csv(R/'membership_draft.csv',parse_dates=['effective_date'])
snapshots={d:set(g.symbol) for d,g in membership.groupby('effective_date')}
effective=sorted(snapshots)
schedule=[]
for period,group in pd.Series(days,index=days).groupby(days.to_period('M')):
 for subset in [group[group.dt.day<=15],group]:
  if len(subset):schedule.append(subset.iloc[-1])
records=[];rankings=[]
for dt in sorted(set(schedule)):
 if dt<pd.Timestamp('2016-01-01'):continue
 k=days.get_loc(dt)
 if k+1>=len(days):continue
 hist=[d for d in effective if d<=dt]
 if not hist:continue
 members=sorted(snapshots[max(hist)]);ok=[s for s in members if s in cl and eligible.loc[dt,s]]
 breadth=float(tests.loc[dt,ok].mean()/6) if ok else np.nan
 m=momentum.loc[dt].reindex(members).dropna().sort_values(ascending=False,kind='stable').head(10)
 a=alpha.loc[dt].reindex(members).dropna().sort_values(ascending=False,kind='stable').head(10)
 intersection=sorted(set(m.index)&set(a.index))
 held=intersection if breadth>=.5 else []
 records.append({'signal_date':dt,'execution_date':days[k+1],'members':len(members),'breadth_eligible':len(ok),'breadth':breadth,'momentum_top10':'|'.join(m.index),'alpha_top10':'|'.join(a.index),'intersection':'|'.join(intersection),'target':'|'.join(held),'status':'DRAFT - corporate-action and identity audit pending'})
 for s in members:rankings.append({'date':dt,'symbol':s,'momentum':momentum.loc[dt].get(s),'alpha_daily':alpha.loc[dt].get(s),'breadth_eligible':s in ok})
signals=pd.DataFrame(records);signals.to_csv(R/'draft_bam_signals.csv',index=False)
pd.DataFrame(rankings).to_csv(R/'draft_signal_inputs.csv',index=False)
events=[]
for i,r in signals.iterrows():
 end=signals.iloc[i+1].execution_date if i+1<len(signals) else days[-1]+pd.Timedelta(days=1)
 held=set(r.target.split('|'))-{''}
 for a in actions[(actions.date>r.execution_date)&(actions.date<=end)&actions.symbol.isin(held)&actions.review.ne('')].to_dict('records'):
  events.append(dict(a,holding_start=str(r.execution_date),holding_end=str(end)))
pd.DataFrame(events).to_csv(R/'draft_held_action_blockers.csv',index=False)
summary={'signals':len(signals),'equity_signals':int(signals.target.ne('').sum()),'held_action_review_records':len(events),'min_breadth_eligible':int(signals.breadth_eligible.min()),'note':'Not an audited backtest. No portfolio returns calculated.'}
(R/'draft_signal_summary.json').write_text(json.dumps(summary,indent=2));print(json.dumps(summary))
