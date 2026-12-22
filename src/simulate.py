"""Synthetic sample run. Builds a 30-day contact log for 200 made-up accounts
under two dialing policies and runs the checker on both.

  naive     dial at 9 a.m., 1 p.m., and 6 p.m. Eastern on weekdays, text daily
            at 8:30 a.m. Eastern, ignore opt-outs
  scheduled ask next_allowed_call() before each dial attempt, skip texts
            after an SMS opt-out, stop after a cease request

Everything here is synthetic. The rates come from assumptions written below,
not from any lender's data.

Usage: python src/simulate.py   (writes data/sample_*.csv and results/sample_run.json)
"""
import csv
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from regf_check import RULES, check, in_window, load_csv, next_allowed_call, parse_rows

EASTERN = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parent.parent
SEED = 7
N_ACCOUNTS = 200
DAYS = 30
START = datetime(2026, 3, 2, tzinfo=timezone.utc)  # a Monday
ZONES = [("America/New_York", 0.47), ("America/Chicago", 0.29), ("America/Denver", 0.07),
         ("America/Los_Angeles", 0.17)]  # rough US population shares by zone
P_ANSWER = 0.12     # assumed right-party contact rate per dial
P_SMS_STOP = 0.03   # assumed chance per text that the borrower replies STOP
P_CEASE = 0.01      # assumed chance per conversation that the borrower sends a cease request
ET_HOURS = [9, 13, 18]


def pick_zone(rng):
    x, acc = rng.random(), 0
    for z, p in ZONES:
        acc += p
        if x < acc:
            return z
    return ZONES[-1][0]


def et(day, hour, minute=0):
    """UTC time for a wall-clock Eastern time on day `day` of the run."""
    d = (START + timedelta(days=day)).date()
    return datetime(d.year, d.month, d.day, hour, minute, tzinfo=EASTERN).astimezone(timezone.utc)


def row(acct, ts, channel, direction, outcome, kind, tz):
    return {"account_id": acct, "ts_utc": ts.strftime("%Y-%m-%dT%H:%M:%S"), "channel": channel,
            "direction": direction, "outcome": outcome, "kind": kind, "tz": tz}


def simulate(policy, seed=SEED):
    rng = random.Random(seed)
    rows = []
    for i in range(N_ACCOUNTS):
        acct, tz = f"A{i:04d}", pick_zone(rng)
        acct_rows, sms_off, ceased = [], False, False
        # Both policies mail the validation notice with the first letter on day 0.
        acct_rows.append(row(acct, et(0, 10), "letter", "out", "delivered", "contact", tz))
        acct_rows.append(row(acct, et(0, 10), "letter", "out", "delivered", "validation_notice", tz))
        for day in range(DAYS):
            wk = (START + timedelta(days=day)).weekday()
            if wk >= 5:
                continue
            # text first
            if not (policy == "scheduled" and (sms_off or ceased)):
                ts = et(day, 8, 30)
                while policy == "scheduled" and not in_window(ts, [tz]):
                    ts += timedelta(minutes=15)
                acct_rows.append(row(acct, ts, "sms", "out", "delivered", "contact", tz))
                if not sms_off and rng.random() < P_SMS_STOP:
                    sms_off = True
                    acct_rows.append(row(acct, ts + timedelta(minutes=3), "sms", "in", "delivered", "opt_out", tz))
            for h in ET_HOURS:
                ts = et(day, h)
                if policy == "scheduled":
                    if ceased:
                        break
                    nxt = next_allowed_call(parse_rows(acct_rows), ts)
                    if nxt is None or nxt.date() != ts.date() or nxt - ts > timedelta(hours=4):
                        continue
                    ts = nxt
                talked = rng.random() < P_ANSWER
                acct_rows.append(row(acct, ts, "call", "out", "talked" if talked else "no_answer", "contact", tz))
                if talked and not ceased and rng.random() < P_CEASE:
                    ceased = True
                    acct_rows.append(row(acct, ts + timedelta(days=1), "letter", "in", "delivered", "cease", tz))
        rows.extend(acct_rows)
    return rows


def write(rows, path):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def main():
    result = {"seed": SEED, "accounts": N_ACCOUNTS, "days": DAYS, "policies": {}}
    for policy in ["naive", "scheduled"]:
        path = ROOT / "data" / f"sample_{policy}.csv"
        write(simulate(policy), path)
        events = load_csv(path)
        vs = check(events)
        outbound_calls = sum(1 for e in events if e.channel == "call" and e.direction == "out")
        counts = {r: sum(1 for v in vs if v.rule == r) for r in RULES}
        flagged_accts = len({v.account_id for v in vs})
        result["policies"][policy] = {
            "events": len(events), "outbound_calls": outbound_calls,
            "right_party_contacts": sum(1 for e in events if e.outcome == "talked"),
            "flags": len(vs), "flags_by_rule": counts, "accounts_flagged": flagged_accts,
        }
        print(policy, result["policies"][policy])
    (ROOT / "results" / "sample_run.json").write_text(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
