import json
from urllib.error import HTTPError

import pytest

from conftest import PRODUCT_ID
from routes import mercadopago_demo, shop

DEMO_URL = "/demonstracao/mercado-pago/"
CHECKOUT_URL = "/checkout"
SANDBOX_URL = "https://sandbox.mercadopago.com.br/checkout/v1/redirect?pref_id=test-pref"
TEST_TOKEN = "APP_USR_test-token-ficticio"
TEST_RETURN_BASE_URL = "https://feito-serido-dev.ngrok-free.app"


@pytest.fixture
def enabled_demo(app, monkeypatch):
    app.config["APP_ENV"] = "staging"
    app.config["MERCADOPAGO_TEST_DEMO_ENABLED"] = True
    monkeypatch.setenv("MERCADOPAGO_TEST_ACCESS_TOKEN", TEST_TOKEN)
    monkeypatch.setenv("MERCADOPAGO_TEST_RETURN_BASE_URL", TEST_RETURN_BASE_URL)


def checkout_form(payment_method="mercadopago_test"):
    return {
        "name": "Pessoa Teste",
        "phone": "83999999999",
        "email": "a@example.invalid",
        "delivery_method": "pickup",
        "payment_method": payment_method,
        "product_id": "id-controlado-pelo-navegador",
        "quantity": "99",
        "unit_price": "0.01",
    }


class FakeResponse:
    status = 201

    def __init__(self, body):
        self.body = json.dumps(body).encode()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self.body


def prepare_checkout(client, login_as, monkeypatch, sb, product, items):
    login_as()
    with client.session_transaction() as session:
        session["cart"] = items
    public_db, query = sb([product])
    order_db, _ = sb()
    monkeypatch.setattr(shop, "public_client", lambda: public_db)
    monkeypatch.setattr(shop, "user_client", lambda: order_db)
    return public_db, query, order_db


def test_staging_checkout_posts_backend_catalog_values_and_does_not_create_order_or_change_stock(
    client, enabled_demo, login_as, monkeypatch, sb, product
):
    _, query, order_db = prepare_checkout(client, login_as, monkeypatch, sb, product, {PRODUCT_ID: 2})
    captured = {}

    def fake_urlopen(api_request, timeout):
        captured["request"] = api_request
        captured["timeout"] = timeout
        return FakeResponse(
            {
                "id": "test-pref",
                "init_point": "https://www.mercadopago.com.br/checkout/v1/redirect?pref_id=production",
                "sandbox_init_point": SANDBOX_URL,
            }
        )

    monkeypatch.setattr(mercadopago_demo, "urlopen", fake_urlopen)
    response = client.post(CHECKOUT_URL, data=checkout_form())

    request = captured["request"]
    preference = json.loads(request.data)
    assert response.status_code == 303
    assert response.headers["Location"] == SANDBOX_URL
    assert request.get_header("Authorization") == f"Bearer {TEST_TOKEN}"
    assert preference["items"] == [
        {
            "id": PRODUCT_ID,
            "title": product["name"],
            "quantity": 2,
            "currency_id": "BRL",
            "unit_price": 28.0,
        }
    ]
    assert preference["auto_return"] == "approved"
    assert preference["back_urls"] == {
        outcome: f"{TEST_RETURN_BASE_URL}/demonstracao/mercado-pago/retorno/{outcome}"
        for outcome in ("success", "pending", "failure")
    }
    assert "payer" not in preference
    assert "localhost" not in json.dumps(preference["back_urls"])
    assert captured["timeout"] == 10
    assert product["stock"] == 5
    with client.session_transaction() as session:
        assert session["cart"] == {PRODUCT_ID: 2}
    order_db.rpc.assert_not_called()
    query.insert.assert_not_called()
    query.update.assert_not_called()
    query.delete.assert_not_called()
    assert TEST_TOKEN.encode() not in response.data


