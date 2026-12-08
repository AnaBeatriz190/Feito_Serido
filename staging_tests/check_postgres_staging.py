"""Read-only preflight for the PostgreSQL connection used by Staging tests."""

from __future__ import annotations

import getpass
import os
import re
import sys
import warnings
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

import psycopg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
CONNECT_TIMEOUT_SECONDS = 10
STATEMENT_TIMEOUT_MS = 10_000
SESSION_POOLER_HOST = re.compile(
    r"aws-[0-9]+-[a-z0-9]+(?:-[a-z0-9]+)*\.pooler\.supabase\.com",
    re.IGNORECASE,
)

FUNCTIONS_QUERY = """
WITH expected(name, arg_types) AS (
    VALUES
        ('place_order', ARRAY['jsonb', 'jsonb']::text[]),
        ('cancel_order', ARRAY['uuid']::text[]),
        ('set_order_item_status', ARRAY['bigint', 'text']::text[]),
        ('refresh_order_status', ARRAY['uuid']::text[])
),
matched AS (
    SELECT expected.name, function.oid
    FROM expected
    LEFT JOIN LATERAL (
        SELECT procedure.oid
        FROM pg_proc AS procedure
        JOIN pg_namespace AS namespace ON namespace.oid = procedure.pronamespace
        WHERE namespace.nspname = 'public'
          AND procedure.proname = expected.name
          AND procedure.prokind = 'f'
          AND ARRAY(
              SELECT format_type(argument.type_oid, NULL)
              FROM unnest(procedure.proargtypes::oid[])
                   WITH ORDINALITY AS argument(type_oid, position)
              ORDER BY argument.position
          ) = expected.arg_types
        LIMIT 1
    ) AS function ON true
)
SELECT name,
       oid IS NOT NULL AS exists,
       CASE
           WHEN oid IS NULL THEN false
           WHEN name = 'refresh_order_status'
               THEN has_function_privilege(current_user, oid, 'EXECUTE')
           WHEN EXISTS (
               SELECT 1 FROM pg_roles WHERE rolname = 'authenticated'
           )
               THEN has_function_privilege('authenticated', oid, 'EXECUTE')
           ELSE false
       END AS executable
FROM matched
ORDER BY name
"""

PRIVILEGES_QUERY = """
WITH required(table_name, privilege_name) AS (
    VALUES
        ('profiles', 'SELECT'),
        ('categories', 'SELECT'),
        ('products', 'SELECT'),
        ('products', 'INSERT'),
        ('products', 'UPDATE'),
        ('products', 'DELETE'),
        ('orders', 'SELECT'),
        ('orders', 'UPDATE'),
        ('orders', 'DELETE'),
        ('order_items', 'SELECT'),
        ('order_items', 'UPDATE'),
        ('favorites', 'SELECT'),
        ('reviews', 'SELECT')
),
checks AS (
    SELECT format('public.%s %s', required.table_name, required.privilege_name) AS label,
           coalesce(
               has_table_privilege(current_user, relation.oid, required.privilege_name),
               false
           ) AS granted
    FROM required
    LEFT JOIN pg_namespace AS namespace ON namespace.nspname = 'public'
    LEFT JOIN pg_class AS relation
        ON relation.relnamespace = namespace.oid
       AND relation.relname = required.table_name
    UNION ALL
    SELECT 'schema public USAGE', has_schema_privilege(current_user, 'public', 'USAGE')
    UNION ALL
    SELECT 'SET ROLE authenticated',
           CASE
               WHEN current_user = 'authenticated' THEN true
               WHEN EXISTS (
                   SELECT 1 FROM pg_roles WHERE rolname = 'authenticated'
               ) THEN pg_has_role(current_user, 'authenticated', 'MEMBER')
               ELSE false
           END
    UNION ALL
    SELECT 'fixture tables owner or BYPASSRLS',
           coalesce(
               (
                   SELECT role.rolsuper OR role.rolbypassrls
                   FROM pg_roles AS role
                   WHERE role.rolname = current_user
               ),
               false
           )
           OR NOT EXISTS (
               SELECT 1
               FROM (
                   VALUES
                       ('profiles'),
                       ('categories'),
                       ('products'),
                       ('orders'),
                       ('order_items'),
                       ('favorites'),
                       ('reviews')
               ) AS fixture(name)
               LEFT JOIN pg_namespace AS namespace ON namespace.nspname = 'public'
               LEFT JOIN pg_class AS relation
                   ON relation.relnamespace = namespace.oid
                  AND relation.relname = fixture.name
               WHERE relation.oid IS NULL
                  OR relation.relowner <> (
                      SELECT role.oid FROM pg_roles AS role WHERE role.rolname = current_user
                  )
           )
)
SELECT label, granted
FROM checks
ORDER BY label
"""


class PreflightError(RuntimeError):
    """The selected environment or destination is not safe for this check."""


