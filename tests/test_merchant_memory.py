from datetime import datetime, timezone

from slipbot.ledger import learn_category, merchant_key, remembered_category

NOW = datetime(2026, 12, 5, 5, 0, tzinfo=timezone.utc)  # 12:00 in Bangkok

CATEGORIES = {"อาหาร": True, "ช้อปปิ้ง": True, "อื่น ๆ": True}
# MerchantMap tab rows: merchant, category, updated_at
MEMORY = [["7-Eleven", "ช้อปปิ้ง", "2026-12-01T10:00:00+07:00"]]


def test_remembered_category_is_used_for_the_same_merchant_at_another_branch():
    assert remembered_category("7-ELEVEN สาขา 01234", MEMORY, CATEGORIES) == "ช้อปปิ้ง"


def test_new_merchant_has_no_remembered_category():
    assert remembered_category("ร้านข้าวมันไก่", MEMORY, CATEGORIES) is None


def test_remembered_category_that_was_deleted_from_categories_is_ignored():
    assert remembered_category("7-Eleven", MEMORY, {"อาหาร": True}) is None


def test_half_filled_row_typed_by_hand_is_skipped():
    assert remembered_category("Lotus", [["Lotus"], *MEMORY], CATEGORIES) is None


def test_blank_merchant_is_never_remembered():
    assert remembered_category("", [["", "อาหาร", ""]], CATEGORIES) is None


def test_branch_and_case_do_not_matter():
    assert merchant_key("7-ELEVEN สาขา 01234") == merchant_key("7-Eleven") == "7-eleven"


def test_spaces_do_not_matter():
    assert merchant_key("  ร้าน ข้าวมันไก่ ") == merchant_key("ร้านข้าวมันไก่")


def test_name_that_starts_with_the_word_branch_keeps_its_name():
    assert merchant_key("สาขาเพชรบุรีพาณิชย์") == "สาขาเพชรบุรีพาณิชย์"


def test_blank_merchant_has_no_key():
    assert merchant_key("") == merchant_key("   ") == ""


def test_confirming_without_changing_the_category_remembers_nothing():
    assert learn_category(MEMORY, "ร้านข้าวมันไก่", proposed="อาหาร", chosen="อาหาร", now=NOW) is None


def test_changed_category_for_a_new_merchant_adds_a_row():
    assert learn_category(MEMORY, "ร้านข้าวมันไก่", proposed="อื่น ๆ", chosen="อาหาร", now=NOW) == (
        "append", None, ["ร้านข้าวมันไก่", "อาหาร", "2026-12-05T12:00:00+07:00"],
    )


def test_changed_category_for_a_remembered_merchant_updates_its_row():
    memory = [["Lotus", "อาหาร", ""], *MEMORY]

    assert learn_category(memory, "7-ELEVEN สาขา 9", proposed="ช้อปปิ้ง", chosen="อาหาร", now=NOW) == (
        "update", 1, ["7-Eleven", "อาหาร", "2026-12-05T12:00:00+07:00"],
    )


def test_merchant_without_a_name_is_not_remembered():
    assert learn_category(MEMORY, "", proposed="อื่น ๆ", chosen="อาหาร", now=NOW) is None
