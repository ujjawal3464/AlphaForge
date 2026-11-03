"""Apply fixed parking choices to the same draft BAM signal path.

Price-based research: same-open switching, fractional units, specified costs.
ETF cashflow/settlement and source audits must pass before final publication.
"""
from pathlib import Path
from itertools import combinations
import json,sys
import numpy as np
import pandas as pd
R=Path(__file__).parent
gross_mode='--gross' in sys.argv
close_mode='--close' in sys.argv
suffix=('_gross' if gross_mode else '')+('_close' if close_mode else '')
baseline_suffix='_close' if close_mode else ''
execution_column='close' if close_mode else 'open'
base=pd.read_csv(R/('draft_nav_'+('gross' if gross_mode else 'net')+baseline_suffix+'.csv'),parse_dates=['date']).set_index('date')
price={}
reconciled=pd.read_csv(R/'reconciled_etf_prices.csv',parse_dates=['date']) if (R/'reconciled_etf_prices.csv').exists() else None
for name in ['GOLDBEES','SILVERBEES','LIQUIDCASE','MOGSEC','GSEC10IETF','GILT5YBEES','LTGILTBEES']:
 rows=[]
 for p in (R/'prices').glob(name+'_*.json'):
  z=json.loads(p.read_text());rows.extend(json.loads(z['response']['content'][0]['text']))
 d=pd.DataFrame(rows);d['date']=pd.to_datetime(d.date.str[:10])
 if reconciled is not None:d=reconciled[reconciled.symbol.eq(name)].copy()
 aligned=d.drop_duplicates('date').set_index('date').sort_index().reindex(base.index)
 aligned['stale_close']=aligned.close.isna()
 # Mark-to-last-observed-close for at most five sessions; never fill execution opens.
 aligned['close']=aligned.close.ffill(limit=5)
 price[name]=aligned
ret=base.nav.pct_change(fill_method=None);ret.iloc[0]=base.nav.iloc[0]/1_000_000-1
cash_state=base.regime.eq('cash')
starts=base.index[cash_state & ~cash_state.shift(fill_value=False)]
def run(names,start,cost):
 nav=1_000_000.;units={};rows=[];intervals=[];entry=None;entry_nav=None;min_nav=None;entry_cost=0.;peak=None;interval_dd=0.
 for dt,row in base.loc[start:].iterrows():
  was_cash=bool(units) or (entry is not None)
  is_cash=row.regime=='cash'
  fees=0.
  if was_cash:
   # Equity re-entry sells ETF at open; cash days value at close.
   col='close' if is_cash else execution_column
   marks={s:price[s].reindex([dt]).iloc[0] for s in units}
   if any(not np.isfinite(m[col]) or m[col]<=0 or (not is_cash and not m.volume>0) for m in marks.values()):
    return None,None,{'date':str(dt),'issue':'missing ETF mark/execution','choice':'+'.join(names)}
   nav=sum(units[s]*marks[s][col] for s in units) if units else nav
   if not is_cash:
    fees=nav*cost if names else 0.;nav-=fees;min_nav=min(min_nav,nav)
    interval_dd=min(interval_dd,nav/peak-1)
    intervals.append({'entry':entry,'exit':dt,'entry_nav':entry_nav,'exit_nav':nav,'return':nav/entry_nav-1,'worst_from_entry':min_nav/entry_nav-1,'max_drawdown':interval_dd,'entry_cost':entry_cost,'exit_cost':fees})
    units={};entry=None
  # Baseline factor includes equity overnight return and actual stock turnover.
  if dt!=start and (not is_cash or not was_cash):nav*=1+ret.loc[dt]
  if is_cash and not was_cash:
   entry=dt;entry_nav=nav;entry_cost=0.
   if names:
    marks={s:price[s].reindex([dt]).iloc[0] for s in names}
    if any(not np.isfinite(m[execution_column]) or m[execution_column]<=0 or not m.volume>0 for m in marks.values()):return None,None,{'date':str(dt),'issue':'missing ETF entry','choice':'+'.join(names)}
    invested=nav/(1+cost);fees=nav-invested;entry_cost=fees
    units={s:invested/len(names)/marks[s][execution_column] for s in names}
    nav=sum(units[s]*marks[s].close for s in names)
   min_nav=min(entry_nav,nav);peak=max(entry_nav,nav);interval_dd=min(0.,nav/entry_nav-1)
  if is_cash:
   min_nav=min(min_nav,nav);peak=max(peak,nav);interval_dd=min(interval_dd,nav/peak-1)
  rows.append({'date':dt,'nav':nav,'parking_cost':fees,'regime':row.regime})
 if entry is not None:intervals.append({'entry':entry,'exit':base.index[-1],'entry_nav':entry_nav,'exit_nav':nav,'return':nav/entry_nav-1,'worst_from_entry':min_nav/entry_nav-1,'max_drawdown':interval_dd,'entry_cost':entry_cost,'exit_cost':0.,'open_interval':True})
 return pd.DataFrame(rows),pd.DataFrame(intervals),None
