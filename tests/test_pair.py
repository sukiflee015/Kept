from datetime import date, time
from decimal import Decimal

from slipbot.ledger import COLUMNS, Draft, find_duplicate, find_pair, join_images, merge_into_row, merge_pair


def draft(doc_type, at, amount="250", merchant="", category="อื่น ๆ", ref_no=""):
    return Draft(
        doc_type=doc_type, date=date(2026, 12, 5), time=at, merchant=merchant,
        amount=Decimal(amount), category=category, ref_no=ref_no, payment_method="", confidence=0.9,
    )


SLIP = draft("slip_transfer", time(12, 0), merchant="บจก. ซีพี ออลล์", ref_no="REF1")
RECEIPT = draft("receipt", time(12, 5), merchant="7-Eleven", category="ช้อปปิ้ง")


def row(**v):
    return [v.get(c, "") for c in COLUMNS]


def test_receipt_pairs_with_a_slip_draft_of_the_same_amount_five_minutes_apart():
    assert find_pair(RECEIPT, drafts=[SLIP], rows=[]) == ("draft", SLIP)


def test_eleven_minutes_apart_is_not_a_pair():
    late = draft("receipt", time(12, 11))
    assert find_pair(late, drafts=[SLIP], rows=[]) is None


def test_different_amount_is_not_a_pair():
    assert find_pair(draft("receipt", time(12, 5), amount="251"), drafts=[SLIP], rows=[]) is None


def test_two_slips_are_not_a_pair():
    assert find_pair(draft("e_wallet", time(12, 2)), drafts=[SLIP], rows=[]) is None


def test_document_without_a_time_is_never_paired():
    assert find_pair(draft("handwritten_bill", None), drafts=[SLIP], rows=[]) is None


def test_receipt_pairs_with_a_slip_already_recorded():
    # Sheets returns the date as a serial day and the time as a fraction of a day
    recorded = row(id="a1", date=46361, time=0.5, doc_type="slip_transfer", amount=250, ref_no="REF1")

    kind, match = find_pair(RECEIPT, drafts=[], rows=[recorded])

    assert (kind, match["id"]) == ("row", "a1")


def test_row_that_was_already_merged_is_not_paired_again():
    merged = row(id="a1", date=46361, time=0.5, doc_type="slip_transfer+receipt", amount=250)

    assert find_pair(RECEIPT, drafts=[], rows=[merged]) is None


def test_merged_draft_takes_what_each_document_knows_best():
    slip = draft("slip_transfer", time(12, 0), merchant="บจก. ซีพี ออลล์", ref_no="REF1")
    slip.payment_method = "PromptPay"

    m = merge_pair(RECEIPT, slip)  # order does not matter

    assert (m.merchant, m.category) == ("7-Eleven", "ช้อปปิ้ง")  # from the receipt
    assert (m.ref_no, m.payment_method, m.time) == ("REF1", "PromptPay", time(12, 0))  # from the slip
    assert m.amount == Decimal("250")
    assert m.doc_type == "slip_transfer+receipt"


def test_merged_transaction_keeps_both_images():
    assert join_images("/data/images/slip.jpg", "/data/images/receipt.jpg") == "/data/images/slip.jpg;/data/images/receipt.jpg"
    assert join_images("", "hash-b") == "hash-b"


def recorded_slip():
    return dict(zip(COLUMNS, row(
        id="a1", date=46361, time=0.5, doc_type="slip_transfer", merchant="บจก. ซีพี ออลล์", amount=250,
        category="อื่น ๆ", ref_no="REF1", payment_method="PromptPay", confidence=0.9, user_id="42",
        image_path="/data/images/slip.jpg", image_hash="hash-slip", created_at="2026-12-05T12:01:00+07:00",
    )))


def test_receipt_merged_into_a_recorded_slip_rewrites_that_row():
    new = dict(zip(COLUMNS, merge_into_row(recorded_slip(), RECEIPT, "/data/images/receipt.jpg", "hash-receipt")))

    assert (new["id"], new["user_id"], new["created_at"]) == ("a1", "42", "2026-12-05T12:01:00+07:00")
    assert (new["merchant"], new["category"]) == ("7-Eleven", "ช้อปปิ้ง")
    assert (new["ref_no"], new["date"], new["time"]) == ("REF1", "2026-12-05", "12:00")
    assert new["doc_type"] == "slip_transfer+receipt"
    assert new["image_path"] == "/data/images/slip.jpg;/data/images/receipt.jpg"
    assert new["image_hash"] == "hash-slip;hash-receipt"


def test_both_images_of_a_merged_row_are_still_caught_as_duplicates():
    merged = merge_into_row(recorded_slip(), RECEIPT, "/data/images/receipt.jpg", "hash-receipt")

    assert find_duplicate("", "hash-receipt", [merged])["id"] == "a1"
    assert find_duplicate("", "hash-slip", [merged])["id"] == "a1"
    assert find_duplicate("", "hash-other", [merged]) is None


def test_merged_draft_is_a_duplicate_if_either_of_its_images_was_recorded():
    assert find_duplicate("", "hash-new;hash-slip", [list(recorded_slip().values())])["id"] == "a1"


def test_merged_transaction_pays_for_reading_both_images():
    from dataclasses import replace

    import pytest

    slip = replace(SLIP, ai_cost_usd=0.0002)
    receipt = replace(RECEIPT, ai_cost_usd=0.0003)
    assert merge_pair(slip, receipt).ai_cost_usd == pytest.approx(0.0005)

    recorded = {**recorded_slip(), "ai_cost_usd": 0.0002}  # Sheets returns the number
    new = dict(zip(COLUMNS, merge_into_row(recorded, receipt, "/data/images/r.jpg", "h")))
    assert float(new["ai_cost_usd"]) == pytest.approx(0.0005)
