"""Fixed idle-capital alternatives on the user's frozen 2022-2026 BAM path.
No hindsight-based rotation. Unknown executable prices fail the comparison.
"""
from pathlib import Path
from itertools import combinations
import json
import numpy as np
import pandas as pd
R=Path(__file__).parent;O=R.parent/'outputs'/'bam_2022_2026_parking';O.mkdir(parents=True,exist_ok=True)
assets=['GOLDBEES','SILVERBEES','GILT5YBEES','LTGILTBEES','LIQUIDCASE']
p=pd.read_csv(R/'reconciled_etf_prices.csv',parse_dates=['date'])
base_open=pd.read_csv(R/'draft_nav_net_2022.csv',parse_dates=['date']).set_index('date')
base_close=pd.read_csv(R/'draft_nav_net_close_2022.csv',parse_dates=['date']).set_index('date')
price={s:p[p.symbol.eq(s)].set_index('date').sort_index().reindex(base_open.index) for s in assets}
for d in price.values():
 d['stale_mark']=d.close.isna();d['close']=d.close.ffill(limit=5)
first={s:price[s].open.first_valid_index() for s in assets}
choices=[()]+[(s,) for s in assets]+list(combinations(assets,2))
def simulate(names,start,fill,cost):
 base=(base_open if fill=='open' else base_close)
 rr=base.nav.pct_change(fill_method=None);rr.iloc[0]=base.nav.iloc[0]/1e6-1
 nav=1e6;units={};reserve=0.;in_cash=False;daily=[];intervals=[];trades=[];fallbacks=[];entry=None;entry_nav=0.;peak=0.;worst=0.;dd=0.
 for dt,row in base.loc[start:].iterrows():
  wanted=row.regime=='cash';fees=0.
  if in_cash:
   column='close' if wanted else fill
   nav=reserve
   for s,q in units.items():
    bar=price[s].loc[dt];mark=bar[column]
    if not np.isfinite(mark) or mark<=0 or (not wanted and not bar.volume>0):raise ValueError(f'{s}: missing {column} on {dt.date()}')
    nav+=q*mark
    if not wanted:
     fee=q*mark*cost;fees+=fee;nav-=fee
     trades.append({'date':dt,'asset':s,'side':'sell','units':q,'price':mark,'notional':q*mark,'cost':fee,'daily_volume':bar.volume,'day_volume_fraction':q/bar.volume})
   if not wanted:
    worst=min(worst,nav/entry_nav-1);dd=min(dd,nav/peak-1)
    intervals.append({'entry':entry,'exit':dt,'entry_capital':entry_nav,'exit_capital':nav,'net_parking_return':nav/entry_nav-1,'worst_loss_from_entry':worst,'max_interval_drawdown':dd,'open_interval':False})
    units={};reserve=0.;in_cash=False
  if not wanted or not in_cash:
   # Full-period run includes the initial stock purchase. Later cohorts start in cash.
   if dt!=start or start==base.index[0]:nav*=1+rr.loc[dt]
  if wanted and not in_cash:
   entry=dt;entry_nav=nav;reserve=nav if not names else 0.;units={}
   for s in names:
    allocation=entry_nav/len(names)
    if dt<first[s]:
     reserve+=allocation;fallbacks.append({'entry':dt,'asset':s,'allocation':allocation,'reason':'Not yet listed; this leg remains cash for the entire interval'})
     continue
    bar=price[s].loc[dt];mark=bar[fill]
    if not np.isfinite(mark) or mark<=0 or not bar.volume>0:raise ValueError(f'{s}: missing entry {fill} on {dt.date()}')
    invested=allocation/(1+cost);q=invested/mark;units[s]=q;fee=allocation-invested;fees+=fee
    trades.append({'date':dt,'asset':s,'side':'buy','units':q,'price':mark,'notional':invested,'cost':fee,'daily_volume':bar.volume,'day_volume_fraction':q/bar.volume})
   nav=reserve+sum(q*price[s].loc[dt,'close'] for s,q in units.items())
   peak=max(entry_nav,nav);worst=min(0.,nav/entry_nav-1);dd=worst;in_cash=True
  if wanted:
   peak=max(peak,nav);worst=min(worst,nav/entry_nav-1);dd=min(dd,nav/peak-1)
  daily.append({'date':dt,'nav':nav,'bam_regime':row.regime,'parking_cost':fees})
 if in_cash:intervals.append({'entry':entry,'exit':base.index[-1],'entry_capital':entry_nav,'exit_capital':nav,'net_parking_return':nav/entry_nav-1,'worst_loss_from_entry':worst,'max_interval_drawdown':dd,'open_interval':True})
 return pd.DataFrame(daily),pd.DataFrame(intervals),pd.DataFrame(trades),pd.DataFrame(fallbacks)
