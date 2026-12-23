"""Себестоимость по FIFO.

`allocate` — чистая функция без БД: её легко тестировать и переиспользовать
(например, в будущем модуле планирования закупок).
`recalculate` — полный пересчёт для всей базы. Полный пересчёт выбран сознательно:
данные маркетплейсов меняются задним числом, и любое изменение в прошлом
сдвигает очередь партий для всех последующих продаж.
"""
from __future__ import annotations

import sqlite3
from collections import defaultdict, deque
from dataclasses import dataclass


@dataclass(frozen=True)
class Receipt:
    id: int
    product_id: int
    date: str
    qty: int
    unit_cost_kop: int


@dataclass(frozen=True)
class Sale:
    id: int
    product_id: int
    date: str
    qty: int  # уже за вычетом возвратов


@dataclass(frozen=True)
class Allocation:
    sale_id: int
    receipt_id: int | None  # None = товара не хватило
    qty: int
    unit_cost_kop: int


def allocate(receipts: list[Receipt], sales: list[Sale]) -> tuple[list[Allocation], list[tuple[int, int]]]:
    """Распределяет продажи по партиям. Возвращает (списания, [(sale_id, нехватка_шт)])."""
    # События по времени; в один день поступление обрабатываем раньше продажи.
    events = [(r.date, 0, r.id, r) for r in receipts] + [(s.date, 1, s.id, s) for s in sales]
    events.sort(key=lambda e: e[:3])

    layers: dict[int, deque[list]] = defaultdict(deque)  # product_id -> [[receipt, остаток]]
    allocations: list[Allocation] = []
    shortages: list[tuple[int, int]] = []

    for _, kind, _, item in events:
        if kind == 0:
            layers[item.product_id].append([item, item.qty])
            continue
        need = item.qty
        queue = layers[item.product_id]
        while need > 0 and queue:
            layer = queue[0]
            take = min(need, layer[1])
            allocations.append(Allocation(item.id, layer[0].id, take, layer[0].unit_cost_kop))
            layer[1] -= take
            need -= take
            if layer[1] == 0:
                queue.popleft()
        if need > 0:
            allocations.append(Allocation(item.id, None, need, 0))
            shortages.append((item.id, need))
    return allocations, shortages


def recalculate(conn: sqlite3.Connection) -> list[tuple[int, int]]:
    """Пересчитывает cogs_allocations целиком в одной транзакции."""
    receipts = [Receipt(*row) for row in conn.execute(
        "SELECT id, product_id, date, qty, unit_cost_kop FROM receipts")]
    sales = [Sale(*row) for row in conn.execute(
        "SELECT id, product_id, date, net_qty FROM sales_net WHERE net_qty > 0")]
    allocations, shortages = allocate(receipts, sales)
    with conn:
        conn.execute("DELETE FROM cogs_allocations")
        conn.executemany(
            "INSERT INTO cogs_allocations (sale_id, receipt_id, qty, unit_cost_kop) VALUES (?,?,?,?)",
            [(a.sale_id, a.receipt_id, a.qty, a.unit_cost_kop) for a in allocations],
        )
    return shortages
