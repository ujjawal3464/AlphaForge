"""Research ledger on unadjusted exchange prices. Refuses unknown held actions.

Cash dividends are credited on ex-date (explicit timing approximation).
Draft inputs remain draft: this script does not certify the signal audit.
"""
from pathlib import Path
import json,sys
import numpy as np
import pandas as pd
R=Path(__file__).parent
close_mode='--close' in sys.argv
suffix='_close' if close_mode else ''
start_date=sys.argv[sys.argv.index('--start')+1] if '--start' in sys.argv else None
if start_date:suffix+='_'+start_date[:4]
raw=pd.read_pickle(R/'raw_nse_prices.pkl')
assert not raw.duplicated(['date','symbol']).any()
op=raw.pivot(index='date',columns='symbol',values='open')
cl=raw.pivot(index='date',columns='symbol',values='close')
vol=raw.pivot(index='date',columns='symbol',values='volume')
sig=pd.read_csv(R/'draft_bam_signals.csv',parse_dates=['signal_date','execution_date']).fillna({'target':''})
if start_date:sig=sig[sig.execution_date>=pd.Timestamp(start_date)].copy()
actions=pd.read_csv(R/'parsed_entitlements.csv',parse_dates=['date']).fillna({'review':''})
actions_by_date={d:g for d,g in actions.groupby('date')}
targets={r.execution_date: r.target.split('|') if r.target else [] for r in sig.itertuples()}
days=cl.index[cl.index>=sig.execution_date.min()]
def run(rate):
 cash=1_000_000.;units={};daily=[];trades=[];divs=[];issues=[];last_marks={}
 for dt in days:
  if dt in actions_by_date:
   opening_units=units.copy()
   for a in actions_by_date[dt].itertuples():
    qty=opening_units.get(a.symbol,0.)
    if qty==0:continue
    if a.review:issues.append({'date':str(dt),'symbol':a.symbol,'issue':a.review});break
    if a.cash_per_share:
     receipt=qty*a.cash_per_share;cash+=receipt;divs.append({'date':dt,'symbol':a.symbol,'amount':receipt})
    units[a.symbol]=units.get(a.symbol,0.)*a.share_multiplier
   if issues:break
  day_cost=0.;turnover=0.
  if dt in targets:
   selected=targets[dt];symbols=sorted(set(units)|set(selected))
   prices=(cl if close_mode else op).loc[dt].reindex(symbols)
   bad=[s for s in symbols if not np.isfinite(prices[s]) or prices[s]<=0 or not vol.loc[dt,s]>0]
   if bad:issues.append({'date':str(dt),'symbol':'|'.join(bad),'issue':'missing/zero-volume execution price'});break
   old={s:units.get(s,0.)*prices[s] for s in symbols}
   wealth=cash+sum(old.values())
   if selected:
    def traded(v):return sum(abs((v/len(selected) if s in selected else 0)-old[s]) for s in symbols)
    lo=0.;hi=wealth
    for _ in range(60):
     mid=(lo+hi)/2
     if mid+rate*traded(mid)>wealth:hi=mid
     else:lo=mid
    target_value=(lo+hi)/2
   else:target_value=0.
   new={s:target_value/len(selected)/prices[s] for s in selected}
   for s in symbols:
    change=new.get(s,0)-units.get(s,0)
    if abs(change*prices[s])<1e-7:continue
    notional=change*prices[s];cost=abs(notional)*rate;cash-=notional+cost;day_cost+=cost;turnover+=abs(notional)
    trades.append({'date':dt,'symbol':s,'quantity_change':change,'price':prices[s],'notional':notional,'cost':cost})
   units=new
  value=0.
  for s,q in units.items():
   mark=cl.loc[dt,s]
   if not np.isfinite(mark) or mark<=0:issues.append({'date':str(dt),'symbol':s,'issue':'missing held closing valuation'});break
   value+=q*mark
  if issues:break
  if cash < -0.01:raise RuntimeError('negative cash')
  daily.append({'date':dt,'nav':cash+value,'cash':cash,'equity_value':value,'cost':day_cost,'turnover':turnover,'holdings':'|'.join(sorted(units)),'regime':'equity' if units else 'cash'})
 return pd.DataFrame(daily),pd.DataFrame(trades),pd.DataFrame(divs),issues
summary={}
for label,rate in [('gross',0),('net',.00175)]:
 daily,trades,divs,issues=run(rate)
 daily.to_csv(R/f'draft_nav_{label}{suffix}.csv',index=False)
 trades.to_csv(R/f'draft_trades_{label}{suffix}.csv',index=False)
 divs.to_csv(R/f'draft_dividends_{label}{suffix}.csv',index=False)
 summary[label]={'days_completed':len(daily),'issues':issues,'complete_price_path':len(daily)==len(days)}
summary['status']='Research model with idealized funding and ex-date dividend credit, before tax. See Method for source reconciliation and execution limitations.'
(R/f'draft_ledger_audit{suffix}.json').write_text(json.dumps(summary,indent=2));print(json.dumps(summary))
