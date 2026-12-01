"""
Testes de integração contra um Supabase EXCLUSIVO de homologação.

Ficam fora da suíte padrão (pytest.ini: testpaths = tests) e só rodam com:

    pytest integration_tests -m integration

Travas de segurança (todas obrigatórias, senão os testes são PULADOS):
  1. SUPABASE_TEST_ENVIRONMENT=staging
  2. INTEGRATION_SUPABASE_URL e INTEGRATION_SUPABASE_PUBLISHABLE_KEY definidas
  3. a URL é diferente de PRODUCTION_SUPABASE_URL (quando informada)
  4. a chave usada é a publishable (anon), nunca a secreta

As credenciais vêm de variáveis próprias (INTEGRATION_*), nunca do .env da aplicação.
Os testes atuais são somente leitura ou tentativas que o RLS deve BLOQUEAR.
"""

from __future__ import annotations

import os

import pytest

REQUIRED = ("INTEGRATION_SUPABASE_URL", "INTEGRATION_SUPABASE_PUBLISHABLE_KEY")


def _skip_reason() -> str | None:
    if os.getenv("SUPABASE_TEST_ENVIRONMENT") != "staging":
        return "defina SUPABASE_TEST_ENVIRONMENT=staging para rodar testes de integração"
    missing = [name for name in REQUIRED if not os.getenv(name)]
    if missing:
        return "variáveis ausentes: " + ", ".join(missing)
    url = os.environ["INTEGRATION_SUPABASE_URL"].rstrip("/")
    production = os.getenv("PRODUCTION_SUPABASE_URL", "").rstrip("/")
    if production and url == production:
        pytest.exit("RECUSADO: INTEGRATION_SUPABASE_URL aponta para o banco de PRODUÇÃO.", returncode=2)
    if os.environ["INTEGRATION_SUPABASE_PUBLISHABLE_KEY"].startswith("sb_secret_"):
        pytest.exit("RECUSADO: use a chave publishable, não a secreta, nos testes de integração.", returncode=2)
    return None


def pytest_collection_modifyitems(config, items):
    reason = _skip_reason()
    for item in items:
        item.add_marker(pytest.mark.integration)
        if reason:
            item.add_marker(pytest.mark.skip(reason=reason))


@pytest.fixture(scope="session")
def anon_client():
    from supabase import ClientOptions, create_client

    return create_client(
        os.environ["INTEGRATION_SUPABASE_URL"],
        os.environ["INTEGRATION_SUPABASE_PUBLISHABLE_KEY"],
        options=ClientOptions(auto_refresh_token=False, persist_session=False),
    )
