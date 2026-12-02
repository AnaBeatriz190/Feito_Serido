import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from flask import session

from conftest import BUYER_ID
from core import auth, supabase
from routes import account


@pytest.mark.parametrize(
    "path",
    [
        "/checkout",
        "/conta/perfil",
        "/conta/pedidos",
        "/conta/favoritos",
        "/painel/",
        "/painel/produtos/novo",
        "/pedidos/TESTE",
    ],
)
def test_login_required(client, path):
    response = client.get(path)
    assert response.status_code == 302
    assert response.location.startswith("/conta/entrar?next=")


def test_buyer_cannot_access_panel(client, login_as):
    login_as()
    response = client.get("/painel/")
    assert response.status_code == 302 and response.location == "/conta/perfil"


def test_invalid_login_does_not_contact_db(client, monkeypatch):
    fake = MagicMock()
    monkeypatch.setattr(account, "auth_client", fake)
    r = client.post("/conta/entrar", data={"email": "invalido", "password": ""})
    assert r.status_code == 200 and "Informe e-mail e senha." in r.get_data(as_text=True)
    fake.assert_not_called()


def test_wrong_password(client, monkeypatch):
    fake = MagicMock()
    fake.auth.sign_in_with_password.side_effect = Exception("Invalid login credentials")
    monkeypatch.setattr(account, "auth_client", lambda: fake)
    r = client.post("/conta/entrar", data={"email": "a@example.invalid", "password": "wrong"})
    assert r.status_code == 200 and "E-mail ou senha incorretos." in r.get_data(as_text=True)
    with client.session_transaction() as sess:
        assert "auth" not in sess


def test_login_success(client, monkeypatch, sb):
    fake = MagicMock()
    tokens = SimpleNamespace(
        access_token="fake",
        refresh_token="fake-refresh",
        expires_at=int(time.time()) + 3600,
        user=SimpleNamespace(id=BUYER_ID, email="a@example.invalid"),
    )
    fake.auth.sign_in_with_password.return_value = SimpleNamespace(session=tokens)
    db, q = sb({"role": "buyer", "full_name": "Pessoa Teste"})
    monkeypatch.setattr(account, "auth_client", lambda: fake)
    monkeypatch.setattr(auth, "user_client", lambda: db)
    r = client.post("/conta/entrar?next=/checkout", data={"email": " A@EXAMPLE.INVALID ", "password": "fake-password"})
    assert r.status_code == 302 and r.location == "/checkout"
    fake.auth.sign_in_with_password.assert_called_once_with({"email": "a@example.invalid", "password": "fake-password"})
    q.eq.assert_called_once_with("id", BUYER_ID)
    with client.session_transaction() as sess:
        assert sess["auth"]["user_id"] == BUYER_ID and sess["profile"]["role"] == "buyer"


def test_logout(client, login_as):
    login_as()
    assert client.post("/conta/sair").status_code == 302
    with client.session_transaction() as sess:
        assert "auth" not in sess and "profile" not in sess


@pytest.fixture
def register_form():
    return dict(
        full_name="Pessoa Teste",
        email="a@example.invalid",
        phone="83999999999",
        password="password123",
        password_confirm="password123",
        role="buyer",
        store_name="",
        city="",
        terms=True,
    )


@pytest.mark.parametrize(
    "changes,field",
    [
        ({"full_name": ""}, "full_name"),
        ({"email": "invalid"}, "email"),
        ({"phone": "1"}, "phone"),
        ({"password": "123"}, "password"),
        ({"password_confirm": "different"}, "password_confirm"),
        ({"terms": False}, "terms"),
        ({"role": "artisan"}, "store_name"),
    ],
)
def test_register_validation(register_form, changes, field):
    register_form.update(changes)
    assert field in account._validate_register(register_form)


def test_register_confirmation(client, monkeypatch, register_form):
    fake = MagicMock()
    fake.auth.sign_up.return_value = SimpleNamespace(session=None)
    monkeypatch.setattr(account, "auth_client", lambda: fake)
    register_form["terms"] = "on"
    response = client.post("/conta/cadastrar", data=register_form)
    assert response.status_code == 200
    args = fake.auth.sign_up.call_args.args[0]
    assert args["options"]["data"]["role"] == "buyer"
    assert args["options"]["email_redirect_to"].endswith("/conta/callback")
    assert register_form["email"] in response.get_data(as_text=True)


def test_expired_session_cleared(client, login_as, monkeypatch):
    login_as()
    with client.session_transaction() as sess:
        sess["auth"] = dict(sess["auth"], expires_at=0)
    fake = MagicMock()
    fake.auth.refresh_session.side_effect = RuntimeError("expired")
    monkeypatch.setattr(auth, "auth_client", lambda: fake)
    assert client.get("/conta/perfil").location.startswith("/conta/entrar")
    with client.session_transaction() as sess:
        assert "auth" not in sess


def test_pkce_storage(app):
    with app.test_request_context():
        storage = supabase.FlaskSessionStorage()
        assert storage.get_item("verifier") is None
        storage.set_item("verifier", "fake")
        assert storage.get_item("verifier") == "fake"
        storage.remove_item("verifier")
        assert storage.KEY not in session


@pytest.mark.parametrize("unknown", [False, True])
def test_password_recovery_does_not_disclose_account(client, monkeypatch, unknown):
    fake = MagicMock()
    if unknown:
        fake.auth.reset_password_for_email.side_effect = RuntimeError("user not found")
    monkeypatch.setattr(account, "auth_client", lambda: fake)
    r = client.post("/conta/recuperar-senha", data={"email": "a@example.invalid"})
    assert r.status_code == 302 and r.location == "/conta/entrar"
    fake.auth.reset_password_for_email.assert_called_once()
    with client.session_transaction() as sess:
        assert any("Se houver uma conta" in message for _, message in sess["_flashes"])


def test_password_update(client, login_as, monkeypatch):
    login_as()
    fake = MagicMock()
    monkeypatch.setattr(account, "auth_client", lambda: fake)
    r = client.post("/conta/nova-senha", data={"password": "new-password123", "password_confirm": "new-password123"})
    assert r.status_code == 302 and r.location == "/conta/perfil"
    fake.auth.update_user.assert_called_once_with({"password": "new-password123"})


def test_account_favorites_excludes_drafts(client, login_as, monkeypatch, sb, product):
    login_as()
    db, q = sb(
        [{"product": product}, {"product": dict(product, name="Rascunho secreto", status="draft")}, {"product": None}]
    )
    monkeypatch.setattr(account, "user_client", lambda: db)
    r = client.get("/conta/favoritos")
    assert r.status_code == 200
    assert "Queijo teste" in r.get_data(as_text=True) and "Rascunho secreto" not in r.get_data(as_text=True)
    q.eq.assert_called_once_with("user_id", BUYER_ID)
