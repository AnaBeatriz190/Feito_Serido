"""Testes dos scripts de CI/CD (scripts/ci/). Valores sensíveis são montados em tempo de execução."""

import base64
import json

import pytest

from scripts.ci import check_config, check_secrets, health_check, test_summary

# Montados por concatenação para que este arquivo não contenha um padrão de credencial literal
# (o push protection do GitHub e o gitleaks não distinguem valores fictícios de reais).
SECRET_PREFIX = "sb_" + "secret_"
REALISTIC_SECRET = SECRET_PREFIX + "Ab3dEf6hIj9kLm2nOp5qRs8t"
FAKE_SECRET = SECRET_PREFIX + "FICTICIA"
PEM_HEADER = "-----BEGIN " + "PRIVATE KEY-----"


def _jwt(role):
    def part(data):
        return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")

    return f"{part({'alg': 'HS256'})}.{part({'role': role, 'iss': 'supabase'})}.{'s' * 43}"


# ---------------------------------------------------------------- check_secrets


@pytest.mark.parametrize(
    "text,rule",
    [
        (f"SUPABASE_SECRET_KEY={REALISTIC_SECRET}", "Chave secreta do Supabase"),
        (f"key = '{_jwt('service_role')}'", "JWT"),
        (PEM_HEADER, "Chave privada PEM"),
        ("token=ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4", "Token do GitHub"),
    ],
)
def test_detects_credentials(text, rule):
    findings = check_secrets.scan_text(text, "arquivo.txt")
    assert len(findings) == 1 and rule in findings[0].rule
    assert findings[0].location == "arquivo.txt:1"


def test_found_secret_is_never_printed_in_full():
    finding = check_secrets.scan_text(REALISTIC_SECRET, "x")[0]
    assert REALISTIC_SECRET not in str(finding)
    assert str(finding).endswith("(sb_secret_…)")


@pytest.mark.parametrize(
    "text", [f"SUPABASE_SECRET_KEY={SECRET_PREFIX}xxxxxxxxxxxxxxxx", f"{SECRET_PREFIX}FICTICIA_somente_para_teste_000"]
)
def test_placeholders_are_allowed(text):
    assert check_secrets.scan_text(text, ".env.example") == []


@pytest.mark.parametrize(
    "path,text,flagged",
    [
        ("templates/base.html", "{{ config.SUPABASE_SECRET_KEY }}", True),
        ("static/js/app.js", "const role = 'service_role'", True),
        ("templates/base.html", "<p>Feito no Seridó</p>", False),
        ("core/supabase.py", "SUPABASE_SECRET_KEY", False),  # backend pode referenciar
    ],
)
def test_frontend_cannot_reference_server_credentials(path, text, flagged):
    assert bool(check_secrets.check_frontend(path, text)) is flagged


@pytest.mark.parametrize("path,flagged", [("routes/shop.py", True), ("app.py", True), ("scripts/seed_demo.py", False)])
def test_service_client_forbidden_in_request_code(path, flagged):
    assert bool(check_secrets.check_request_code(path, "client = service_client()")) is flagged


@pytest.mark.parametrize(
    "path,flagged",
    [
        (".env", True),
        (".env.production", True),
        ("config/server.pem", True),
        (".env.example", False),
        ("app.py", False),
    ],
)
def test_sensitive_file_names(path, flagged):
    assert bool(check_secrets.check_file_name(path)) is flagged


def test_current_repository_passes_policy():
    """O próprio repositório não pode ter credenciais nem .env versionado."""
    assert check_secrets.scan_worktree() == []


# ---------------------------------------------------------------- check_config


@pytest.fixture
def prod_env():
    return {
        "SUPABASE_URL": "https://productionref1234567.supabase.co",
        "PRODUCTION_PROJECT_REF": "productionref1234567",
        "SUPABASE_PUBLISHABLE_KEY": "sb_publishable_FICTICIA",
        "FLASK_SECRET_KEY": "f" * 64,
        "SESSION_COOKIE_SECURE": "true",
        "APP_URL": "https://loja.example.invalid",
        "APP_ENV": "production",
    }


def test_valid_production_config(prod_env):
    assert check_config.validate(prod_env, "production") == ([], [])


def test_valid_staging_config():
    staging_env = {
        "APP_ENV": "staging",
        "STAGING_PROJECT_REF": "stagingref1234567890",
        "SUPABASE_URL": "https://stagingref1234567890.supabase.co",
        "SUPABASE_PUBLISHABLE_KEY": "sb_publishable_FICTICIA",
        "FLASK_SECRET_KEY": "s" * 64,
        "SESSION_COOKIE_SECURE": "true",
        "APP_URL": "https://staging.example.invalid",
    }

    assert check_config.validate(staging_env, "staging") == ([], [])


