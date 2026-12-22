"""Reg F contact-log checker.

Reads a CSV of servicing and collections touches and flags the contact
patterns that Regulation F (12 CFR part 1006) and the FDCPA make risky for a
debt collector. It is a screening tool, not legal advice.

CSV columns
  account_id  one row per debt
  ts_utc      ISO 8601 timestamp in UTC, e.g. 2026-03-02T14:05:00
  channel     call | sms | email | letter
  direction   out | in
  outcome     talked | voicemail | no_answer | not_connected | delivered
  kind        contact | validation_notice | opt_out | cease
  tz          consumer time zone(s), IANA names joined by "|"
              (list every zone you have reason to think they are in)

Rules checked (section numbers are 12 CFR 1006)
  FREQ_7IN7        more than 7 outbound calls placed in 7 consecutive days
                   (1006.14(b)(2)(i)(A)). Calls that never connected to the
                   network are excluded, per 1006.14(b)(3)(i).
  AFTER_TALK       an outbound call within 7 days after a phone conversation
                   about the debt, the conversation day being day 1
                   (1006.14(b)(2)(i)(B)).
  TIME_8_TO_9      an outbound call, text, or email sent before 8 a.m. or
                   after 9 p.m. in any of the consumer's possible time zones
                   (1006.6(b)(1)(i) and the official interpretation for
                   unknown or multiple locations).
  OPTED_OUT        an outbound message on a channel after the consumer opted
                   out of that channel (1006.6(e)).
  AFTER_CEASE      an outbound call, text, or email after a cease request
                   (1006.6(c)). Letters are left for human review because
                   some notices are still allowed.
  VALIDATION_LATE  no validation notice in the initial communication or within
                   5 days after it, not counting Saturdays, Sundays, and
                   federal holidays (1006.34(a)(1)).
  TEXT_CAP         optional house rule, off by default. More than N outbound
                   texts plus emails in 7 consecutive days. Reg F sets no
                   number for texts or emails, only the general harassment
                   standard in 1006.14(a), so the cap is the lender's choice.

Usage: python src/regf_check.py contacts.csv [--out violations.csv]
"""
import argparse
import csv
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

RULES = ["FREQ_7IN7", "AFTER_TALK", "TIME_8_TO_9", "OPTED_OUT", "AFTER_CEASE", "VALIDATION_LATE", "TEXT_CAP"]
ELECTRONIC = {"call", "sms", "email"}


@dataclass
class Event:
    row: int
    account_id: str
    ts: datetime  # aware, UTC
    channel: str
    direction: str
    outcome: str
    kind: str
    tzs: list

    def local(self, tz=None):
        return self.ts.astimezone(ZoneInfo(tz or self.tzs[0]))


@dataclass
class Violation:
    rule: str
    account_id: str
    row: int
    ts_utc: str
    detail: str


def parse_rows(rows):
    events = []
    for i, r in enumerate(rows, start=2):  # row 1 is the header
        ts = datetime.fromisoformat(r["ts_utc"].replace("Z", ""))
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=ZoneInfo("UTC"))
        tzs = [t.strip() for t in (r.get("tz") or "America/New_York").split("|") if t.strip()]
        events.append(Event(i, r["account_id"], ts, r["channel"].strip().lower(),
                            r["direction"].strip().lower(), (r.get("outcome") or "").strip().lower(),
                            (r.get("kind") or "contact").strip().lower(), tzs))
    events.sort(key=lambda e: (e.account_id, e.ts, e.row))
    return events


def load_csv(path):
    with open(path, newline="") as f:
        return parse_rows(list(csv.DictReader(f)))


