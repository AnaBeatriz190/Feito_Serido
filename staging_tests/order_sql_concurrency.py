"""Staging-only PostgreSQL regression/concurrency tests for order SQL functions.

This module is intentionally not named test_*.py, so the unit suite does not
discover it. Run it explicitly after reviewing staging_tests/README.md.
"""

from __future__ import annotations

import getpass
import json
import os
import sys
import time
import uuid
import warnings
from _thread import LockType
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock
from typing import Any

import psycopg
import pytest
from psycopg.errors import LockNotAvailable

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT))

from staging_tests.check_postgres_staging import (  # noqa: E402
    PreflightError,
    validate_database_uri,
    validate_environment,
)

BUYER_EMAIL = "cliente@demo.feitonoserido.local"
LOCK_WAIT_TIMEOUT_SECONDS = 8
STATEMENT_TIMEOUT_MS = 45_000
LOCK_TIMEOUT_MS = 12_000
IDLE_TRANSACTION_TIMEOUT_MS = 60_000
WORKER_RESULT_TIMEOUT_SECONDS = STATEMENT_TIMEOUT_MS / 1000 + 10


@dataclass(frozen=True)
class StagingDatabase:
    dsn: str = field(repr=False)
    buyer_id: str
    artisan_id: str


@dataclass(frozen=True)
class SqlOutcome:
    succeeded: bool
    value: Any = None
    sqlstate: str | None = None


@dataclass(frozen=True)
class SqlAction:
    name: str
    actor_id: str
    statement: str
    parameters: tuple[Any, ...]
    order_marker: str | None = None


