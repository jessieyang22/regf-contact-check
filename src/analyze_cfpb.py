"""Summarize the saved CFPB pulls (data/raw/*.json) into results/cfpb_summary.json
and results/cfpb_yearly.csv.

Question: of the debt collection complaints about credit card and payday loan
debt, how many are about contact behavior that a contact-log check can catch
before it happens, and did that change after Reg F took effect on 2021-11-30?

Usage: python src/analyze_cfpb.py
"""
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
OUT = ROOT / "results"

# (issue, sub_issue) pairs a contact log can show, mapped to the checker rule
# that catches them. The newer "Electronic communications" issue (texts and
# emails) sits next to the phone labels. Reg F's 7-in-7 presumption covers
# calls only, so a text cap is a house rule, noted in the README.
CONTROLLABLE = {
    ("Electronic communications", "Frequent or repeated messages"): "FREQ_7IN7 / AFTER_TALK",
    ("Electronic communications", "Contacted before 8am or after 9pm"): "TIME_8_TO_9",
    ("Electronic communications", "You told them to stop contacting you, but they keep trying"): "OPTED_OUT / AFTER_CEASE",
    ("Communication tactics", "Frequent or repeated calls"): "FREQ_7IN7 / AFTER_TALK",
    ("Communication tactics", "Frequent or repeated messages"): "FREQ_7IN7 / AFTER_TALK",
    ("Communication tactics", "Called before 8am or after 9pm"): "TIME_8_TO_9",
    ("Communication tactics", "Contacted before 8am or after 9pm"): "TIME_8_TO_9",
    ("Communication tactics", "You told them to stop contacting you, but they keep trying"): "OPTED_OUT / AFTER_CEASE",
    ("Threatened to contact someone or share information improperly", "Contacted you after you asked them to stop"): "OPTED_OUT / AFTER_CEASE",
    ("Written notification about debt", "Didn't receive notice of right to dispute"): "VALIDATION_LATE",
}
GROUP = {
    "FREQ_7IN7 / AFTER_TALK": "too many calls or texts",
    "TIME_8_TO_9": "contact before 8 a.m. or after 9 p.m.",
    "OPTED_OUT / AFTER_CEASE": "kept contacting after a stop request",
    "VALIDATION_LATE": "no notice of right to dispute",
}
PERIODS = {
    "pre_regf_24m": ("2019-12", "2021-11"),
    "post_regf_24m": ("2021-12", "2023-11"),
    "latest_12m": ("2025-12", "2026-11"),
}


def load():
    recs = [json.loads(p.read_text()) for p in sorted(RAW.glob("*.json"))]
    return {r["month"]: r for r in recs}


def tally(recs):
    total = sum(r["total"] for r in recs)
    by_rule = {g: 0 for g in GROUP}
    by_pair = {}
    for r in recs:
        for issue, v in r["issues"].items():
            for sub, n in v["sub_issues"].items():
                rule = CONTROLLABLE.get((issue, sub))
                if rule:
                    by_rule[rule] += n
                    key = f"{issue} / {sub}"
                    by_pair[key] = by_pair.get(key, 0) + n
    ctrl = sum(by_rule.values())
    freq = by_rule["FREQ_7IN7 / AFTER_TALK"]
    freq_elec = by_pair.get("Electronic communications / Frequent or repeated messages", 0)
    comm = sum(r["issues"].get("Communication tactics", {}).get("count", 0) for r in recs)
    relief = sum(r["company_response"].get("Closed with monetary relief", 0) +
                 r["company_response"].get("Closed with non-monetary relief", 0) for r in recs)
    return {
        "months": len(recs),
        "complaints": total,
        "controllable": ctrl,
        "controllable_pct": round(100 * ctrl / total, 1) if total else None,
        "communication_tactics_pct": round(100 * comm / total, 1) if total else None,
        "by_rule": {GROUP[k]: {"count": v, "pct": round(100 * v / total, 1) if total else None} for k, v in by_rule.items()},
        "by_sub_issue": dict(sorted(by_pair.items(), key=lambda kv: -kv[1])),
        "frequency_from_texts_emails": freq_elec,
        "frequency_from_texts_emails_pct": round(100 * freq_elec / freq, 1) if freq else None,
        "closed_with_relief_pct": round(100 * relief / total, 1) if total else None,
    }


def main():
    data = load()
    months = sorted(data)
    # Taxonomy check: every sub-issue label seen, so a renamed label can't hide.
    labels = sorted({(i, s) for r in data.values() for i, v in r["issues"].items() for s in v["sub_issues"]})
    summary = {
        "source": "CFPB Consumer Complaint Database public API, product = Debt collection, "
                  "sub-product in (Credit card debt, Payday loan debt)",
        "first_month": months[0], "last_month": months[-1],
        "periods": {},
        "yearly": {},
        "labels_seen": [f"{i} / {s}" for i, s in labels],
    }
    for name, (a, b) in PERIODS.items():
        summary["periods"][name] = {"from": a, "to": b, **tally([data[m] for m in months if a <= m <= b])}
    for y in sorted({m[:4] for m in months}):
        summary["yearly"][y] = tally([data[m] for m in months if m.startswith(y)])
    pre, post, late = (summary["periods"][k] for k in PERIODS)
    calls = "too many calls or texts"
    summary["headline"] = {
        "latest_12m_complaints": late["complaints"],
        "latest_12m_controllable_pct": late["controllable_pct"],
        "pre_regf_calls_pct": pre["by_rule"][calls]["pct"],
        "post_regf_calls_pct": post["by_rule"][calls]["pct"],
        "latest_12m_calls_pct": late["by_rule"][calls]["pct"],
        "latest_12m_frequency_texts_emails_pct": late["frequency_from_texts_emails_pct"],
        "pre_regf_controllable_pct": pre["controllable_pct"],
        "post_regf_controllable_pct": post["controllable_pct"],
    }
    OUT.mkdir(exist_ok=True)
    (OUT / "cfpb_summary.json").write_text(json.dumps(summary, indent=1))
    with open(OUT / "cfpb_yearly.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["year", "months", "complaints", "controllable", "controllable_pct"] +
                   [f"{g}_{m}" for g in GROUP.values() for m in ("count", "pct")])
        for y, t in summary["yearly"].items():
            w.writerow([y, t["months"], t["complaints"], t["controllable"], t["controllable_pct"]] +
                       [t["by_rule"][g][m] for g in GROUP.values() for m in ("count", "pct")])
    print(json.dumps(summary["headline"], indent=1))
    for y, t in summary["yearly"].items():
        print(y, t["months"], t["complaints"], t["controllable_pct"], {k: v["pct"] for k, v in t["by_rule"].items()})


if __name__ == "__main__":
    main()
