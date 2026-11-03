"""Independent consistency checks of the research outputs, not audit certification."""
from pathlib import Path
import json
import numpy as np
import pandas as pd
R=Path(__file__).parent
checks=[]
def check(name,condition):
 checks.append({'check':name,'pass':bool(condition)})
 if not condition:raise AssertionError(name)
sig=pd.read_csv(R/'draft_bam_signals.csv',parse_dates=['signal_date','execution_date']).fillna({'target':'','momentum_top10':'','alpha_top10':''})
cal=pd.to_datetime((R/'trading_days.txt').read_text().splitlines())
check('all trades use the next trading session after signal',all(cal[cal.get_loc(r.signal_date)+1]==r.execution_date for r in sig.itertuples()))
check('targets match intersection and breadth gate',all(set(r.target.split('|'))-{''} == ((set(r.momentum_top10.split('|'))&set(r.alpha_top10.split('|')))-{''} if r.breadth>=.5 else set()) for r in sig.itertuples()))
net=pd.read_csv(R/'draft_nav_net.csv',parse_dates=['date']).set_index('date');gross=pd.read_csv(R/'draft_nav_gross.csv',parse_dates=['date']).set_index('date')
check('NAV equals equity plus cash',np.allclose(net.nav,net.equity_value+net.cash,rtol=0,atol=.00001))
check('cash is nonnegative without leverage',net.cash.min()>-.01)
check('gross wealth is at least net wealth',bool((gross.nav+1e-5>=net.nav).all()))
trades=pd.read_csv(R/'draft_trades_net.csv')
check('stock costs equal 0.175% of each traded notional',np.allclose(trades.cost,trades.notional.abs()*.00175,atol=1e-6))
check('daily costs reconcile to trade ledger',abs(net.cost.sum()-trades.cost.sum())<.0001)
parking=pd.read_csv(R/'draft_parking_nav.csv',parse_dates=['date'])
for cohort,d in parking[parking.choice.eq('CASH_0')].groupby('cohort'):
 expected=net.loc[d.date,'nav'].to_numpy()/net.loc[d.date.min(),'nav']*1_000_000
 check(cohort+': uninvested cash exactly reproduces baseline',np.allclose(d.nav,expected,rtol=1e-10,atol=.0001))
 check(cohort+': zero fees on uninvested cash',d.parking_cost.eq(0).all())
metrics=pd.read_csv(R/'draft_parking_metrics.csv')
gross_metrics=pd.read_csv(R/'draft_parking_metrics_gross.csv')
matched=metrics[metrics.parking_cost_per_side.eq(.0005)].merge(gross_metrics,on=['cohort','choice'],suffixes=('_net','_gross'))
check('every overlay gross terminal wealth is at least net',bool((matched.final_wealth_gross>=matched.final_wealth_net-.0001).all()))
if (R/'draft_parking_nav_close.csv').exists():
 closing=pd.read_csv(R/'draft_parking_nav_close.csv',parse_dates=['date'])
 close_base=pd.read_csv(R/'draft_nav_net_close.csv',parse_dates=['date']).set_index('date')
 for cohort,d in closing[closing.choice.eq('CASH_0')].groupby('cohort'):
  expected=close_base.loc[d.date,'nav'].to_numpy()/close_base.loc[d.date.min(),'nav']*1_000_000
  check(cohort+': closing execution cash matches closing baseline',np.allclose(d.nav,expected,rtol=1e-10,atol=.0001))
for key,d in metrics.groupby(['cohort','choice']):
 check(str(key)+': higher parking cost cannot improve terminal wealth',bool((d.sort_values('parking_cost_per_side').final_wealth.diff().dropna()<=.0001).all()))
(R/'research_validation.json').write_text(json.dumps({'checks':checks,'passed':len(checks),'scope':'Internal arithmetic and timing checks only; source audit and economic assumptions remain separate.'},indent=2))
print(json.dumps({'passed':len(checks)}))
