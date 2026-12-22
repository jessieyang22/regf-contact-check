import sys
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from regf_check import add_business_days, check, federal_holidays, next_allowed_call, parse_rows  # noqa: E402

NY = "America/New_York"


def r(ts, channel="call", direction="out", outcome="no_answer", kind="contact", tz=NY, acct="A1"):
    return {"account_id": acct, "ts_utc": ts, "channel": channel, "direction": direction,
            "outcome": outcome, "kind": kind, "tz": tz}


def rules(rows):
    return [v.rule for v in check(parse_rows(rows))]


def test_eighth_call_in_seven_days_is_flagged():
    rows = [r(f"2026-03-1{d}T15:00:00") for d in range(0, 7)] + [r("2026-03-16T18:00:00")]
    assert rules(rows) == ["FREQ_7IN7"]
    # seven calls is fine
    assert rules(rows[:7]) == []


def test_not_connected_calls_do_not_count():
    rows = [r(f"2026-03-1{d}T15:00:00") for d in range(0, 7)] + [r("2026-03-16T18:00:00", outcome="not_connected")]
    assert rules(rows) == []


def test_window_rolls():
    # 4 calls on day 1, 4 calls on day 8: never 8 in any 7 consecutive days
    rows = [r(f"2026-03-02T1{h}:00:00") for h in range(4, 8)] + [r(f"2026-03-09T1{h}:00:00") for h in range(4, 8)]
    assert "FREQ_7IN7" not in rules(rows)


def test_call_after_conversation():
    rows = [r("2026-03-02T15:00:00", outcome="talked"), r("2026-03-08T15:00:00")]
    assert rules(rows) == ["AFTER_TALK"]
    # day 8 after the conversation is allowed
    rows = [r("2026-03-02T15:00:00", outcome="talked"), r("2026-03-09T15:00:00")]
    assert rules(rows) == []


def test_inbound_conversation_counts():
    rows = [r("2026-03-02T15:00:00", direction="in", outcome="talked"), r("2026-03-03T15:00:00")]
    assert rules(rows) == ["AFTER_TALK"]


def test_time_window_uses_every_zone():
    # 9:30 a.m. Eastern is 6:30 a.m. Pacific
    assert rules([r("2026-03-02T14:30:00", tz=NY)]) == []
    assert rules([r("2026-03-02T14:30:00", tz=f"{NY}|America/Los_Angeles")]) == ["TIME_8_TO_9"]
    # 9:30 p.m. Eastern text
    assert rules([r("2026-03-03T02:30:00", channel="sms", outcome="delivered")]) == ["TIME_8_TO_9"]
    # letters have no time rule
    assert rules([r("2026-03-03T02:30:00", channel="letter", outcome="delivered"),
                  r("2026-03-03T02:30:00", channel="letter", outcome="delivered", kind="validation_notice")]) == []


def test_dst_is_handled():
    # 12:30 UTC on 2026-03-09 is 8:30 a.m. EDT (after the March 8 switch), fine
    assert rules([r("2026-03-09T12:30:00")]) == []
    # same UTC time on 2026-03-06 is 7:30 a.m. EST, too early
    assert rules([r("2026-03-06T12:30:00")]) == ["TIME_8_TO_9"]


def test_opt_out_is_per_channel():
    rows = [r("2026-03-02T15:00:00", channel="sms", outcome="delivered"),
            r("2026-03-02T15:05:00", channel="sms", direction="in", outcome="delivered", kind="opt_out"),
            r("2026-03-03T15:00:00", channel="sms", outcome="delivered"),
            r("2026-03-03T16:00:00", channel="email", outcome="delivered")]
    vs = check(parse_rows(rows))
    assert [(v.rule, v.row) for v in vs if v.rule == "OPTED_OUT"] == [("OPTED_OUT", 4)]


def test_cease_blocks_electronic_contact():
    rows = [r("2026-03-02T15:00:00", channel="letter", direction="in", outcome="delivered", kind="cease"),
            r("2026-03-03T15:00:00"),
            r("2026-03-03T15:00:00", channel="letter", outcome="delivered")]
    assert rules(rows).count("AFTER_CEASE") == 1


def test_validation_notice_deadline_skips_weekends_and_holidays():
    assert date(2026, 1, 19) in federal_holidays(2026)  # MLK Day
    assert date(2026, 7, 3) in federal_holidays(2026)   # July 4 falls on Saturday
    # Thursday 2026-01-15 + 5 business days skips the weekend and MLK Day
    assert add_business_days(date(2026, 1, 15), 5) == date(2026, 1, 23)
    first = r("2026-01-15T15:00:00", outcome="talked")
    late = r("2026-01-26T15:00:00", channel="letter", outcome="delivered", kind="validation_notice")
    ontime = r("2026-01-23T15:00:00", channel="letter", outcome="delivered", kind="validation_notice")
    assert "VALIDATION_LATE" in rules([first, late])
    assert "VALIDATION_LATE" not in rules([first, ontime])


def test_scheduler_returns_a_clean_slot():
    rows = [r("2026-03-02T18:00:00", outcome="talked", tz=f"{NY}|America/Los_Angeles")]
    evts = parse_rows(rows)
    nxt = next_allowed_call(evts, datetime(2026, 3, 3, 12, 0, tzinfo=timezone.utc))
    # blocked through 2026-03-08 by the conversation, then must wait for 8 a.m. Pacific
    assert nxt == datetime(2026, 3, 9, 15, 0, tzinfo=timezone.utc)
    probe = r(nxt.strftime("%Y-%m-%dT%H:%M:%S"), tz=f"{NY}|America/Los_Angeles")
    probe["kind"] = "contact"
    assert [v for v in check(parse_rows(rows + [probe])) if v.rule != "VALIDATION_LATE"] == []


def test_scheduler_stops_after_cease():
    evts = parse_rows([r("2026-03-02T15:00:00", channel="letter", direction="in", outcome="delivered", kind="cease")])
    assert next_allowed_call(evts, datetime(2026, 3, 3, 15, 0, tzinfo=timezone.utc)) is None


def test_text_cap_is_off_by_default_and_counts_texts_and_emails():
    rows = [r(f"2026-03-0{d}T15:00:00", channel="sms", outcome="delivered") for d in range(2, 7)]
    rows += [r("2026-03-06T16:00:00", channel="email", outcome="delivered")]
    assert "TEXT_CAP" not in rules(rows)
    vs = check(parse_rows(rows), max_texts=5)
    assert [v.rule for v in vs if v.rule == "TEXT_CAP"] == ["TEXT_CAP"]