def validate_environment(
    environ: dict[str, str],
    project_dir: Path = ROOT,
) -> str:
    selected_environment = environ.get("APP_ENV", "").strip().lower()
    if selected_environment != "staging":
        raise PreflightError("Defina APP_ENV=staging; este script recusa Production.")

    from config import EnvironmentConfigurationError
    from config import load_staging_connection_config

    try:
        settings = load_staging_connection_config(environ=environ, project_dir=project_dir)
    except EnvironmentConfigurationError as error:
        raise PreflightError(str(error)) from None
    if settings["APP_ENV"] != "staging":
        raise PreflightError("A configuração selecionada não é Staging.")

    return settings["SUPABASE_PROJECT_REF"]


def validate_database_uri(uri: str, expected_ref: str) -> str:
    try:
        parsed = urlsplit(uri)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        raise PreflightError(
            "URI PostgreSQL inválida; o destino não foi validado."
        ) from None

    if (
        parsed.scheme not in {"postgres", "postgresql"}
        or not hostname
        or not parsed.username
        or parsed.password is None
        or parsed.query
        or parsed.fragment
    ):
        raise PreflightError(
            "URI recusada: informe uma URI PostgreSQL válida sem parâmetros de "
            "redirecionamento de host."
        )

    if hostname.lower() == f"db.{expected_ref}.supabase.co" and port in {None, 5432}:
        return "direct"

    pooler_username = unquote(parsed.username)
    if (
        SESSION_POOLER_HOST.fullmatch(hostname)
        and port == 5432
        and pooler_username == f"postgres.{expected_ref}"
    ):
        return "session_pooler"

    raise PreflightError(
        "URI recusada: use Direct Connection do projeto Staging ou Session Pooler "
        "oficial em porta 5432 com usuário postgres.<STAGING_PROJECT_REF>. "
        "Transaction Pooler e projetos diferentes não são aceitos."
    )


def read_database_uri() -> str:
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass("URI PostgreSQL Staging (entrada oculta): ").strip()
        except (getpass.GetPassWarning, EOFError):
            raise PreflightError(
                "Use um terminal interativo com entrada oculta para informar a URI."
            ) from None


def inspect_database(connection: Any) -> tuple[list[tuple[str, bool, bool]], list[tuple[str, bool]]]:
    with connection.transaction():
        connection.execute("SET TRANSACTION READ ONLY")
        functions = connection.execute(FUNCTIONS_QUERY).fetchall()
        privileges = connection.execute(PRIVILEGES_QUERY).fetchall()
    return functions, privileges


def main() -> int:
    try:
        project_ref = validate_environment(dict(os.environ))
        print("Ambiente validado: APP_ENV=staging e SUPABASE_URL correspondem.")
        uri = read_database_uri()
        connection_mode = validate_database_uri(uri, project_ref)
        if connection_mode == "session_pooler":
            print("Session Pooler validado para o projeto Staging: modo Session, porta 5432.")
        else:
            print("Direct Connection validada para o projeto Staging selecionado.")
            print(
                "Nota de rede: Direct Connection requer IPv6, salvo se o projeto "
                "tiver o complemento IPv4."
            )

        with psycopg.connect(
            uri,
            connect_timeout=CONNECT_TIMEOUT_SECONDS,
            sslmode="require",
            application_name="staging-postgres-preflight",
            options=(
                "-c default_transaction_read_only=on "
                f"-c statement_timeout={STATEMENT_TIMEOUT_MS}"
            ),
        ) as connection:
            functions, privileges = inspect_database(connection)
    except PreflightError as error:
        print(f"Pré-verificação recusada: {error}", file=sys.stderr)
        return 1
    except psycopg.Error:
        print(
            "Não foi possível conectar ou concluir os diagnósticos. "
            "Detalhes do erro e da URI foram omitidos.",
            file=sys.stderr,
        )
        print(
            "Para rede IPv4, confirme no painel a URI Session Pooler do mesmo projeto "
            "(porta 5432, modo Session). Nenhum destino alternativo foi selecionado.",
            file=sys.stderr,
        )
        return 1

    existing_functions = sum(bool(row[1]) for row in functions)
    executable_functions = sum(bool(row[1]) and bool(row[2]) for row in functions)
    failed_privileges = [label for label, granted in privileges if not granted]

    print(f"Funções de pedidos encontradas: {existing_functions}/4.")
    if existing_functions < 4:
        print("Funções ausentes ou com assinatura inesperada:")
        for name, exists, _ in functions:
            if not exists:
                print(f"  - public.{name}")
    print(f"EXECUTE nas funções exigidas: {executable_functions}/4.")
    print(
        "Privilégios para a suíte: "
        + ("suficientes." if not failed_privileges else "insuficientes.")
    )
    for label, granted in privileges:
        if not granted:
            print(f"  - Falta: {label}")

    return 0 if existing_functions == 4 and executable_functions == 4 and not failed_privileges else 1


if __name__ == "__main__":
    raise SystemExit(main())
