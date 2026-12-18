"""Parse ADT messages, build bed stays and the midnight census, and load them into SQLite.

Usage:
    python -m hl7adt.load --input data/adt_messages.hl7 --db data/census.db
"""

from __future__ import annotations

import argparse
import sqlite3
from datetime import timedelta
from pathlib import Path

from .generate import WARDS
from .parser import read_events
from .stays import build_stays, midnight_census

SCHEMA = """
DROP TABLE IF EXISTS census_daily;
DROP TABLE IF EXISTS bed_stay;
DROP TABLE IF EXISTS rejected_event;
DROP TABLE IF EXISTS ward;

CREATE TABLE ward (
    ward      TEXT PRIMARY KEY,
    name      TEXT NOT NULL,
    beds      INTEGER NOT NULL
);

CREATE TABLE bed_stay (
    stay_id       INTEGER PRIMARY KEY,
    visit_number  TEXT NOT NULL,
    mrn           TEXT NOT NULL,
    ward          TEXT NOT NULL REFERENCES ward (ward),
    room          TEXT NOT NULL,
    bed           TEXT NOT NULL,
    start_time    TEXT NOT NULL,
    end_time      TEXT,              -- NULL while the patient is still in the bed
    end_reason    TEXT,              -- TRANSFER, DISCHARGE or NULL
    hours         REAL               -- NULL while open
);

CREATE TABLE census_daily (
    census_date   TEXT NOT NULL,     -- patients in the ward at 00:00 of this date
    ward          TEXT NOT NULL REFERENCES ward (ward),
    patients      INTEGER NOT NULL,
    PRIMARY KEY (census_date, ward)
);

CREATE TABLE rejected_event (
    control_id    TEXT NOT NULL,
    trigger_event TEXT NOT NULL,
    visit_number  TEXT NOT NULL,
    occurred_at   TEXT NOT NULL,
    reason        TEXT NOT NULL
);
"""


def load(input_path: Path, db_path: Path) -> dict[str, int]:
    events = list(read_events(input_path))
    result = build_stays(events)
    first_day = min(e.occurred_at for e in events).date() + timedelta(days=1)
    last_day = max(e.occurred_at for e in events).date()
    census = midnight_census(result.stays, first_day, last_day)

    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.executescript(SCHEMA)
        conn.executemany("INSERT INTO ward VALUES (?, ?, ?)",
                         [(code, name, beds) for code, (name, beds, _) in WARDS.items()])
        conn.executemany(
            "INSERT INTO bed_stay (visit_number, mrn, ward, room, bed, start_time, end_time, end_reason, hours) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(s.visit_number, s.mrn, s.ward, s.room, s.bed, s.start.isoformat(sep=" "),
              s.end.isoformat(sep=" ") if s.end else None, s.end_reason,
              round((s.end - s.start).total_seconds() / 3600, 2) if s.end else None)
             for s in result.stays])
        # every ward gets a row for every day, including days with zero patients
        days = [first_day + timedelta(days=i) for i in range((last_day - first_day).days + 1)]
        conn.executemany("INSERT INTO census_daily VALUES (?, ?, ?)",
                         [(d.isoformat(), w, census.get((d, w), 0)) for d in days for w in WARDS])
        conn.executemany("INSERT INTO rejected_event VALUES (?, ?, ?, ?, ?)",
                         [(e.control_id, e.trigger, e.visit_number, e.occurred_at.isoformat(sep=" "), reason)
                          for e, reason in result.rejected])
    return {
        "messages": len(events),
        "duplicates_ignored": result.duplicates,
        "cancelled_visits": result.cancelled_visits,
        "rejected_events": len(result.rejected),
        "bed_stays": len(result.stays),
        "census_days": len(days),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", type=Path, default=Path("data/adt_messages.hl7"))
    parser.add_argument("--db", type=Path, default=Path("data/census.db"))
    args = parser.parse_args()
    for key, value in load(args.input, args.db).items():
        print(f"{key:<20} {value:>7}")


if __name__ == "__main__":
    main()