@pytest.mark.parametrize(
    "changes,message",
    [
        ({"SUPABASE_PUBLISHABLE_KEY": FAKE_SECRET}, "chave SECRETA"),
        ({"SUPABASE_PUBLISHABLE_KEY": _jwt("service_role")}, "chave SECRETA"),
        ({"SUPABASE_SECRET_KEY": FAKE_SECRET}, "ignora o RLS"),
        ({"FLASK_SECRET_KEY": "curta"}, "FLASK_SECRET_KEY fraca"),
        ({"SESSION_COOKIE_SECURE": "false"}, "SESSION_COOKIE_SECURE"),
        ({"APP_URL": "http://loja.example.invalid"}, "APP_URL precisa usar https"),
        ({"SUPABASE_URL": "http://projeto.supabase.co"}, "SUPABASE_URL precisa usar https"),
        ({"APP_ENV": "staging"}, "não corresponde"),
        ({"PRODUCTION_PROJECT_REF": ""}, "PRODUCTION_PROJECT_REF"),
        ({"SUPABASE_URL": "https://productionref1234567.attacker.invalid"}, "não corresponde"),
    ],
)
def test_invalid_production_config(prod_env, changes, message):
    errors, _ = check_config.validate({**prod_env, **changes}, "production")
    assert any(message in error for error in errors)


def test_anon_jwt_is_accepted_as_publishable(prod_env):
    errors, _ = check_config.validate({**prod_env, "SUPABASE_PUBLISHABLE_KEY": _jwt("anon")}, "production")
    assert errors == []


def test_development_only_warns():
    errors, warnings = check_config.validate({"APP_ENV": "development"}, "development")
    assert errors == [] and any("SUPABASE_URL" in w for w in warnings)


def test_checker_requires_app_env_even_for_development():
    errors, _ = check_config.validate({}, "development")
    assert any("APP_ENV deve ser definido" in error for error in errors)


def test_checker_rejects_privileged_key_under_publishable_name(prod_env):
    errors, _ = check_config.validate(
        {**prod_env, "SUPABASE_PUBLISHABLE_KEY": _jwt("service_role")},
        "production",
    )
    assert any("chave SECRETA" in error for error in errors)


def test_config_output_never_shows_values(prod_env, monkeypatch, capsys):
    leaked = {**prod_env, "SUPABASE_SECRET_KEY": REALISTIC_SECRET}
    monkeypatch.setattr(check_config.os, "environ", leaked)
    assert check_config.main(["--environment", "production"]) == 1
    output = capsys.readouterr().out
    assert REALISTIC_SECRET not in output and prod_env["FLASK_SECRET_KEY"] not in output


# ---------------------------------------------------------------- health_check


@pytest.fixture
def fake_fetch(monkeypatch):
    responses = []

    def fetch(url, timeout):
        return responses.pop(0) if len(responses) > 1 else responses[0]

    monkeypatch.setattr(health_check, "fetch", fetch)
    monkeypatch.setattr(health_check.time, "sleep", lambda _: None)
    return responses


def test_health_check_success(fake_fetch):
    fake_fetch.append((200, {"status": "ok", "version": "v1.0.0"}))
    assert health_check.main(["https://loja.example.invalid", "--expect-version", "v1.0.0"]) == 0


def test_health_check_retries_until_healthy(fake_fetch):
    fake_fetch.extend([(503, {"status": "unavailable"}), (200, {"status": "ok", "version": "v1"})])
    assert health_check.main(["https://loja.example.invalid", "--attempts", "3"]) == 0


def test_health_check_detects_wrong_version(fake_fetch):
    fake_fetch.append((200, {"status": "ok", "version": "v0.9.0"}))
    assert health_check.main(["https://x.invalid", "--expect-version", "v1.0.0", "--attempts", "2"]) == 1


def test_health_check_rejects_non_http_scheme():
    with pytest.raises(ValueError):
        health_check.fetch("file:///etc/passwd", timeout=1)


# ---------------------------------------------------------------- test_summary

JUNIT = """<?xml version="1.0"?>
<testsuites><testsuite name="pytest" tests="4">
  <testcase classname="tests.test_a" name="test_ok"/>
  <testcase classname="tests.test_a" name="test_quebrado"><failure message="assert"/></testcase>
  <testcase classname="tests.test_a" name="test_conhecido"><skipped type="pytest.xfail" message="bug #12"/></testcase>
  <testcase classname="tests.test_a" name="test_pulado"><skipped type="pytest.skip" message="sem rede"/></testcase>
</testsuite></testsuites>"""

COVERAGE = """<?xml version="1.0"?>
<coverage line-rate="0.70"><packages><package><classes>
  <class filename="routes/painel.py" line-rate="0.55"/>
  <class filename="core/cart.py" line-rate="1.0"/>
</classes></package></packages></coverage>"""


def test_summary_reports_xfail_failures_and_coverage(tmp_path):
    junit, coverage = tmp_path / "junit.xml", tmp_path / "coverage.xml"
    junit.write_text(JUNIT, encoding="utf-8")
    coverage.write_text(COVERAGE, encoding="utf-8")
    report = test_summary.render(junit, coverage)
    assert "| 1 | 1 | 0 | 1 | 1 | 4 |" in report
    assert "`tests.test_a::test_quebrado`" in report
    assert "`tests.test_a::test_conhecido`: bug #12" in report
    assert "❌ 70.00% (mínimo exigido: 75%)" in report
    assert "routes/painel.py" in report and "core/cart.py" not in report


def test_summary_without_reports(tmp_path):
    assert "não encontrado" in test_summary.render(tmp_path / "nao-existe.xml", None)
