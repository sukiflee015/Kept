from datetime import date
from decimal import Decimal

from slipbot.ledger import Transaction, summarize

CATEGORIES = {"อาหาร": True, "เดินทาง": True, "โอนภายใน": False, "รายรับ": False}
TODAY = date(2026, 12, 5)


def tx(amount, category, day=TODAY):
    return Transaction(date=day, amount=Decimal(amount), category=category)


def test_today_sums_only_expenses_by_category():
    txs = [
        tx("60", "อาหาร"),
        tx("45.50", "อาหาร"),
        tx("30", "เดินทาง"),
        tx("1000", "โอนภายใน"),
        tx("5000", "รายรับ"),
    ]

    assert summarize(txs, CATEGORIES, TODAY, TODAY) == {
        "อาหาร": Decimal("105.50"),
        "เดินทาง": Decimal("30"),
    }


def test_slip_dated_yesterday_is_not_counted_today():
    txs = [tx("60", "อาหาร"), tx("99", "อาหาร", day=date(2026, 12, 4))]

    assert summarize(txs, CATEGORIES, TODAY, TODAY) == {"อาหาร": Decimal("60")}


def test_today_is_bangkok_today_even_when_utc_is_still_yesterday():
    from datetime import datetime, timezone

    from slipbot.ledger import bangkok_today

    assert bangkok_today(datetime(2026, 12, 4, 17, 30, tzinfo=timezone.utc)) == TODAY
    assert bangkok_today(datetime(2026, 12, 4, 16, 59, tzinfo=timezone.utc)) == date(2026, 12, 4)


def test_rows_read_back_from_the_sheet_are_summarized():
    from slipbot.ledger import COLUMNS, transactions_from_rows

    def row(**v):
        return [v.get(c, "") for c in COLUMNS]

    rows = [
        row(date="2026-12-05", amount="60.00", category="อาหาร"),
        row(date="2026-12-05", amount="1,250", category="อาหาร"),  # typed by hand in Sheets
        row(date="", amount="", category=""),  # blank row left after a manual delete
    ]

    txs = transactions_from_rows(rows)

    assert summarize(txs, CATEGORIES, TODAY, TODAY) == {"อาหาร": Decimal("1310.00")}


def test_sheet_dates_returned_as_serial_numbers_are_understood():
    from slipbot.ledger import COLUMNS, transactions_from_rows

    row = dict.fromkeys(COLUMNS, "")
    row.update(date=46361, amount=60, category="อาหาร")  # 46361 = 2026-12-05 in Sheets

    assert transactions_from_rows([list(row.values())])[0].date == TODAY


def test_refund_reduces_its_category():
    txs = [tx("500", "อาหาร"), tx("-120", "อาหาร")]

    assert summarize(txs, CATEGORIES, TODAY, TODAY) == {"อาหาร": Decimal("380")}
