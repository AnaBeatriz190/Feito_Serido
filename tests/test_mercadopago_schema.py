"""Offline contract checks for the Mercado Pago financial foundation migration."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "supabase" / "migrations" / "20261207142121_mercadopago_marketplace_financial_foundation.sql"

TABLES = (
    "mercadopago_artisan_accounts",
    "order_payment_attempts",
    "mercadopago_payments",
    "payment_webhook_inbox",
    "payment_outbox",
)


def _migration_sql() -> str:
    return MIGRATION.read_text(encoding="utf-8")


def _table_definition(sql: str, table: str) -> str:
    match = re.search(
        rf"create table private\.{re.escape(table)}\s*\((.*?)\n\);",
        sql,
        flags=re.IGNORECASE | re.DOTALL,
    )
    assert match, f"Missing private.{table} table"
    return match.group(1).lower()


def test_financial_tables_are_private_and_have_forced_rls():
    sql = _migration_sql().lower()
    for table in TABLES:
        assert f"create table private.{table}" in sql
        assert f"alter table private.{table} enable row level security" in sql
        assert f"alter table private.{table} force row level security" in sql

    assert "revoke all on schema private from public, anon, authenticated" in sql
    assert "revoke all on all tables in schema private from public, anon, authenticated" in sql
    assert not re.search(
        r"\bgrant\b[^;]*\bto\s+(?:public|anon|authenticated)\b",
        sql,
        flags=re.IGNORECASE | re.DOTALL,
    )
    assert re.search(r"\bto service_role\s*;", sql, flags=re.IGNORECASE)


def test_oauth_credentials_are_ciphertext_and_cleared_when_disconnected():
    sql = _migration_sql()
    account = _table_definition(sql, "mercadopago_artisan_accounts")
    assert re.search(r"access_token_ciphertext\s+bytea", account)
    assert re.search(r"refresh_token_ciphertext\s+bytea", account)
    assert re.search(r"token_key_version\s+text", account)
    assert "mercadopago_account_token_state" in account
    assert "access_token_ciphertext is not null" in account
    assert "refresh_token_ciphertext is not null" in account
    assert "access_token_ciphertext is null" in account
    assert "refresh_token_ciphertext is null" in account
    assert not re.search(r"\b(?:access|refresh)_token\s+text\b", account)


def test_payment_attempts_enforce_idempotency_amount_currency_and_zero_fee():
    attempt = _table_definition(_migration_sql(), "order_payment_attempts")
    assert "idempotency_key         uuid not null unique" in attempt
    assert "external_reference      text not null unique" in attempt
    assert re.search(
        r"amount\s+numeric\(10,\s*2\)\s+not null\s+"
        r"check\s*\(\s*amount\s*>\s*0\s+and\s+amount\s*<>\s*'nan'::numeric\s*\)",
        attempt,
    )
    assert "currency                text not null default 'brl'" in attempt
    assert "check (currency = 'brl')" in attempt
    assert "platform_fee            numeric(10, 2) not null default 0" in attempt
    assert "check (platform_fee = 0)" in attempt
    assert "financial_status" in attempt
    assert "public.orders.status" in _migration_sql().lower()


def test_received_payments_and_webhook_deliveries_are_deduplicable():
    sql = _migration_sql().lower()
    payment = _table_definition(sql, "mercadopago_payments")
    inbox = _table_definition(sql, "payment_webhook_inbox")
    assert "provider_payment_id     text not null unique" in payment
    assert "collector_id" in payment
    assert "amount" in payment and "currency" in payment and "financial_status" in payment
    assert re.search(
        r"amount\s+numeric\(10,\s*2\)\s+not null\s+"
        r"check\s*\(\s*amount\s*>\s*0\s+and\s+amount\s*<>\s*'nan'::numeric\s*\)",
        payment,
    )
    assert re.search(
        r"constraint mercadopago_payments_id_attempt_key\s+"
        r"unique\s*\(\s*id\s*,\s*payment_attempt_id\s*\)",
        payment,
    )
    assert "request_id" in inbox and "resource_id" in inbox
    assert "unique (provider, request_id)" in inbox
    assert "payload_sha256" in inbox
    assert "payment_webhook_inbox_queue_idx" in sql


def test_outbox_has_operation_scoped_idempotency_and_queue_index():
    sql = _migration_sql().lower()
    outbox = _table_definition(_migration_sql(), "payment_outbox")
    assert "idempotency_key             uuid not null unique" in outbox
    assert "create_preference" in outbox
    assert "cancel_payment" in outbox
    assert "refund_payment" in outbox
    assert "payment_outbox_attempt_operation_key" in sql
    assert "payment_outbox_payment_operation_key" in sql
    assert "payment_outbox_queue_idx" in sql
    assert re.search(
        r"payment_attempt_id\s+uuid not null\s+"
        r"references private\.order_payment_attempts \(id\) on delete restrict",
        outbox,
    )
    assert re.search(
        r"constraint payment_outbox_payment_attempt_fkey\s+"
        r"foreign key\s*\(\s*payment_id\s*,\s*payment_attempt_id\s*\)\s+"
        r"references private\.mercadopago_payments\s*"
        r"\(\s*id\s*,\s*payment_attempt_id\s*\)\s+on delete restrict",
        outbox,
    )


def test_migration_does_not_change_existing_order_schema_or_rpc_behavior():
    sql = _migration_sql().lower()
    assert not re.search(r"\balter\s+table\s+public\.(?:orders|order_items)\b", sql)
    assert not re.search(
        r"\bcreate\s+or\s+replace\s+function\s+public\.(?:place_order|cancel_order|set_order_item_status)\b",
        sql,
    )
