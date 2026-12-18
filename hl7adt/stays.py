"""Turn a stream of ADT events into bed stays, then count the midnight census.

Rules
- Events are applied in the order they happened (EVN-2), not the order they arrived.
- A repeated message control ID (a resend) is ignored.
- A01 opens a stay, A02 closes the current stay and opens one at the new location,
  A03 closes the current stay.
- A11 (cancel admit) removes the whole visit, as if it never happened.
- An event for a visit with no open stay (for example a transfer before the admit
  arrived) is reported as a rejected event instead of silently dropped.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Iterable

from .parser import AdtEvent


@dataclass
class BedStay:
    visit_number: str
    mrn: str
    ward: str
    room: str
    bed: str
    start: datetime
    end: datetime | None = None   # None = still in this bed
    end_reason: str | None = None  # TRANSFER or DISCHARGE


@dataclass
class StayResult:
    stays: list[BedStay] = field(default_factory=list)
    rejected: list[tuple[AdtEvent, str]] = field(default_factory=list)
    duplicates: int = 0
    cancelled_visits: int = 0


def build_stays(events: Iterable[AdtEvent]) -> StayResult:
    result = StayResult()
    seen: set[str] = set()
    by_visit: dict[str, list[AdtEvent]] = defaultdict(list)
    for event in events:
        if event.control_id in seen:
            result.duplicates += 1
            continue
        seen.add(event.control_id)
        by_visit[event.visit_number].append(event)

    for visit, visit_events in by_visit.items():
        ordered = sorted(visit_events, key=lambda e: (e.occurred_at, e.sent_at))
        if any(e.trigger == "A11" for e in ordered):
            result.cancelled_visits += 1
            continue

        stays: list[BedStay] = []
        for event in ordered:
            current = stays[-1] if stays and stays[-1].end is None else None
            if event.trigger == "A01":
                if current or stays:
                    result.rejected.append((event, "admit for a visit that is already admitted"))
                    continue
                stays.append(_open(event))
            elif event.trigger == "A02":
                if not current:
                    result.rejected.append((event, "transfer without an open stay"))
                    continue
                current.end, current.end_reason = event.occurred_at, "TRANSFER"
                stays.append(_open(event))
            elif event.trigger == "A03":
                if not current:
                    result.rejected.append((event, "discharge without an open stay"))
                    continue
                current.end, current.end_reason = event.occurred_at, "DISCHARGE"
            else:
                result.rejected.append((event, f"unsupported trigger {event.trigger}"))
        result.stays.extend(stays)
    result.stays.sort(key=lambda s: (s.start, s.visit_number))
    return result


def _open(event: AdtEvent) -> BedStay:
    if event.location is None:
        raise ValueError(f"{event.trigger} {event.control_id} has no PV1-3 location")
    loc = event.location
    return BedStay(event.visit_number, event.mrn, loc.ward, loc.room, loc.bed, event.occurred_at)


def midnight_census(stays: Iterable[BedStay], first_day: date, last_day: date) -> dict[tuple[date, str], int]:
    """Patients in each ward at 00:00 of each day: start <= midnight < end."""
    census: dict[tuple[date, str], int] = defaultdict(int)
    for stay in stays:
        day = max(first_day, stay.start.date() + timedelta(days=1)) if stay.start.time() != time(0) \
            else max(first_day, stay.start.date())
        last = last_day if stay.end is None else min(last_day, _last_midnight_before(stay.end))
        while day <= last:
            census[(day, stay.ward)] += 1
            day += timedelta(days=1)
    return dict(census)


def _last_midnight_before(end: datetime) -> date:
    """The last day whose midnight falls strictly before `end`."""
    return end.date() if end.time() != time(0) else end.date() - timedelta(days=1)