def test_multi_artisan_cart_hides_and_rejects_test_payment_without_api_call(
    client, enabled_demo, login_as, monkeypatch, sb, product
):
    second_product = dict(
        product, id="55555555-5555-4555-8555-555555555555", artisan_id="66666666-6666-4666-8666-666666666666"
    )
    login_as()
    with client.session_transaction() as session:
        session["cart"] = {PRODUCT_ID: 1, second_product["id"]: 1}
    public_db, query = sb([product, second_product])
    order_db, _ = sb()
    monkeypatch.setattr(shop, "public_client", lambda: public_db)
    monkeypatch.setattr(shop, "user_client", lambda: order_db)
    monkeypatch.setattr(
        mercadopago_demo,
        "urlopen",
        lambda *_args, **_kwargs: pytest.fail("Carrinho multiarteãs não deve criar preferência."),
    )

    page = client.get(CHECKOUT_URL)
    page_text = page.get_data(as_text=True)
    assert "Mercado Pago (teste) não está disponível" in page_text
    assert b'name="payment_method" value="mercadopago_test"' not in page.data

    response = client.post(CHECKOUT_URL, data=checkout_form())

    assert response.status_code == 200
    assert "uma única artesã" in response.get_data(as_text=True)
    order_db.rpc.assert_not_called()
    query.insert.assert_not_called()
    query.update.assert_not_called()
    query.delete.assert_not_called()


def test_stock_change_blocks_test_preference_until_cart_is_reviewed(
    client, enabled_demo, login_as, monkeypatch, sb, product
):
    product["stock"] = 1
    _, query, order_db = prepare_checkout(client, login_as, monkeypatch, sb, product, {PRODUCT_ID: 2})
    monkeypatch.setattr(
        mercadopago_demo,
        "urlopen",
        lambda *_args, **_kwargs: pytest.fail("Carrinho alterado não deve criar preferência."),
    )

    response = client.post(CHECKOUT_URL, data=checkout_form())

    assert response.status_code == 200
    assert b"Ajustamos" in response.data
    assert product["stock"] == 1
    with client.session_transaction() as session:
        assert session["cart"] == {PRODUCT_ID: 1}
    order_db.rpc.assert_not_called()
    query.insert.assert_not_called()
    query.update.assert_not_called()
    query.delete.assert_not_called()


@pytest.mark.parametrize("environment", ["development", "production"])
def test_test_payment_option_is_hidden_outside_authorized_staging(
    client, app, login_as, monkeypatch, sb, product, environment
):
    app.config["APP_ENV"] = environment
    app.config["MERCADOPAGO_TEST_DEMO_ENABLED"] = True
    login_as()
    with client.session_transaction() as session:
        session["cart"] = {PRODUCT_ID: 1}
    public_db, _ = sb([product])
    monkeypatch.setattr(shop, "public_client", lambda: public_db)

    response = client.get(CHECKOUT_URL)

    assert response.status_code == 200
    assert b"Mercado Pago (teste)" not in response.data


def test_staging_demo_page_requires_explicit_flag(client, app):
    app.config["APP_ENV"] = "staging"
    app.config["MERCADOPAGO_TEST_DEMO_ENABLED"] = False
    assert client.get(DEMO_URL).status_code == 404

    app.config["MERCADOPAGO_TEST_DEMO_ENABLED"] = True
    response = client.get(DEMO_URL)
    assert response.status_code == 200
    assert b"pelo fluxo normal" in response.data


@pytest.mark.parametrize(
    "outcome,title",
    [
        ("success", "Retorno de sucesso recebido (não confirmado)"),
        ("pending", "Retorno pendente recebido (não confirmado)"),
        ("failure", "Retorno de falha recebido (não confirmado)"),
    ],
)
def test_return_pages_never_claim_financial_confirmation(client, enabled_demo, outcome, title):
    response = client.get(
        f"{DEMO_URL}retorno/{outcome}?status=approved&payment_id=private-id",
        follow_redirects=True,
    )
    page_text = response.get_data(as_text=True)

    assert response.status_code == 200
    assert title in page_text
    assert "não comprova pagamento aprovado" in page_text
    assert "private-id" not in page_text
    assert "Nenhum pedido foi criado" in page_text


