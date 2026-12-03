import re
from unittest.mock import MagicMock

from conftest import PRODUCT_ID
from routes import shop


def test_csrf_missing_token_blocks_post(app, client, monkeypatch):
    app.config["WTF_CSRF_ENABLED"] = True
    fetch = MagicMock()
    monkeypatch.setattr(shop, "_fetch_product", fetch)
    r = client.post("/carrinho/adicionar", data={"product_id": PRODUCT_ID})
    assert r.status_code == 302
    fetch.assert_not_called()
    with client.session_transaction() as sess:
        assert any("formulário expirou" in msg for _, msg in sess["_flashes"])


def test_csrf_valid_token_allows_post(app, client, monkeypatch, product):
    app.config["WTF_CSRF_ENABLED"] = True
    monkeypatch.setattr(shop, "_fetch_product", lambda _: product)
    html = client.get("/conta/entrar").get_data(as_text=True)
    token = re.search(r'name="csrf_token"\s+value="([^"]+)"', html).group(1)
    response = client.post(
        "/carrinho/adicionar",
        data={"product_id": PRODUCT_ID, "csrf_token": token},
        headers={"X-Requested-With": "fetch"},
    )
    assert response.status_code == 200 and response.json["cart_count"] == 1


def test_cookie_flags(client):
    response = client.get("/conta/entrar")
    cookie = response.headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie
