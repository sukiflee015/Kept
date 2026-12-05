from datetime import date, datetime, time, timezone
from decimal import Decimal

from slipbot.ledger import COLUMNS, Draft, confirm

NOW_UTC = datetime(2026, 12, 4, 17, 30, tzinfo=timezone.utc)  # 00:30 on 5 Dec in Bangkok


class FakeSheet:
    def __init__(self):
        self.rows = []

    def append(self, row):
        self.rows.append(row)


def draft():
    return Draft(
        doc_type="slip_transfer",
        date=date(2026, 12, 4),
        time=time(23, 50),
        merchant="ร้านข้าวมันไก่",
        amount=Decimal("60.00"),
        category="อาหาร",
        ref_no="REF123",
        payment_method="PromptPay",
        confidence=0.92,
    )


def test_confirming_a_draft_writes_one_transaction_row():
    sheet = FakeSheet()

    confirm(draft(), sheet, user_id="42", image_path="/data/images/a.jpg", now=NOW_UTC)

    assert len(sheet.rows) == 1
    row = dict(zip(COLUMNS, sheet.rows[0]))
    assert row["date"] == "2026-12-04"
    assert row["time"] == "23:50"
    assert row["doc_type"] == "slip_transfer"
    assert row["merchant"] == "ร้านข้าวมันไก่"
    assert row["amount"] == "60.00"
    assert row["category"] == "อาหาร"
    assert row["ref_no"] == "REF123"
    assert row["payment_method"] == "PromptPay"
    assert row["confidence"] == "0.92"
    assert row["user_id"] == "42"
    assert row["image_path"] == "/data/images/a.jpg"
    assert row["created_at"] == "2026-12-05T00:30:00+07:00"


def test_note_from_an_edited_draft_is_saved():
    from dataclasses import replace

    sheet = FakeSheet()

    confirm(replace(draft(), note="กับเพื่อน"), sheet, user_id="42", image_path="", now=NOW_UTC)

    assert dict(zip(COLUMNS, sheet.rows[0]))["note"] == "กับเพื่อน"


def test_image_hash_is_saved_so_the_same_image_is_caught_later():
    sheet = FakeSheet()

    confirm(draft(), sheet, user_id="42", image_path="", image_hash="abc123", now=NOW_UTC)

    assert dict(zip(COLUMNS, sheet.rows[0]))["image_hash"] == "abc123"


def test_each_transaction_gets_its_own_short_id():
    sheet = FakeSheet()

    confirm(draft(), sheet, user_id="42", image_path="", now=NOW_UTC)
    confirm(draft(), sheet, user_id="42", image_path="", now=NOW_UTC)

    ids = [dict(zip(COLUMNS, r))["id"] for r in sheet.rows]
    assert ids[0] != ids[1]
    assert all(len(i) == 8 for i in ids)


def test_transaction_columns_match_the_sheet_layout():
    assert COLUMNS == [
        "id", "date", "time", "doc_type", "merchant", "amount", "category",
        "ref_no", "payment_method", "note", "confidence", "user_id",
        "image_path", "image_hash", "ai_cost_usd", "created_at",
    ]
