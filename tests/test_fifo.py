from app.fifo import Receipt, Sale, allocate

# Данные из задания (product_id: 1 = Товар А, 2 = Товар Б). Цены в копейках.
RECEIPTS = [
    Receipt(id=1, product_id=1, date="2026-12-01", qty=1, unit_cost_kop=80000),
    Receipt(id=2, product_id=1, date="2026-12-03", qty=3, unit_cost_kop=100000),
    Receipt(id=3, product_id=2, date="2026-12-04", qty=5, unit_cost_kop=60000),
]
SALES = [
    Sale(id=1, product_id=1, date="2026-12-05", qty=2),  # Ozon
    Sale(id=2, product_id=1, date="2026-12-06", qty=1),  # WB
    Sale(id=3, product_id=2, date="2026-12-07", qty=2),  # Ozon
]


def as_tuples(allocs):
    return [(a.sale_id, a.receipt_id, a.qty, a.unit_cost_kop) for a in allocs]


def test_fifo_takes_oldest_batch_first():
    allocs, shortages = allocate(RECEIPTS, SALES)
    assert as_tuples(allocs) == [
        (1, 1, 1, 80000),   # первая продажа А: 1 шт по 800 …
        (1, 2, 1, 100000),  # … и 1 шт по 1000
        (2, 2, 1, 100000),  # продажа WB: из второй партии
        (3, 3, 2, 60000),
    ]
    assert shortages == []


def test_backdated_receipt_changes_cost_of_past_sales():
    # Поступление «задним числом» 02.12 по 500 ₽ должно встать в очередь раньше партии 03.12.
    late = Receipt(id=4, product_id=1, date="2026-12-02", qty=1, unit_cost_kop=50000)
    allocs, _ = allocate(RECEIPTS + [late], SALES)
    first_sale = [(a.receipt_id, a.unit_cost_kop) for a in allocs if a.sale_id == 1]
    assert first_sale == [(1, 80000), (4, 50000)]


def test_receipt_on_same_day_is_available_for_sale():
    allocs, shortages = allocate(
        [Receipt(id=1, product_id=1, date="2026-12-10", qty=1, unit_cost_kop=100)],
        [Sale(id=1, product_id=1, date="2026-12-10", qty=1)],
    )
    assert shortages == [] and as_tuples(allocs) == [(1, 1, 1, 100)]


def test_shortage_is_reported_not_hidden():
    allocs, shortages = allocate(RECEIPTS, SALES + [Sale(id=9, product_id=2, date="2026-12-08", qty=10)])
    assert shortages == [(9, 7)]  # на складе 3 шт Товара Б, не хватило 7
    missing = [a for a in allocs if a.sale_id == 9 and a.receipt_id is None]
    assert missing[0].qty == 7