cohorts={'2022_full_with_disclosed_fallback':base_open.index[0],'2022_common_metals_and_gilts':pd.Timestamp('2022-05-02'),'2024_all_assets_available':pd.Timestamp('2024-03-18')}
metrics=[];navs=[];periods=[];tradeframes=[];fallbackframes=[];errors=[];checks=[]
for cohort,start in cohorts.items():
 for fill in ['open','close']:
  for cost in ([.0005,.001,.002] if fill=='open' else [.0005]):
   for names in choices:
    if cohort=='2022_common_metals_and_gilts' and 'LIQUIDCASE' in names:continue
    choice='+'.join(names) if names else 'CASH_0'
    key={'cohort':cohort,'fill':fill,'choice':choice,'etf_cost_per_side':cost}
    try:d,ints,t,f=simulate(names,start,fill,cost)
    except ValueError as e:errors.append(dict(key,error=str(e)));continue
    years=(d.date.iloc[-1]-start).days/365.25
    high=np.maximum.accumulate(np.r_[1e6,d.nav])[1:]
    rt=d.nav.pct_change(fill_method=None);rt.iloc[0]=d.nav.iloc[0]/1e6-1
    without=rt[d.date.dt.year.ne(2025)]
    metrics.append(dict(key,start=start,end=d.date.iloc[-1],final_wealth=d.nav.iloc[-1],cagr=(d.nav.iloc[-1]/1e6)**(1/years)-1,max_drawdown=float((d.nav/high-1).min()),worst_parking_interval=ints.net_parking_return.min(),positive_closed_intervals=int((ints.net_parking_return.gt(0)&~ints.open_interval).sum()),closed_intervals=int((~ints.open_interval).sum()),fallback_legs=len(f),max_trade_fraction_of_daily_volume=t.day_volume_fraction.max() if len(t) else 0.,trades_above_daily_volume=int(t.day_volume_fraction.gt(1).sum()) if len(t) else 0,trades_above_10pct_daily_volume=int(t.day_volume_fraction.gt(.1).sum()) if len(t) else 0,return_excluding_2025=float((1+without).prod()-1)))
    if not names:
     base=base_open if fill=='open' else base_close
     expected=base.loc[d.date,'nav'].to_numpy()*(1 if start==base.index[0] else 1e6/base.loc[start,'nav'])
     assert np.allclose(d.nav,expected,rtol=1e-10,atol=.0001)
     assert d.parking_cost.eq(0).all();checks.append(dict(key,check='Cash reproduces baseline exactly'))
    if cost==.0005:
     navs.append(d.assign(**key));periods.append(ints.assign(**key))
     if len(t):tradeframes.append(t.assign(**key))
     if len(f):fallbackframes.append(f.assign(**key))
m=pd.DataFrame(metrics)
cash=m[m.choice.eq('CASH_0')][['cohort','fill','etf_cost_per_side','cagr','final_wealth']].rename(columns={'cagr':'baseline_cagr','final_wealth':'baseline_wealth'})
m=m.merge(cash,on=['cohort','fill','etf_cost_per_side']);m['extra_rupees']=m.final_wealth-m.baseline_wealth;m['cagr_uplift']=m.cagr-m.baseline_cagr
for key,grp in m[m['fill'].eq('open')].groupby(['cohort','choice']):
 assert (grp.sort_values('etf_cost_per_side').final_wealth.diff().dropna()<=.0001).all()
 checks.append({'cohort':key[0],'choice':key[1],'check':'Higher costs do not improve wealth'})
m.to_csv(O/'comparison.csv',index=False)
pd.concat(navs,ignore_index=True).to_csv(O/'daily_NAV.csv',index=False)
pd.concat(periods,ignore_index=True).to_csv(O/'cash_interval_returns.csv',index=False)
pd.concat(tradeframes,ignore_index=True).to_csv(O/'parking_trades_and_liquidity.csv',index=False)
pd.concat(fallbackframes,ignore_index=True).to_csv(O/'prelisting_cash_fallbacks.csv',index=False)
(O/'validation.json').write_text(json.dumps({'passed_checks':len(checks),'errors':errors,'checks':checks},indent=2,default=str))
print(json.dumps({'comparisons':len(m),'errors':errors,'checks':len(checks)}))
print(m[m.cohort.eq('2022_full_with_disclosed_fallback')&m['fill'].eq('open')&m.etf_cost_per_side.eq(.0005)][['choice','cagr','max_drawdown','final_wealth','fallback_legs','max_trade_fraction_of_daily_volume','trades_above_daily_volume']].to_string(index=False))
