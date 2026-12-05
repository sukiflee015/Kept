import json
from datetime import date, time
from decimal import Decimal

import pytest

from slipbot.ledger import parse_ai_reply


def reply(**overrides):
    body = {
        "doc_type": "slip_transfer",
        "date": "2026-10-31",
        "time": "12:45",
        "merchant": "ร้านข้าวมันไก่",
        "amount": 60.00,
        "category": "อาหาร",
        "ref_no": "2025103112450012",
        "payment_method": "PromptPay",
        "confidence": 0.92,
    }
    body.update(overrides)
    return json.dumps(body, ensure_ascii=False)


def test_reads_a_transfer_slip_into_a_draft():
    d = parse_ai_reply(reply())

    assert d.date == date(2026, 10, 31)
    assert d.time == time(12, 45)
    assert d.merchant == "ร้านข้าวมันไก่"
    assert d.amount == Decimal("60")
    assert d.category == "อาหาร"
    assert d.ref_no == "2025103112450012"
    assert d.confidence == 0.92


def test_buddhist_year_becomes_christian_year():
    assert parse_ai_reply(reply(date="2569-10-31")).date == date(2026, 10, 31)


def test_buddhist_leap_day_is_accepted():
    assert parse_ai_reply(reply(date="2567-02-29")).date == date(2024, 2, 29)


def test_amount_written_as_text_with_comma():
    assert parse_ai_reply(reply(amount="1,250.00")).amount == Decimal("1250.00")


def test_missing_amount_is_rejected():
    with pytest.raises(ValueError):
        parse_ai_reply(reply(amount=None))


def test_reply_that_is_not_json_is_rejected():
    with pytest.raises(ValueError):
        parse_ai_reply("ขออภัย อ่านไม่ออก")


def test_photo_that_is_not_a_slip_is_reported_as_such():
    from slipbot.ledger import NotAReceipt

    with pytest.raises(NotAReceipt):
        parse_ai_reply(json.dumps({"doc_type": "not_receipt", "amount": None, "date": None}))


def test_unreadable_slip_is_not_mistaken_for_a_non_slip():
    from slipbot.ledger import NotAReceipt

    with pytest.raises(ValueError) as e:
        parse_ai_reply(reply(amount=None))
    assert not isinstance(e.value, NotAReceipt)
