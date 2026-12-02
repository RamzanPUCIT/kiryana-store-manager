"""Products (stock) and customers (udhaar khata)."""

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from . import db
from .auth import current_user
from .errors import ApiError

router = APIRouter(dependencies=[Depends(current_user)])


# ---------- products ----------
class ProductIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    urdu_name: str = ""
    aliases: str = ""
    unit: str = "pcs"
    price: int = Field(ge=0)
    stock: float = Field(default=0, ge=0)
    min_stock: float = Field(default=0, ge=0)


def get_product(pid: int) -> dict:
    p = db.one("SELECT * FROM products WHERE id = ?", (pid,))
    if not p:
        raise ApiError(404, "Product not found")
    return p


@router.get("/products", tags=["products"])
def list_products():
    return db.rows("SELECT * FROM products ORDER BY name")


@router.get("/products/low-stock", tags=["products"])
def low_stock():
    return db.rows("SELECT * FROM products WHERE stock <= min_stock ORDER BY stock - min_stock")


@router.get("/products/{pid}", tags=["products"])
def read_product(pid: int):
    return get_product(pid)


@router.post("/products", status_code=201, tags=["products"])
def create_product(body: ProductIn):
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO products (name, urdu_name, aliases, unit, price, stock, min_stock) VALUES (?,?,?,?,?,?,?)",
            (body.name.strip(), body.urdu_name, body.aliases, body.unit, body.price, body.stock, body.min_stock),
        )
    return get_product(cur.lastrowid)


@router.put("/products/{pid}", tags=["products"])
def update_product(pid: int, body: ProductIn):
    get_product(pid)
    with db.connect() as conn:
        conn.execute(
            """UPDATE products SET name=?, urdu_name=?, aliases=?, unit=?, price=?, stock=?, min_stock=?,
               updated_at=datetime('now') WHERE id=?""",
            (body.name.strip(), body.urdu_name, body.aliases, body.unit, body.price, body.stock, body.min_stock, pid),
        )
    return get_product(pid)


@router.delete("/products/{pid}", status_code=204, tags=["products"])
def delete_product(pid: int):
    get_product(pid)
    if db.one("SELECT 1 AS x FROM sale_items WHERE product_id = ? LIMIT 1", (pid,)):
        raise ApiError(409, "Product has sales history; set its stock to 0 instead")
    with db.connect() as conn:
        conn.execute("DELETE FROM products WHERE id = ?", (pid,))
    return Response(status_code=204)


# ---------- customers + udhaar khata ----------
class CustomerIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    phone: str = ""


class PaymentIn(BaseModel):
    amount: int = Field(gt=0)
    note: str = ""


def balance(cid: int) -> int:
    r = db.one("SELECT COALESCE(SUM(amount), 0) AS b FROM ledger WHERE customer_id = ?", (cid,))
    return int(r["b"])


def get_customer(cid: int) -> dict:
    c = db.one("SELECT * FROM customers WHERE id = ?", (cid,))
    if not c:
        raise ApiError(404, "Customer not found")
    return c


@router.get("/customers", tags=["udhaar khata"])
def list_customers():
    return db.rows(
        """SELECT c.*, COALESCE(SUM(l.amount), 0) AS balance
           FROM customers c LEFT JOIN ledger l ON l.customer_id = c.id
           GROUP BY c.id ORDER BY balance DESC, c.name"""
    )


@router.post("/customers", status_code=201, tags=["udhaar khata"])
def create_customer(body: CustomerIn):
    with db.connect() as conn:
        cur = conn.execute("INSERT INTO customers (name, phone) VALUES (?, ?)", (body.name.strip(), body.phone))
    return {**get_customer(cur.lastrowid), "balance": 0}


@router.get("/customers/{cid}/khata", tags=["udhaar khata"])
def khata(cid: int):
    c = get_customer(cid)
    entries = db.rows(
        "SELECT id, kind, amount, sale_id, note, created_at FROM ledger WHERE customer_id = ? ORDER BY id", (cid,)
    )
    return {**c, "balance": balance(cid), "entries": entries}


@router.post("/customers/{cid}/payments", status_code=201, tags=["udhaar khata"])
def receive_payment(cid: int, body: PaymentIn):
    get_customer(cid)
    owed = balance(cid)
    if body.amount > owed:
        raise ApiError(400, f"Payment is more than the balance owed (Rs {owed})")
    now = db.now_local()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO ledger (customer_id, amount, kind, note, created_at, day) VALUES (?, ?, 'payment', ?, ?, ?)",
            (cid, -body.amount, body.note, now.isoformat(timespec="seconds"), now.date().isoformat()),
        )
    return {"customer_id": cid, "paid": body.amount, "balance": balance(cid)}