@dataclass
class Scenario:
    database: StagingDatabase
    prefix: str = field(default_factory=lambda: f"stgsql-{uuid.uuid4().hex}")
    product_ids: list[str] = field(default_factory=list)
    order_markers: list[str] = field(default_factory=list)
    owned_orders: dict[str, str] = field(default_factory=dict)
    ownership_lock: LockType = field(default_factory=Lock, repr=False)
    product_counter: int = 0
    order_counter: int = 0

    def create_product(self, stock: int) -> str:
        self.product_counter += 1
        slug = f"{self.prefix}-p{self.product_counter}"
        with _connect(self.database.dsn, f"{self.prefix}-setup") as connection:
            category = connection.execute(
                "SELECT id FROM public.categories WHERE slug = 'ceramica'"
            ).fetchone()
            if category is None:
                raise RuntimeError("A categoria de teste não existe no Staging.")
            product_id = connection.execute(
                """
                INSERT INTO public.products
                    (artisan_id, category_id, slug, name, description, price, stock, status)
                VALUES
                    (%s::uuid, %s, %s, %s, %s, 10.00, %s, 'published')
                RETURNING id::text
                """,
                (
                    self.database.artisan_id,
                    category[0],
                    slug,
                    f"Produto fictício {self.product_counter}",
                    "Registro temporário da suíte de regressão SQL.",
                    stock,
                ),
            ).fetchone()[0]
            connection.commit()
        self.product_ids.append(product_id)
        return product_id

    def make_order_action(self, items: list[dict[str, Any]], name: str) -> SqlAction:
        self.order_counter += 1
        marker = f"{self.prefix}-o{self.order_counter}"
        self.order_markers.append(marker)
        customer = {
            "name": "Comprador de teste",
            "phone": "83999990000",
            "email": BUYER_EMAIL,
            "delivery_method": "pickup",
            "payment_method": "pix",
            "notes": marker,
        }
        return SqlAction(
            name=name,
            actor_id=self.database.buyer_id,
            statement="SELECT (public.place_order(%s::jsonb, %s::jsonb)).id::text",
            parameters=(json.dumps(items), json.dumps(customer)),
            order_marker=marker,
        )

    def place_order(self, items: list[dict[str, Any]]) -> str:
        action = self.make_order_action(items, f"{self.prefix}-place")
        outcome = _execute_action(self.database.dsn, action, scenario=self)
        if not outcome.succeeded:
            raise AssertionError(f"place_order falhou; SQLSTATE={outcome.sqlstate}.")
        return str(outcome.value)

    def register_order(self, order_id: str, marker: str | None) -> None:
        if marker is None:
            raise AssertionError("Pedido criado sem marcador de propriedade da suíte.")
        with self.ownership_lock:
            self.owned_orders[order_id] = marker

    def order_items(self, order_id: str) -> list[tuple[int, str, int, str]]:
        with _connect(self.database.dsn, f"{self.prefix}-read-items") as connection:
            rows = connection.execute(
                """
                SELECT id, product_id::text, quantity, status
                FROM public.order_items
                WHERE order_id = %s::uuid
                ORDER BY id
                """,
                (order_id,),
            ).fetchall()
        return [(row[0], row[1], row[2], row[3]) for row in rows]

    def order_state(self, order_id: str) -> tuple[str, list[str]]:
        with _connect(self.database.dsn, f"{self.prefix}-read-state") as connection:
            order = connection.execute(
                "SELECT status FROM public.orders WHERE id = %s::uuid",
                (order_id,),
            ).fetchone()
            items = connection.execute(
                """
                SELECT status FROM public.order_items
                WHERE order_id = %s::uuid
                ORDER BY id
                """,
                (order_id,),
            ).fetchall()
        if order is None:
            raise AssertionError("O pedido de teste não foi encontrado.")
        return order[0], [row[0] for row in items]

    def product_stock(self, product_id: str) -> int:
        with _connect(self.database.dsn, f"{self.prefix}-read-stock") as connection:
            row = connection.execute(
                """
                SELECT stock FROM public.products
                WHERE id = %s::uuid AND artisan_id = %s::uuid
                """,
                (product_id, self.database.artisan_id),
            ).fetchone()
        if row is None:
            raise AssertionError("O produto de teste não foi encontrado.")
        return row[0]

    def order_count_for_marker(self, marker: str) -> int:
        with _connect(self.database.dsn, f"{self.prefix}-read-marker") as connection:
            return connection.execute(
                """
                SELECT count(*) FROM public.orders
                WHERE buyer_id = %s::uuid AND notes = %s
                """,
                (self.database.buyer_id, marker),
            ).fetchone()[0]

    def cleanup(self) -> None:
        with _connect(self.database.dsn, f"{self.prefix}-cleanup") as connection:
            with connection.transaction():
                for order_id, marker in self.owned_orders.items():
                    connection.execute(
                        """
                        DELETE FROM public.orders
                        WHERE id = %s::uuid
                          AND buyer_id = %s::uuid
                          AND notes = %s
                        """,
                        (order_id, self.database.buyer_id, marker),
                    )
                if self.product_ids:
                    connection.execute(
                        """
                        SELECT id FROM public.products
                        WHERE id = ANY(%s::uuid[])
                          AND artisan_id = %s::uuid
                        ORDER BY id
                        FOR UPDATE
                        """,
                        (self.product_ids, self.database.artisan_id),
                    ).fetchall()
                    deleted_products = connection.execute(
                        """
                        DELETE FROM public.products AS p
                        WHERE p.id = ANY(%s::uuid[])
                          AND p.artisan_id = %s::uuid
                          AND NOT EXISTS (
                              SELECT 1 FROM public.order_items AS oi
                              WHERE oi.product_id = p.id
                          )
                          AND NOT EXISTS (
                              SELECT 1 FROM public.favorites AS f
                              WHERE f.product_id = p.id
                          )
                          AND NOT EXISTS (
                              SELECT 1 FROM public.reviews AS r
                              WHERE r.product_id = p.id
                          )
                        RETURNING p.id
                        """,
                        (self.product_ids, self.database.artisan_id),
                    ).fetchall()
                    if len(deleted_products) != len(self.product_ids):
                        raise RuntimeError(
                            "Limpeza interrompida: produto de teste ausente ou referenciado "
                            "por outro registro; nenhum dado foi removido."
                        )


def _read_database_dsn() -> str:
    dsn = os.environ.get("STAGING_TEST_DATABASE_URL", "").strip()
    if dsn:
        return dsn
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass("PostgreSQL Staging DSN (entrada oculta): ").strip()
        except getpass.GetPassWarning:
            raise RuntimeError(
                "Defina STAGING_TEST_DATABASE_URL ou use um terminal com entrada oculta."
            ) from None


