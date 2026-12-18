import sqlite3
from datetime import date, datetime

import pytest

from hl7adt.generate import generate
from hl7adt.load import load
from hl7adt.parser import HL7ParseError, parse_message, parse_ts, split_messages
from hl7adt.report import SQL_DIR, run_query
from hl7adt.stays import BedStay, build_stays, midnight_census


def msg(trigger, control_id, occurred, sent=None, visit="V1", ward="MED", room="M01", bed="A"):
    sent = sent or occurred
    pv1 = ["1", "I", f"{ward}^{room}^{bed}"] + [""] * 15 + [f"{visit}^^^H^VN"]
    return "\r".join([
        f"MSH|^~\\&|PAS|H|BED|H|{sent}||ADT^{trigger}^ADT_A01|{control_id}|P|2.5",
        f"EVN|{trigger}|{occurred}",
        "PID|1||MRN1^^^H^MR",
        "PV1|" + "|".join(pv1),
    ])


def events(*messages):
    return [parse_message(m) for m in messages]


# ---------- parser ----------

def test_parse_admit_message():
    e = parse_message(msg("A01", "C1", "20260105083000", sent="20260105083130"))
    assert (e.trigger, e.control_id, e.mrn, e.visit_number) == ("A01", "C1", "MRN1", "V1")
    assert e.occurred_at == datetime(2026, 1, 5, 8, 30)
    assert e.sent_at == datetime(2026, 1, 5, 8, 31, 30)
    assert str(e.location) == "MED/M01/A"


def test_timestamp_with_minutes_precision_and_timezone():
    assert parse_ts("202601050830+0100") == datetime(2026, 1, 5, 8, 30)


def test_split_handles_crlf_and_lf_separators():
    batch = msg("A01", "C1", "20260105083000").replace("\r", "\r\n") + "\n" + msg("A03", "C2", "20260106083000")
    assert len(split_messages(batch)) == 2


def test_non_adt_message_is_rejected():
    with pytest.raises(HL7ParseError):
        parse_message(msg("A01", "C1", "20260105083000").replace("ADT^A01", "ORU^R01"))


# ---------- stays ----------

def test_admit_transfer_discharge_builds_two_stays():
    result = build_stays(events(
        msg("A01", "C1", "20260105080000", ward="ICU", room="I01"),
        msg("A02", "C2", "20260107120000", ward="CARD", room="C03"),
        msg("A03", "C3", "20260110090000", ward="CARD", room="C03"),
    ))
    assert [(s.ward, s.end_reason) for s in result.stays] == [("ICU", "TRANSFER"), ("CARD", "DISCHARGE")]
    assert result.stays[0].end == result.stays[1].start


def test_late_message_is_applied_in_event_order():
    # the transfer is sent before the admit arrives, but happened after it
    result = build_stays(events(
        msg("A02", "C2", "20260107120000", sent="20260107120100", ward="CARD"),
        msg("A01", "C1", "20260105080000", sent="20260107180000", ward="ICU"),
    ))
    assert [s.ward for s in result.stays] == ["ICU", "CARD"]
    assert not result.rejected


def test_resent_duplicate_is_ignored():
    admit = msg("A01", "C1", "20260105080000")
    result = build_stays(events(admit, admit))
    assert result.duplicates == 1 and len(result.stays) == 1


def test_cancel_admit_removes_visit():
    result = build_stays(events(
        msg("A01", "C1", "20260105080000"),
        msg("A11", "C2", "20260105083000"),
    ))
    assert result.stays == [] and result.cancelled_visits == 1


def test_discharge_without_admit_is_rejected_not_dropped():
    result = build_stays(events(msg("A03", "C1", "20260105080000")))
    assert result.stays == []
    assert result.rejected[0][1] == "discharge without an open stay"


# ---------- census ----------

def stay(start, end):
    return BedStay("V1", "M1", "MED", "M01", "A", start, end)


def test_census_counts_patient_present_at_midnight():
    census = midnight_census([stay(datetime(2026, 1, 5, 14), datetime(2026, 1, 7, 10))],
                             date(2026, 1, 1), date(2026, 1, 10))
    assert census == {(date(2026, 1, 6), "MED"): 1, (date(2026, 1, 7), "MED"): 1}


def test_census_boundaries_at_exact_midnight():
    # admitted exactly at midnight: counted; discharged exactly at midnight: not counted
    census = midnight_census([stay(datetime(2026, 1, 5, 0), datetime(2026, 1, 6, 0))],
                             date(2026, 1, 1), date(2026, 1, 10))
    assert census == {(date(2026, 1, 5), "MED"): 1}


def test_same_day_stay_is_not_in_census():
    census = midnight_census([stay(datetime(2026, 1, 5, 8), datetime(2026, 1, 5, 20))],
                             date(2026, 1, 1), date(2026, 1, 10))
    assert census == {}


def test_open_stay_counts_until_end_of_period():
    census = midnight_census([stay(datetime(2026, 1, 8, 8), None)], date(2026, 1, 1), date(2026, 1, 10))
    assert sorted(d.day for d, _ in census) == [9, 10]


# ---------- end to end ----------

def test_pipeline_end_to_end(tmp_path):
    hl7 = tmp_path / "adt.hl7"
    db = tmp_path / "census.db"
    generate(30, hl7, seed=1)
    counts = load(hl7, db)
    assert counts["rejected_events"] == 0
    assert counts["bed_stays"] > 100

    with sqlite3.connect(db) as conn:
        over_capacity = conn.execute(
            "SELECT COUNT(*) FROM census_daily c JOIN ward w USING (ward) WHERE c.patients > w.beds").fetchone()[0]
        assert over_capacity == 0
        # no bed may hold two patients at once
        overlaps = conn.execute("""
            SELECT COUNT(*) FROM bed_stay a JOIN bed_stay b
              ON a.ward = b.ward AND a.room = b.room AND a.bed = b.bed AND a.stay_id < b.stay_id
             WHERE a.start_time < COALESCE(b.end_time, '9999') AND b.start_time < COALESCE(a.end_time, '9999')
        """).fetchone()[0]
        assert overlaps == 0
        for path in SQL_DIR.glob("*.sql"):
            columns, rows = run_query(conn, path.stem)
            assert rows, f"{path.stem} returned no rows"
