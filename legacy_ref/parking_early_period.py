from pathlib import Path
import ast,json,zipfile
import numpy as np
import pandas as pd
R=Path(__file__).parent;O=R.parent/'outputs'/'bam_2016_2020_parking';O.mkdir(exist_ok=True)
# Reuse the exact previously delivered interval-switching implementation.
tree=ast.parse((R/'bam_parking_2022.py').read_text())
fn=next(x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name=='simulate')
exec(compile(ast.Module(body=[fn],type_ignores=[]),str(R/'bam_parking_2022.py'),'exec'))
p=pd.read_csv(R/'reconciled_etf_prices.csv',parse_dates=['date'])
raw=pd.read_csv(R/'etf_nse_observations.csv',parse_dates=['date']).set_index(['symbol','date'])
metrics=[];days=[];intervals=[];trades=[];errors=[];checks=[];standalone=[]
for year,suffix in [(2016,''),(2017,'_2017')]:
 base_open=pd.read_csv(R/f'draft_nav_net{suffix}.csv',parse_dates=['date']).set_index('date').loc[:'2020-12-31']
 base_close=pd.read_csv(R/f'draft_nav_net_close{suffix}.csv',parse_dates=['date']).set_index('date').loc[:'2020-12-31']
 start=base_open.index[0];end=base_open.index[-1];years=(end-start).days/365.25
 price={s:p[p.symbol.eq(s)].set_index('date').sort_index().reindex(base_open.index) for s in ['GOLDBEES','LTGILTBEES']}
 for v in price.values():v['close']=v.close.ffill(limit=5)
 first={s:price[s].open.first_valid_index() for s in price}
 for fill in ['open','close']:
  for cost in ([.0005,.001,.002] if fill=='open' else [.0005]):
   for names in [(),('GOLDBEES',),('LTGILTBEES',),('GOLDBEES','LTGILTBEES')]:
    key={'period':f'{year}-2020','choice':'+'.join(names) or 'CASH_0','fill':fill,'etf_cost_per_side':cost}
    try:d,ints,t,f=simulate(names,start,fill,cost)
    except ValueError as e:errors.append(dict(key,error=str(e)));continue
    if len(t):
     t['adjusted_units']=t['units']
     for idx,tr in t.iterrows():
      actual=raw.loc[(tr.asset,tr.date)]
      t.loc[idx,'raw_execution_price']=actual[fill]
      t.loc[idx,'units']=tr.notional/actual[fill]
      t.loc[idx,'daily_volume']=actual.volume
      t.loc[idx,'day_volume_fraction']=tr.notional/(actual[fill]*actual.volume)
    high=np.maximum.accumulate(np.r_[1e6,d.nav])[1:]
    metrics.append(dict(key,start=start,end=end,cagr=(d.nav.iloc[-1]/1e6)**(1/years)-1,max_drawdown=(d.nav/high-1).min(),final_wealth=d.nav.iloc[-1],intervals=len(ints),cash_sessions=d.bam_regime.eq('cash').sum(),positive_closed_intervals=int((ints.net_parking_return.gt(0)&~ints.open_interval).sum()),closed_intervals=int((~ints.open_interval).sum()),max_daily_volume_fraction=t.day_volume_fraction.max() if len(t) else 0))
    if not names:
     assert np.allclose(d.nav,(base_open if fill=='open' else base_close).nav);checks.append('Cash matches '+str(key))
    if cost==.0005:
     days.append(d.assign(**key));intervals.append(ints.assign(**key))
     if len(t):trades.append(t.assign(**key))
 for label,a,b in [('whole_period',start,end),('through_2018',start,pd.Timestamp('2018-12-31'))]:
  g=price['GOLDBEES'].loc[a:b];q=1e6/(g.open.iloc[0]*1.0005);nav=q*g.close;nav.iloc[-1]*=.9995
  standalone.append({'period':f'{year}-2020','slice':label,'start':g.index[0],'end':g.index[-1],'cagr':(nav.iloc[-1]/1e6)**(365.25/(g.index[-1]-g.index[0]).days)-1,'total_return':nav.iloc[-1]/1e6-1})
m=pd.DataFrame(metrics);d=pd.concat(days);it=pd.concat(intervals)
for key,g in m[m['fill'].eq('open')].groupby(['period','choice']):
 assert (g.sort_values('etf_cost_per_side').final_wealth.diff().dropna()<=.0001).all();checks.append('Cost monotonic '+str(key))
m.to_csv(O/'comparison.csv',index=False);d.to_csv(O/'daily_NAV.csv',index=False);it.to_csv(O/'cash_intervals.csv',index=False)
pd.concat(trades).to_csv(O/'parking_trades.csv',index=False);pd.DataFrame(standalone).to_csv(O/'gold_buy_and_hold.csv',index=False)
period_returns=[]
for key,g in d[d['fill'].eq('open')].groupby(['period','choice']):
 g=g.set_index('date').sort_index()
 for freq in ['M','Q','Y']:
  v=g.nav.groupby(g.index.to_period(freq)).last();rt=v.pct_change();rt.iloc[0]=v.iloc[0]/1e6-1
  assert np.isclose((1+rt).prod(),v.iloc[-1]/1e6)
  period_returns.extend({'period':key[0],'choice':key[1],'frequency':freq,'date':str(dt),'return':r} for dt,r in rt.items())
pd.DataFrame(period_returns).to_csv(O/'period_returns.csv',index=False)
g=p[(p.symbol=='GOLDBEES')&(p.date>='2022-01-03')&(p.date<='2026-10-30')].sort_values('date')
standalone.append({'period':'2022-2026','slice':'whole_period','start':g.date.iloc[0],'end':g.date.iloc[-1],'cagr':((g.close.iloc[-1]*.9995)/(g.open.iloc[0]*1.0005))**(365.25/(g.date.iloc[-1]-g.date.iloc[0]).days)-1,'total_return':(g.close.iloc[-1]*.9995)/(g.open.iloc[0]*1.0005)-1})
pd.DataFrame(standalone).to_csv(O/'gold_buy_and_hold.csv',index=False)
(O/'validation.json').write_text(json.dumps({'passed_checks':len(checks),'checks':checks,'unavailable_comparisons':errors},indent=2))
print(m[(m['fill']=='open')&(m.etf_cost_per_side==.0005)].to_string(index=False))
print(pd.DataFrame(standalone).to_string(index=False))
print('Unavailable:',len(errors),errors[:1])
