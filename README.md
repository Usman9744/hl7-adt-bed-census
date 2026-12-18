# HL7 v2 ADT → Bed Stays → Midnight Ward Census

Hospitals report bed occupancy as the **midnight census**: how many patients are in each ward at 00:00. The source is usually a stream of **HL7 v2 ADT messages** from the patient administration system. This project parses that stream, rebuilds every patient's bed stays, and answers bed-management questions with SQL.

All data is synthetic. No real patient information is used.

## What it shows

| Area | Implementation |
|------|----------------|
| HL7 v2 parsing | Own parser for MSH, EVN, PID and PV1. Handles field, component and segment separators (`\r`, `\n`, `\r\n`), MLLP framing characters and HL7 timestamps |
| ADT events | A01 admit, A02 transfer, A03 discharge, A11 cancel admit |
| Messy interface data | Late messages applied in event order (EVN-2), not arrival order (MSH-7). Resent duplicates removed by MSH-10. Cancelled admissions removed. Impossible events (such as a discharge without an admit) kept in a `rejected_event` table instead of dropped silently |
| Interval logic | Bed stays as time intervals; midnight census with exact boundary rules (admitted at 00:00 counts, discharged at 00:00 does not) |
| SQL | CTEs, window functions (`LEAD`, `ROW_NUMBER`), occupancy against bed capacity |
| Quality | 14 pytest tests, including checks that no bed is double-booked and no ward goes over capacity |
| CI | GitHub Actions runs the tests and the full pipeline on every push |

## Pipeline

```
hl7adt/generate.py        hl7adt/parser.py          hl7adt/stays.py               hl7adt/load.py + sql/
┌───────────────────┐    ┌──────────────────┐    ┌───────────────────────┐    ┌────────────────────────┐
│ Synthetic ADT feed │ →  │ Parse MSH/EVN/   │ →  │ Dedupe, reorder,       │ →  │ SQLite: bed_stay,      │
│ (late, duplicate,  │    │ PID/PV1          │    │ cancel → bed stays →   │    │ census_daily, ward,    │
│ cancelled msgs)    │    │                  │    │ midnight census        │    │ rejected_event → SQL   │
└───────────────────┘    └──────────────────┘    └───────────────────────┘    └────────────────────────┘
```

Example message (segments shown on separate lines):

```
MSH|^~\&|PAS|DEMO_HOSP|BEDMGMT|DEMO_HOSP|20260105083130||ADT^A02^ADT_A01|MSG0000412|P|2.5
EVN|A02|20260105083000
PID|1||MRN123456^^^DEMO_HOSP^MR||Patient^3456
PV1|1|I|CARD^C03^A|||||||||||||||||V000187^^^DEMO_HOSP^VN
```

## Quick start

Needs Python 3.10+.

```sh
pip install -r requirements.txt
python -m hl7adt.generate --days 90     # writes data/adt_messages.hl7
python -m hl7adt.load                   # builds data/census.db
python -m hl7adt.report                 # prints every query in sql/
pytest
```

## Questions answered

| Query | Question |
|-------|----------|
| `sql/ward_occupancy.sql` | Average and peak occupancy per ward, and how many nights each ward was at 90 % or more |
| `sql/peak_days.sql` | The busiest nights for the hospital and which ward was fullest |
| `sql/transfer_flows.sql` | Which transfers happen (for example ICU → Surgery), how often, and how long patients stayed before moving |
| `sql/weekday_pattern.sql` | How the census changes across the week |

### Sample output (90 days, seed 7)

```
ward  name                 beds  avg_midnight_census  peak_census  avg_occupancy_pct  days_at_90pct_or_more
ORTH  Orthopedics          20    14.7                 20           73.6               17
MED   Internal Medicine    32    20.8                 31           64.9               5
SURG  General Surgery      28    14.7                 25           52.4               0
CARD  Cardiology           24    11.4                 17           47.6               0
ICU   Intensive Care Unit  12    5.0                  9            41.9               0
```

The load step reported 2,486 messages, 55 duplicates ignored, 27 cancelled visits, 0 rejected events and 1,318 bed stays.
