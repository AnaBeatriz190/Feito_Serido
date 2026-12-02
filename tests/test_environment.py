"""Isolamento dos testes e segurança da configuração por ambiente."""

import os
from pathlib import Path

import pytest
from flask import request

import app as app_module
from app import InsecureConfigurationError, create_app
from config import Config
from conftest import SENSITIVE_ENV_VARS

# Montado por concatenação: um literal com formato de chave dispara o push protection do GitHub.
FAKE_SECRET = "sb_" + "secret_" + "FICTICIA_somente_para_teste_000000"


def test_real_credentials_are_not_loaded():
    """O .env real nunca é carregado e nenhuma credencial fica no ambiente dos testes."""
    assert os.environ["FEITO_SKIP_DOTENV"] == "1"
    for name in SENSITIVE_ENV_VARS:
        assert name not in os.environ
    assert Config.SUPABASE_URL == ""
    assert Config.SUPABASE_SECRET_KEY == ""


def _config(**overrides):
    attrs = {"TESTING": True, "SECRET_KEY": "x" * 32, "SECRET_KEY_IS_EPHEMERAL": False, **overrides}
    return type("EnvConfig", (Config,), attrs)


@pytest.mark.parametrize("env", ["staging", "production"])
def test_deployed_env_requires_secret_key(env):
    with pytest.raises(InsecureConfigurationError, match="FLASK_SECRET_KEY"):
        create_app(_config(APP_ENV=env, SECRET_KEY_IS_EPHEMERAL=True, SESSION_COOKIE_SECURE=True))


@pytest.mark.parametrize("env", ["staging", "production"])
def test_deployed_env_requires_secure_cookie(env):
    with pytest.raises(InsecureConfigurationError, match="SESSION_COOKIE_SECURE"):
        create_app(_config(APP_ENV=env, SESSION_COOKIE_SECURE=False))


def test_valid_production_config_starts():
    app = create_app(_config(APP_ENV="production", SESSION_COOKIE_SECURE=True))
    assert app.config["APP_ENV"] == "production"


def test_development_allows_ephemeral_key():
    assert create_app(_config(APP_ENV="development", SECRET_KEY_IS_EPHEMERAL=True))


@pytest.mark.parametrize(
    "trust_proxy,expected", [(True, "https://loja.example.invalid/"), (False, "http://localhost/")]
)
def test_proxy_headers_only_trusted_when_enabled(trust_proxy, expected):
    """Com TRUST_PROXY, links externos saem em https; sem ele, os cabeçalhos do proxy são ignorados."""
    app = create_app(_config(TRUST_PROXY=trust_proxy))
    headers = {"X-Forwarded-Proto": "https", "X-Forwarded-Host": "loja.example.invalid"}
    with app.test_client() as client:
        client.get("/healthz", headers=headers)
        assert request.url.startswith(expected)


def test_debugger_only_in_development():
    source = Path(app_module.__file__).read_text(encoding="utf-8")
    assert "debug=True" not in source
    assert 'debug=app.config["APP_ENV"] == "development"' in source


@pytest.mark.parametrize("path", ["/sobre", "/como-funciona", "/conta/entrar", "/conta/cadastrar", "/carrinho"])
def test_secret_key_never_reaches_html(path):
    """Mesmo com a chave secreta configurada no servidor, ela não aparece nas páginas."""
    app = create_app(_config(SUPABASE_SECRET_KEY=FAKE_SECRET, WTF_CSRF_ENABLED=False))
    body = app.test_client().get(path).get_data(as_text=True)
    assert FAKE_SECRET not in body
    assert "sb_secret_" not in body
