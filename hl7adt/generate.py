"""Generate a synthetic stream of HL7 v2.5 ADT messages for a small hospital.

The stream contains the problems real interface engines see:
- late messages (sent hours after the event happened),
- resent duplicates (same MSH-10 control ID),
- cancelled admissions (A11).

Usage:
    python -m hl7adt.generate --days 90 --out data/adt_messages.hl7 --seed 7
"""

from __future__ import annotations

import argparse
import random
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

# ward code -> (name, beds, mean length of stay in hours)
WARDS = {
    "ICU":  ("Intensive Care Unit", 12, 70),
    "CARD": ("Cardiology", 24, 110),
    "MED":  ("Internal Medicine", 32, 130),
    "SURG": ("General Surgery", 28, 100),
    "ORTH": ("Orthopedics", 20, 140),
}
# where patients may be transferred to, with probability of a transfer at all
TRANSFERS = {
    "ICU": (0.75, ["CARD", "MED", "SURG"]),
    "CARD": (0.10, ["ICU"]),
    "MED": (0.08, ["ICU"]),
    "SURG": (0.12, ["ICU", "ORTH"]),
    "ORTH": (0.05, ["SURG"]),
}
ADMISSION_WEIGHTS = {"ICU": 1, "CARD": 3, "MED": 5, "SURG": 4, "ORTH": 3}
START = datetime(2026, 1, 1)


@dataclass
class Event:
    trigger: str
    occurred_at: datetime
    mrn: str
    visit: str
    ward: str
    room: str
    bed: str
    patient_class: str = "I"


def hl7_ts(dt: datetime) -> str:
    return dt.strftime("%Y%m%d%H%M%S")


def to_message(event: Event, control_id: str, sent_at: datetime) -> str:
    segments = [
        f"MSH|^~\\&|PAS|DEMO_HOSP|BEDMGMT|DEMO_HOSP|{hl7_ts(sent_at)}||ADT^{event.trigger}^ADT_A01|"
        f"{control_id}|P|2.5",
        f"EVN|{event.trigger}|{hl7_ts(event.occurred_at)}",
        f"PID|1||{event.mrn}^^^DEMO_HOSP^MR||Patient^{event.mrn[-4:]}",
        # PV1-19 (visit number) is the 19th field after the segment name.
        "PV1|" + "|".join(["1", event.patient_class, f"{event.ward}^{event.room}^{event.bed}"]
                          + [""] * 15 + [f"{event.visit}^^^DEMO_HOSP^VN"]),
    ]
    return "\r".join(segments)


class BedBoard:
    """Tracks which beds are free so generated stays never exceed capacity."""

    def __init__(self) -> None:
        self.busy_until: dict[tuple[str, str, str], datetime] = {}

    def beds(self, ward: str):
        for n in range(WARDS[ward][1]):
            yield ward, f"{ward[0]}{n // 2 + 1:02d}", "AB"[n % 2]

    def take(self, ward: str, start: datetime, end: datetime, rng: random.Random):
        free = [b for b in self.beds(ward) if self.busy_until.get(b, START) <= start]
        if not free:
            return None
        bed = rng.choice(free)
        self.busy_until[bed] = end
        return bed


def simulate(days: int, rng: random.Random) -> list[Event]:
    board = BedBoard()
    events: list[Event] = []
    visit_no = 0
    end_of_period = START + timedelta(days=days)
    arrivals = []
    for day in range(days):
        # more admissions on weekdays than at weekends
        weekday = (START + timedelta(days=day)).weekday()
        for _ in range(rng.randint(12, 18) if weekday < 5 else rng.randint(6, 10)):
            arrivals.append(START + timedelta(days=day, minutes=rng.randrange(24 * 60)))

    for arrival in sorted(arrivals):
        visit_no += 1
        visit = f"V{visit_no:06d}"
        mrn = f"MRN{rng.randrange(10**6):06d}"
        ward = rng.choices(list(ADMISSION_WEIGHTS), weights=list(ADMISSION_WEIGHTS.values()))[0]
        when = arrival
        trigger = "A01"
        hops = 0
        while True:
            hours = max(4.0, rng.expovariate(1 / WARDS[ward][2]))
            leave = when + timedelta(hours=hours)
            bed = board.take(ward, when, leave, rng)
            if bed is None:
                if trigger == "A02":
                    # transfer target full: discharge from the current bed instead
                    events.append(Event("A03", when, mrn, visit, *prev_bed))
                break  # on admission a full ward means the patient goes elsewhere
            events.append(Event(trigger, when, mrn, visit, *bed))
            prev_bed = bed
            if trigger == "A01" and rng.random() < 0.02:
                events.append(Event("A11", when + timedelta(minutes=rng.randint(5, 90)), mrn, visit, *bed))
                board.busy_until[bed] = when
                break
            if leave >= end_of_period:
                break  # still in hospital when the data ends
            p_transfer, targets = TRANSFERS[ward]
            if hops < 2 and rng.random() < p_transfer:
                ward, when, trigger, hops = rng.choice(targets), leave, "A02", hops + 1
                continue
            events.append(Event("A03", leave, mrn, visit, *bed))
            break
    return events


def generate(days: int, out: Path, seed: int = 7) -> int:
    rng = random.Random(seed)
    messages = []
    for n, event in enumerate(simulate(days, rng), start=1):
        control_id = f"MSG{n:07d}"
        delay = timedelta(seconds=rng.randint(1, 120))
        if rng.random() < 0.04:
            delay = timedelta(hours=rng.uniform(1, 30))  # late interface message
        sent = event.occurred_at + delay
        messages.append((sent, to_message(event, control_id, sent)))
        if rng.random() < 0.03:  # resend of the same message
            resent = sent + timedelta(minutes=rng.randint(1, 60))
            messages.append((resent, to_message(event, control_id, sent)))
    messages.sort(key=lambda m: m[0])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(m for _, m in messages) + "\n", encoding="utf-8", newline="")
    return len(messages)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--out", type=Path, default=Path("data/adt_messages.hl7"))
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    print(f"Wrote {generate(args.days, args.out, args.seed)} ADT messages to {args.out}")


if __name__ == "__main__":
    main()
