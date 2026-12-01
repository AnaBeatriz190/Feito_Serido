from decimal import Decimal
from io import BytesIO
from unittest.mock import MagicMock

import pytest
from postgrest.exceptions import APIError
from werkzeug.datastructures import FileStorage

from core import helpers as h


@pytest.mark.parametrize(
    "raw,expected", [("1.234,56", "1234.56"), ("28,00", "28.00"), ("R$ 12,00", "12.00"), ("16.50", "16.50")]
)
def test_parse_price(raw, expected):
    assert h.parse_price(raw) == Decimal(expected)


@pytest.mark.parametrize("raw", ["", "abc", "0", None])
def test_invalid_price(raw):
    assert h.parse_price(raw) is None


def test_negative_price_rejected():
    assert h.parse_price("-28,00") is None


def test_formatting():
    assert h.brl(Decimal("1234.56")) == "R$ 1.234,56"
    assert h.format_date("2026-11-30T13:09:00Z", with_time=True) == "30/11/2026 13:09"
    assert h.slugify(" Queijo Bêbado / Picuí ") == "queijo-bebado-picui"
    assert h.initials("Pedro Reginaldo") == "PR"
    assert h.whatsapp_link("(83) 99999-9999") == "https://wa.me/5583999999999"
    assert h.whatsapp_link("123") is None


@pytest.mark.parametrize("raw,expected", [("5", 5), ("0", None), ("6", None), ("abc", None), ("2.5", None)])
def test_integer_bounds(raw, expected):
    assert h.parse_int(raw, minimum=1, maximum=5) == expected


@pytest.mark.parametrize("target", ["https://example.invalid/", "//example.invalid/", "javascript:alert(1)"])
def test_external_redirect_rejected(app, target):
    with app.test_request_context("/conta/entrar", query_string={"next": target}):
        assert h.safe_next() == "/"


def test_internal_redirect(app):
    with app.test_request_context("/conta/entrar?next=/checkout"):
        assert h.safe_next() == "/checkout"


@pytest.mark.parametrize(
    "head,mime",
    [
        (b"\xff\xd8\xffhello", "image/jpeg"),
        (b"\x89PNG\r\n\x1a\n", "image/png"),
        (b"RIFF1234WEBP", "image/webp"),
        (b"<svg>", None),
    ],
)
def test_image_signature(head, mime):
    assert h.detect_image_type(head) == mime


def test_invalid_upload_never_reaches_storage(app):
    db = MagicMock()
    with app.app_context(), pytest.raises(h.ImageError):
        h.upload_images(db, "user-test", [FileStorage(BytesIO(b"not an image"), filename="fake.jpg")])
    db.storage.from_.assert_not_called()


def test_oversized_upload(app):
    app.config["MAX_IMAGE_BYTES"] = 8
    db = MagicMock()
    with app.app_context(), pytest.raises(h.ImageError):
        h.upload_images(db, "user-test", [FileStorage(BytesIO(b"\xff\xd8\xff" + b"a" * 10), filename="big.jpg")])
    db.storage.from_.assert_not_called()


def test_upload_valid_signature(app):
    db = MagicMock()
    bucket = db.storage.from_.return_value
    bucket.get_public_url.return_value = "https://example.invalid/image.jpg"
    data = b"\xff\xd8\xfftest"
    with app.app_context():
        assert h.upload_images(db, "user-test", [FileStorage(BytesIO(data), filename="photo.jpg")]) == [
            "https://example.invalid/image.jpg"
        ]
    path, content, options = bucket.upload.call_args.args
    assert path.startswith("user-test/") and path.endswith(".jpg")
    assert content == data and options["content-type"] == "image/jpeg"


@pytest.mark.parametrize(
    "code,message",
    [
        ("23505", "Este registro já existe."),
        ("42501", "Você não tem permissão para esta ação."),
        ("P0001", "Sem estoque"),
    ],
)
def test_db_error_translation(app, code, message):
    with app.app_context():
        assert h.error_message(APIError({"code": code, "message": "Sem estoque"})) == message
