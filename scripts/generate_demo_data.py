"""Генерирует расширенный демо-набор: ~3 месяца, 6 товаров, сотни продаж на Ozon и WB.

Формат файлов тот же, что у имитации API (mock_api/*.json), поэтому данные проходят
через те же адаптеры, FIFO и отчёты. Генерация детерминированная (фиксированный seed).
Продажи никогда не превышают остаток: при нехватке товара продажа не происходит,
а закупка пополняет склад с задержкой поставки — как в жизни.

    python scripts/generate_demo_data.py
"""
import json
import math
import random
from datetime import date, timedelta
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "mock_api" / "extended"
START, END = date(2026, 9, 28), date(2026, 12, 23)
rng = random.Random(2026)

# sku, название, закупка, цена Ozon, цена WB, спрос/день Ozon, WB, логистика Ozon, WB, доля рекламы
PRODUCTS = [
    ("TM-450", "Термокружка 450 мл", 420, 1290, 1190, 2.2, 1.6, 95, 85, 0.06),
    ("YM-PRO", "Коврик для йоги", 780, 2190, 1990, 1.1, 1.4, 160, 210, 0.08),
    ("LED-DL", "Настольная LED-лампа", 1150, 2890, 2690, 0.9, 0.7, 180, 190, 0.07),
    ("CB-ORG", "Органайзер для кабелей", 140, 590, 490, 2.6, 2.0, 70, 75, 0.04),
    ("FC-SET", "Набор контейнеров (5 шт.)", 390, 990, 950, 1.0, 1.5, 140, 290, 0.10),
    ("WC-15W", "Беспроводная зарядка 15 Вт", 610, 1590, 1490, 1.3, 0.9, 80, 85, 0.12),
]
COMMISSION = {"ozon": 0.18, "wb": 0.155}


def poisson(lam):
    l, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= l:
            return k
        k += 1


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    catalog = {"products": [{"sku": sku, "name": name, "listings": {"ozon": f"OZ-{sku}", "wb": str(300100 + i)}}
                            for i, (sku, name, *_) in enumerate(PRODUCTS)]}
    purchases, ozon, wb = [], [], []
    stock = {}
    incoming = []  # (дата прихода, sku, qty, цена)
    doc_no = 0

    def order(sku, base_cost, qty, arrive):
        nonlocal doc_no
        doc_no += 1
        cost = round(base_cost * rng.uniform(0.92, 1.12))  # цена закупки меняется от партии к партии
        incoming.append((arrive, sku, qty, cost))
        purchases.append({"doc_number": f"ПТ-{doc_no:04d}", "date": arrive.isoformat(), "sku": sku,
                          "qty": qty, "unit_cost": cost})

    for sku, _, cost, *_ in PRODUCTS:
        stock[sku] = 0
        order(sku, cost, rng.randint(60, 90), START)

    day, ozon_no, wb_no = START, 0, 0
    while day <= END:
        for arr in [x for x in incoming if x[0] == day]:
            stock[arr[1]] += arr[2]
            incoming.remove(arr)
        weekday = 1.25 if day.weekday() >= 5 else 1.0
        season = 1.0 + 0.6 * max(0, (day - date(2026, 11, 20)).days) / 33  # предновогодний рост
        for sku, name, cost, p_oz, p_wb, d_oz, d_wb, log_oz, log_wb, ads in PRODUCTS:
            for mp, price, demand, logistic in (("ozon", p_oz, d_oz, log_oz), ("wb", p_wb, d_wb, log_wb)):
                for _ in range(poisson(demand * weekday * season)):
                    qty = 1 if rng.random() < 0.85 else 2
                    if stock[sku] < qty:
                        break
                    stock[sku] -= qty
                    unit = round(price * rng.uniform(0.9, 1.0))  # скидки и акции
                    revenue = unit * qty
                    commission = round(revenue * COMMISSION[mp], 2)
                    logistics = round(logistic * qty * rng.uniform(0.85, 1.2), 2)
                    advertising = round(revenue * ads * rng.uniform(0.5, 1.5), 2)
                    if mp == "ozon":
                        ozon_no += 1
                        ozon.append({"posting_number": f"{day:%m%d}-{ozon_no:05d}-1",
                                     "in_process_at": f"{day.isoformat()}T{rng.randint(8, 22):02d}:{rng.randint(0, 59):02d}:00Z",
                                     "products": [{"offer_id": f"OZ-{sku}", "quantity": qty, "price": f"{unit:.2f}"}],
                                     "financial_data": {"commission_amount": commission, "logistics": logistics,
                                                        "advertising": advertising}})
                    else:
                        wb_no += 1
                        wb.append({"srid": f"wb-{day:%m%d}-{wb_no:05d}", "sale_dt": day.isoformat(),
                                   "nm_id": int(catalog["products"][[p[0] for p in PRODUCTS].index(sku)]["listings"]["wb"]),
                                   "quantity": qty, "retail_price_withdisc_rub": unit,
                                   "ppvz_sales_commission": commission, "delivery_rub": logistics,
                                   "advert_rub": advertising})
            # пополнение: если остатка меньше чем на ~12 дней и ничего не едет — заказываем
            if stock[sku] < (d_oz + d_wb) * 12 and not any(x[1] == sku for x in incoming):
                order(sku, cost, rng.randint(50, 110), day + timedelta(days=rng.randint(4, 9)))
        day += timedelta(days=1)

    purchases = [p for p in purchases if p["date"] <= END.isoformat()]
    files = {
        "catalog.json": catalog,
        "purchases.json": {"comment": "Расширенный демо-набор (сгенерирован scripts/generate_demo_data.py)",
                           "documents": purchases},
        "ozon_postings.json": {"comment": "Расширенный демо-набор", "result": ozon},
        "wb_sales.json": {"comment": "Расширенный демо-набор", "data": wb},
    }
    for name, data in files.items():
        (OUT / name).write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{len(purchases)} поступлений, {len(ozon)} продаж Ozon, {len(wb)} продаж WB → {OUT}")


if __name__ == "__main__":
    main()
