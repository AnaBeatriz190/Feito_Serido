-- Financial foundation for Mercado Pago Marketplace (Checkout Pro Preferences).
-- This migration does not alter public orders, order_items, or their RPCs.
begin;

create schema if not exists private;
revoke all on schema private from public, anon, authenticated;
grant usage on schema private to service_role;

comment on schema private is
    'Non-PostgREST financial integration data; do not add this schema to exposed API schemas.';

create table private.mercadopago_artisan_accounts (
    id                          uuid primary key default gen_random_uuid(),
    artisan_id                  uuid not null unique
                                    references public.profiles (id) on delete cascade,
    provider_user_id            text not null unique
                                    check (length(btrim(provider_user_id)) between 1 and 64),
    access_token_ciphertext     bytea,
    refresh_token_ciphertext    bytea,
    token_key_version           text,
    token_expires_at            timestamptz,
    scopes                      text[] not null default '{}'::text[],
    connection_status           text not null default 'connected'
                                    check (connection_status in ('connected', 'reauth_required', 'revoked')),
    connected_at                timestamptz not null default now(),
    created_at                  timestamptz not null default now(),
    updated_at                  timestamptz not null default now(),
    constraint mercadopago_account_token_state check (
        (
            connection_status = 'connected'
            and access_token_ciphertext is not null
            and refresh_token_ciphertext is not null
            and octet_length(access_token_ciphertext) > 0
            and octet_length(refresh_token_ciphertext) > 0
            and nullif(btrim(token_key_version), '') is not null
            and token_expires_at is not null
        )
        or (
            connection_status <> 'connected'
            and access_token_ciphertext is null
            and refresh_token_ciphertext is null
            and token_key_version is null
            and token_expires_at is null
        )
    ),
    constraint mercadopago_account_id_artisan_key unique (id, artisan_id)
);

comment on table private.mercadopago_artisan_accounts is
    'OAuth account links. Token columns must contain application-encrypted ciphertext, never plaintext.';
comment on column private.mercadopago_artisan_accounts.access_token_ciphertext is
    'Envelope-encrypted OAuth access token; encryption keys must remain outside PostgreSQL.';
comment on column private.mercadopago_artisan_accounts.refresh_token_ciphertext is
    'Envelope-encrypted OAuth refresh token; rotate atomically with the access token.';

create table private.order_payment_attempts (
    id                      uuid primary key default gen_random_uuid(),
    order_id                uuid not null
                                references public.orders (id) on delete restrict,
    artisan_id              uuid not null
                                references public.profiles (id) on delete restrict,
    artisan_account_id      uuid not null,
    provider                text not null default 'mercadopago'
                                check (provider = 'mercadopago'),
    attempt_number          integer not null check (attempt_number > 0),
    idempotency_key         uuid not null unique,
    external_reference      text not null unique
                                check (length(btrim(external_reference)) between 1 and 64),
    preference_id           text unique
                                check (preference_id is null or length(btrim(preference_id)) > 0),
    checkout_url            text
                                check (checkout_url is null or checkout_url like 'https://%'),
    amount                  numeric(10, 2) not null
                                check (amount > 0 and amount <> 'NaN'::numeric),
    currency                text not null default 'BRL'
                                check (currency = 'BRL'),
    platform_fee            numeric(10, 2) not null default 0
                                check (platform_fee = 0),
    financial_status        text not null default 'creating'
                                check (
                                    financial_status in (
                                        'creating',
                                        'pending',
                                        'in_process',
                                        'approved',
                                        'rejected',
                                        'cancel_pending',
                                        'cancelled',
                                        'expired',
                                        'refund_pending',
                                        'refunded',
                                        'charged_back',
                                        'failed',
                                        'reconciliation_required'
                                    )
                                ),
    provider_status         text,
    provider_status_detail  text,
    is_live_mode            boolean,
    expires_at              timestamptz,
    approved_at             timestamptz,
    created_at              timestamptz not null default now(),
    updated_at              timestamptz not null default now(),
    constraint payment_attempt_account_artisan_fkey
        foreign key (artisan_account_id, artisan_id)
        references private.mercadopago_artisan_accounts (id, artisan_id)
        on delete restrict,
    constraint payment_attempt_order_number_key unique (order_id, attempt_number)
);

