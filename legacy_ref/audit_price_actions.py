"""Identify corporate-action and identity issues before computing any NAV."""
from pathlib import Path
import ast,json
import pandas as pd
R=Path(__file__).parent
tree=ast.parse((R/'build_membership.py').read_text())
aliases=next(ast.literal_eval(n.value) for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='aliases' for t in n.targets))
raw=pd.read_pickle(R/'raw_nse_prices.pkl').sort_values(['symbol','date','series'])
dups=raw[raw.duplicated(['symbol','date'],keep=False)]
dups.to_csv(R/'duplicate_security_days.csv',index=False)
ca=pd.DataFrame(json.loads((R/'corporate_actions.json').read_text()))
ca['original_symbol']=ca.symbol
ca['symbol']=ca.symbol.replace(aliases)
if (R/'isin_identity_map.json').exists():
 isin_map=json.loads((R/'isin_identity_map.json').read_text())
 unknown=~ca.symbol.isin(raw.symbol.unique())
 ca.loc[unknown,'symbol']=ca.loc[unknown,'isin'].map(isin_map).fillna(ca.loc[unknown,'symbol'])
ca['date']=pd.to_datetime(ca.exDate,format='%d-%b-%Y',errors='coerce')
ca=ca[ca.symbol.isin(raw.symbol.unique())].copy()
ca['category']='other'
for kind,pattern in [('dividend','dividend'),('bonus','bonus'),('split','split|sub.division|face value'),('rights','rights'),('restructuring','demerger|de.merger|amalgamation|merger|scheme|capital reduction')]:
 ca.loc[ca.subject.str.contains(pattern,case=False,na=False),'category']=kind
ca.to_csv(R/'relevant_corporate_actions.csv',index=False)
ca[ca.category.isin(['split','bonus','rights','restructuring'])].to_csv(R/'capital_actions_review.csv',index=False)
primary=raw.assign(priority=raw.series.map({'EQ':0,'BE':1,'BZ':2,'SM':3,'ST':4})).sort_values(['symbol','date','priority']).drop_duplicates(['symbol','date'])
primary['prior_observed_close']=primary.groupby('symbol').close.shift()
primary['overnight_ratio']=primary.open/primary.prior_observed_close
jumps=primary[(primary.overnight_ratio<0.75)|(primary.overnight_ratio>1.35)]
jumps=jumps.merge(ca.groupby(['symbol','date']).subject.agg(' | '.join),on=['symbol','date'],how='left')
jumps.to_csv(R/'large_price_moves_review.csv',index=False)
ids=primary.groupby(['symbol','isin'],dropna=False).agg(first=('date','min'),last=('date','max'),observations=('date','size')).reset_index()
ids.to_csv(R/'security_identity_ranges.csv',index=False)
summary={'duplicate_symbol_days':int(dups.groupby(['symbol','date']).ngroups),'relevant_actions':len(ca),'capital_actions':int(ca.category.isin(['split','bonus','rights','restructuring']).sum()),'large_overnight_moves':len(jumps),'action_categories':ca.category.value_counts().to_dict()}
(R/'action_audit_summary.json').write_text(json.dumps(summary,indent=2))
print(json.dumps(summary))
