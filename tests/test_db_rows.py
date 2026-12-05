from datetime import date, time
from decimal import Decimal

from slipbot.ledger import COLUMNS, db_to_row, find_duplicate, row_to_db, row_to_draft, transactions_from_rows

# What supabase-py hands back for a transactions row: ISO dates/times, numbers, nulls.
DB_ROW = {
    "id": "tx-1", "date": "2026-12-06", "time": "09:15:00", "doc_type": "receipt",
    "merchant": "ร้านกาแฟ", "amount": 55.5, "category": "อาหาร", "ref_no": None,
    "payment_method": None, "note": None, "confidence": 0.9, "user_id": "42",
    "image_path": "data/a.jpg", "image_hash": "abc", "ai_cost_usd": None,
    "created_at": "2026-12-06T02:20:00+00:00",
}


def test_db_row_is_read_by_the_summary():
    [t] = transactions_from_rows([db_to_row(DB_ROW)])

    assert (t.date, t.amount, t.category) == (date(2026, 12, 6), Decimal("55.5"), "อาหาร")


def test_db_row_can_be_paired_and_merged():
    d = row_to_draft(dict(zip(COLUMNS, db_to_row(DB_ROW))))

    assert (d.time, d.amount, d.ref_no, d.note, d.ai_cost_usd) == (time(9, 15), Decimal("55.5"), "", "", 0.0)


def test_null_ref_no_does_not_match_another_null():
    assert find_duplicate("", "zzz", [db_to_row(DB_ROW)]) is None
    assert find_duplicate("", "abc", [db_to_row(DB_ROW)])["id"] == "tx-1"


def test_blank_cells_go_to_the_database_as_null():
    # an "unread" draft: no time, no ref_no, no AI cost
    row = ["tx-2", "2026-12-06", "", "unread", "", "0", "อื่น ๆ", "", "", "", "0", "42",
           "data/b.jpg", "def", "", "2026-12-06T09:20:00+07:00"]

    record = row_to_db(row)

    assert record["id"] == "tx-2" and record["amount"] == "0"
    assert (record["time"], record["ref_no"], record["ai_cost_usd"], record["merchant"]) == (None, None, None, None)


def test_row_survives_the_round_trip():
    assert db_to_row(row_to_db(db_to_row(DB_ROW))) == db_to_row(DB_ROW)