comment on table private.order_payment_attempts is
    'Financial checkout attempts; financial_status is deliberately separate from public.orders.status.';
comment on column private.order_payment_attempts.idempotency_key is
    'Local operation identity. Do not assume the Preferences API accepts this as a provider idempotency key.';
comment on column private.order_payment_attempts.platform_fee is
    'Marketplace commission is fixed at zero for this phase.';

create unique index order_payment_attempts_one_active_per_order_idx
    on private.order_payment_attempts (order_id)
    where financial_status in (
        'creating',
        'pending',
        'in_process',
        'approved',
        'cancel_pending',
        'refund_pending',
        'reconciliation_required'
    );
create index order_payment_attempts_artisan_created_idx
    on private.order_payment_attempts (artisan_id, created_at desc);
create index order_payment_attempts_status_expiry_idx
    on private.order_payment_attempts (financial_status, expires_at)
    where expires_at is not null;

create table private.mercadopago_payments (
    id                      uuid primary key default gen_random_uuid(),
    payment_attempt_id      uuid not null
                                references private.order_payment_attempts (id) on delete restrict,
    provider_payment_id     text not null unique
                                check (length(btrim(provider_payment_id)) between 1 and 64),
    provider_preference_id  text,
    provider_external_ref   text,
    collector_id            text not null
                                check (length(btrim(collector_id)) between 1 and 64),
    amount                  numeric(10, 2) not null
                                check (amount > 0 and amount <> 'NaN'::numeric),
    currency                text not null check (currency = 'BRL'),
    financial_status        text not null
                                check (
                                    financial_status in (
                                        'pending',
                                        'in_process',
                                        'approved',
                                        'rejected',
                                        'cancelled',
                                        'refunded',
                                        'partially_refunded',
                                        'charged_back',
                                        'unknown'
                                    )
                                ),
    provider_status         text not null,
    provider_status_detail  text,
    is_live_mode            boolean not null,
    approved_at             timestamptz,
    last_reconciled_at      timestamptz not null default now(),
    created_at              timestamptz not null default now(),
    updated_at              timestamptz not null default now(),
    constraint mercadopago_payments_id_attempt_key unique (id, payment_attempt_id)
);

comment on table private.mercadopago_payments is
    'Canonical payment resources fetched from Mercado Pago; a preference may produce multiple payment resources.';

create index mercadopago_payments_attempt_idx
    on private.mercadopago_payments (payment_attempt_id, created_at);
create index mercadopago_payments_status_idx
    on private.mercadopago_payments (financial_status, last_reconciled_at);

create table private.payment_webhook_inbox (
    id                  bigint generated always as identity primary key,
    provider            text not null default 'mercadopago'
                            check (provider = 'mercadopago'),
    request_id          text not null
                            check (length(btrim(request_id)) between 1 and 128),
    resource_type       text not null
                            check (resource_type = 'payment'),
    resource_id         text not null
                            check (length(btrim(resource_id)) between 1 and 64),
    action              text not null
                            check (length(btrim(action)) between 1 and 100),
    provider_user_id    text,
    is_live_mode        boolean,
    signature_ts_ms     bigint not null check (signature_ts_ms > 0),
    payload_sha256      bytea not null
                            check (octet_length(payload_sha256) = 32),
    processing_status   text not null default 'received'
                            check (
                                processing_status in (
                                    'received',
                                    'processing',
                                    'retry',
                                    'processed',
                                    'dead_letter'
                                )
                            ),
    processing_attempts integer not null default 0
                            check (processing_attempts >= 0),
    received_at         timestamptz not null default now(),
    next_attempt_at     timestamptz,
    processed_at        timestamptz,
    last_error_code     text,
    constraint payment_webhook_inbox_request_key unique (provider, request_id)
);

