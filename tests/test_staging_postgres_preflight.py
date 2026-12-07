from __future__ import annotations

from pathlib import Path

import pytest

from staging_tests import check_postgres_staging as preflight
from staging_tests import order_sql_concurrency as concurrency

STAGING_REF = "stagingref1234567890"
OTHER_REF = "otherref123456789012"


def _staging_config(tmp_path: Path, url: str) -> None:
    (tmp_path / ".env.staging").write_text(
        f"APP_ENV=staging\nSTAGING_PROJECT_REF={STAGING_REF}\nSUPABASE_URL={url}\n",
        encoding="utf-8",
    )


def test_validate_environment_rejects_production_before_config_load(tmp_path: Path) -> None:
    with pytest.raises(preflight.PreflightError, match="recusa Production"):
        preflight.validate_environment(
            {"APP_ENV": "production", "STAGING_PROJECT_REF": STAGING_REF},
            tmp_path,
        )


def test_validate_environment_matches_staging_config_to_explicit_project(
    tmp_path: Path,
) -> None:
    _staging_config(tmp_path, f"https://{STAGING_REF}.supabase.co")

    assert preflight.validate_environment(
        {
            "APP_ENV": " STAGING ",
            "STAGING_PROJECT_REF": STAGING_REF,
            "SUPABASE_URL": f"https://{STAGING_REF}.supabase.co",
        },
        tmp_path,
    ) == STAGING_REF

    with pytest.raises(preflight.PreflightError, match="não corresponde"):
        preflight.validate_environment(
            {
                "APP_ENV": "staging",
                "STAGING_PROJECT_REF": OTHER_REF,
                "SUPABASE_URL": f"https://{STAGING_REF}.supabase.co",
            },
            tmp_path,
        )


def test_validate_environment_uses_injected_url_without_filling_from_file(
    tmp_path: Path,
) -> None:
    _staging_config(tmp_path, "https://file-project.supabase.co")
    environment = {
        "APP_ENV": "staging",
        "SUPABASE_URL": f"https://{STAGING_REF}.supabase.co",
        "STAGING_PROJECT_REF": STAGING_REF,
    }

    assert preflight.validate_environment(environment, tmp_path) == STAGING_REF


def test_validate_environment_does_not_mix_partial_process_source_with_file(
    tmp_path: Path,
) -> None:
    _staging_config(tmp_path, f"https://{STAGING_REF}.supabase.co")

    with pytest.raises(preflight.PreflightError, match="SUPABASE_URL está ausente"):
        preflight.validate_environment(
            {
                "APP_ENV": "staging",
                "CONTACT_EMAIL": "test@example.invalid",
                "STAGING_PROJECT_REF": STAGING_REF,
            },
            tmp_path,
        )


def test_validate_direct_uri_remains_supported() -> None:
    assert preflight.validate_database_uri(
        f"postgresql://staging_user:fake-password@db.{STAGING_REF}.supabase.co:5432/postgres",
        STAGING_REF,
    ) == "direct"


def test_validate_session_pooler_accepts_only_expected_project() -> None:
    assert preflight.validate_database_uri(
        f"postgresql://postgres.{STAGING_REF}:fake-password@"
        "aws-0-us-east-1.pooler.supabase.com:5432/postgres",
        STAGING_REF,
    ) == "session_pooler"