def _connect(dsn: str, application_name: str):
    connection = psycopg.connect(
        dsn,
        application_name=application_name[:63],
        connect_timeout=10,
        sslmode="require",
        options=(
            f"-c statement_timeout={STATEMENT_TIMEOUT_MS} "
            f"-c lock_timeout={LOCK_TIMEOUT_MS} "
            f"-c idle_in_transaction_session_timeout={IDLE_TRANSACTION_TIMEOUT_MS}"
        ),
    )
    connection.isolation_level = psycopg.IsolationLevel.READ_COMMITTED
    return connection


def _required_uuid(variable_name: str) -> str:
    value = os.environ.get(variable_name, "").strip()
    try:
        return str(uuid.UUID(value))
    except ValueError:
        raise RuntimeError(
            f"Defina {variable_name} com o UUID da conta fictícia correspondente no Staging."
        ) from None


def _load_staging_database() -> StagingDatabase:
    try:
        expected_project_ref = validate_environment(dict(os.environ))
    except PreflightError as error:
        raise RuntimeError(str(error)) from None

    dsn = _read_database_dsn()
    try:
        validate_database_uri(dsn, expected_project_ref)
    except PreflightError as error:
        raise RuntimeError(str(error)) from None

    buyer_id = _required_uuid("STAGING_TEST_BUYER_ID")
    artisan_id = _required_uuid("STAGING_TEST_ARTISAN_ID")
    if buyer_id == artisan_id:
        raise RuntimeError("As contas fictícias de teste devem ser distintas.")

    try:
        connection = _connect(dsn, "stgsql-preflight")
    except psycopg.Error:
        raise RuntimeError("Não foi possível conectar ao PostgreSQL Staging.") from None

    with connection:
        rows = connection.execute(
            """
            SELECT id::text, role
            FROM public.profiles
            WHERE id = ANY(%s::uuid[])
            """,
            ([buyer_id, artisan_id],),
        ).fetchall()
    roles_by_id = {row[0]: row[1] for row in rows}
    if roles_by_id.get(buyer_id) != "buyer" or roles_by_id.get(artisan_id) != "artisan":
        raise RuntimeError(
            "Os UUIDs precisam corresponder às contas fictícias buyer/artisan do Staging."
        )
    return StagingDatabase(dsn, buyer_id, artisan_id)


@pytest.fixture(scope="session")
def staging_database() -> StagingDatabase:
    return _load_staging_database()


@pytest.fixture
def scenario(staging_database: StagingDatabase):
    test_scenario = Scenario(staging_database)
    yield test_scenario
    test_scenario.cleanup()


def _set_actor(connection, actor_id: str) -> None:
    claims = json.dumps({"sub": actor_id, "role": "authenticated"})
    connection.execute(
        """
        SELECT set_config('request.jwt.claim.sub', %s, true),
               set_config('request.jwt.claim.role', 'authenticated', true),
               set_config('request.jwt.claims', %s, true)
        """,
        (actor_id, claims),
    )
    connection.execute("SET LOCAL ROLE authenticated")


def _execute_action(
    dsn: str,
    action: SqlAction,
    scenario: Scenario | None = None,
) -> SqlOutcome:
    try:
        with _connect(dsn, action.name) as connection:
            with connection.transaction():
                _set_actor(connection, action.actor_id)
                row = connection.execute(
                    action.statement,
                    action.parameters,
                ).fetchone()
                value = row[0] if row else None
        if scenario is not None and action.order_marker is not None:
            if value is None:
                raise AssertionError("place_order não retornou o ID do pedido criado.")
            scenario.register_order(str(value), action.order_marker)
        return SqlOutcome(True, value)
    except psycopg.Error as error:
        return SqlOutcome(False, sqlstate=error.sqlstate or "unknown")


def _wait_for_lock_waiters(
    dsn: str,
    application_names: list[str],
    blocker_pid: int,
) -> None:
    deadline = time.monotonic() + LOCK_WAIT_TIMEOUT_SECONDS
    with _connect(dsn, "stgsql-lock-monitor") as connection:
        while time.monotonic() < deadline:
            rows = connection.execute(
                """
                SELECT application_name, pg_blocking_pids(pid)
                FROM pg_stat_activity
                WHERE application_name = ANY(%s::text[])
                  AND wait_event_type = 'Lock'
                  AND state = 'active'
                """,
                (application_names,),
            ).fetchall()
            blockers_by_session = {row[0]: row[1] for row in rows}
            if (
                set(blockers_by_session) == set(application_names)
                and all(
                    blocker_pid in blockers_by_session[name]
                    for name in application_names
                )
            ):
                return
            time.sleep(0.05)
    raise AssertionError(
        "As sessões não foram observadas aguardando o mesmo lock de fixture."
    )


