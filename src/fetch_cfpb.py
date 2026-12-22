"""Pull aggregate debt collection complaint counts from the public CFPB
Consumer Complaint Database API and save each raw response.

Scope: debt collection complaints where the debt type is credit card debt or
payday loan debt (the consumer lending products closest to unsecured
installment, line of credit, and card books). Only aggregate counts are kept.
No company-level tables are written.

Usage: python src/fetch_cfpb.py
"""
import json
import subprocess
import time
import urllib.parse
from datetime import date
from pathlib import Path

API = "https://www.consumerfinance.gov/data-research/consumer-complaints/search/api/v1/"
SUBPRODUCTS = ["Credit card debt", "Payday loan debt"]
RAW = Path(__file__).resolve().parent.parent / "data" / "raw"
START = date(2018, 1, 1)
END = date(2026, 11, 30)  # last full month before the pull


def months(start, end):
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        first = date(y, m, 1)
        ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
        last = date.fromordinal(date(ny, nm, 1).toordinal() - 1)
        yield first, last
        y, m = ny, nm


def query(first, last):
    params = [("size", "0"), ("date_received_min", first.isoformat()),
              ("date_received_max", last.isoformat())]
    params += [("product", f"Debt collection\u2022{s}") for s in SUBPRODUCTS]
    url = API + "?" + urllib.parse.urlencode(params)
    # The CFPB edge rejects Python's default client, so use curl.
    for attempt in range(4):
        try:
            out = subprocess.run(["curl", "-s", "-f", "-m", "120", url],
                                 capture_output=True, check=True).stdout
            return json.loads(out)
        except Exception:
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"failed {url}")


def slim(resp):
    """Keep only aggregate counts. Drops the company aggregation on purpose."""
    a = resp["aggregations"]
    issues = {}
    for b in a["issue"]["issue"]["buckets"]:
        issues[b["key"]] = {
            "count": b["doc_count"],
            "sub_issues": {s["key"]: s["doc_count"] for s in b.get("sub_issue.raw", {}).get("buckets", [])},
        }
    return {
        "total": resp["hits"]["total"]["value"],
        "issues": issues,
        "timely": {b["key"]: b["doc_count"] for b in a["timely"]["timely"]["buckets"]},
        "company_response": {b["key"]: b["doc_count"] for b in a["company_response"]["company_response"]["buckets"]},
        "submitted_via": {b["key"]: b["doc_count"] for b in a["submitted_via"]["submitted_via"]["buckets"]},
    }


def main():
    RAW.mkdir(parents=True, exist_ok=True)
    for first, last in months(START, END):
        out = RAW / f"{first:%Y-%m}.json"
        if out.exists():
            continue
        resp = query(first, last)
        rec = {"month": f"{first:%Y-%m}", "subproducts": SUBPRODUCTS, "source": API, **slim(resp)}
        out.write_text(json.dumps(rec, indent=1, sort_keys=True))
        print(rec["month"], rec["total"], flush=True)
        time.sleep(1)


if __name__ == "__main__":
    main()
