from decimal import Decimal
from unittest.mock import MagicMock

import pytest

from conftest import ARTISAN_ID, PRODUCT_ID
from core import catalog
from routes import painel


@pytest.fixture
def form(monkeypatch):
    monkeypatch.setattr(catalog, "categories", lambda: [{"id": 1, "name": "Alimentos", "slug": "alimentos"}])
    return dict(
        name="Queijo teste", description="Descrição", category_id="1", price="28,00", stock="5", status="published"
    )


@pytest.mark.parametrize(
    "changes,field",
    [
        ({"name": ""}, "name"),
        ({"category_id": "99"}, "category_id"),
        ({"price": "0"}, "price"),
        ({"stock": "-1"}, "stock"),
        ({"made_to_order": "on", "production_days": ""}, "production_days"),
    ],
)
def test_product_validation(app, form, changes, field):
    with app.test_request_context(method="POST", data=dict(form, **changes)):
        _, errors = painel._product_form_from_request()
        assert field in errors


def test_made_to_order(app, form):
    with app.test_request_context(method="POST", data=dict(form, made_to_order="on", production_days="7", stock="")):
        data, errors = painel._product_form_from_request()
        assert not errors
        payload = painel._product_payload(data)
        assert payload["made_to_order"] and payload["production_days"] == 7 and payload["stock"] == 0
        assert Decimal(payload["price"]) == Decimal("28")


def test_create_product(client, login_as, monkeypatch, sb, form):
    login_as("artisan")
    db, q = sb([{"status": "published"}])
    monkeypatch.setattr(painel, "user_client", lambda: db)
    r = client.post("/painel/produtos/novo", data=form)
    assert r.status_code == 302 and r.location == "/painel/produtos"
    payload = q.insert.call_args.args[0]
    assert payload["artisan_id"] == ARTISAN_ID and payload["price"] == "28.00"
    assert payload["slug"].startswith("queijo-teste-") and payload["stock"] == 5


def test_invalid_product_no_insert(client, login_as, monkeypatch, form):
    login_as("artisan")
    fake = MagicMock()
    monkeypatch.setattr(painel, "user_client", fake)
    r = client.post("/painel/produtos/novo", data=dict(form, price=""))
    assert r.status_code == 200
    fake.assert_not_called()


def test_product_ownership_filter(client, login_as, monkeypatch, sb):
    login_as("artisan")
    db, q = sb(None)
    monkeypatch.setattr(painel, "user_client", lambda: db)
    r = client.post(f"/painel/produtos/{PRODUCT_ID}/excluir")
    assert r.status_code == 404
    q.eq.assert_any_call("artisan_id", ARTISAN_ID)
    q.delete.assert_not_called()


def test_product_status(client, login_as, monkeypatch, sb, product):
    login_as("artisan")
    db, q = sb(product)
    monkeypatch.setattr(painel, "user_client", lambda: db)
    r = client.post(f"/painel/produtos/{PRODUCT_ID}/status", data={"status": "archived"})
    assert r.status_code == 302
    q.update.assert_called_once_with({"status": "archived"})


def test_invalid_status(client, login_as, monkeypatch, sb, product):
    login_as("artisan")
    db, q = sb(product)
    monkeypatch.setattr(painel, "user_client", lambda: db)
    assert client.post(f"/painel/produtos/{PRODUCT_ID}/status", data={"status": "invalid"}).status_code == 400
    q.update.assert_not_called()


def test_edit_product(client, login_as, monkeypatch, sb, product, form):
    login_as("artisan")
    db, q = sb(product)
    monkeypatch.setattr(painel, "user_client", lambda: db)
    r = client.post(f"/painel/produtos/{PRODUCT_ID}/editar", data=dict(form, price="30,00"))
    assert r.status_code == 302 and r.location == "/painel/produtos"
    assert q.update.call_args.args[0]["price"] == "30.00"
    q.eq.assert_any_call("artisan_id", ARTISAN_ID)


def test_delete_own_product(client, login_as, monkeypatch, sb, product):
    login_as("artisan")
    db, q = sb(product)
    monkeypatch.setattr(painel, "user_client", lambda: db)
    assert client.post(f"/painel/produtos/{PRODUCT_ID}/excluir").status_code == 302
    q.delete.assert_called_once()
    q.eq.assert_any_call("artisan_id", ARTISAN_ID)


def test_empty_dashboard(client, login_as, monkeypatch, sb):
    login_as("artisan")
    db, q = sb([])
    monkeypatch.setattr(painel, "user_client", lambda: db)
    assert client.get("/painel/").status_code == 200
    q.eq.assert_any_call("artisan_id", ARTISAN_ID)


def test_group_orders_excludes_cancelled():
    items = [
        dict(order_id="o1", status="pending", line_total="28.00"),
        dict(order_id="o1", status="cancelled", line_total="12.00"),
        dict(order_id="o2", status="delivered", line_total="16.00"),
    ]
    first, second = painel._group_by_order(items)
    assert first["total"] == Decimal("28.00") and first["needs_action"] and first["status"] == "pending"
    assert second["total"] == Decimal("16.00") and not second["needs_action"]


def test_update_order_item(client, login_as, monkeypatch, sb):
    login_as("artisan")
    db, _ = sb()
    monkeypatch.setattr(painel, "user_client", lambda: db)
    r = client.post("/painel/pedidos/itens/1/status", data={"status": "confirmed"})
    assert r.status_code == 302 and r.location == "/painel/pedidos"
    db.rpc.assert_called_once_with("set_order_item_status", {"p_item_id": 1, "p_status": "confirmed"})
