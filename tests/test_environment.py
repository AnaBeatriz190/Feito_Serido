"""Isolamento dos testes e segurança da configuração por ambiente."""

import os
from pathlib import Path

import pytest
from flask import request

import app as app_module
from app import InsecureConfigurationError, create_app
from config import (
    AppEnvironmentError,
    Config,
    EnvironmentConfigurationError,
    require_app_environment,
)
from conftest import ISOLATED_ENV_VARS

# Montado por concatenação: um literal com formato de chave dispara o push protection do GitHub.
FAKE_SECRET = "sb_" + "secret_" + "FICTICIA_somente_para_teste_000000"


def test_real_credentials_are_not_loaded():
    """O .env real nunca é carregado e nenhuma credencial fica no ambiente dos testes."""
    assert os.environ["FEITO_SKIP_DOTENV"] == "1"
    for name in ISOLATED_ENV_VARS:
        assert name not in os.environ
    assert Config.SUPABASE_URL == ""
    assert Config.SUPABASE_SECRET_KEY == ""
    assert Config.STAGING_PROJECT_REF == ""
    assert Config.PRODUCTION_PROJECT_REF == ""


def _config(**overrides):
    environment = overrides.get("APP_ENV", "test")
    project_ref = (
        "productionref1234567" if environment == "production" else "stagingref1234567890"
    )
    attrs = {
        "TESTING": True,
        "SECRET_KEY": "x" * 32,
        "SECRET_KEY_IS_EPHEMERAL": False,
        "STAGING_PROJECT_REF": "stagingref1234567890",
        "PRODUCTION_PROJECT_REF": "productionref1234567",
        "SUPABASE_URL": (
            f"https://{project_ref}.supabase.co"
            if environment in {"staging", "production"}
            else ""
        ),
        **overrides,
    }
    return type("EnvConfig", (Config,), attrs)


@pytest.mark.parametrize("value", [None, "", "  "])
def test_app_environment_must_be_explicit(value):
    with pytest.raises(AppEnvironmentError, match="APP_ENV deve ser definido"):
        require_app_environment(value)


@pytest.mark.parametrize("value", ["unknown", "development-local"])
def test_app_environment_rejects_unknown_values(value):
    with pytest.raises(AppEnvironmentError, match="APP_ENV inválido"):
        require_app_environment(value)


@pytest.mark.parametrize("value", ["development", "test", "staging", "production"])
def test_app_environment_accepts_supported_values(value):
    assert require_app_environment(value) == value


@pytest.mark.parametrize("value", [None, "", "unknown"])
def test_app_factory_rejects_missing_or_invalid_environment(value):
    with pytest.raises(AppEnvironmentError):
        create_app(_config(APP_ENV=value))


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


def test_valid_staging_config_starts():
    app = create_app(_config(APP_ENV="staging", SESSION_COOKIE_SECURE=True))
    assert app.config["APP_ENV"] == "staging"


@pytest.mark.parametrize(
    ("environment", "url"),
    [
        ("staging", "https://productionref1234567.supabase.co"),
        ("production", "https://stagingref1234567890.supabase.co"),
    ],
)
def test_deployed_env_rejects_url_for_other_project(environment, url):
    with pytest.raises(InsecureConfigurationError, match="não corresponde"):
        create_app(
            _config(
                APP_ENV=environment,
                SUPABASE_URL=url,
                SESSION_COOKIE_SECURE=True,
            )
        )


def test_deployed_env_requires_explicit_expected_project_ref():
    with pytest.raises(InsecureConfigurationError, match="STAGING_PROJECT_REF"):
        create_app(
            _config(
                APP_ENV="staging",
                STAGING_PROJECT_REF="",
                SESSION_COOKIE_SECURE=True,
            )
        )


def test_deployed_env_rejects_unexpected_supabase_domain():
    with pytest.raises(InsecureConfigurationError, match="não corresponde"):
        create_app(
            _config(
                APP_ENV="production",
                SUPABASE_URL="https://productionref1234567.attacker.invalid",
                SESSION_COOKIE_SECURE=True,
            )
        )


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_deployed_env_rejects_admin_secret_key(environment):
    with pytest.raises(InsecureConfigurationError, match="credenciais Supabase administrativas"):
        create_app(
            _config(
                APP_ENV=environment,
                SUPABASE_SECRET_KEY=FAKE_SECRET,
                SESSION_COOKIE_SECURE=True,
            )
        )


def test_deployed_env_rejects_service_role_alias_in_process(monkeypatch):
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", FAKE_SECRET)
    with pytest.raises(InsecureConfigurationError, match="SUPABASE_SERVICE_ROLE_KEY"):
        create_app(
            _config(
                APP_ENV="production",
                SESSION_COOKIE_SECURE=True,
            )
        )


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


def test_docker_requires_explicit_environment_and_uses_gunicorn():
    root = Path(app_module.__file__).parent
    dockerfile = (root / "Dockerfile").read_text(encoding="utf-8")
    compose = (root / "docker-compose.yml").read_text(encoding="utf-8")

    assert "APP_ENV" in dockerfile
    assert "${APP_ENV:-}" in dockerfile
    assert "gunicorn" in dockerfile
    assert 'CMD ["python", "app.py"]' not in dockerfile
    assert "${APP_ENV:?" in compose
    assert 'if [ "$APP_ENV" != "development" ]' in compose


def test_dockerignore_excludes_environment_and_credential_files():
    dockerignore = (Path(app_module.__file__).parent / ".dockerignore").read_text(encoding="utf-8")
    patterns = set(dockerignore.splitlines())

    assert ".env" in patterns
    assert ".env.*" in patterns
    assert "!.env.example" in patterns
    assert "**/.env.*" in patterns
    assert ".venv" in patterns
    assert "*.pem" in patterns
    assert "**/*.pem" in patterns
    assert "credentials.*" in patterns
    for pattern in (
        "*.p8",
        "**/*.p8",
        "*.jks",
        "**/*.jks",
        "*.keystore",
        "**/*.keystore",
        "*.keytab",
        "**/*.keytab",
        "*secret*.json",
        "**/*secret*.json",
        "*credential*.json",
        "**/*credential*.json",
    ):
        assert pattern in patterns


@pytest.mark.parametrize("path", ["/sobre", "/como-funciona", "/conta/entrar", "/conta/cadastrar", "/carrinho"])
def test_secret_key_never_reaches_html(path):
    """Mesmo com a chave secreta configurada no servidor, ela não aparece nas páginas."""
    app = create_app(_config(SUPABASE_SECRET_KEY=FAKE_SECRET, WTF_CSRF_ENABLED=False))
    body = app.test_client().get(path).get_data(as_text=True)
    assert FAKE_SECRET not in body
    assert "sb_secret_" not in body
