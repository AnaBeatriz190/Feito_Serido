from decimal import Decimal

import pytest
from flask import session

from conftest import ARTISAN_ID, PRODUCT_ID
from core import cart
from routes import shop


def test_cart_session_operations(app):
    with app.test_request_context():
        assert cart.count() == 0
        assert cart.add(PRODUCT_ID, 2) == 2
        assert cart.add(PRODUCT_ID, 4, limit=5) == 5
        cart.set_quantity(PRODUCT_ID, 200)
        assert cart.count() == 99
        cart.remove(PRODUCT_ID)
        assert cart.items() == {}
        cart.add(PRODUCT_ID)
        cart.clear()
        assert "cart" not in session


def test_invalid_uuid(app):
    with app.test_request_context():
        assert cart.add("invalid", 3) == 0
        cart.set_quantity("invalid", 2)
        assert cart.items() == {}


@pytest.mark.parametrize(
    "changes,qty,expected",
    [
        ({}, 2, 2),
        ({"stock": 2}, 5, 2),
        ({"stock": 0}, 2, 0),
        ({"status": "draft"}, 2, 0),
        ({"stock": 0, "made_to_order": True}, 3, 3),
    ],
)
def test_build_cart(app, monkeypatch, sb, product, changes, qty, expected):
    product.update(changes)
    db, q = sb([product])
    monkeypatch.setattr(shop, "public_client", lambda: db)
    with app.test_request_context():
        cart.add(PRODUCT_ID, qty)
        result = shop.build_cart()
        assert result["count"] == expected
        assert result["subtotal"] == Decimal("28.00") * expected
        assert cart.count() == expected
        assert bool(result["warnings"]) == (qty != expected)
    q.in_.assert_called_once_with("id", [PRODUCT_ID])


def test_cart_missing_product(app, monkeypatch, sb):
    db, _ = sb([])
    monkeypatch.setattr(shop, "public_client", lambda: db)
    with app.test_request_context():
        cart.add(PRODUCT_ID)
        assert shop.build_cart()["warnings"]
        assert cart.count() == 0


@pytest.mark.parametrize("changes,code", [({}, 200), ({"stock": 0}, 409), ({"made_to_order": True, "stock": 0}, 200)])
def test_add_route(client, monkeypatch, sb, product, changes, code):
    product.update(changes)
    db, q = sb(product)
    monkeypatch.setattr(shop, "public_client", lambda: db)
    r = client.post(
        "/carrinho/adicionar", data={"product_id": PRODUCT_ID, "quantity": "2"}, headers={"X-Requested-With": "fetch"}
    )
    assert r.status_code == code
    assert r.json["ok"] == (code == 200)
    assert r.json["cart_count"] == (2 if code == 200 else 0)
    q.eq.assert_any_call("status", "published")


def test_cannot_buy_own_product(client, login_as, monkeypatch, sb, product):
    login_as("artisan", ARTISAN_ID)
    db, _ = sb(product)
    monkeypatch.setattr(shop, "public_client", lambda: db)
    r = client.post("/carrinho/adicionar", data={"product_id": PRODUCT_ID}, headers={"X-Requested-With": "fetch"})
    assert r.status_code == 409 and r.json["cart_count"] == 0


def test_update_and_remove(client, monkeypatch, sb, product):
    db, _ = sb(product)
    monkeypatch.setattr(shop, "public_client", lambda: db)
    client.post("/carrinho/adicionar", data={"product_id": PRODUCT_ID})
    assert client.post("/carrinho/atualizar", data={"product_id": PRODUCT_ID, "quantity": 99}).status_code == 302
    with client.session_transaction() as sess:
        assert sess["cart"][PRODUCT_ID] == 5
    client.post("/carrinho/remover", data={"product_id": PRODUCT_ID})
    with client.session_transaction() as sess:
        assert sess["cart"] == {}
