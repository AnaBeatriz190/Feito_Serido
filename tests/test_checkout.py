import pytest
from postgrest.exceptions import APIError

from conftest import PRODUCT_ID
from routes import shop


@pytest.fixture
def checkout_form():
    return dict(
        name="Pessoa Teste",
        phone="83999999999",
        email="a@example.invalid",
        delivery_method="pickup",
        payment_method="pix",
    )


def test_checkout_validation(checkout_form):
    assert shop._validate_checkout(checkout_form) == {}
    errors = shop._validate_checkout(
        dict(checkout_form, name="", phone="1", delivery_method="delivery", payment_method="invalid", zip="123")
    )
    assert {"name", "phone", "payment_method", "street", "number", "district", "city", "state", "zip"} <= errors.keys()


def test_empty_checkout(client, login_as):
    login_as()
    r = client.get("/checkout")
    assert r.status_code == 302 and r.location == "/carrinho"


@pytest.mark.parametrize("failure", [False, True])
def test_place_order(client, login_as, monkeypatch, sb, product, checkout_form, failure):
    login_as()
    with client.session_transaction() as sess:
        sess["cart"] = {PRODUCT_ID: 2}
    public_db, _ = sb([product])
    order_db, q = sb({"code": "TESTE-123"})
    if failure:
        q.execute.side_effect = APIError({"code": "P0001", "message": "Estoque insuficiente"})
    monkeypatch.setattr(shop, "public_client", lambda: public_db)
    monkeypatch.setattr(shop, "user_client", lambda: order_db)
    response = client.post("/checkout", data=dict(checkout_form, price="0.01", total="0.01"))
    method, params = order_db.rpc.call_args.args
    assert method == "place_order"
    assert params["p_items"] == [{"product_id": PRODUCT_ID, "quantity": 2}]
    assert "price" not in params["p_customer"] and "total" not in params["p_customer"]
    with client.session_transaction() as sess:
        if failure:
            assert response.status_code == 200 and sess["cart"][PRODUCT_ID] == 2
            assert "Estoque insuficiente" in response.get_data(as_text=True)
        else:
            assert response.status_code == 302 and response.location.startswith("/pedidos/TESTE-123")
            assert "cart" not in sess


def test_checkout_stock_changed(client, login_as, monkeypatch, sb, product, checkout_form):
    login_as()
    with client.session_transaction() as sess:
        sess["cart"] = {PRODUCT_ID: 9}
    public_db, _ = sb([product])
    order_db, _ = sb()
    monkeypatch.setattr(shop, "public_client", lambda: public_db)
    monkeypatch.setattr(shop, "user_client", lambda: order_db)
    assert client.post("/checkout", data=checkout_form).status_code == 200
    order_db.rpc.assert_not_called()
    with client.session_transaction() as sess:
        assert sess["cart"][PRODUCT_ID] == 5


def test_anonymous_favorite(client):
    r = client.post(f"/favoritos/{PRODUCT_ID}", headers={"X-Requested-With": "fetch"})
    assert r.status_code == 401 and r.json["ok"] is False


@pytest.mark.parametrize("exists", [False, True])
def test_favorite_toggle(client, login_as, monkeypatch, sb, exists):
    login_as()
    db, q = sb([{"product_id": PRODUCT_ID}] if exists else [])
    monkeypatch.setattr(shop, "user_client", lambda: db)
    r = client.post(f"/favoritos/{PRODUCT_ID}", headers={"X-Requested-With": "fetch"})
    assert r.status_code == 200 and r.json["favorited"] is not exists
    if exists:
        q.delete.assert_called_once()
    else:
        q.insert.assert_called_once_with({"product_id": PRODUCT_ID})


@pytest.mark.parametrize(
    "rating,comment,valid", [("5", "Muito bom", True), ("6", "Muito bom", False), ("4", "x", False)]
)
def test_review_validation(client, login_as, monkeypatch, sb, rating, comment, valid):
    login_as()
    db, _ = sb({"id": PRODUCT_ID})
    reviews, q = sb([])
    monkeypatch.setattr(shop, "public_client", lambda: db)
    monkeypatch.setattr(shop, "user_client", lambda: reviews)
    r = client.post("/produtos/queijo-teste/avaliar", data={"rating": rating, "comment": comment})
    assert r.status_code == 302 and r.location.endswith("#avaliacoes")
    if valid:
        q.insert.assert_called_once_with({"product_id": PRODUCT_ID, "rating": 5, "comment": comment})
    else:
        q.insert.assert_not_called()


def test_cancel_order(client, login_as, monkeypatch, sb):
    login_as()
    db, _ = sb()
    monkeypatch.setattr(shop, "_load_order", lambda code: ({"id": "order-id", "code": code}, []))
    monkeypatch.setattr(shop, "user_client", lambda: db)
    r = client.post("/pedidos/TESTE-123/cancelar")
    assert r.status_code == 302 and r.location == "/pedidos/TESTE-123"
    db.rpc.assert_called_once_with("cancel_order", {"p_order_id": "order-id"})


def test_duplicate_review(client, login_as, monkeypatch, sb):
    login_as()
    db, _ = sb({"id": PRODUCT_ID})
    reviews, q = sb()
    q.execute.side_effect = APIError({"code": "23505", "message": "duplicate"})
    monkeypatch.setattr(shop, "public_client", lambda: db)
    monkeypatch.setattr(shop, "user_client", lambda: reviews)
    assert (
        client.post("/produtos/queijo-teste/avaliar", data={"rating": "5", "comment": "Muito bom"}).status_code == 302
    )
    with client.session_transaction() as sess:
        assert any("Você já avaliou" in msg for _, msg in sess["_flashes"])