@pytest.mark.parametrize(
    "return_base_url",
    [
        "http://127.0.0.1:5000",
        "https://localhost:5000",
        "https://127.0.0.1",
        "https://staging.example.test",
    ],
)
def test_local_or_non_https_return_urls_block_preference_creation(
    client, enabled_demo, login_as, monkeypatch, sb, product, return_base_url
):
    monkeypatch.setenv("MERCADOPAGO_TEST_RETURN_BASE_URL", return_base_url)
    _, _, order_db = prepare_checkout(client, login_as, monkeypatch, sb, product, {PRODUCT_ID: 1})
    monkeypatch.setattr(
        mercadopago_demo,
        "urlopen",
        lambda *_args, **_kwargs: pytest.fail("URL de retorno insegura não deve criar preferência."),
    )

    response = client.post(CHECKOUT_URL, data=checkout_form())

    assert response.status_code == 200
    assert "URL pública HTTPS" in response.get_data(as_text=True)
    order_db.rpc.assert_not_called()


def test_missing_test_credential_does_not_call_api_or_create_order(
    client, enabled_demo, login_as, monkeypatch, sb, product
):
    monkeypatch.delenv("MERCADOPAGO_TEST_ACCESS_TOKEN")
    _, _, order_db = prepare_checkout(client, login_as, monkeypatch, sb, product, {PRODUCT_ID: 1})
    monkeypatch.setattr(
        mercadopago_demo,
        "urlopen",
        lambda *_args, **_kwargs: pytest.fail("Sem credencial não deve chamar a API."),
    )

    response = client.post(CHECKOUT_URL, data=checkout_form())

    assert response.status_code == 200
    assert b"credencial de teste do Mercado Pago" in response.data
    order_db.rpc.assert_not_called()


def test_checkout_csrf_failure_does_not_call_api_or_create_order(
    client, app, enabled_demo, login_as, monkeypatch, sb, product
):
    app.config["WTF_CSRF_ENABLED"] = True
    _, _, order_db = prepare_checkout(client, login_as, monkeypatch, sb, product, {PRODUCT_ID: 1})
    monkeypatch.setattr(
        mercadopago_demo,
        "urlopen",
        lambda *_args, **_kwargs: pytest.fail("CSRF inválido não deve chamar a API."),
    )

    response = client.post(CHECKOUT_URL, data=checkout_form())

    assert response.status_code == 302
    order_db.rpc.assert_not_called()


@pytest.mark.parametrize(
    "api_result",
    [
        {"init_point": "https://www.mercadopago.com.br/checkout/v1/redirect?pref_id=prod"},
        {"sandbox_init_point": "https://attacker.invalid/checkout/v1/redirect?pref_id=prod"},
        {"sandbox_init_point": "http://sandbox.mercadopago.com.br/checkout/v1/redirect?pref_id=test"},
    ],
)
def test_api_failure_and_unsafe_checkout_urls_are_not_used(
    client, enabled_demo, login_as, monkeypatch, sb, product, api_result
):
    _, _, order_db = prepare_checkout(client, login_as, monkeypatch, sb, product, {PRODUCT_ID: 1})
    monkeypatch.setattr(
        mercadopago_demo,
        "urlopen",
        lambda *_args, **_kwargs: FakeResponse(api_result),
    )

    response = client.post(CHECKOUT_URL, data=checkout_form())

    assert response.status_code == 200
    response_text = response.get_data(as_text=True)
    assert "Não foi possível iniciar o checkout de teste" in response_text
    assert b"mercadopago.com.br/checkout/v1/redirect?pref_id=prod" not in response.data
    order_db.rpc.assert_not_called()


def test_provider_http_error_is_safe_and_does_not_create_order(
    client, enabled_demo, login_as, monkeypatch, sb, product
):
    _, _, order_db = prepare_checkout(client, login_as, monkeypatch, sb, product, {PRODUCT_ID: 1})

    def fail(*_args, **_kwargs):
        raise HTTPError(mercadopago_demo.PREFERENCES_API_URL, 401, "sensitive provider error", {}, None)

    monkeypatch.setattr(mercadopago_demo, "urlopen", fail)
    response = client.post(CHECKOUT_URL, data=checkout_form())

    assert response.status_code == 200
    response_text = response.get_data(as_text=True)
    assert "Não foi possível iniciar o checkout de teste" in response_text
    assert b"sensitive provider error" not in response.data
    order_db.rpc.assert_not_called()
