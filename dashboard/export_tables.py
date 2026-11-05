"""Flatten the G1 dashboard JSON into CSV tables for the artifact (values copied, never computed)."""
import csv, json, sys
from pathlib import Path

SRC = Path(sys.argv[1])
OUT = Path(sys.argv[2])
OUT.mkdir(parents=True, exist_ok=False)
d = json.loads(SRC.read_text(encoding="utf-8"))
G1 = SRC.as_posix()


def write(name, cols, rows):
    with open(OUT / f"{name}.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow(r)
    print(name, len(rows))


def v(x):
    return x["value"]


o = d["overview"]["bam_cash_2022_2026"]
win = d["overview"]["window"]
labels = {
    "net_cagr": "Net CAGR", "gross_cagr": "Gross CAGR", "max_drawdown": "Max drawdown",
    "final_wealth": "End value", "review_decisions": "Reviews", "cash_review_decisions": "Cash reviews",
    "cash_intervals": "Cash intervals", "cash_sessions": "Sessions in cash", "total_sessions": "Sessions",
}
rows = [dict(metric=k, label=labels[k], value=v(o[k]), unit=o[k]["unit"], as_of=o[k]["as_of"], source=o[k]["source"]) for k in labels]
rows.append(dict(metric="capital", label="Starting capital", value=v(win["capital"]), unit="rupees", as_of=win["capital"]["as_of"], source=win["capital"]["source"]))
bc = d["overview"]["baseline_check"]["passed"]
rows.append(dict(metric="baseline_check_passed", label="Protected baseline check", value=v(bc), unit="bool", as_of=bc["as_of"], source=bc["source"]))
write("headline", ["metric", "label", "value", "unit", "as_of", "source"], rows)

write("annual", ["year", "net_return", "source"],
      [dict(year=y, net_return=v(x), source=x["source"]) for y, x in o["annual_returns"].items()])

nav = d["nav"]["choices"]["CASH_0"]
write("nav", ["date", "nav", "regime", "source"],
      [dict(date=a, nav=b, regime=c, source=nav["source"]) for a, b, c in zip(nav["date"], nav["nav"], nav["bam_regime"])])

prow = []
for period, key in (("2022-2026", "parking_2022_2026"), ("2016-2020", "parking_2016_2020")):
    for p in d["overview"][key]:
        prow.append(dict(period=period, choice=p["choice"], cagr=v(p["cagr"]), max_drawdown=v(p["max_drawdown"]),
                         final_wealth=v(p["final_wealth"]), source=p["cagr"]["source"].rsplit("/", 1)[0]))
write("parking", ["period", "choice", "cagr", "max_drawdown", "final_wealth", "source"], prow)

singles = ["CASH_0", "LIQUIDCASE", "GILT5YBEES", "LTGILTBEES", "GOLDBEES", "SILVERBEES"]
irows = []
for n, i in enumerate(d["cash_intervals"]["intervals"]):
    r = dict(entry=i["entry"], re_entry=i["re_entry"] or "", open_at_end=i["open_at_end"],
             sessions_in_cash=v(i["sessions_in_cash"]), source=i["sessions_in_cash"]["source"].rsplit("/", 1)[0])
    for s in singles:
        r[s] = v(i["net_parking_return"][s])
    irows.append(r)
write("cash_intervals", ["entry", "re_entry", "open_at_end", "sessions_in_cash"] + singles + ["source"], irows)

t = d["today"]
b = t["breadth"]
lr = t["last_review"]
trows = [
    dict(key="as_of", value=t["as_of"], source=t["state"]["source"].split("#")[0]),
    dict(key="state", value=v(t["state"]), source=t["state"]["source"]),
    dict(key="gate_if_reviewed_today", value=v(t["gate_if_reviewed_today"]), source=t["gate_if_reviewed_today"]["source"]),
    dict(key="breadth", value=v(b["value"]), source=b["value"]["source"]),
    dict(key="gate", value=v(b["gate"]), source=b["gate"]["source"]),
    dict(key="distance_to_gate_pp", value=v(b["distance_to_gate_pp"]), source=b["distance_to_gate_pp"]["source"]),
    dict(key="last_review_signal_date", value=lr["signal_date"], source=lr["decision"]["source"].rsplit("/", 1)[0]),
    dict(key="last_review_execution_date", value=lr["execution_date"], source=lr["decision"]["source"].rsplit("/", 1)[0]),
    dict(key="last_review_decision", value=v(lr["decision"]), source=lr["decision"]["source"]),
    dict(key="last_review_breadth", value=v(lr["breadth"]), source=lr["breadth"]["source"]),
    dict(key="members", value=v(t["universe"]["members"]), source=t["universe"]["members"]["source"]),
    dict(key="breadth_eligible", value=v(t["universe"]["breadth_eligible"]), source=t["universe"]["breadth_eligible"]["source"]),
    dict(key="next_review_date", value=v(t["next_review_date"]) or "unknown", source=t["next_review_date"]["source"]),
    dict(key="holdings_at_close", value=len(v(t["holdings_at_close"])), source=t["holdings_at_close"]["source"]),
]
write("today", ["key", "value", "source"], trows)

clabels = {"close_above_sma20": "Close above 20-day average", "close_above_sma50": "Close above 50-day average",
           "close_above_sma100": "Close above 100-day average", "close_above_sma200": "Close above 200-day average",
           "rsi14_above_50": "RSI(14) above 50", "relative_55_vs_nifty50": "55-day return beats Nifty 50"}
write("breadth_tests", ["test", "label", "share", "source"],
      [dict(test=k, label=clabels[k], share=v(x), source=x["source"]) for k, x in b["components"].items()])

write("candidates", ["rank", "symbol", "source"],
      [dict(rank=n + 1, symbol=s, source=t["candidates"]["source"]) for n, s in enumerate(v(t["candidates"]))])

write("caveats", ["n", "caveat", "source"],
      [dict(n=n + 1, caveat=c, source=f"{G1}#/today/caveats/{n}") for n, c in enumerate(t["caveats"])])

br = d["brief"]
text = v(br["text"]).replace("\r\n", "\n")
disc = d["disclaimer"]
body = text.split(disc)[0]
paras = [p.strip() for p in body.split("\n\n") if p.strip()]
paras = [p for p in paras if not p.startswith("#") and not p.startswith("Agents run ")]
write("brief", ["n", "sentence", "source"], [dict(n=n + 1, sentence=p, source=br["text"]["source"]) for n, p in enumerate(paras)])

u = br["usage_total"]
fc = br["findings_counts"]
brows = [
    dict(key="run_id", value=br["run_id"], source=br["run_status"]["source"]),
    dict(key="status", value=v(br["status"]), source=br["status"]["source"]),
    dict(key="attempts", value=v(br["attempts"]), source=br["attempts"]["source"]),
    dict(key="dry_run", value=v(br["dry_run"]), source=br["dry_run"]["source"]),
    dict(key="verified", value=v(fc["verified"]), source=fc["verified"]["source"]),
    dict(key="rejected", value=v(fc["rejected"]), source=fc["rejected"]["source"]),
    dict(key="pending", value=v(fc["pending"]), source=fc["pending"]["source"]),
    dict(key="cost_usd", value=v(u["cost_usd"]), source=u["cost_usd"]["source"]),
    dict(key="input_tokens", value=v(u["input_tokens"]), source=u["input_tokens"]["source"]),
    dict(key="output_tokens", value=v(u["output_tokens"]), source=u["output_tokens"]["source"]),
]
write("agents_run", ["key", "value", "source"], brows)

write("runs", ["kind", "run_id", "data_version", "as_of", "selected", "dry_run", "git_commit"],
      [dict(kind=r["kind"], run_id=r["run_id"], data_version=r.get("data_version") or "", as_of=r.get("as_of") or "",
            selected=r["selected"], dry_run="" if r.get("dry_run") is None else r["dry_run"], git_commit=r["git_commit"][:7])
       for r in d["runs"]])
