from slipbot.ledger import ref_from_qr

# Slip-verification QR: tag 00 holds nested TLV (00 API id, 01 bank code, 02 transaction ref),
# then 51 country and 91 CRC. Written out by hand from the layout, not generated.
SLIP_QR = "0041" "0006000001" "0103014" "02202025103112450012ABCD" "5102TH" "9104A1B2"
PROMPTPAY_QR = "00020101021129370016A000000677010111011300668123456785802TH530376463041234"


def test_transaction_ref_is_read_from_a_bank_slip_qr():
    assert ref_from_qr([SLIP_QR]) == "2025103112450012ABCD"


def test_promptpay_payment_qr_is_not_a_slip():
    assert ref_from_qr([PROMPTPAY_QR]) is None


def test_truncated_qr_is_ignored():
    assert ref_from_qr([SLIP_QR[:14]]) is None


def test_first_slip_qr_wins_when_the_image_has_several_codes():
    assert ref_from_qr(["https://example.com", PROMPTPAY_QR, SLIP_QR]) == "2025103112450012ABCD"


def test_no_codes_found():
    assert ref_from_qr([]) is None