# ---------- federal holidays (5 U.S.C. 6103), with weekend observance ----------
def _nth_weekday(year, month, weekday, n):
    d = date(year, month, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def _last_weekday(year, month, weekday):
    d = date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def _observed(d):
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


def federal_holidays(year):
    fixed = [date(year, 1, 1), date(year, 6, 19), date(year, 7, 4), date(year, 11, 11), date(year, 12, 25)]
    days = {_observed(d) for d in fixed}
    days |= {
        _nth_weekday(year, 1, 0, 3),   # MLK Day
        _nth_weekday(year, 2, 0, 3),   # Washington's Birthday
        _last_weekday(year, 5, 0),     # Memorial Day
        _nth_weekday(year, 9, 0, 1),   # Labor Day
        _nth_weekday(year, 10, 0, 2),  # Columbus Day
        _nth_weekday(year, 11, 3, 4),  # Thanksgiving
    }
    return days


def add_business_days(d, n):
    while n > 0:
        d += timedelta(days=1)
        if d.weekday() < 5 and d not in federal_holidays(d.year):
            n -= 1
    return d


def in_window(ts, tzs):
    """True if `ts` falls between 8 a.m. and 9 p.m. in every zone in `tzs`."""
    for tz in tzs:
        lt = ts.astimezone(ZoneInfo(tz)).time()
        if lt < time(8, 0) or lt > time(21, 0):
            return False
    return True


# ---------- rules ----------
def check_account(evts, as_of=None, max_calls=7, max_texts=None):
    out = []
    acct = evts[0].account_id
    v = lambda rule, e, detail: out.append(Violation(rule, acct, e.row, e.ts.isoformat(), detail))

    placed = [e for e in evts if e.channel == "call" and e.direction == "out" and e.outcome != "not_connected"]

    # FREQ_7IN7: count calls by local date, check every 7-day window ending on a call day.
    for e in placed:
        d = e.local().date()
        window = [c for c in placed if d - timedelta(days=6) <= c.local().date() <= d and c.ts <= e.ts]
        if len(window) > max_calls:
            v("FREQ_7IN7", e, f"call #{len(window)} in the 7 days ending {d}")

    # TEXT_CAP: optional house limit on texts plus emails.
    if max_texts is not None:
        msgs = [e for e in evts if e.channel in ("sms", "email") and e.direction == "out" and e.kind == "contact"]
        for e in msgs:
            d = e.local().date()
            n = sum(1 for c in msgs if d - timedelta(days=6) <= c.local().date() <= d and c.ts <= e.ts)
            if n > max_texts:
                v("TEXT_CAP", e, f"message #{n} in the 7 days ending {d}, cap {max_texts}")

    # AFTER_TALK: conversation day is day 1 of the 7-day period.
    talks = [e for e in evts if e.channel == "call" and e.outcome == "talked"]
    for e in placed:
        for t in talks:
            td = t.local().date()
            if t.ts < e.ts and td <= e.local().date() <= td + timedelta(days=6):
                v("AFTER_TALK", e, f"call within 7 days of a conversation on {td}")
                break

    # TIME_8_TO_9: check every possible zone.
    for e in evts:
        if e.direction != "out" or e.channel not in ELECTRONIC or e.kind != "contact":
            continue
        for tz in e.tzs:
            lt = e.local(tz).time()
            if lt < time(8, 0) or lt > time(21, 0):
                v("TIME_8_TO_9", e, f"{e.channel} at {lt:%H:%M} in {tz}")
                break

    # OPTED_OUT and AFTER_CEASE.
    opted, ceased = {}, None
    for e in evts:
        if e.kind == "opt_out" and e.direction == "in":
            opted.setdefault(e.channel, e.ts)
            continue
        if e.kind == "cease" and e.direction == "in":
            ceased = ceased or e.ts
            continue
        if e.direction != "out" or e.kind != "contact":
            continue
        if e.channel in opted and e.ts > opted[e.channel]:
            v("OPTED_OUT", e, f"{e.channel} after opt-out on {opted[e.channel]:%Y-%m-%d}")
        if ceased and e.ts > ceased and e.channel in ELECTRONIC:
            v("AFTER_CEASE", e, f"{e.channel} after cease request on {ceased:%Y-%m-%d}")

    # VALIDATION_LATE: initial communication = first outbound message that reached the consumer.
    reached = [e for e in evts if e.direction == "out" and e.kind == "contact" and
               (e.outcome in ("talked", "delivered") or e.channel == "letter")]
    notices = [e for e in evts if e.kind == "validation_notice" and e.direction == "out"]
    if reached:
        first = reached[0]
        deadline = add_business_days(first.local().date(), 5)
        ok = [n for n in notices if n.local().date() <= deadline]
        end = as_of or max(e.local().date() for e in evts)
        if not ok and end > deadline:
            v("VALIDATION_LATE", first, f"initial communication {first.local().date()}, no notice by {deadline}")
    return out


def check(events, as_of=None, max_calls=7, max_texts=None):
    by_acct = defaultdict(list)
    for e in events:
        by_acct[e.account_id].append(e)
    out = []
    for acct in sorted(by_acct):
        out.extend(check_account(by_acct[acct], as_of=as_of, max_calls=max_calls, max_texts=max_texts))
    return out


def next_allowed_call(evts, now, max_calls=7):
    """Earliest UTC time at or after `now` when one more outbound call to this
    account clears FREQ_7IN7, AFTER_TALK, TIME_8_TO_9, OPTED_OUT, and AFTER_CEASE.
    Returns None if calls are blocked for good (opt-out of calls or cease) or
    nothing opens up within 30 days."""
    if any(e.direction == "in" and (e.kind == "cease" or (e.kind == "opt_out" and e.channel == "call")) for e in evts):
        return None
    tzs = evts[0].tzs if evts else ["America/New_York"]
    home = ZoneInfo(tzs[0])
    placed = [e for e in evts if e.channel == "call" and e.direction == "out" and e.outcome != "not_connected"]
    talks = [e for e in evts if e.channel == "call" and e.outcome == "talked"]
    t = now.replace(second=0, microsecond=0)
    limit = now + timedelta(days=30)
    while t <= limit:
        d = t.astimezone(home).date()
        blocked_until = None
        # AFTER_TALK: blocked until local midnight starting day 8 after the latest conversation.
        for c in talks:
            td = c.local().date()
            if c.ts < t and td <= d <= td + timedelta(days=6):
                cand = datetime.combine(td + timedelta(days=7), time(0, 0), home)
                blocked_until = max(blocked_until or cand, cand)
        if blocked_until is None:
            n = sum(1 for c in placed if c.ts <= t and d - timedelta(days=6) <= c.local().date() <= d)
            if n >= max_calls:
                blocked_until = datetime.combine(d + timedelta(days=1), time(0, 0), home)
        if blocked_until is not None:
            t = blocked_until.astimezone(t.tzinfo)
            continue
        if in_window(t, tzs):
            return t
        t += timedelta(minutes=15)
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("--out")
    ap.add_argument("--max-calls", type=int, default=7, help="stricter state or house limit, e.g. 2")
    ap.add_argument("--max-texts", type=int, default=None, help="house cap on texts plus emails per 7 days")
    a = ap.parse_args()
    events = load_csv(a.csv)
    vs = check(events, max_calls=a.max_calls, max_texts=a.max_texts)
    counts = defaultdict(int)
    for x in vs:
        counts[x.rule] += 1
    accts = {e.account_id for e in events}
    print(f"{len(events)} events, {len(accts)} accounts, {len(vs)} flags")
    for r in RULES:
        print(f"  {r:16s} {counts[r]}")
    if a.out:
        with open(a.out, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["rule", "account_id", "row", "ts_utc", "detail"])
            for x in vs:
                w.writerow([x.rule, x.account_id, x.row, x.ts_utc, x.detail])


if __name__ == "__main__":
    main()