def test_concurrency_loader_rejects_production_before_reading_database_uri(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setattr(
        concurrency,
        "_read_database_dsn",
        lambda: pytest.fail("Production deve ser recusado antes de solicitar a URI."),
    )

    with pytest.raises(RuntimeError, match="recusa Production"):
        concurrency._load_staging_database()


@pytest.mark.parametrize(
    ("missing_variable", "buyer_id", "artisan_id"),
    [
        ("STAGING_TEST_BUYER_ID", "", "00000000-0000-0000-0000-000000000002"),
        ("STAGING_TEST_ARTISAN_ID", "00000000-0000-0000-0000-000000000001", ""),
    ],
)
def test_concurrency_loader_requires_both_fixture_uuids_before_connecting(
    monkeypatch: pytest.MonkeyPatch,
    missing_variable: str,
    buyer_id: str,
    artisan_id: str,
) -> None:
    for name in (
        "SUPABASE_URL",
        "NEXT_PUBLIC_SUPABASE_URL",
        "SUPABASE_PUBLISHABLE_KEY",
        "NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY",
        "SUPABASE_ANON_KEY",
        "SUPABASE_SECRET_KEY",
        "SUPABASE_SERVICE_ROLE_KEY",
        "SUPABASE_ACCESS_TOKEN",
        "SUPABASE_DB_PASSWORD",
        "SUPABASE_DB_URL",
        "SUPABASE_JWT_SECRET",
        "DATABASE_URL",
        "PGPASSWORD",
        "STAGING_PROJECT_REF",
        "PRODUCTION_PROJECT_REF",
        "FLASK_SECRET_KEY",
        "SECRET_KEY",
        "SESSION_COOKIE_SECURE",
        "CONTACT_EMAIL",
        "CONTACT_WHATSAPP",
    ):
        monkeypatch.delenv(name, raising=False)

    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setenv("SUPABASE_URL", f"https://{STAGING_REF}.supabase.co")
    monkeypatch.setenv("STAGING_PROJECT_REF", STAGING_REF)
    monkeypatch.setenv(
        "STAGING_TEST_DATABASE_URL",
        "postgresql://staging_user:fake-password@"
        f"db.{STAGING_REF}.supabase.co:5432/postgres",
    )
    if buyer_id:
        monkeypatch.setenv("STAGING_TEST_BUYER_ID", buyer_id)
    else:
        monkeypatch.delenv("STAGING_TEST_BUYER_ID", raising=False)
    if artisan_id:
        monkeypatch.setenv("STAGING_TEST_ARTISAN_ID", artisan_id)
    else:
        monkeypatch.delenv("STAGING_TEST_ARTISAN_ID", raising=False)

    def reject_connection(*args: object, **kwargs: object) -> None:
        pytest.fail(
            f"UUIDs devem ser validados antes da conexão "
            f"({len(args) + len(kwargs)} argumento(s))."
        )

    monkeypatch.setattr(
        concurrency,
        "_connect",
        reject_connection,
    )

    with pytest.raises(RuntimeError, match=f"Defina {missing_variable}"):
        concurrency._load_staging_database()


@pytest.mark.parametrize(
    "uri",
    [
        f"postgresql://postgres.{STAGING_REF}:fake-password@"
        "aws-0-us-east-1.pooler.supabase.com:6543/postgres",
        "postgresql://postgres.other-project:fake-password@"
        "aws-0-us-east-1.pooler.supabase.com:5432/postgres",
        f"postgresql://other-user.{STAGING_REF}:fake-password@"
        "aws-0-us-east-1.pooler.supabase.com:5432/postgres",
        f"postgresql://postgres.{STAGING_REF}:fake-password@"
        "attacker.example.com:5432/postgres",
        f"postgresql://postgres.{STAGING_REF}:fake-password@"
        "custom.pooler.supabase.com:5432/postgres",
        "postgresql://staging_user:fake-password@"
        "db.other-project.supabase.co:5432/postgres",
        f"mysql://postgres.{STAGING_REF}:fake-password@"
        "aws-0-us-east-1.pooler.supabase.com:5432/postgres",
        f"postgresql://postgres.{STAGING_REF}:fake-password@"
        "aws-0-us-east-1.pooler.supabase.com:5432/postgres?host=attacker.example.com",
    ],
)
def test_validate_database_uri_rejects_invalid_endpoints(uri: str) -> None:
    with pytest.raises(preflight.PreflightError, match="URI recusada"):
        preflight.validate_database_uri(uri, STAGING_REF)


def test_invalid_uri_is_rejected_before_connection_without_printing_it(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake_uri = (
        "postgresql://postgres.other-project:fake-password@"
        "aws-0-us-east-1.pooler.supabase.com:5432/postgres"
    )
    monkeypatch.setattr(preflight, "validate_environment", lambda _: STAGING_REF)
    monkeypatch.setattr(preflight, "read_database_uri", lambda: fake_uri)

    def reject_connection(*args: object, **kwargs: object) -> None:
        pytest.fail(
            f"Invalid URI reached connect with {len(args) + len(kwargs)} argument(s)"
        )

    monkeypatch.setattr(
        preflight.psycopg,
        "connect",
        reject_connection,
    )

    assert preflight.main() == 1
    captured = capsys.readouterr()
    output = captured.out + captured.err
    assert fake_uri not in output
    assert "fake-password" not in output


def test_staging_database_repr_does_not_expose_uri() -> None:
    from staging_tests.order_sql_concurrency import StagingDatabase

    fake_uri = f"postgresql://postgres.{STAGING_REF}:fake-password@host.invalid:5432/postgres"
    database = StagingDatabase(fake_uri, "fake-buyer-id", "fake-artisan-id")

    assert fake_uri not in repr(database)
    assert "fake-password" not in repr(database)


def test_diagnostics_use_selects_in_read_only_transaction() -> None:
    class FakeCursor:
        def __init__(self, rows: list[tuple]) -> None:
            self.rows = rows

        def fetchall(self) -> list[tuple]:
            return self.rows

    class FakeConnection:
        def __init__(self) -> None:
            self.statements: list[str] = []

        def transaction(self) -> FakeConnection:
            return self

        def __enter__(self) -> FakeConnection:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def execute(self, statement: str) -> FakeCursor:
            normalized = statement.strip()
            self.statements.append(normalized)
            if normalized == "SET TRANSACTION READ ONLY":
                return FakeCursor([])
            if normalized == preflight.FUNCTIONS_QUERY.strip():
                return FakeCursor(
                    [
                        ("place_order", True, True),
                        ("cancel_order", True, True),
                        ("set_order_item_status", True, True),
                        ("refresh_order_status", True, True),
                    ]
                )
            if normalized == preflight.PRIVILEGES_QUERY.strip():
                return FakeCursor([("fake privilege check", True)])
            raise AssertionError("Unexpected query in preflight")

    connection = FakeConnection()
    functions, privileges = preflight.inspect_database(connection)

    assert connection.statements[0] == "SET TRANSACTION READ ONLY"
    assert connection.statements[1:] == [
        preflight.FUNCTIONS_QUERY.strip(),
        preflight.PRIVILEGES_QUERY.strip(),
    ]
    assert len(functions) == 4
    assert privileges == [("fake privilege check", True)]
