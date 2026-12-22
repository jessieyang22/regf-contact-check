# regf-contact-check

A contact-log checker for consumer loan collections. Give it a CSV of calls, texts, emails, and letters, and it flags the contact patterns that Regulation F makes risky. Contacts too often, outside 8 a.m. to 9 p.m., after a stop request, or with no validation notice in time all get flagged. It also has a scheduler that returns the next time an account can be called without tripping any of those rules.

I paired it with a pull of CFPB complaint data to see how many real collection complaints are about things a log check like this can catch.

## Why Finosu

[Finosu](https://www.finosu.com) (YC S24, New York) is an AI-native servicer for consumer lenders. Per its site, it runs borrower outreach by voice, SMS, email, chat, and mail, with payments, hardship plans, and compliance and QA built in. It covers personal installment loans, lines of credit, BNPL, credit cards, and rent-to-own. The site lists consent, contact timing, contact frequency, and opt-outs as controls, and says onboarding starts with a CSV upload. Sources: [finosu.com](https://www.finosu.com), [YC profile](https://www.ycombinator.com/companies/finosu), [YC launch post](https://www.ycombinator.com/launches/LcO-finosu-automated-compliance-for-consumer-lending).

This repo is a small open version of that kind of check, built only from public rules and public data. It is not based on anything from Finosu's product.

## Headline

CFPB debt collection complaints where the debt was credit card or payday loan debt, December 2025 to November 2026.

- 39,354 complaints. 5,920 of them, or 15.0%, were about contact behavior a contact log shows.
- By type, 6.6% were about too many calls or texts, 3.5% about contact after a stop request, 4.2% about no notice of the right to dispute, and 0.6% about contact before 8 a.m. or after 9 p.m.
- Texts and emails are a growing share. The CFPB added an "Electronic communications" label in August 2023. Over the last 12 months, 37.1% of the too-many-contacts complaints carried that label. Reg F's 7-calls-in-7-days line covers calls only, so a text cap has to be a house rule. The checker has one (`--max-texts`).
- Reg F took effect November 30, 2021. In the 24 months before, too-many-calls complaints were 3.9% of these complaints. In the 24 months after, they were 5.4%, and the controllable share went from 10.4% to 14.4%. Shares moved a lot with identity-theft filings in 2020 and 2021, so this is no clean before-and-after test of the rule.

## Results

Yearly view (`results/cfpb_yearly.csv`, 2026 is January to November).

| Year | Complaints | Controllable share | Too many calls or texts | Stop request ignored | No dispute notice | Before 8 a.m. or after 9 p.m. |
|---|---|---|---|---|---|---|
| 2018 | 12,482 | 17.9% | 8.8% | 4.5% | 4.2% | 0.5% |
| 2019 | 12,063 | 18.0% | 8.6% | 4.3% | 4.3% | 0.8% |
| 2020 | 14,788 | 11.8% | 4.8% | 2.9% | 3.5% | 0.6% |
| 2021 | 20,766 | 9.0% | 3.1% | 2.2% | 3.6% | 0.2% |
| 2022 | 15,341 | 15.3% | 4.9% | 2.9% | 7.2% | 0.3% |
| 2023 | 17,038 | 14.1% | 6.1% | 3.2% | 4.3% | 0.5% |
| 2024 | 28,848 | 21.0% | 5.6% | 3.3% | 11.6% | 0.5% |
| 2025 | 41,387 | 16.7% | 6.3% | 3.5% | 6.2% | 0.6% |
| 2026 | 35,877 | 15.0% | 6.5% | 3.5% | 4.3% | 0.6% |

Synthetic sample run (`results/sample_run.json`). 200 made-up accounts over 30 days, with an assumed 12% answer rate per dial.

- A naive dialer (9 a.m., 1 p.m., and 6 p.m. Eastern every weekday, plus a daily 8:30 a.m. Eastern text) placed 13,200 calls and got 26,364 flags. Every account was flagged.
- The same accounts run through `next_allowed_call()` got 4,358 calls and 0 flags.
- Right-party contacts fell from 1,587 to 521. That gap is the real cost of the rules. Better timing per account is where a servicer earns it back. The rates here come from my assumptions, not lender data.

## What the checker flags

| Rule | What it catches | Reg F section |
|---|---|---|
| FREQ_7IN7 | an 8th call in 7 consecutive days on one debt (calls that never connected don't count) | 1006.14(b)(2)(i)(A), (b)(3) |
| AFTER_TALK | a call within 7 days after a phone conversation, the conversation day being day 1 | 1006.14(b)(2)(i)(B) |
| TIME_8_TO_9 | a call, text, or email before 8 a.m. or after 9 p.m. in any zone the consumer might be in | 1006.6(b)(1)(i) |
| OPTED_OUT | a message on a channel the consumer opted out of | 1006.6(e) |
| AFTER_CEASE | a call, text, or email after a cease request (letters go to review) | 1006.6(c) |
| VALIDATION_LATE | no validation notice within 5 days of the initial communication, skipping weekends and federal holidays | 1006.34(a)(1) |
| TEXT_CAP | optional house cap on texts plus emails per 7 days | none, house rule |

Input columns are `account_id, ts_utc, channel, direction, outcome, kind, tz`. The docstring in `src/regf_check.py` spells them out. `tz` can list several zones (for example `America/New_York|America/Los_Angeles`) when the area code and address disagree, and the time rule then checks all of them.

## How to run

```
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh                                            # fetch, analyze, simulate, test
python3 src/regf_check.py data/sample_naive.csv --out flags.csv
python3 src/regf_check.py my_log.csv --max-calls 2 --max-texts 5
```

`src/fetch_cfpb.py` calls the public [CFPB complaint API](https://cfpb.github.io/api/ccdb/) once per month from January 2018 to November 2026 and saves only aggregate counts to `data/raw/`. No company names are stored. Python 3.9+ with no packages beyond pytest.

`tests/test_readme_numbers.py` fails if any headline number above stops matching `results/`.

## Limits

- CFPB complaints are unverified consumer reports. They are a signal of where friction is, not a measure of violations.
- The scope is credit card and payday loan debt only. Installment loans, BNPL, and rent-to-own often land under "Other debt" or "I do not know," which also hold medical, utility, and other debts, so I left them out.
- Reg F applies to third-party debt collectors. First-party servicers collecting their own loans are often outside it, though many states and lenders hold themselves to the same lines, and some states set stricter ones (`--max-calls`).
- The checker leaves out the exceptions for calls the consumer asked for or consented to within the past 7 days, and it does not judge message content. It is a screen for human review, not legal advice.
- Federal holidays follow 5 U.S.C. 6103 with weekend observance.
