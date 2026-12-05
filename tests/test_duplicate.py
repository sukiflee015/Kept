from slipbot.ledger import COLUMNS, find_duplicate


def row(**v):
    return [v.get(c, "") for c in COLUMNS]


ROWS = [
    row(id="a1", date="2026-12-05", merchant="ร้านข้าวมันไก่", amount=60, ref_no="REF111", image_hash="hash-a"),
    row(id="b2", date="2026-12-05", merchant="7-Eleven", amount=45, ref_no="", image_hash="hash-b"),
]


def test_same_ref_no_is_a_duplicate_even_from_a_new_screenshot():
    assert find_duplicate("REF111", "hash-new", ROWS)["id"] == "a1"


def test_same_image_is_a_duplicate():
    assert find_duplicate("", "hash-b", ROWS)["id"] == "b2"


def test_new_slip_is_not_a_duplicate():
    assert find_duplicate("REF999", "hash-new", ROWS) is None


def test_blank_ref_no_never_matches_other_blank_ref_nos():
    assert find_duplicate("", "hash-new", ROWS) is None


def test_same_amount_alone_is_not_a_duplicate():
    assert find_duplicate("REF222", "hash-c", [row(id="c", amount=60, ref_no="REF333")]) is None


def test_slip_whose_row_was_deleted_by_hand_can_be_sent_again():
    assert find_duplicate("REF111", "hash-a", ROWS[1:]) is None


def test_ref_no_stored_as_a_number_by_sheets_still_matches():
    assert find_duplicate("2025103112450012", "", [row(id="d", ref_no=2025103112450012)])["id"] == "d"
