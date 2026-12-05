from slipbot.ledger import FALLBACK_CATEGORY, resolve_category

CATEGORIES = {"อาหาร": True, "เดินทาง": True, "อื่น ๆ": True, "รายรับ": False}


def test_known_category_is_kept():
    assert resolve_category("เดินทาง", CATEGORIES) == "เดินทาง"


def test_category_the_ai_made_up_becomes_other():
    assert resolve_category("ค่ากาแฟ", CATEGORIES) == FALLBACK_CATEGORY == "อื่น ๆ"


def test_missing_category_becomes_other():
    assert resolve_category("", CATEGORIES) == "อื่น ๆ"


def test_category_just_added_in_the_sheet_is_usable():
    assert resolve_category("สัตว์เลี้ยง", {**CATEGORIES, "สัตว์เลี้ยง": True}) == "สัตว์เลี้ยง"


def test_whitespace_from_the_ai_is_ignored():
    assert resolve_category(" อาหาร ", CATEGORIES) == "อาหาร"