def _row_lock_available(
    dsn: str,
    application_name: str,
    statement: str,
    parameters: tuple[Any, ...],
) -> bool:
    try:
        with _connect(dsn, application_name) as connection:
            with connection.transaction():
                row = connection.execute(statement, parameters).fetchone()
                if row is None:
                    raise AssertionError("A sonda de lock não encontrou o registro de teste.")
        return True
    except LockNotAvailable:
        return False


def _run_controlled_conflict(
    scenario: Scenario,
    actions: list[SqlAction],
    blocker_lock: tuple[str, tuple[Any, ...]],
    probe_lock: tuple[str, tuple[Any, ...]],
) -> tuple[list[SqlOutcome], bool]:
    if len(actions) != 2:
        raise ValueError("O harness de conflito requer exatamente duas operações.")

    run_tag = uuid.uuid4().hex[:8]
    names = [f"stgsql-{run_tag}-a", f"stgsql-{run_tag}-b"]
    blocker = _connect(scenario.database.dsn, f"stgsql-{run_tag}-blocker")
    pool = ThreadPoolExecutor(max_workers=2)
    futures = []
    outcomes: list[SqlOutcome] = []
    probe_available = False
    try:
        blocker_rows = blocker.execute(*blocker_lock).fetchall()
        if not blocker_rows:
            raise AssertionError("O lock de sincronização não encontrou o registro de teste.")
        blocker_pid = blocker.execute("SELECT pg_backend_pid()").fetchone()[0]

        for index, action in enumerate(actions):
            named_action = SqlAction(
                names[index],
                action.actor_id,
                action.statement,
                action.parameters,
                action.order_marker,
            )
            futures.append(
                pool.submit(
                    _execute_action,
                    scenario.database.dsn,
                    named_action,
                    scenario,
                )
            )
            _wait_for_lock_waiters(
                scenario.database.dsn,
                names[: index + 1],
                blocker_pid,
            )

        probe_available = _row_lock_available(
            scenario.database.dsn,
            f"stgsql-{run_tag}-probe",
            probe_lock[0],
            probe_lock[1],
        )
        blocker.rollback()
        outcomes = [
            future.result(timeout=WORKER_RESULT_TIMEOUT_SECONDS)
            for future in futures
        ]
    finally:
        blocker.rollback()
        blocker.close()
        pool.shutdown(wait=True, cancel_futures=True)
    return outcomes, probe_available


def _cancel_action(scenario: Scenario, order_id: str, name: str) -> SqlAction:
    return SqlAction(
        name=name,
        actor_id=scenario.database.buyer_id,
        statement="SELECT (public.cancel_order(%s::uuid)).status",
        parameters=(order_id,),
    )


def _set_item_status_action(
    scenario: Scenario,
    item_id: int,
    status: str,
    name: str,
) -> SqlAction:
    return SqlAction(
        name=name,
        actor_id=scenario.database.artisan_id,
        statement="SELECT (public.set_order_item_status(%s::bigint, %s::text)).status",
        parameters=(item_id, status),
    )


def _assert_order_status_matches_items(
    scenario: Scenario,
    order_id: str,
) -> tuple[str, list[str]]:
    order_status, item_statuses = scenario.order_state(order_id)
    total = len(item_statuses)
    cancelled = item_statuses.count("cancelled")
    delivered = item_statuses.count("delivered")
    shipped = item_statuses.count("shipped")
    confirmed = item_statuses.count("confirmed")

    if total == 0 or cancelled == total:
        expected = "cancelled"
    elif delivered + cancelled == total:
        expected = "delivered"
    elif shipped + delivered + cancelled == total:
        expected = "shipped"
    elif confirmed + shipped + delivered > 0:
        expected = "confirmed"
    else:
        expected = "pending"

    assert order_status == expected
    return order_status, item_statuses


