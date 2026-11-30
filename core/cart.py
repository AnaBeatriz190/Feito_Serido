"""Carrinho guardado na sessão: {product_id: quantidade}. Preços sempre vêm do banco."""

from __future__ import annotations

import uuid

from flask import session

MAX_QTY = 99


def _valid_id(product_id: str) -> bool:
    try:
        uuid.UUID(str(product_id))
        return True
    except ValueError:
        return False


def items() -> dict[str, int]:
    raw = session.get("cart") or {}
    return {pid: int(qty) for pid, qty in raw.items() if _valid_id(pid) and int(qty) > 0}


def _save(data: dict[str, int]) -> None:
    session["cart"] = data
    session.modified = True


def count() -> int:
    return sum(items().values())


def add(product_id: str, quantity: int = 1, limit: int | None = None) -> int:
    if not _valid_id(product_id):
        return 0
    data = items()
    new_qty = min(data.get(product_id, 0) + max(quantity, 1), MAX_QTY)
    if limit is not None:
        new_qty = min(new_qty, limit)
    data[product_id] = new_qty
    _save(data)
    return new_qty


def set_quantity(product_id: str, quantity: int) -> None:
    data = items()
    if quantity <= 0:
        data.pop(product_id, None)
    elif _valid_id(product_id):
        data[product_id] = min(quantity, MAX_QTY)
    _save(data)


def remove(product_id: str) -> None:
    set_quantity(product_id, 0)


def clear() -> None:
    session.pop("cart", None)
