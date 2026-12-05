import io

from PIL import Image

from slipbot.ledger import shrink_image


def png(w, h, mode="RGB"):
    buf = io.BytesIO()
    Image.new(mode, (w, h)).save(buf, "PNG")
    return buf.getvalue()


def size_of(data):
    with Image.open(io.BytesIO(data)) as img:
        return img.format, img.size


def test_large_phone_photo_is_shrunk_keeping_its_shape():
    assert size_of(shrink_image(png(3024, 4032))) == ("JPEG", (1200, 1600))


def test_small_screenshot_is_not_enlarged():
    assert size_of(shrink_image(png(800, 600))) == ("JPEG", (800, 600))


def test_transparent_png_becomes_a_jpeg():
    assert size_of(shrink_image(png(400, 300, mode="RGBA"))) == ("JPEG", (400, 300))
