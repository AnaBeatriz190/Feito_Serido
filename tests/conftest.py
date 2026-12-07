"""Fixtures isoladas: nenhum teste pode acessar o Supabase real."""

import os

# Isolamento: precisa acontecer ANTES de importar app/config, que leem o ambiente na importação.
# - não carrega o .env real do desenvolvedor;
# - remove credenciais que estejam definidas no ambiente (ex.: terminal com variáveis exportadas).
os.environ["FEITO_SKIP_DOTENV"] = "1"
os.environ["APP_ENV"] = "test"
ISOLATED_ENV_VARS = (
    "SUPABASE_URL",
    "SUPABASE_PUBLISHABLE_KEY",
    "SUPABASE_SECRET_KEY",
    "SUPABASE_SERVICE_ROLE_KEY",
    "SUPABASE_ACCESS_TOKEN",
    "SUPABASE_DB_PASSWORD",
    "SUPABASE_DB_URL",
    "SUPABASE_JWT_SECRET",
    "DATABASE_URL",
    "PGPASSWORD",
    "SUPABASE_ANON_KEY",
    "SUPABASE_JWKS_URL",
    "STAGING_PROJECT_REF",
    "PRODUCTION_PROJECT_REF",
    "NEXT_PUBLIC_SUPABASE_URL",
    "NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY",
    "FLASK_SECRET_KEY",
    "SECRET_KEY",
)
for _name in ISOLATED_ENV_VARS:
    os.environ.pop(_name, None)

import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app import create_app
from config import Config
from core import supabase

PRODUCT_ID = "11111111-1111-4111-8111-111111111111"
BUYER_ID = "22222222-2222-4222-8222-222222222222"
ARTISAN_ID = "33333333-3333-4333-8333-333333333333"


@pytest.fixture(autouse=True)
def forbid_real_supabase(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("Acesso real ao Supabase proibido nos testes.")

    monkeypatch.setattr(supabase, "create_client", blocked)


@pytest.fixture
def app():
    class TestConfig(Config):
        TESTING = True
        SECRET_KEY = "somente-testes-chave-ficticia"
        SECRET_KEY_IS_EPHEMERAL = False
        SUPABASE_URL = ""
        SUPABASE_PUBLISHABLE_KEY = ""
        SUPABASE_SECRET_KEY = ""
        SESSION_COOKIE_SECURE = False
        WTF_CSRF_ENABLED = False  # ativado explicitamente nos testes de CSRF

    return create_app(TestConfig)


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def login_as(client):
    def login(role="buyer", user_id=None):
        with client.session_transaction() as sess:
            sess["auth"] = dict(
                user_id=user_id or (ARTISAN_ID if role == "artisan" else BUYER_ID),
                email="teste@example.invalid",
                access_token="fake-access",
                refresh_token="fake-refresh",
                expires_at=int(time.time()) + 3600,
            )
            sess["profile"] = dict(role=role, full_name="Pessoa Teste", phone="83999999999", store_name="Loja Teste")

    return login


@pytest.fixture
def product():
    return dict(
        id=PRODUCT_ID,
        slug="queijo-teste",
        name="Queijo teste",
        price="28.00",
        stock=5,
        made_to_order=False,
        production_days=None,
        status="published",
        artisan_id=ARTISAN_ID,
        images=[],
        artisan=dict(store_name="Loja Teste", slug="loja-teste", city="Picuí"),
    )


@pytest.fixture
def query():
    """Mock fluente das operações PostgREST; resultados definidos por cada teste."""

    def make(data=None, count=None):
        q = MagicMock()
        for method in (
            "select",
            "eq",
            "neq",
            "in_",
            "order",
            "range",
            "limit",
            "maybe_single",
            "insert",
            "update",
            "delete",
            "gte",
            "lte",
            "or_",
        ):
            getattr(q, method).return_value = q
        q.execute.return_value = SimpleNamespace(data=data, count=count)
        return q

    return make


@pytest.fixture
def sb(query):
    def make(data=None, count=None):
        db = MagicMock()
        q = query(data, count)
        db.table.return_value = q
        db.rpc.return_value = q
        return db, q

    return make
