import pytest

from config import EnvironmentConfigurationError, load_admin_environment_config
from scripts import cadastrar_produtores, seed_demo

STAGING_REF = "stagingref1234567890"
PRODUCTION_REF = "productionref1234567"


def _settings(environment):
    project_ref = PRODUCTION_REF if environment == "production" else STAGING_REF
    return {
        "APP_ENV": environment,
        "SUPABASE_PROJECT_REF": project_ref,
        "SECRET_KEY": "test-key",
        "SECRET_KEY_IS_EPHEMERAL": False,
        "SUPABASE_URL": f"https://{project_ref}.supabase.co",
        "SUPABASE_PUBLISHABLE_KEY": f"{environment}-publishable",
        "SUPABASE_SECRET_KEY": f"{environment}-secret",
        "CONTACT_EMAIL": "",
        "CONTACT_WHATSAPP": "",
        "SESSION_COOKIE_SECURE": True,
    }


def _write_environment_file(directory, name, environment, url=None):
    project_ref = PRODUCTION_REF if environment == "production" else STAGING_REF
    reference_name = (
        "PRODUCTION_PROJECT_REF" if environment == "production" else "STAGING_PROJECT_REF"
    )
    (directory / name).write_text(
        "\n".join(
            (
                f"APP_ENV={environment}",
                f"{reference_name}={project_ref}",
                f"SUPABASE_URL={url or f'https://{project_ref}.supabase.co'}",
                f"SUPABASE_PUBLISHABLE_KEY={environment}-publishable",
                f"SUPABASE_SECRET_KEY={environment}-secret",
            )
        ),
        encoding="utf-8",
    )


def test_admin_loader_uses_complete_injected_configuration_only(tmp_path):
    _write_environment_file(
        tmp_path,
        ".env.staging",
        "staging",
        url=f"https://{STAGING_REF}.supabase.co",
    )
    injected = {
        "APP_ENV": "staging",
        "STAGING_PROJECT_REF": STAGING_REF,
        "SUPABASE_URL": f"https://{STAGING_REF}.supabase.co",
        "SUPABASE_PUBLISHABLE_KEY": "injected-publishable",
        "SUPABASE_SECRET_KEY": "injected-secret",
    }

    settings = load_admin_environment_config(environ=injected, project_dir=tmp_path)

    assert settings["APP_ENV"] == "staging"
    assert settings["SUPABASE_URL"] == f"https://{STAGING_REF}.supabase.co"
    assert settings["SUPABASE_PROJECT_REF"] == STAGING_REF
    assert settings["SUPABASE_PUBLISHABLE_KEY"] == "injected-publishable"
    assert settings["SUPABASE_SECRET_KEY"] == "injected-secret"


def test_admin_loader_never_fills_partial_injected_settings_from_file(tmp_path):
    _write_environment_file(tmp_path, ".env.staging", "staging")

    with pytest.raises(EnvironmentConfigurationError, match="nenhum valor será carregado"):
        load_admin_environment_config(
            environ={"APP_ENV": "staging", "SUPABASE_URL": "https://injected.invalid"},
            project_dir=tmp_path,
        )


def test_admin_loader_reads_only_the_file_matching_explicit_environment(tmp_path):
    _write_environment_file(
        tmp_path,
        ".env.staging",
        "staging",
        url=f"https://{STAGING_REF}.supabase.co",
    )
    _write_environment_file(
        tmp_path,
        ".env.production",
        "production",
        url=f"https://{PRODUCTION_REF}.supabase.co",
    )
    (tmp_path / ".env").write_text(
        "SUPABASE_URL=https://generic.invalid\n",
        encoding="utf-8",
    )

    settings = load_admin_environment_config(
        environ={"APP_ENV": "staging"},
        project_dir=tmp_path,
    )

    assert settings["SUPABASE_URL"] == f"https://{STAGING_REF}.supabase.co"


def test_admin_loader_rejects_file_with_mismatched_environment(tmp_path):
    _write_environment_file(tmp_path, ".env.staging", "production")

    with pytest.raises(EnvironmentConfigurationError, match="não corresponde"):
        load_admin_environment_config(
            environ={"APP_ENV": "staging"},
            project_dir=tmp_path,
        )


def test_admin_loader_does_not_fall_back_to_generic_dotenv(tmp_path):
    (tmp_path / ".env").write_text(
        "APP_ENV=staging\nSUPABASE_URL=https://generic.invalid\n",
        encoding="utf-8",
    )

    with pytest.raises(EnvironmentConfigurationError, match=r".env.staging"):
        load_admin_environment_config(
            environ={"APP_ENV": "staging"},
            project_dir=tmp_path,
        )


def test_seed_demo_rejects_production_before_creating_a_client(monkeypatch):
    def unexpected_client(*args, **kwargs):
        pytest.fail("seed_demo não pode criar cliente fora de Staging.")

    monkeypatch.setattr(seed_demo, "create_client", unexpected_client)

    with pytest.raises(PermissionError, match="só pode ser executado"):
        seed_demo.service(_settings("production"))


