from decimal import Decimal
from unittest.mock import MagicMock

import pytest
from postgrest.exceptions import APIError

from core import catalog, supabase
from routes import public


@pytest.mark.parametrize(
    "path",
    [
        "/sobre",
        "/como-funciona",
        "/conta/entrar",
        "/conta/cadastrar",
        "/conta/recuperar-senha",
        "/carrinho",
        "/static/css/app.css",
        "/static/js/app.js",
    ],
)
def test_public_pages(client, path):
    r = client.get(path)
    assert r.status_code == 200
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "SAMEORIGIN"


def test_not_found(client):
    assert client.get("/nao-existe").status_code == 404


def test_legacy_redirect(client):
    r = client.get("/catalogo.html")
    assert r.status_code == 301 and r.location == "/produtos"


def test_missing_configuration(client):
    assert client.get("/produtos").status_code == 503


def test_missing_schema(client, monkeypatch):
    def fail(**kwargs):
        raise APIError({"code": "PGRST205", "message": "missing table"})

    monkeypatch.setattr(catalog, "search_products", fail)
    assert client.get("/produtos").status_code == 503


def test_search_filters(app, monkeypatch, sb):
    db, q = sb([], 25)
    monkeypatch.setattr(catalog, "public_client", lambda: db)
    with app.app_context():
        assert catalog.search_products(
            query="queijo,()",
            category_id=3,
            sort="menor-preco",
            page=2,
            min_price=Decimal("10"),
            max_price=Decimal("30"),
        ) == ([], 25)
    q.eq.assert_any_call("status", "published")
    q.eq.assert_any_call("category_id", 3)
    q.or_.assert_called_once_with("name.ilike.*queijo*,description.ilike.*queijo*")
    q.gte.assert_called_once_with("price", "10")
    q.lte.assert_called_once_with("price", "30")
    q.order.assert_any_call("price", desc=False)
    q.range.assert_called_once_with(12, 23)


def test_combined_search_and_availability(app, monkeypatch, sb):
    db, q = sb([], 0)
    monkeypatch.setattr(catalog, "public_client", lambda: db)
    params = q.request.params
    with app.app_context():
        catalog.search_products(query="queijo", available_only=True)
    params.add.assert_called_once_with(
        "and", "(or(name.ilike.*queijo*,description.ilike.*queijo*),or(stock.gt.0,made_to_order.is.true))"
    )


def test_categories_cache(app, monkeypatch, sb):
    db, q = sb([{"id": 1, "slug": "alimentos", "name": "Alimentos"}])
    monkeypatch.setattr(catalog, "public_client", lambda: db)
    with app.app_context():
        assert catalog.category_by_slug("alimentos")["id"] == 1
        assert catalog.category_by_slug("invalid") is None
    q.execute.assert_called_once()


def test_catalog_renders_product(client, monkeypatch, product):
    search = MagicMock(return_value=([product], 1))
    monkeypatch.setattr(catalog, "search_products", search)
    monkeypatch.setattr(catalog, "categories", lambda: [])
    r = client.get("/produtos?q=queijo&ordem=menor-preco")
    assert r.status_code == 200
    assert "Queijo teste" in r.get_data(as_text=True) and "R$ 28,00" in r.get_data(as_text=True)
    assert search.call_args.kwargs["query"] == "queijo"


def test_catalog_out_of_range(client, monkeypatch):
    monkeypatch.setattr(catalog, "search_products", lambda **kwargs: ([], 13))
    r = client.get("/produtos?pagina=99")
    assert r.status_code == 302 and "pagina=2" in r.location


def test_product_not_found(client, monkeypatch, sb):
    db, _ = sb(None)
    monkeypatch.setattr(public, "public_client", lambda: db)
    assert client.get("/produtos/inexistente").status_code == 404


def test_public_client_cached_per_app(app, monkeypatch):
    build = MagicMock()
    monkeypatch.setattr(supabase, "_build", build)
    with app.app_context():
        assert supabase.public_client() is supabase.public_client()
    build.assert_called_once_with()


def test_user_client_uses_access_token(app, monkeypatch):
    from flask import session

    build = MagicMock()
    monkeypatch.setattr(supabase, "_build", build)
    with app.test_request_context():
        session["auth"] = {"access_token": "fake-user-token"}
        assert supabase.user_client() is supabase.user_client()
    build.assert_called_once_with(access_token="fake-user-token")


def test_home_renders(client, monkeypatch, sb, product):
    db, _ = sb([])
    monkeypatch.setattr(public, "public_client", lambda: db)
    monkeypatch.setattr(catalog, "featured_products", lambda limit: [product])
    monkeypatch.setattr(catalog, "categories", lambda: [])
    response = client.get("/")
    assert response.status_code == 200 and "Queijo teste" in response.get_data(as_text=True)
