from datetime import date, time
from decimal import Decimal

import pytest

from slipbot.ledger import Draft, edit_draft


def draft():
    return Draft(
        doc_type="slip_transfer", date=date(2026, 12, 5), time=time(12, 45),
        merchant="ร้านข้าวมันไก่", amount=Decimal("60"), category="อาหาร",
        ref_no="REF1", payment_method="PromptPay", confidence=0.6,
    )


def edit(**fields):
    values = {"amount": "60", "merchant": "ร้านข้าวมันไก่", "date": "2026-12-05", "time": "12:45", "note": ""}
    values.update(fields)
    return edit_draft(draft(), **values)


def test_edited_values_replace_what_the_ai_read():
    d = edit(amount="65", merchant="ข้าวมันไก่ประตูน้ำ", date="2026-12-04", time="19:05", note="กับเพื่อน")

    assert (d.amount, d.merchant, d.date, d.time, d.note) == (
        Decimal("65"), "ข้าวมันไก่ประตูน้ำ", date(2026, 12, 4), time(19, 5), "กับเพื่อน",
    )
    assert (d.category, d.ref_no) == ("อาหาร", "REF1")  # untouched fields stay


def test_refund_is_entered_as_a_negative_amount():
    assert edit(amount="-1,200.50").amount == Decimal("-1200.50")


@pytest.mark.parametrize("fields", [
    {"amount": ""},
    {"amount": "หกสิบ"},
    {"date": "5/12/2026"},
    {"date": "2026-02-30"},
    {"time": "25:00"},
])
def test_unreadable_input_is_rejected(fields):
    with pytest.raises(ValueError):
        edit(**fields)


@pytest.mark.parametrize("confidence, needs_review", [(0.79, True), (0.8, False), (0.95, False), (0.0, True)])
def test_low_confidence_draft_needs_review(confidence, needs_review):
    from dataclasses import replace

    assert replace(draft(), confidence=confidence).needs_review is needs_review


def test_blank_time_is_allowed():
    assert edit(time="").time is None