def test_cancel_same_order_twice_restores_stock_once(scenario: Scenario):
    product_id = scenario.create_product(stock=6)
    order_id = scenario.place_order([{"product_id": product_id, "quantity": 2}])

    first = _execute_action(
        scenario.database.dsn,
        _cancel_action(scenario, order_id, "cancel-first"),
    )
    second = _execute_action(
        scenario.database.dsn,
        _cancel_action(scenario, order_id, "cancel-second"),
    )

    assert first.succeeded and second.succeeded
    assert scenario.product_stock(product_id) == 6
    status, item_statuses = _assert_order_status_matches_items(scenario, order_id)
    assert status == "cancelled"
    assert item_statuses == ["cancelled"]


def test_buyer_cancel_races_artisan_confirmation(scenario: Scenario):
    product_id = scenario.create_product(stock=4)
    order_id = scenario.place_order([{"product_id": product_id, "quantity": 1}])
    item_id = scenario.order_items(order_id)[0][0]
    actions = [
        _cancel_action(scenario, order_id, "buyer-cancel"),
        _set_item_status_action(scenario, item_id, "confirmed", "artisan-confirm"),
    ]

    outcomes, item_lock_available = _run_controlled_conflict(
        scenario,
        actions,
        (
            "SELECT id FROM public.orders WHERE id = %s::uuid FOR UPDATE",
            (order_id,),
        ),
        (
            "SELECT id FROM public.order_items WHERE id = %s::bigint FOR UPDATE NOWAIT",
            (item_id,),
        ),
    )

    assert item_lock_available, (
        "A operação da artesã não deve bloquear o item antes de obter o lock do pedido."
    )
    assert sum(outcome.succeeded for outcome in outcomes) == 1
    assert all(
        outcome.sqlstate == "P0001"
        for outcome in outcomes
        if not outcome.succeeded
    )
    status, item_statuses = _assert_order_status_matches_items(scenario, order_id)
    if status == "cancelled":
        assert item_statuses == ["cancelled"]
        assert scenario.product_stock(product_id) == 4
    else:
        assert status == "confirmed"
        assert item_statuses == ["confirmed"]
        assert scenario.product_stock(product_id) == 3


def test_buyer_cancel_races_artisan_item_cancel_without_double_restore(
    scenario: Scenario,
):
    product_id = scenario.create_product(stock=4)
    order_id = scenario.place_order([{"product_id": product_id, "quantity": 1}])
    item_id = scenario.order_items(order_id)[0][0]
    actions = [
        _cancel_action(scenario, order_id, "buyer-cancel"),
        _set_item_status_action(scenario, item_id, "cancelled", "artisan-item-cancel"),
    ]

    outcomes, item_lock_available = _run_controlled_conflict(
        scenario,
        actions,
        (
            "SELECT id FROM public.orders WHERE id = %s::uuid FOR UPDATE",
            (order_id,),
        ),
        (
            "SELECT id FROM public.order_items WHERE id = %s::bigint FOR UPDATE NOWAIT",
            (item_id,),
        ),
    )

    assert item_lock_available, (
        "O cancelamento do item não deve bloquear o item antes do lock do pedido."
    )
    assert any(outcome.succeeded for outcome in outcomes)
    assert all(
        outcome.sqlstate == "P0001"
        for outcome in outcomes
        if not outcome.succeeded
    )
    status, item_statuses = _assert_order_status_matches_items(scenario, order_id)
    assert status == "cancelled"
    assert item_statuses == ["cancelled"]
    assert scenario.product_stock(product_id) == 4


