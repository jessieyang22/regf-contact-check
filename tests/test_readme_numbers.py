"""Fails if a headline number in README.md does not match the results files
the code wrote."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text()


def fmt(n):
    return f"{n:,}"


def expected():
    s = json.loads((ROOT / "results" / "cfpb_summary.json").read_text())
    run = json.loads((ROOT / "results" / "sample_run.json").read_text())
    h, p = s["headline"], s["periods"]
    late = p["latest_12m"]
    naive, sched = run["policies"]["naive"], run["policies"]["scheduled"]
    return {
        "latest complaints": fmt(h["latest_12m_complaints"]),
        "latest controllable pct": f"{h['latest_12m_controllable_pct']}%",
        "latest controllable count": fmt(late["controllable"]),
        "pre calls pct": f"{h['pre_regf_calls_pct']}%",
        "post calls pct": f"{h['post_regf_calls_pct']}%",
        "latest calls pct": f"{h['latest_12m_calls_pct']}%",
        "pre controllable pct": f"{h['pre_regf_controllable_pct']}%",
        "post controllable pct": f"{h['post_regf_controllable_pct']}%",
        "latest stop pct": f"{late['by_rule']['kept contacting after a stop request']['pct']}%",
        "latest notice pct": f"{late['by_rule']['no notice of right to dispute']['pct']}%",
        "latest time pct": f"{late['by_rule']['contact before 8 a.m. or after 9 p.m.']['pct']}%",
        "latest texts share": f"{h['latest_12m_frequency_texts_emails_pct']}%",
        "latest calls count rule pct": f"{late['by_rule']['too many calls or texts']['pct']}%",
        "naive flags": fmt(naive["flags"]),
        "naive calls": fmt(naive["outbound_calls"]),
        "sched calls": fmt(sched["outbound_calls"]),
        "sched flags": f"{sched['flags']} flags",
        "naive rpc": fmt(naive["right_party_contacts"]),
        "sched rpc": fmt(sched["right_party_contacts"]),
    }


def test_headline_numbers_match_results():
    missing = {k: v for k, v in expected().items() if v not in README}
    assert not missing, f"README is missing or has stale numbers: {missing}"


def test_readme_has_no_unchecked_percentages_in_headline():
    # Every percentage in the Results headline block must come from the results files.
    block = README.split("## Headline")[1].split("\n## ")[0]
    allowed = set(expected().values())
    found = set(re.findall(r"\d+(?:\.\d+)?%", block))
    assert found <= allowed, f"unchecked numbers in headline: {found - allowed}"


def test_yearly_table_matches_csv():
    import csv
    with open(ROOT / "results" / "cfpb_yearly.csv") as f:
        for r in csv.DictReader(f):
            row = "| {} | {:,} | {}% | {}% | {}% | {}% | {}% |".format(
                r["year"], int(r["complaints"]), r["controllable_pct"], r["too many calls or texts_pct"],
                r["kept contacting after a stop request_pct"], r["no notice of right to dispute_pct"],
                r["contact before 8 a.m. or after 9 p.m._pct"])
            assert row in README, f"yearly row differs from results: {row}"
