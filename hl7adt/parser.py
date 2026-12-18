"""A small HL7 v2.x parser for ADT messages.

Only the parts needed for bed management are read:
    MSH-7  message date/time       MSH-9  message type (ADT^A01)
    MSH-10 message control ID      EVN-2  event date/time (when it happened)
    PID-3  patient identifier      PV1-2  patient class (I, E, O)
    PV1-3  assigned location (ward^room^bed)
    PV1-19 visit number
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterator


class HL7ParseError(ValueError):
    pass


@dataclass(frozen=True)
class Location:
    ward: str
    room: str
    bed: str

    def __str__(self) -> str:
        return f"{self.ward}/{self.room}/{self.bed}"


@dataclass(frozen=True)
class AdtEvent:
    control_id: str
    trigger: str            # A01, A02, A03, A11
    sent_at: datetime       # MSH-7: when the system sent the message
    occurred_at: datetime   # EVN-2: when the event happened (may be earlier)
    mrn: str
    visit_number: str
    patient_class: str
    location: Location | None


def parse_ts(value: str) -> datetime:
    """Parse an HL7 TS value such as 20250314083000 or 202503140830+0100."""
    digits = re.match(r"\d+", value or "")
    if not digits or len(digits.group()) < 8:
        raise HL7ParseError(f"Invalid HL7 timestamp: {value!r}")
    text = digits.group()[:14].ljust(14, "0")
    return datetime.strptime(text, "%Y%m%d%H%M%S")


def split_messages(raw: str) -> list[str]:
    """Split a batch of messages. Accepts \\r, \\n or \\r\\n as segment separators."""
    text = raw.replace("\r\n", "\r").replace("\n", "\r").strip("\r\x0b\x1c ")
    parts = re.split(r"\r(?=MSH)", text)
    return [p for p in (part.strip("\r\x0b\x1c ") for part in parts) if p]


def _segments(message: str) -> dict[str, list[str]]:
    if not message.startswith("MSH"):
        raise HL7ParseError("Message must start with MSH")
    field_sep = message[3]
    segments: dict[str, list[str]] = {}
    for line in message.split("\r"):
        if not line:
            continue
        fields = line.split(field_sep)
        if fields[0] == "MSH":
            # MSH-1 is the field separator itself, so shift by one to keep HL7 numbering.
            fields = ["MSH", field_sep] + fields[1:]
        segments.setdefault(fields[0], fields)
    return segments


def _field(segment: list[str], index: int) -> str:
    return segment[index] if index < len(segment) else ""


def _component(value: str, component_sep: str, index: int) -> str:
    parts = value.split(component_sep)
    return parts[index] if index < len(parts) else ""


def parse_message(message: str) -> AdtEvent:
    seg = _segments(message)
    for required in ("MSH", "PID", "PV1"):
        if required not in seg:
            raise HL7ParseError(f"Missing {required} segment")
    msh, pid, pv1 = seg["MSH"], seg["PID"], seg["PV1"]
    comp = _field(msh, 2)[:1] or "^"

    msg_type = _field(msh, 9)
    if _component(msg_type, comp, 0) != "ADT":
        raise HL7ParseError(f"Not an ADT message: {msg_type!r}")
    trigger = _component(msg_type, comp, 1)
    sent_at = parse_ts(_field(msh, 7))
    occurred = _field(seg["EVN"], 2) if "EVN" in seg else ""
    occurred_at = parse_ts(occurred) if occurred else sent_at

    location_field = _field(pv1, 3)
    location = None
    if location_field:
        location = Location(*(_component(location_field, comp, i) for i in range(3)))

    mrn = _component(_field(pid, 3), comp, 0)
    visit = _component(_field(pv1, 19), comp, 0)
    if not mrn or not visit:
        raise HL7ParseError("PID-3 patient ID and PV1-19 visit number are required")

    return AdtEvent(
        control_id=_field(msh, 10),
        trigger=trigger,
        sent_at=sent_at,
        occurred_at=occurred_at,
        mrn=mrn,
        visit_number=visit,
        patient_class=_field(pv1, 2),
        location=location,
    )


def read_events(path: Path) -> Iterator[AdtEvent]:
    for message in split_messages(path.read_text(encoding="utf-8")):
        yield parse_message(message)