def test_inverse_checkouts_on_shared_products_do_not_deadlock(scenario: Scenario):
    first_product = scenario.create_product(stock=2)
    second_product = scenario.create_product(stock=2)
    lower_product, higher_product = sorted((first_product, second_product))
    first_order = scenario.make_order_action(
        [
            {"product_id": lower_product, "quantity": 1},
            {"product_id": higher_product, "quantity": 1},
        ],
        "checkout-a",
    )
    second_order = scenario.make_order_action(
        [
            {"product_id": higher_product, "quantity": 1},
            {"product_id": lower_product, "quantity": 1},
        ],
        "checkout-b",
    )
    actions = [first_order, second_order]
    outcomes, higher_lock_available = _run_controlled_conflict(
        scenario,
        actions,
        (
            "SELECT id FROM public.products WHERE id = %s::uuid FOR UPDATE",
            (lower_product,),
        ),
        (
            "SELECT id FROM public.products WHERE id = %s::uuid FOR UPDATE NOWAIT",
            (higher_product,),
        ),
    )

    assert higher_lock_available, (
        "O checkout com payload inverso não deve segurar o produto maior enquanto "
        "aguarda o menor; isso verifica a ordem determinística dos locks."
    )
    assert all(outcome.succeeded for outcome in outcomes), [
        outcome.sqlstate for outcome in outcomes
    ]
    order_ids = [str(outcome.value) for outcome in outcomes]
    assert len(set(order_ids)) == 2
    for order_id in order_ids:
        status, item_statuses = _assert_order_status_matches_items(scenario, order_id)
        assert status == "pending"
        assert item_statuses == ["pending", "pending"]
    assert scenario.product_stock(lower_product) == 0
    assert scenario.product_stock(higher_product) == 0


def test_repeated_product_lines_decrement_aggregate_quantity(scenario: Scenario):
    product_id = scenario.create_product(stock=5)
    order_id = scenario.place_order(
        [
            {"product_id": product_id, "quantity": 2},
            {"product_id": product_id, "quantity": 1},
        ]
    )

    lines = scenario.order_items(order_id)
    with _connect(scenario.database.dsn, f"{scenario.prefix}-read-total") as connection:
        subtotal = connection.execute(
            "SELECT subtotal FROM public.orders WHERE id = %s::uuid",
            (order_id,),
        ).fetchone()[0]

    assert sum(line[2] for line in lines) == 3
    assert scenario.product_stock(product_id) == 2
    assert subtotal == 30
    _assert_order_status_matches_items(scenario, order_id)

    cancelled = _execute_action(
        scenario.database.dsn,
        _cancel_action(scenario, order_id, "cancel-repeated-product-lines"),
    )

    assert cancelled.succeeded
    assert scenario.product_stock(product_id) == 5
    status, item_statuses = _assert_order_status_matches_items(scenario, order_id)
    assert status == "cancelled"
    assert item_statuses == ["cancelled", "cancelled"]


def test_insufficient_stock_rolls_back_order_and_earlier_stock_decrement(
    scenario: Scenario,
):
    available_product = scenario.create_product(stock=5)
    empty_product = scenario.create_product(stock=0)
    action = scenario.make_order_action(
        [
            {"product_id": available_product, "quantity": 2},
            {"product_id": empty_product, "quantity": 1},
        ],
        "insufficient-stock",
    )

    outcome = _execute_action(scenario.database.dsn, action, scenario=scenario)

    assert not outcome.succeeded
    assert outcome.sqlstate == "P0001"
    assert scenario.product_stock(available_product) == 5
    assert scenario.product_stock(empty_product) == 0
    assert scenario.order_count_for_marker(action.order_marker or "") == 0


def test_refresh_order_status_recomputes_state_from_items(scenario: Scenario):
    first_product = scenario.create_product(stock=3)
    second_product = scenario.create_product(stock=3)
    order_id = scenario.place_order(
        [
            {"product_id": first_product, "quantity": 1},
            {"product_id": second_product, "quantity": 1},
        ]
    )
    first_item_id = scenario.order_items(order_id)[0][0]
    confirmed = _execute_action(
        scenario.database.dsn,
        _set_item_status_action(
            scenario,
            first_item_id,
            "confirmed",
            "refresh-confirm-item",
        ),
    )
    assert confirmed.succeeded

    with _connect(scenario.database.dsn, f"{scenario.prefix}-refresh") as connection:
        with connection.transaction():
            changed = connection.execute(
                """
                UPDATE public.orders
                SET status = 'pending'
                WHERE id = %s::uuid
                  AND buyer_id = %s::uuid
                  AND notes = %s
                """,
                (order_id, scenario.database.buyer_id, scenario.order_markers[0]),
            )
            assert changed.rowcount == 1
            connection.execute(
                "SELECT public.refresh_order_status(%s::uuid)",
                (order_id,),
            )

    status, item_statuses = _assert_order_status_matches_items(scenario, order_id)
    assert status == "confirmed"
    assert item_statuses == ["confirmed", "pending"]