def test_seed_demo_accepts_only_staging_and_uses_its_configuration(monkeypatch):
    marker = object()
    calls = []

    def fake_client(url, key, *, options):
        calls.append((url, key))
        return marker

    monkeypatch.setattr(seed_demo, "create_client", fake_client)

    assert seed_demo.service(_settings("staging")) is marker
    assert calls == [(f"https://{STAGING_REF}.supabase.co", "staging-secret")]


def test_producer_admin_client_blocks_production_before_client_creation(monkeypatch):
    def unexpected_client(*args, **kwargs):
        pytest.fail("A autorização deve ser verificada antes do cliente Supabase.")

    monkeypatch.setattr(cadastrar_produtores, "create_client", unexpected_client)

    with pytest.raises(PermissionError, match="--allow-production-writes"):
        cadastrar_produtores.admin_client(_settings("production"))


def test_producer_admin_client_allows_production_only_with_flag(monkeypatch):
    marker = object()
    calls = []

    def fake_client(url, key, *, options):
        calls.append((url, key))
        return marker

    monkeypatch.setattr(cadastrar_produtores, "create_client", fake_client)

    assert (
        cadastrar_produtores.admin_client(
            _settings("production"),
            allow_production_writes=True,
        )
        is marker
    )
    assert calls == [(f"https://{PRODUCTION_REF}.supabase.co", "production-secret")]


def test_producer_admin_client_rejects_development_environment(monkeypatch):
    def unexpected_client(*args, **kwargs):
        pytest.fail("Cadastro administrativo deve exigir Staging ou Production.")

    monkeypatch.setattr(cadastrar_produtores, "create_client", unexpected_client)

    with pytest.raises(PermissionError, match="somente em Staging ou Production"):
        cadastrar_produtores.admin_client(_settings("development"))


def test_seed_demo_rejects_mismatched_project_before_client_creation(monkeypatch):
    settings = _settings("staging")
    settings["SUPABASE_URL"] = f"https://{PRODUCTION_REF}.supabase.co"
    monkeypatch.setattr(
        seed_demo,
        "create_client",
        lambda *args, **kwargs: pytest.fail("A URL incompatível não pode criar cliente."),
    )

    with pytest.raises(EnvironmentConfigurationError, match="não corresponde"):
        seed_demo.service(settings)


def test_producer_admin_client_rejects_mismatched_project_before_client_creation(monkeypatch):
    settings = _settings("production")
    settings["SUPABASE_URL"] = f"https://{STAGING_REF}.supabase.co"
    monkeypatch.setattr(
        cadastrar_produtores,
        "create_client",
        lambda *args, **kwargs: pytest.fail("A URL incompatível não pode criar cliente."),
    )

    with pytest.raises(EnvironmentConfigurationError, match="não corresponde"):
        cadastrar_produtores.admin_client(settings, allow_production_writes=True)


@pytest.mark.parametrize(
    ("environment", "url", "error"),
    [
        ("staging", f"https://{PRODUCTION_REF}.supabase.co", "não corresponde"),
        ("production", f"https://{STAGING_REF}.supabase.co", "não corresponde"),
        ("staging", f"https://{STAGING_REF}.attacker.invalid", "não corresponde"),
    ],
)
def test_admin_loader_rejects_mismatched_or_unexpected_project(
    tmp_path,
    environment,
    url,
    error,
):
    reference_name = (
        "STAGING_PROJECT_REF" if environment == "staging" else "PRODUCTION_PROJECT_REF"
    )
    expected_ref = STAGING_REF if environment == "staging" else PRODUCTION_REF
    injected = {
        "APP_ENV": environment,
        reference_name: expected_ref,
        "SUPABASE_URL": url,
        "SUPABASE_PUBLISHABLE_KEY": "fake-publishable-key",
        "SUPABASE_SECRET_KEY": "fake-admin-key",
    }

    with pytest.raises(EnvironmentConfigurationError, match=error):
        load_admin_environment_config(environ=injected, project_dir=tmp_path)


@pytest.mark.parametrize(
    ("environment", "reference_name", "project_ref"),
    [
        ("staging", "STAGING_PROJECT_REF", STAGING_REF),
        ("production", "PRODUCTION_PROJECT_REF", PRODUCTION_REF),
    ],
)
def test_admin_loader_accepts_correct_project_for_each_environment(
    tmp_path,
    environment,
    reference_name,
    project_ref,
):
    injected = {
        "APP_ENV": environment,
        reference_name: project_ref,
        "SUPABASE_URL": f"https://{project_ref}.supabase.co",
        "SUPABASE_PUBLISHABLE_KEY": "fake-publishable-key",
        "SUPABASE_SECRET_KEY": "fake-admin-key",
    }

    settings = load_admin_environment_config(environ=injected, project_dir=tmp_path)

    assert settings["APP_ENV"] == environment
    assert settings["SUPABASE_PROJECT_REF"] == project_ref


def test_admin_loader_requires_explicit_project_reference():
    with pytest.raises(EnvironmentConfigurationError, match="STAGING_PROJECT_REF"):
        load_admin_environment_config(
            environ={
                "APP_ENV": "staging",
                "SUPABASE_URL": f"https://{STAGING_REF}.supabase.co",
                "SUPABASE_PUBLISHABLE_KEY": "fake-publishable-key",
                "SUPABASE_SECRET_KEY": "fake-admin-key",
            }
        )