comment on table private.payment_webhook_inbox is
    'Verified webhook delivery metadata only; fetch canonical payment data from the provider API.';
comment on column private.payment_webhook_inbox.payload_sha256 is
    'SHA-256 of the received body for diagnostics; raw webhook bodies and signatures are not retained.';

create index payment_webhook_inbox_queue_idx
    on private.payment_webhook_inbox (processing_status, next_attempt_at, received_at)
    where processing_status in ('received', 'retry');
create index payment_webhook_inbox_resource_idx
    on private.payment_webhook_inbox (provider, resource_type, resource_id, received_at desc);

create table private.payment_outbox (
    id                          uuid primary key default gen_random_uuid(),
    payment_attempt_id          uuid not null
                                    references private.order_payment_attempts (id) on delete restrict,
    payment_id                  uuid,
    operation                   text not null
                                    check (operation in ('create_preference', 'cancel_payment', 'refund_payment')),
    operation_number            integer not null default 1
                                    check (operation_number > 0),
    idempotency_key             uuid not null unique,
    delivery_status             text not null default 'queued'
                                    check (
                                        delivery_status in (
                                            'queued',
                                            'processing',
                                            'retry',
                                            'completed',
                                            'dead_letter'
                                        )
                                    ),
    delivery_attempts           integer not null default 0
                                    check (delivery_attempts >= 0),
    available_at                timestamptz not null default now(),
    locked_at                   timestamptz,
    completed_at                timestamptz,
    last_error_code             text,
    created_at                  timestamptz not null default now(),
    constraint payment_outbox_payment_operation_check check (
        (operation = 'create_preference' and payment_id is null)
        or (operation <> 'create_preference' and payment_id is not null)
    ),
    constraint payment_outbox_payment_attempt_fkey
        foreign key (payment_id, payment_attempt_id)
        references private.mercadopago_payments (id, payment_attempt_id)
        on delete restrict
);

comment on table private.payment_outbox is
    'Durable payment side-effect queue. Payloads and credentials are loaded from trusted server-side records.';

create unique index payment_outbox_attempt_operation_key
    on private.payment_outbox (payment_attempt_id, operation, operation_number)
    where payment_id is null;
create unique index payment_outbox_payment_operation_key
    on private.payment_outbox (payment_id, operation, operation_number)
    where payment_id is not null;
create index payment_outbox_queue_idx
    on private.payment_outbox (available_at, created_at)
    where delivery_status in ('queued', 'retry');

alter table private.mercadopago_artisan_accounts enable row level security;
alter table private.mercadopago_artisan_accounts force row level security;
alter table private.order_payment_attempts enable row level security;
alter table private.order_payment_attempts force row level security;
alter table private.mercadopago_payments enable row level security;
alter table private.mercadopago_payments force row level security;
alter table private.payment_webhook_inbox enable row level security;
alter table private.payment_webhook_inbox force row level security;
alter table private.payment_outbox enable row level security;
alter table private.payment_outbox force row level security;

-- No policies are created: anon and authenticated therefore have no row access.
revoke all on all tables in schema private from public, anon, authenticated;
revoke all on all sequences in schema private from public, anon, authenticated;
grant select, insert, update, delete on
    private.mercadopago_artisan_accounts,
    private.order_payment_attempts,
    private.mercadopago_payments,
    private.payment_webhook_inbox,
    private.payment_outbox
to service_role;
grant usage, select on all sequences in schema private to service_role;

alter default privileges in schema private
    revoke all on tables from public, anon, authenticated;
alter default privileges in schema private
    revoke all on sequences from public, anon, authenticated;

commit;
