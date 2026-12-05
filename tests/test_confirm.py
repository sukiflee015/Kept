from datetime import date, datetime, time, timezone
from decimal import Decimal

import pytest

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


class FlakySheet(FakeSheet):
    """Fails the first `failures` appends; with `lands=True` the row is written before the error (a timeout)."""

    def __init__(self, failures, lands=False):
        super().__init__()
        self.failures, self.lands = failures, lands

    def append(self, row):
        if self.failures:
            self.failures -= 1
            if self.lands:
                self.rows.append(row)
            raise ConnectionError("Sheets API unavailable")
        self.rows.append(row)

    def has_row(self, tx_id):
        return any(r[0] == tx_id for r in self.rows)


def save(sheet):
    return confirm(draft(), sheet, user_id="42", image_path="", now=NOW_UTC, pause=lambda seconds: None)


def test_brief_sheets_outage_is_retried_without_the_owner_noticing():
    sheet = FlakySheet(failures=2)

    save(sheet)

    assert len(sheet.rows) == 1


def test_lasting_outage_is_reported_after_three_tries():
    sheet = FlakySheet(failures=99)

    with pytest.raises(ConnectionError):
        save(sheet)
    assert sheet.rows == []


def test_write_that_landed_before_a_timeout_is_not_written_twice():
    sheet = FlakySheet(failures=1, lands=True)

    save(sheet)

    assert len(sheet.rows) == 1


def test_ai_cost_of_the_draft_is_saved():
    from dataclasses import replace

    sheet = FakeSheet()

    confirm(replace(draft(), ai_cost_usd=0.00023), sheet, user_id="42", image_path="", now=NOW_UTC)

    assert dict(zip(COLUMNS, sheet.rows[0]))["ai_cost_usd"] == "0.00023"


def test_ref_no_refused_by_the_database_is_not_retried():
    from slipbot.ledger import DuplicateRef

    class RefusingSheet:
        calls = 0

        def append(self, row):
            self.calls += 1
            raise DuplicateRef(row[COLUMNS.index("ref_no")])

        def has_row(self, tx_id):
            return False

    sheet = RefusingSheet()

    with pytest.raises(DuplicateRef):
        confirm(draft(), sheet, user_id="42", image_path="", now=NOW_UTC, pause=lambda _: None)
    assert sheet.calls == 1
