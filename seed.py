"""Demo data so a stranger can try the system in 5 minutes: python seed.py"""

import random
from datetime import timedelta

from dotenv import load_dotenv

load_dotenv()

from app import db  # noqa: E402

PRODUCTS = [
    # name, urdu, aliases, unit, price (Rs), stock, min_stock
    ("Sugar (cheeni)", "چینی", "cheeni,chini,sugar", "kg", 160, 48, 10),
    ("Atta flour", "آٹا", "atta,aata,flour", "kg", 120, 75, 20),
    ("Cooking oil 1L", "تیل", "oil,tel,cooking oil", "bottle", 560, 22, 6),
    ("Banaspati ghee 1kg", "گھی", "ghee,banaspati", "pack", 590, 4, 6),
    ("Basmati rice", "چاول", "chawal,chawal basmati,rice", "kg", 380, 30, 8),
    ("Daal masoor", "دال مسور", "daal,dal,masoor", "kg", 340, 18, 5),
    ("Tea 190g", "چائے کی پتی", "chai,patti,chai ki patti,tea", "pack", 520, 15, 5),
    ("Milk pack 1L", "دودھ", "doodh,milk", "pack", 250, 3, 8),
    ("Surf 1kg", "سرف", "surf,detergent,washing powder", "pack", 450, 12, 4),
    ("Soap", "صابن", "sabun,soap", "pcs", 120, 40, 10),
    ("Eggs (dozen)", "انڈے", "anday,ande,eggs", "dozen", 360, 9, 4),
    ("Salt 800g", "نمک", "namak,salt", "pack", 70, 25, 6),
]
CUSTOMERS = [("Aslam Sahib", "0300-0000001"), ("Bilal (gali no. 3)", "0300-0000002"), ("Nasreen Baji", "0300-0000003")]


def main() -> None:
    db.init_db()
    if db.one("SELECT 1 AS x FROM products LIMIT 1"):
        print("Already seeded.")
        return
    random.seed(7)
    with db.connect() as conn:
        conn.executemany(
            "INSERT INTO products (name, urdu_name, aliases, unit, price, stock, min_stock) VALUES (?,?,?,?,?,?,?)",
            PRODUCTS,
        )
        conn.executemany("INSERT INTO customers (name, phone) VALUES (?, ?)", CUSTOMERS)
        prices = {r[0]: r[1] for r in conn.execute("SELECT id, price FROM products")}
        today = db.now_local().replace(hour=9, minute=0, second=0, microsecond=0)
        for back in (2, 1):  # two earlier days of history (stock is not reduced for these)
            day = today - timedelta(days=back)
            for n in range(random.randint(8, 12)):
                at = day + timedelta(minutes=37 * n)
                udhaar = random.random() < 0.3
                cust = random.randint(1, 3) if udhaar else None
                picks = random.sample(list(prices), random.randint(1, 4))
                lines = [(pid, random.choice([1, 1, 2, 3])) for pid in picks]
                total = sum(prices[p] * q for p, q in lines)
                cur = conn.execute(
                    "INSERT INTO sales (created_at, day, customer_id, payment, total) VALUES (?, ?, ?, ?, ?)",
                    (at.isoformat(timespec="seconds"), at.date().isoformat(), cust, "udhaar" if udhaar else "cash", total),
                )
                for pid, q in lines:
                    conn.execute(
                        "INSERT INTO sale_items (sale_id, product_id, qty, unit_price, line_total) VALUES (?,?,?,?,?)",
                        (cur.lastrowid, pid, q, prices[pid], prices[pid] * q),
                    )
                if udhaar:
                    conn.execute(
                        "INSERT INTO ledger (customer_id, sale_id, amount, kind, created_at, day) VALUES (?,?,?,'sale',?,?)",
                        (cust, cur.lastrowid, total, at.isoformat(timespec="seconds"), at.date().isoformat()),
                    )
    print(f"Seeded {len(PRODUCTS)} products, {len(CUSTOMERS)} customers and two days of sales.")


if __name__ == "__main__":
    main()
