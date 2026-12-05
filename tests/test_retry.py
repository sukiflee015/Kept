import json
from datetime import date
from decimal import Decimal

import pytest

from slipbot.ledger import FALLBACK_CATEGORY, NotAReceipt, read_with_retry

TODAY = date(2026, 12, 6)
GOOD = json.dumps({"doc_type": "slip_transfer", "date": "2026-12-06", "time": "09:15",
                   "merchant": "ร้านกาแฟ", "amount": 55, "category": "อาหาร", "confidence": 0.9},
                  ensure_ascii=False)


class FakeAI:
    """Replies in turn; each call costs 0.0001 USD."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), 0

    def __call__(self):
        self.calls += 1
        return self.replies.pop(0), 0.0001


def test_good_first_reply_needs_one_call():
    ai = FakeAI(GOOD)

    d = read_with_retry(ai, today=TODAY)

    assert (ai.calls, d.merchant, d.ai_cost_usd) == (1, "ร้านกาแฟ", pytest.approx(0.0001))


def test_broken_json_is_asked_again_once():
    ai = FakeAI("{oops", GOOD)

    d = read_with_retry(ai, today=TODAY)

    assert (ai.calls, d.amount) == (2, Decimal("55"))
    assert d.ai_cost_usd == pytest.approx(0.0002)  # both calls are paid for


def test_two_broken_replies_give_a_blank_draft_to_fill_in_by_hand():
    ai = FakeAI("{oops", "still not json")

    d = read_with_retry(ai, today=TODAY)

    assert ai.calls == 2
    assert (d.doc_type, d.amount, d.date, d.category) == ("unread", Decimal("0"), TODAY, FALLBACK_CATEGORY)
    assert d.needs_review
    assert d.ai_cost_usd == pytest.approx(0.0002)


def test_photo_that_is_no_slip_is_not_asked_again():
    ai = FakeAI(json.dumps({"doc_type": "not_receipt"}), GOOD)

    with pytest.raises(NotAReceipt):
        read_with_retry(ai, today=TODAY)
    assert ai.calls == 1
