from types import SimpleNamespace

from slipbot.ledger import split_attachments


def att(filename, content_type):
    return SimpleNamespace(filename=filename, content_type=content_type)


def test_images_are_read_and_pdfs_are_turned_away():
    a, b, pdf = att("slip.jpg", "image/jpeg"), att("receipt.png", "image/png"), att("bill.pdf", "application/pdf")

    images, unsupported = split_attachments([a, pdf, b])

    assert images == [a, b]  # in the order they were sent
    assert unsupported == [pdf]


def test_attachment_without_a_content_type_is_judged_by_its_extension():
    jpg, doc = att("IMG_0012.JPG", None), att("notes.docx", None)

    assert split_attachments([jpg, doc]) == ([jpg], [doc])