cohorts={'gold_since_2016':['GOLDBEES'],'bonds_gold':['GOLDBEES','MOGSEC'],'silver_bonds_gold':['GOLDBEES','MOGSEC','SILVERBEES'],'all_available':['GOLDBEES','MOGSEC','SILVERBEES','GSEC10IETF','LIQUIDCASE']}
cohorts.update({'liquid_gilt_proxies':['GOLDBEES','GILT5YBEES','SILVERBEES','LTGILTBEES','LIQUIDCASE'],'long_gilt_gold':['GOLDBEES','LTGILTBEES']})
if close_mode:cohorts={k:v for k,v in cohorts.items() if k in ['all_available','liquid_gilt_proxies']}
metrics=[];errors=[];navs=[];interval_rows=[]
for cohort,assets in cohorts.items():
 earliest=max(price[s].open.first_valid_index() for s in assets)
 start=next(d for d in starts if d>=earliest)
 choices=[()]+[(s,) for s in assets]+list(combinations(assets,2))
 for cost in ([0.] if gross_mode else ([.0005] if close_mode else [.0005,.001,.002])):
  for names in choices:
   d,ints,error=run(names,start,cost)
   if error:errors.append(dict(error,cohort=cohort,cost=cost));continue
   choice='+'.join(names) if names else 'CASH_0'
   years=(d.date.iloc[-1]-start).days/365.25
   high=np.maximum.accumulate(np.r_[1_000_000,d.nav.to_numpy()])[1:]
   metrics.append({'cohort':cohort,'start':start,'end':d.date.iloc[-1],'choice':choice,'parking_cost_per_side':cost,'final_wealth':d.nav.iloc[-1],'cagr':(d.nav.iloc[-1]/1_000_000)**(1/years)-1,'max_drawdown':float((d.nav/high-1).min()),'cash_intervals':len(ints),'parking_cost_rupees':d.parking_cost.sum(),'worst_cash_interval':ints['return'].min(),'worst_within_cash_interval':ints.worst_from_entry.min()})
   if cost==.0005 or gross_mode:
    navs.append(d.assign(cohort=cohort,choice=choice));interval_rows.append(ints.assign(cohort=cohort,choice=choice))
pd.DataFrame(metrics).to_csv(R/f'draft_parking_metrics{suffix}.csv',index=False)
pd.concat(navs,ignore_index=True).to_csv(R/f'draft_parking_nav{suffix}.csv',index=False)
pd.concat(interval_rows,ignore_index=True).to_csv(R/f'draft_cash_intervals{suffix}.csv',index=False)
(R/f'parking_execution_issues{suffix}.json').write_text(json.dumps(errors,indent=2))
print(json.dumps({'valid_comparisons':len(metrics),'blocked_comparisons':len(errors),'status':'DRAFT, same-open settlement and historical prices require validation'}))
